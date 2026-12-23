"""Run with python -m app.jobs.worker [--once]. Transport goes through Fetcher."""

import argparse
import asyncio
import json
import random
import signal
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.registry import build_providers
from app.core.logging import configure_logging, redact
from app.core.settings import Settings, ai_live_ready, get_settings
from app.crawlers.base.access import AccessGate, ResourceKind, SourcePolicy
from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.errors import FetchError, PolicyBlocked
from app.crawlers.base.fetcher import Fetcher, FetchResult, HttpFetcher
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.base.pacing import CooldownDeferred, PacingController, host_from_url
from app.crawlers.pipeline.registry import factory_for, register_default_adapters
from app.db import session_factory
from app.face_swap.worker import process_next_face_swap
from app.imagegen.worker import process_next as process_image
from app.intelligence.runner import run_pending_analyses
from app.jobs import service
from app.jobs.handlers import extract, persist
from app.jobs.queue import (
    claim,
    defer_job,
    defer_queued_jobs,
    fail,
    heartbeat,
    job_level,
    recover_expired,
)
from app.jobs.runs import refresh_run
from app.models import CrawlJob, CrawlRun, Source, utcnow
from app.repositories.catalog import CatalogRepository, IdentityConflict
from app.schemas.enums import CrawlLevel, JobState, ProviderProfile, RunState, WorkflowMode
from app.storage import LocalObjectStore, ObjectStore
from app.suppliers.sync import process_next_sync
from app.workflows.engine import process_next_workflow_job

SessionFactory = Callable[[], Session]
FetcherFactory = Callable[[CrawlRun, Callable[[], SourcePolicy]], Fetcher]


class RunStopped(PolicyBlocked):
    code = "run_stopped"


class GuardedFetcher:
    def __init__(
        self,
        inner: Fetcher,
        before: Callable[[], None],
        *,
        pace: Callable[[str], Awaitable[None]] | None = None,
        on_rate_limit: Callable[[str, str | None], Any] | None = None,
    ) -> None:
        self.inner = inner
        self.before = before
        self.pace = pace
        self.on_rate_limit = on_rate_limit
        self.results: list[FetchResult] = []

    async def fetch(
        self, url: str, *, level: CrawlLevel = CrawlLevel.DETAIL, resource: ResourceKind = "page"
    ) -> FetchResult:
        self.before()
        if self.pace is not None:
            await self.pace(url)
        result = await self.inner.fetch(url, level=level, resource=resource)
        if result.status >= 400:
            status = result.status
            raise FetchError(
                "access_restricted"
                if status in {401, 403}
                else "not_found"
                if status == 404
                else "rate_limited"
                if status == 429
                else "upstream_error"
                if status >= 500
                else "http_error",
                status=status,
                retryable=status == 429 or status >= 500,
                retry_after=result.headers.get("retry-after"),
            )
        self.results.append(result)
        return result


