"""Optional daily workflow scheduler (disabled by default)."""

import argparse
import asyncio
import signal
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from croniter import CroniterBadCronError, croniter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.db import session_factory
from app.models import Source, Supplier, WorkflowRun, utcnow
from app.schemas.enums import (
    AccessStatus,
    DataOrigin,
    ProviderProfile,
    SupplierApproval,
    WorkflowMode,
)
from app.schemas.setup import AutomationScheduleV1
from app.schemas.workflow import DevelopmentRunCreate
from app.setup.errors import SetupError
from app.setup.runs import start_run
from app.setup.state import read_setting
from app.workflows.engine import create_run
from app.workflows.errors import WorkflowControlError

SessionFactory = Callable[[], Session]


def prev_scheduled_instant(schedule: str, timezone_name: str, now_utc: datetime) -> datetime:
    if now_utc.tzinfo is None:
        raise ValueError("clock must return timezone-aware UTC datetime")
    tz = ZoneInfo(timezone_name)
    now_local = now_utc.astimezone(tz)
    prev_local = croniter(schedule, now_local + timedelta(microseconds=1)).get_prev(datetime)
    return prev_local.astimezone(UTC)


class WorkflowScheduler:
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

    def tick(self) -> UUID | None:
        logger = structlog.get_logger()
        with self.sessions() as session, session.begin():
            saved = read_setting(session, "automation_schedule")
            if isinstance(saved, dict):
                schedule = AutomationScheduleV1.model_validate(saved)
                if (
                    not schedule.enabled
                    or read_setting(session, "live_pilot_passed", False) is not True
                ):
                    return None
                now = self.clock().astimezone(UTC)
                due = prev_scheduled_instant(schedule.cron, schedule.timezone, now)
                # Skip old slots after downtime; never replay a backlog.
                if now - due > timedelta(seconds=60):
                    return None
                key = f"automation:daily:{due.isoformat()}"
                if session.scalar(select(WorkflowRun.id).where(WorkflowRun.idempotency_key == key)):
                    return None
                try:
                    run = start_run(
                        session,
                        self.settings.model_copy(
                            update={"daily_idea_target": schedule.daily_idea_target}
                        ),
                        profile=schedule.profile,
                        actor="workflow_scheduler",
                        idempotency_key=key,
                    )
                    return run.id
                except (SetupError, WorkflowControlError) as exc:
                    logger.info("workflow_schedule_blocked", error_type=type(exc).__name__)
                    return None
        if not self.settings.workflow_scheduler_enabled:
            logger.info("workflow_scheduler_disabled")
            return None
        cron_expr = (self.settings.workflow_schedule_cron or "").strip()
        if not cron_expr:
            logger.warning("workflow_scheduler_missing_cron")
            return None

        now_utc = self.clock().astimezone(UTC)
        try:
            due_at_utc = prev_scheduled_instant(cron_expr, self.settings.app_timezone, now_utc)
        except (CroniterBadCronError, ZoneInfoNotFoundError, ValueError) as exc:
            logger.warning("workflow_schedule_invalid", schedule=cron_expr, error=str(exc))
            return None

        schedule_key = f"daily:{due_at_utc.isoformat()}"
        with self.sessions() as session, session.begin():
            mode = WorkflowMode.LIVE if self.settings.ai_workflow_enabled else WorkflowMode.FIXTURE
            profile = (
                ProviderProfile.CONFIGURED
                if mode == WorkflowMode.LIVE and self.settings.ai_live_enabled
                else ProviderProfile.MOCK
            )
            origin = DataOrigin.AUTHORIZED_LIVE if mode == WorkflowMode.LIVE else DataOrigin.FIXTURE
            source_ids = list(
                session.scalars(
                    select(Source.id).where(Source.access_status == AccessStatus.APPROVED)
                )
            )
            supplier_ids = list(
                session.scalars(
                    select(Supplier.id).where(
                        Supplier.approval_status == SupplierApproval.APPROVED,
                        Supplier.data_origin == origin
                        if mode == WorkflowMode.FIXTURE
                        else Supplier.data_origin.in_(
                            [DataOrigin.AUTHORIZED_LIVE, DataOrigin.AUTHORIZED_IMPORT]
                        ),
                    )
                )
            )
            body = DevelopmentRunCreate(
                mode=mode,
                provider_profile=profile,
                market_source_ids=source_ids,
                supplier_ids=supplier_ids,
                market="US",
                target_ideas=5,
                max_candidates=10,
                max_images=10,
                max_cost_usd=(
                    self.settings.ai_run_budget_usd
                    if profile == ProviderProfile.CONFIGURED
                    else Decimal("0.00")
                ),
                snapshot_cutoff=None,
                reuse_existing_crawl=True,
            )
            try:
                run = create_run(
                    session,
                    body,
                    actor="workflow_scheduler",
                    settings=self.settings,
                    schedule_key=schedule_key,
                    now=now_utc,
                )
                return run.id
            except WorkflowControlError as exc:
                logger.info("workflow_schedule_skipped", code=exc.code, message=exc.message)
                return None

    async def run(self, *, once: bool = False, poll_interval: float = 15.0) -> None:
        while not self.stopping:
            self.tick()
            if once:
                return
            await asyncio.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="POD workflow scheduler")
    parser.add_argument("--once", action="store_true", help="Evaluate schedule once and exit")
    args = parser.parse_args()
    configure_logging()
    scheduler = WorkflowScheduler()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda _signum, _frame: scheduler.stop())
    asyncio.run(scheduler.run(once=args.once))


if __name__ == "__main__":
    main()
