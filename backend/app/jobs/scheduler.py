"""Run with python -m app.jobs.scheduler [--once]. Disabled by default."""

import argparse
import asyncio
import signal
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from croniter import CroniterBadCronError, croniter
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.crawlers.base.access import AccessGate
from app.crawlers.base.errors import CrawlError
from app.db import session_factory
from app.jobs import service
from app.jobs.errors import RunConflict, RunInvalid, RunNotPermitted
from app.models import CrawlRun, Source, utcnow
from app.schemas.api import CrawlLimits, CrawlRunCreate, SourceConfig
from app.schemas.enums import CrawlLevel

SessionFactory = Callable[[], Session]


def prev_scheduled_instant(schedule: str, timezone_name: str, now_utc: datetime) -> datetime:
    """Return the latest cron instant <= now_utc, normalized to UTC."""
    if now_utc.tzinfo is None:
        raise ValueError("clock must return timezone-aware UTC datetime")
    tz = ZoneInfo(timezone_name)
    now_local = now_utc.astimezone(tz)
    prev_local = croniter(schedule, now_local + timedelta(microseconds=1)).get_prev(datetime)
    return prev_local.astimezone(UTC)


class Scheduler:
    def __init__(
        self,
        sessions: SessionFactory | None = None,
        *,
        settings: Settings | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.sessions = sessions or session_factory()
        self.settings = settings or get_settings()
        self.clock = clock
        self.stopping = False

    def stop(self) -> None:
        self.stopping = True

    def _can_run_live(self, source: Source) -> list[CrawlLevel] | None:
        try:
            policy = service.source_policy(source)
            AccessGate(self.settings).check(policy, CrawlLevel.DISCOVERY)
        except (CrawlError, ValidationError):
            return None
        levels = [
            lvl
            for lvl in (CrawlLevel.DISCOVERY, CrawlLevel.DETAIL)
            if lvl in policy.permission_scope.levels
        ]
        return levels or [CrawlLevel.DISCOVERY]

    def _schedule_source(self, source_id: UUID, now_utc: datetime) -> UUID | None:
        logger = structlog.get_logger()
        with self.sessions() as session, session.begin():
            source = session.get(Source, source_id)
            if source is None:
                return None
            try:
                config = SourceConfig.model_validate(source.config)
            except ValidationError:
                logger.warning(
                    "schedule_skipped_invalid_config",
                    source_id=str(source.id),
                    domain=source.domain,
                )
                return None

            if not config.schedule or not config.schedule.strip():
                return None

            try:
                due_at_utc = prev_scheduled_instant(config.schedule, config.timezone, now_utc)
            except (CroniterBadCronError, ZoneInfoNotFoundError, ValueError) as exc:
                logger.warning(
                    "schedule_invalid",
                    source_id=str(source.id),
                    domain=source.domain,
                    schedule=config.schedule,
                    timezone=config.timezone,
                    error=str(exc),
                )
                return None

            latest_created_at = session.scalar(
                select(CrawlRun.created_at)
                .where(CrawlRun.source_id == source.id, CrawlRun.trigger == "schedule")
                .order_by(CrawlRun.created_at.desc(), CrawlRun.id.desc())
                .limit(1)
            )
            if latest_created_at is not None and latest_created_at.astimezone(UTC) >= due_at_utc:
                return None

            live_levels = self._can_run_live(source)
            fixture_set = getattr(config, "fixture_set", None)
            if live_levels is not None:
                body = CrawlRunCreate(
                    source_id=source.id,
                    mode="live",
                    levels=live_levels,
                    limits=CrawlLimits(deep_crawl_budget=config.deep_crawl_budget),
                )
            elif isinstance(fixture_set, str) and fixture_set:
                body = CrawlRunCreate(
                    source_id=source.id,
                    mode="fixture",
                    fixture_set=fixture_set,
                    levels=[CrawlLevel.DISCOVERY, CrawlLevel.DETAIL],
                    limits=CrawlLimits(deep_crawl_budget=config.deep_crawl_budget),
                )
            else:
                logger.info(
                    "blocked: source not approved",
                    source_id=str(source.id),
                    domain=source.domain,
                    access_status=source.access_status.value,
                )
                return None

            try:
                run = service.create_run(session, body, actor="scheduler")
            except RunConflict:
                logger.info(
                    "schedule_skipped_conflict",
                    source_id=str(source.id),
                    domain=source.domain,
                )
                return None
            except RunNotPermitted:
                logger.info(
                    "blocked: source not approved",
                    source_id=str(source.id),
                    domain=source.domain,
                )
                return None
            except RunInvalid as exc:
                logger.warning(
                    "schedule_skipped_invalid",
                    source_id=str(source.id),
                    domain=source.domain,
                    error=exc.message,
                )
                return None

            run.trigger = "schedule"
            run.created_at = now_utc
            session.flush()
            logger.info(
                "schedule_run_created",
                run_id=str(run.id),
                source_id=str(source.id),
                domain=source.domain,
                mode=run.mode,
                scheduled_for=due_at_utc.isoformat(),
            )
            return run.id

    def tick(self) -> list[UUID]:
        """Evaluate all configured sources once and enqueue due runs."""
        logger = structlog.get_logger()
        if not self.settings.crawl_scheduler_enabled:
            logger.info("scheduler_disabled")
            return []

        now_utc = self.clock().astimezone(UTC)
        with self.sessions() as session:
            source_ids = list(session.scalars(select(Source.id).order_by(Source.created_at, Source.id)))

        created: list[UUID] = []
        for source_id in source_ids:
            if self.stopping:
                break
            run_id = self._schedule_source(source_id, now_utc)
            if run_id is not None:
                created.append(run_id)
        return created

    async def run(self, *, once: bool = False, poll_interval: float = 15.0) -> None:
        if not self.settings.crawl_scheduler_enabled:
            structlog.get_logger().info("scheduler_disabled")
            return
        while not self.stopping:
            self.tick()
            if once:
                return
            await asyncio.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="POD crawl scheduler")
    parser.add_argument("--once", action="store_true", help="Evaluate schedules once and exit")
    args = parser.parse_args()
    configure_logging()
    scheduler = Scheduler()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda _signum, _frame: scheduler.stop())
    asyncio.run(scheduler.run(once=args.once))


if __name__ == "__main__":
    main()
