"""Public API write services. Flush only; HTTP/CLI callers own transactions."""

from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import structlog
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.logging import redact
from app.core.settings import get_settings
from app.crawlers.base.access import AccessGate, SourcePolicy
from app.crawlers.base.errors import CrawlError
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.pipeline.normalize import canonical_url, content_hash
from app.jobs.errors import RunConflict, RunInvalid, RunNotFound, RunNotPermitted
from app.jobs.queue import enqueue, job_level
from app.jobs.runs import ACTIVE_RUNS, refresh_run
from app.models import Collection, CrawlJob, CrawlRun, Source, utcnow
from app.schemas.api import CrawlRunCreate, DiscoverCollectionPayload, RunCounters, SourceConfig
from app.schemas.enums import CrawlLevel, DataOrigin, JobState, JobType, RunState

# Tests may replace this path with tests/fakes; user input is a safe set name only.
FIXTURES_ROOT = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


def source_policy(source: Source) -> SourcePolicy:
    config = SourceConfig.model_validate(source.config)
    return SourcePolicy(
        access_status=source.access_status,
        permission_ref=source.permission_ref,
        approved_by=source.approved_by,
        expires_at=source.expires_at,
        permission_scope=source.permission_scope,
        rate_limit=source.rate_limit,
        allowed_hosts=config.allowed_hosts,
        image_cdn_hosts=config.image_cdn_hosts,
    )


def check_live(source: Source, levels: list[CrawlLevel]) -> None:
    try:
        for level in levels:
            AccessGate(get_settings()).check(source_policy(source), level)
    except (CrawlError, ValidationError) as exc:
        raise RunNotPermitted("Live run is outside the current source permission") from exc


def create_run(session: Session, body: CrawlRunCreate, *, actor: str) -> CrawlRun:
    """Validate policy/config and seed a queued run; raises typed 403/409/422/404 errors."""
    source = session.scalars(
        select(Source)
        .where(Source.id == body.source_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if source is None:
        raise RunNotFound("Source does not exist")
    if session.scalar(
        select(CrawlRun.id)
        .where(CrawlRun.source_id == source.id, CrawlRun.status.in_(ACTIVE_RUNS))
        .limit(1)
    ):
        raise RunConflict("An active run already exists for this source")
    try:
        config = SourceConfig.model_validate(source.config)
        policy = source_policy(source)
        if body.mode == "fixture":
            assert body.fixture_set is not None
            FixtureFetcher(body.fixture_set, fixtures_root=FIXTURES_ROOT)
        else:
            check_live(source, list(dict.fromkeys([CrawlLevel.DISCOVERY, *body.levels])))
            if not config.allowed_hosts:
                raise RunInvalid("Live runs require an explicit allowed_hosts list")
        collections = (
            list(
                session.scalars(
                    select(Collection).where(
                        Collection.id.in_(body.collection_ids), Collection.source_id == source.id
                    )
                )
            )
            if body.collection_ids
            else []
        )
        if len(collections) != len(set(body.collection_ids)):
            raise RunInvalid("Collection IDs must belong to this source")
        targets = (
            [item.canonical_url for item in collections]
            if body.collection_ids
            else config.seed_collection_urls
        )
        if not targets:
            raise RunInvalid("At least one seed collection URL is required")
        allowed = set(config.allowed_hosts or [source.domain])
        for target in targets:
            canonical_url(target)
            if urlsplit(target).hostname not in allowed:
                raise RunInvalid("Seed collection host is outside source configuration")
    except (OSError, ValueError, CrawlError) as exc:
        raise RunInvalid("Invalid fixture set or source configuration") from exc
    run = CrawlRun(
        source_id=source.id,
        mode=body.mode,
        fixture_set=body.fixture_set,
        levels=[item.value for item in body.levels],
        data_origin=DataOrigin.FIXTURE if body.mode == "fixture" else DataOrigin.AUTHORIZED_LIVE,
        limits=body.limits.model_dump(mode="json"),
        collection_ids=[str(item) for item in body.collection_ids],
        status=RunState.QUEUED,
        counters=RunCounters().model_dump(),
        policy_version=content_hash(policy.model_dump(mode="json")),
    )
    session.add(run)
    session.flush()
    for target in targets:
        collection_id = next(
            (item.id for item in collections if item.canonical_url == target), None
        )
        enqueue(
            session,
            run,
            JobType.DISCOVER_COLLECTION,
            target,
            DiscoverCollectionPayload(
                collection_url=target,
                collection_id=collection_id,
                visited_cursors=[canonical_url(target)],
            ),
            priority=10,
            max_attempts=get_settings().crawl_max_attempts,
        )
    refresh_run(session, run)
    structlog.get_logger().info(
        "run_created", run_id=str(run.id), actor=redact(actor), mode=run.mode
    )
    return run


def cancel_run(
    session: Session, run_id: UUID, *, reason: str | None = None, actor: str = "system"
) -> CrawlRun:
    """Cancel pending work; in-flight handlers may finish safe persistence without fetching."""
    run = session.get(CrawlRun, run_id)
    if run is None:
        raise RunNotFound("Run does not exist")
    session.execute(select(Source.id).where(Source.id == run.source_id).with_for_update())
    session.refresh(run, with_for_update=True)
    if run.status in ACTIVE_RUNS:
        run.status = RunState.CANCELED
        run.finished_at = utcnow()
        session.execute(
            update(CrawlJob)
            .where(
                CrawlJob.run_id == run.id,
                CrawlJob.state.in_([JobState.QUEUED, JobState.RETRY_WAIT]),
            )
            .values(state=JobState.CANCELED)
        )
        refresh_run(session, run)
    structlog.get_logger().info(
        "run_canceled", run_id=str(run.id), actor=redact(actor), reason=redact(reason)
    )
    return run


def retry_job(
    session: Session, job_id: UUID, *, reason: str | None = None, actor: str = "system"
) -> CrawlJob:
    """Retry failed/retry_wait work; blocked work requires currently approved live policy.

    Reset the bounded attempt window on explicit administrative retry. Canceled runs
    cannot be restarted, and a different active run for the source is a conflict.
    """
    # Match claim/handler lock order: source, run, job.
    candidate = session.get(CrawlJob, job_id)
    if candidate is None:
        raise RunNotFound("Job does not exist")
    run = session.get(CrawlRun, candidate.run_id)
    assert run is not None
    source = session.scalars(
        select(Source)
        .where(Source.id == run.source_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    session.refresh(run, with_for_update=True)
    session.refresh(candidate, with_for_update=True)
    if run.status == RunState.CANCELED or candidate.state not in {
        JobState.FAILED,
        JobState.RETRY_WAIT,
        JobState.BLOCKED,
    }:
        raise RunConflict("Job is not eligible for retry")
    if session.scalar(
        select(CrawlRun.id)
        .where(
            CrawlRun.source_id == source.id, CrawlRun.id != run.id, CrawlRun.status.in_(ACTIVE_RUNS)
        )
        .limit(1)
    ):
        raise RunConflict("A different run is active for the source")
    if run.mode == "live" or candidate.state == JobState.BLOCKED:
        check_live(source, [CrawlLevel(job_level(candidate))])
    candidate.state = JobState.QUEUED
    candidate.attempt = 0
    candidate.available_at = utcnow()
    candidate.lease_owner = None
    candidate.lease_until = None
    candidate.last_error = None
    run.status = RunState.QUEUED
    run.finished_at = None
    refresh_run(session, run)
    structlog.get_logger().info(
        "job_retried",
        job_id=str(candidate.id),
        run_id=str(run.id),
        actor=redact(actor),
        reason=redact(reason),
    )
    return candidate