class Worker:
    def __init__(
        self,
        sessions: SessionFactory | None = None,
        *,
        settings: Settings | None = None,
        store: ObjectStore | None = None,
        fixtures_root: Path | None = None,
        fetcher_factory: FetcherFactory | None = None,
        clock: Callable[[], datetime] = utcnow,
        lease_seconds: float = 120,
        rng: random.Random | None = None,
    ) -> None:
        self.rng = rng or random.Random()
        self.sessions = sessions or session_factory()
        register_default_adapters()
        self.settings = settings or get_settings()
        self._reload_setup_settings = settings is None
        from app.setup.worker import WorkerSetupHooks

        self._setup_hooks = WorkerSetupHooks()
        self.store = store or LocalObjectStore(self.settings.object_storage_path)
        self.pacing = PacingController(self.store, self.settings, rng=self.rng)
        self.fixtures_root = fixtures_root
        self.fetcher_factory = fetcher_factory
        self.clock = clock
        self.owner = str(uuid4())
        self.lease_seconds = lease_seconds
        self.stopping = False

    def _pacing(self) -> PacingController:
        self.pacing.settings = self.settings
        return self.pacing

    def stop(self) -> None:
        self.stopping = True

    def _current(self, run_id: UUID, job_id: UUID) -> tuple[CrawlRun, Source]:
        with self.sessions() as session:
            run = session.get(CrawlRun, run_id, populate_existing=True)
            job = session.get(CrawlJob, job_id, populate_existing=True)
            if run is None or job is None or run.status in {RunState.CANCELED, RunState.BLOCKED}:
                raise RunStopped("run stopped")
            if (
                job.state != JobState.RUNNING
                or job.lease_owner != self.owner
                or job.lease_until is None
                or job.lease_until <= self.clock()
            ):
                raise RunStopped("lease lost")
            source = session.get(Source, run.source_id, populate_existing=True)
            assert source is not None
            session.expunge(run)
            session.expunge(source)
            return run, source

    async def _heartbeat(self, job_id: UUID) -> None:
        while True:
            await asyncio.sleep(max(0.05, self.lease_seconds / 3))
            with self.sessions() as session, session.begin():
                if not heartbeat(
                    session, job_id, self.owner, now=self.clock(), lease_seconds=self.lease_seconds
                ):
                    return

    def _pace_interval(self, run: CrawlRun, policy: SourcePolicy) -> float:
        """Seconds until the next request to this source may start."""
        assert policy.rate_limit is not None
        return self._pacing().pace_interval(run.mode, policy.rate_limit.requests_per_second)

    def _rate_limit_cooldown(
        self, source_id: UUID, retry_after: str | None, *, url: str | None = None
    ) -> float:
        """A 429 throttles the source & host: push next request time out and back off."""
        with self.sessions() as session, session.begin():
            # Same row lock as request reservations, so the write cannot interleave with one.
            session.execute(select(Source).where(Source.id == source_id).with_for_update())
            next_at = self._pacing().record_rate_limit(
                source_id, retry_after, host=host_from_url(url)
            )
        structlog.get_logger().warning(
            "crawl_source_cooldown",
            source_id=str(source_id),
            host=host_from_url(url),
            wait_seconds=round(max(0.0, next_at - time.time()), 1),
        )
        return next_at

    async def execute(self, job_id: UUID) -> None:
        start = time.monotonic()
        with self.sessions() as session:
            job = session.get(CrawlJob, job_id)
            assert job is not None
            run = session.get(CrawlRun, job.run_id)
            assert run is not None
            source = session.get(Source, run.source_id)
            assert source is not None
            session.expunge_all()

        def before() -> None:
            if self.stopping:
                raise RunStopped("worker shutting down")
            self._current(run.id, job.id)

        async def pace_for_url(url: str) -> None:
            before()
            with self.sessions() as session, session.begin():
                fresh = session.scalars(
                    select(Source).where(Source.id == source.id).with_for_update()
                ).one()
                policy = service.source_policy(fresh)
                AccessGate(self.settings).check(policy, CrawlLevel(job_level(job)))
                assert policy.rate_limit is not None
                wait = self._pacing().reserve_slot(
                    source.id,
                    mode=run.mode,
                    requests_per_second=policy.rate_limit.requests_per_second,
                    host=host_from_url(url),
                )
            if wait > 0:
                await asyncio.sleep(wait)
                before()

        def policy_provider() -> SourcePolicy:
            self._current(run.id, job.id)
            # Small operational records are separate from source raw documents.
            # Source row lock serializes reservations across worker processes; store
            # first so a DB rollback/crash can only consume budget conservatively.
            with self.sessions() as session, session.begin():
                fresh = session.scalars(
                    select(Source).where(Source.id == source.id).with_for_update()
                ).one()
                policy = service.source_policy(fresh)
                AccessGate(self.settings).check(policy, CrawlLevel(job_level(job)))
                assert policy.rate_limit is not None
                budget_key = f"jobs/budget/{run.id}.json"
                try:
                    requests = (
                        int(json.loads(self.store.get(budget_key))["reserved"])
                        if self.store.exists(budget_key)
                        else 0
                    )
                except (ValueError, KeyError, TypeError):
                    raise PolicyBlocked("invalid request accounting") from None
                if requests >= policy.rate_limit.max_requests_per_run:
                    raise PolicyBlocked("request budget reached")
                self.store.put(budget_key, json.dumps({"reserved": requests + 1}).encode())
            return policy

        guarded: GuardedFetcher | None = None
        heartbeat_task = asyncio.create_task(self._heartbeat(job.id))
        error: Exception | None = None
        try:
            fetcher = (
                self.fetcher_factory(run, policy_provider)
                if self.fetcher_factory
                else FixtureFetcher(
                    run.fixture_set or "",
                    fixtures_root=self.fixtures_root or service.FIXTURES_ROOT,
                    clock=self.clock,
                )
                if run.mode == "fixture"
                else HttpFetcher(self.settings, policy_provider)
            )
            guarded = GuardedFetcher(
                fetcher,
                before,
                pace=pace_for_url if run.mode == "live" else None,
                on_rate_limit=(
                    (
                        lambda url, retry_after: self._rate_limit_cooldown(
                            source.id, retry_after, url=url
                        )
                    )
                    if run.mode == "live"
                    else None
                ),
            )
            context = ExtractionContext(
                source_id=source.id,
                crawl_run_id=run.id,
                data_origin=run.data_origin,
                parser_version="1.1",
                selector_version=str(source.config.get("selector_version") or "unverified"),
            )
            result = await extract(factory_for(source.domain)(guarded, context), job)
            with self.sessions() as session, session.begin():
                current_source = session.scalars(
                    select(Source).where(Source.id == source.id).with_for_update()
                ).one()
                current_run = session.scalars(
                    select(CrawlRun).where(CrawlRun.id == run.id).with_for_update()
                ).one()
                current_job = session.scalars(
                    select(CrawlJob).where(CrawlJob.id == job.id).with_for_update()
                ).one()
                if (
                    current_job.state != JobState.RUNNING
                    or current_job.lease_owner != self.owner
                    or current_job.lease_until is None
                    or current_job.lease_until <= self.clock()
                ):
                    return
                repo = CatalogRepository(session)
                raw_ids: dict[str, UUID] = {}
                policy = service.source_policy(current_source)
                if current_run.mode == "live":
                    AccessGate(self.settings).check(policy, CrawlLevel(job_level(job)))
                allow_raw = run.mode == "fixture" or policy.permission_scope.raw_storage
                for fetched in guarded.results:
                    raw = repo.raw_document(
                        current_run,
                        current_source,
                        fetched,
                        self.store,
                        settings=self.settings,
                        policy=policy,
                        level=CrawlLevel(job_level(job)),
                    )
                    if raw:
                        raw_ids[fetched.final_url] = raw.id
                try:
                    state = persist(
                        session,
                        current_run,
                        current_job,
                        result,
                        guarded.results,
                        self.settings,
                        raw_ids=raw_ids,
                        allow_raw=allow_raw,
                    )
                except IdentityConflict:
                    state = JobState.FAILED
                    current_job.last_error = {
                        "code": "identity_conflict",
                        "message": "Ambiguous identity requires review",
                        "retryable": False,
                        "details": None,
                    }
                current_job.state = state
                current_job.lease_owner = None
                current_job.lease_until = None
                refresh_run(session, current_run, now=self.clock())
            if run.mode == "live" and guarded.results and state != JobState.FAILED:
                with self.sessions() as session, session.begin():
                    session.execute(select(Source).where(Source.id == source.id).with_for_update())
                    hosts = [h for r in guarded.results if (h := host_from_url(r.final_url))]
                    self._pacing().record_success(source.id, hosts=hosts)
        except CooldownDeferred as exc:
            error = exc
            available_dt = max(self.clock(), datetime.fromtimestamp(exc.until, UTC))
            with self.sessions() as session, session.begin():
                deferred_run = session.scalars(
                    select(CrawlRun).where(CrawlRun.id == run.id).with_for_update()
                ).one()
                deferred_job = session.scalars(
                    select(CrawlJob).where(CrawlJob.id == job.id).with_for_update()
                ).one()
                if (
                    deferred_job.state == JobState.RUNNING
                    and deferred_job.lease_owner == self.owner
                ):
                    defer_job(session, deferred_run, deferred_job, available_dt, now=self.clock())
            structlog.get_logger().info(
                "crawl_job_deferred",
                run_id=str(run.id),
                job_id=str(job.id),
                source=source.domain,
                host=exc.host,
                until=available_dt.isoformat(),
            )
        except Exception as exc:
            error = exc
            cooldown_until: float | None = None
            if run.mode == "live" and isinstance(exc, FetchError) and exc.code == "rate_limited":
                cooldown_until = self._rate_limit_cooldown(source.id, exc.retry_after, url=exc.url)
            with self.sessions() as session, session.begin():
                session.execute(select(Source).where(Source.id == source.id).with_for_update())
                failed_run = session.scalars(
                    select(CrawlRun).where(CrawlRun.id == run.id).with_for_update()
                ).one()
                failed_job = session.scalars(
                    select(CrawlJob).where(CrawlJob.id == job.id).with_for_update()
                ).one()
                if failed_job.state == JobState.RUNNING and failed_job.lease_owner == self.owner:
                    if isinstance(exc, RunStopped) and failed_run.status not in {
                        RunState.CANCELED,
                        RunState.BLOCKED,
                    }:
                        failed_job.state = (
                            JobState.RETRY_WAIT
                            if failed_job.attempt < failed_job.max_attempts
                            else JobState.FAILED
                        )
                        failed_job.available_at = self.clock()
                        failed_job.lease_owner = None
                        failed_job.lease_until = None
                        refresh_run(session, failed_run)
                    else:
                        fail(session, failed_run, failed_job, exc, now=self.clock())
                        if cooldown_until is not None:
                            cooldown_dt = max(
                                self.clock(), datetime.fromtimestamp(cooldown_until, UTC)
                            )
                            new_state: Any = failed_job.state
                            if (
                                new_state == JobState.RETRY_WAIT
                                and failed_job.available_at < cooldown_dt
                            ):
                                failed_job.available_at = cooldown_dt
                            defer_queued_jobs(session, source.id, cooldown_dt)
                            refresh_run(session, failed_run, now=self.clock())
        finally:
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)
            structlog.get_logger().info(
                "crawl_job_finished",
                run_id=str(run.id),
                job_id=str(job.id),
                source=source.domain,
                level=job_level(job),
                timing_ms=round((time.monotonic() - start) * 1000),
                error_code=(
                    "cooldown_deferred"
                    if isinstance(error, CooldownDeferred)
                    else getattr(error, "code", "parse_error")
                    if error
                    else None
                ),
                error_type=type(error).__name__ if error else None,
                error_host=host_from_url(getattr(error, "url", None)) if error else None,
                retry_after=getattr(error, "retry_after", None) if error else None,
                error_message=(" ".join(str(redact(str(error))).split())[:240] if error else None),
            )

    async def drain(self, *, run_id: UUID | None = None) -> int:
        """Drain ready jobs in round-robin (image, workflow, crawl); delayed retries wait."""
        processed = 0
        while not self.stopping:
            if self._reload_setup_settings:
                self.settings = get_settings()
            self._setup_hooks.tick(self.sessions, self.settings, self.owner)
            sync_processed = run_id is None and await process_next_sync(
                self.sessions, self.settings, self.store, self.owner
            )
            if sync_processed:
                processed += 1
            image_processed = run_id is None and await process_image(
                self.sessions, self.settings, self.store, self.owner
            )
            if image_processed:
                processed += 1
            face_swap_processed = run_id is None and await process_next_face_swap(
                self.sessions, self.settings, self.store, self.owner
            )
            if face_swap_processed:
                processed += 1
            workflow_processed = run_id is None and await process_next_workflow_job(
                self.sessions,
                self.settings,
                self.store,
                self.owner,
                clock=self.clock,
                lease_seconds=self.lease_seconds,
            )
            if workflow_processed:
                processed += 1
            analysis_processed = False
            if run_id is None:
                mock_providers = build_providers(
                    self.settings, ProviderProfile.MOCK, mode=WorkflowMode.FIXTURE
                )
                done_analyses = await run_pending_analyses(
                    self.sessions, mock_providers, limit=1, store=self.store
                )
                if done_analyses:
                    analysis_processed = True
                    processed += len(done_analyses)
                elif (
                    ai_live_ready(self.settings)[0] and self.settings.ai_vision_provider == "gemini"
                ):
                    live_providers = build_providers(
                        self.settings, ProviderProfile.CONFIGURED, mode=WorkflowMode.LIVE
                    )
                    done_live = await run_pending_analyses(
                        self.sessions, live_providers, limit=1, store=self.store
                    )
                    if done_live:
                        analysis_processed = True
                        processed += len(done_live)
            with self.sessions() as session, session.begin():
                recover_expired(session, now=self.clock())
                job = claim(
                    session,
                    self.owner,
                    now=self.clock(),
                    lease_seconds=self.lease_seconds,
                    concurrency=self.settings.crawl_default_concurrency,
                    run_id=run_id,
                )
                claimed_id = job.id if job else None
            if claimed_id is None:
                if sync_processed or image_processed or workflow_processed or analysis_processed:
                    continue
                break
            await self.execute(claimed_id)
            processed += 1
        return processed

    async def run(self, *, once: bool = False) -> None:
        while not self.stopping:
            await self.drain()
            if once:
                return
            await asyncio.sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser(description="POD leased crawler worker")
    parser.add_argument("--once", action="store_true", help="Drain ready jobs and exit")
    args = parser.parse_args()
    configure_logging()
    worker = Worker()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda _signum, _frame: worker.stop())
    asyncio.run(worker.run(once=args.once))


if __name__ == "__main__":
    main()
