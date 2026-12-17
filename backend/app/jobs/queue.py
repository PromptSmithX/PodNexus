"""PostgreSQL leased queue. Higher integer priorities run first, then due time/ID."""

import json
import math
import random
from collections.abc import Callable
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.logging import redact
from app.crawlers.base.errors import AccessDenied, FetchError, PolicyBlocked
from app.crawlers.pipeline.normalize import canonical_url
from app.jobs.runs import ACTIVE_RUNS, refresh_run
from app.models import CrawlJob, CrawlRun, MarketProduct, Source, utcnow
from app.repositories.catalog import diagnostic
from app.schemas.api import (
    DiscoverCollectionPayload,
    ExtractPersonalizationPayload,
    ExtractProductPayload,
)
from app.schemas.enums import JobState, JobType, RunState
from app.schemas.extraction import context_key

Payload = DiscoverCollectionPayload | ExtractProductPayload | ExtractPersonalizationPayload
TRANSIENT_CODES = {"timeout", "network_error", "rate_limited", "upstream_error"}
BLOCK_CODES = {"access_denied", "policy_blocked", "access_restricted", "captcha_suspected"}


def job_level(job: CrawlJob) -> str:
    return {
        JobType.DISCOVER_COLLECTION: "discovery",
        JobType.EXTRACT_PRODUCT: "detail",
        JobType.EXTRACT_PERSONALIZATION: "personalization",
    }[job.job_type]


def enqueue(
    session: Session,
    run: CrawlRun,
    job_type: JobType,
    target_url: str,
    payload: Payload,
    *,
    priority: int = 0,
    max_attempts: int = 3,
    now: datetime | None = None,
) -> CrawlJob:
    target = canonical_url(target_url)
    if isinstance(payload, DiscoverCollectionPayload):
        payload = payload.model_copy(update={"collection_url": target})
    else:
        payload = payload.model_copy(update={"product_url": target})
    discriminator = (
        payload.cursor
        if isinstance(payload, DiscoverCollectionPayload)
        else context_key(payload.market_context)
        if isinstance(payload, ExtractProductPayload)
        else "personalization"
    )
    key = json.dumps([str(run.id), job_type.value, target, discriminator], separators=(",", ":"))
    session.execute(
        insert(CrawlJob)
        .values(
            run_id=run.id,
            job_type=job_type,
            target_url=target,
            dedup_key=key,
            payload=payload.model_dump(mode="json"),
            priority=priority,
            max_attempts=max_attempts,
            available_at=now or utcnow(),
        )
        .on_conflict_do_nothing(index_elements=[CrawlJob.dedup_key])
    )
    return session.scalars(select(CrawlJob).where(CrawlJob.dedup_key == key)).one()


def recover_expired(session: Session, *, now: datetime | None = None) -> int:
    instant = now or utcnow()
    candidates = list(
        session.execute(
            select(CrawlJob.id, CrawlRun.source_id, CrawlRun.id)
            .join(CrawlRun, CrawlRun.id == CrawlJob.run_id)
            .where(CrawlJob.state == JobState.RUNNING, CrawlJob.lease_until <= instant)
        )
    )
    run_ids: set[UUID] = set()
    recovered = 0
    for job_id, source_id, run_id in candidates:
        if (
            session.scalar(
                select(Source.id).where(Source.id == source_id).with_for_update(skip_locked=True)
            )
            is None
        ):
            continue
        run = session.scalars(select(CrawlRun).where(CrawlRun.id == run_id).with_for_update()).one()
        job = session.scalars(
            select(CrawlJob)
            .where(
                CrawlJob.id == job_id,
                CrawlJob.state == JobState.RUNNING,
                CrawlJob.lease_until <= instant,
            )
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if job is None:
            continue
        recovered += 1
        if run.status == RunState.CANCELED:
            job.state = JobState.CANCELED
        elif run.status == RunState.BLOCKED:
            job.state = JobState.BLOCKED
        else:
            job.state = JobState.RETRY_WAIT if job.attempt < job.max_attempts else JobState.FAILED
        job.available_at = instant
        job.lease_owner = None
        job.lease_until = None
        job.last_error = {
            "code": "lease_expired",
            "message": "Worker lease expired",
            "retryable": job.state == JobState.RETRY_WAIT,
            "details": None,
        }
        run_ids.add(job.run_id)
    for run_id in run_ids:
        locked = session.scalars(
            select(CrawlRun).where(CrawlRun.id == run_id).with_for_update()
        ).one()
        refresh_run(session, locked, now=instant)
    return recovered


def claim(
    session: Session,
    owner: str,
    *,
    now: datetime | None = None,
    lease_seconds: float = 120,
    concurrency: int = 1,
    run_id: UUID | None = None,
) -> CrawlJob | None:
    """Claim without waiting on another claimer; caller commits before executing."""
    instant = now or utcnow()
    due = (
        CrawlJob.state.in_([JobState.QUEUED, JobState.RETRY_WAIT]),
        CrawlJob.available_at <= instant,
        CrawlJob.attempt < CrawlJob.max_attempts,
        CrawlRun.status.in_(ACTIVE_RUNS),
    )
    candidates = select(CrawlJob).join(CrawlRun, CrawlRun.id == CrawlJob.run_id).where(*due)
    if run_id is not None:
        candidates = candidates.where(CrawlJob.run_id == run_id)
    # Serialize the source's capacity check across processes, skipping busy sources.
    source_ids = session.scalars(
        select(CrawlRun.source_id)
        .join(CrawlJob, CrawlRun.id == CrawlJob.run_id)
        .where(*due, *([CrawlJob.run_id == run_id] if run_id else []))
        .order_by(CrawlJob.priority.desc(), CrawlJob.available_at, CrawlJob.id)
    )
    for source_id in dict.fromkeys(source_ids):
        source = session.scalars(
            select(Source).where(Source.id == source_id).with_for_update(skip_locked=True)
        ).one_or_none()
        if source is None:
            continue
        active = (
            session.scalar(
                select(func.count())
                .select_from(CrawlJob)
                .join(CrawlRun, CrawlRun.id == CrawlJob.run_id)
                .where(
                    CrawlRun.source_id == source.id,
                    CrawlJob.state == JobState.RUNNING,
                    CrawlJob.lease_until > instant,
                )
            )
            or 0
        )
        if active >= concurrency:
            continue
        job = session.scalars(
            candidates.where(CrawlRun.source_id == source.id)
            .order_by(CrawlJob.priority.desc(), CrawlJob.available_at, CrawlJob.id)
            .limit(1)
            .with_for_update(of=CrawlJob, skip_locked=True)
        ).one_or_none()
        if job is None:
            continue
        job.state = JobState.RUNNING
        job.attempt += 1
        job.lease_owner = owner
        job.lease_until = instant + timedelta(seconds=lease_seconds)
        run = session.scalars(
            select(CrawlRun).where(CrawlRun.id == job.run_id).with_for_update()
        ).one()
        run.status = RunState.RUNNING
        run.started_at = run.started_at or instant
        refresh_run(session, run, now=instant)
        session.flush()
        return job
    return None


def heartbeat(
    session: Session,
    job_id: UUID,
    owner: str,
    *,
    now: datetime | None = None,
    lease_seconds: float = 120,
) -> bool:
    instant = now or utcnow()
    return (
        session.execute(
            update(CrawlJob)
            .where(
                CrawlJob.id == job_id,
                CrawlJob.state == JobState.RUNNING,
                CrawlJob.lease_owner == owner,
                CrawlJob.lease_until > instant,
            )
            .values(lease_until=instant + timedelta(seconds=lease_seconds))
            .returning(CrawlJob.id)
        ).scalar_one_or_none()
        is not None
    )


def defer_queued_jobs(session: Session, source_id: UUID, available_at: datetime) -> int:
    """Push queued jobs of a rate-limited source out until cooldown expires."""
    run_ids = select(CrawlRun.id).where(
        CrawlRun.source_id == source_id,
        CrawlRun.status.in_(ACTIVE_RUNS),
    )
    result = session.execute(
        update(CrawlJob)
        .where(
            CrawlJob.run_id.in_(run_ids),
            CrawlJob.state == JobState.QUEUED,
            CrawlJob.available_at < available_at,
        )
        .values(available_at=available_at)
        .returning(CrawlJob.id)
    )
    return len(result.all())


def defer_job(
    session: Session,
    run: CrawlRun,
    job: CrawlJob,
    available_at: datetime,
    *,
    now: datetime | None = None,
) -> None:
    """Return a claimed job to queue/retry_wait without consuming an attempt."""
    instant = now or utcnow()
    if job.attempt > 0:
        job.attempt -= 1
    job.state = JobState.RETRY_WAIT if job.attempt > 0 else JobState.QUEUED
    job.available_at = available_at
    job.lease_owner = None
    job.lease_until = None
    refresh_run(session, run, now=instant)


def retry_delay(
    attempt: int,
    *,
    retry_after: str | None = None,
    now: datetime | None = None,
    jitter: Callable[[], float] = random.random,
    base: float = 5,
    cap: float = 300,
) -> float:
    delay = min(cap, base * 2 ** min(max(attempt - 1, 0), 20))
    delay = min(cap, delay * (0.5 + jitter() * 0.5))
    if retry_after:
        try:
            requested = float(retry_after)
        except ValueError:
            try:
                requested = (parsedate_to_datetime(retry_after) - (now or utcnow())).total_seconds()
            except (TypeError, ValueError, OverflowError):
                requested = 0
        if math.isfinite(requested):
            maximum_wait = (
                datetime.max.replace(tzinfo=(now or utcnow()).tzinfo) - (now or utcnow())
            ).total_seconds() - 1
            delay = max(delay, min(requested, maximum_wait))
    return float(max(0, delay))


# A site that answers 429 usually throttles the whole client for minutes, not seconds:
# give rate-limited jobs more, slower attempts than other transient errors.
RATE_LIMIT_MIN_ATTEMPTS = 8
RATE_LIMIT_BASE_DELAY = 60.0
RATE_LIMIT_MAX_DELAY = 900.0


def _attempt_limit(job: CrawlJob, code: str, status: int | None) -> int:
    if (code == "rate_limited" or status == 429) and job.max_attempts < RATE_LIMIT_MIN_ATTEMPTS:
        # Stored on the job so claim() and lease recovery see the same budget.
        job.max_attempts = RATE_LIMIT_MIN_ATTEMPTS
    return job.max_attempts


def fail(
    session: Session,
    run: CrawlRun,
    job: CrawlJob,
    error: Exception,
    *,
    now: datetime | None = None,
    jitter: Callable[[], float] = random.random,
) -> None:
    instant = now or utcnow()
    code = getattr(error, "code", "parse_error")
    status = error.status if isinstance(error, FetchError) else None
    blocked = (
        isinstance(error, (AccessDenied, PolicyBlocked))
        or code in BLOCK_CODES
        or status in {401, 403}
    )
    transient = not blocked and (
        code in TRANSIENT_CODES or status == 429 or (status is not None and 500 <= status < 600)
    )
    if run.status == RunState.CANCELED:
        job.state = JobState.CANCELED
    elif blocked:
        job.state = JobState.BLOCKED
        run.status = RunState.BLOCKED
        # A restriction stops all pending work for this source, across runs.
        other_runs = list(
            session.scalars(
                select(CrawlRun)
                .where(CrawlRun.source_id == run.source_id, CrawlRun.status.in_(ACTIVE_RUNS))
                .with_for_update()
            )
        )
        for other in [run, *other_runs]:
            other.status = RunState.BLOCKED
            other.finished_at = instant
            session.execute(
                update(CrawlJob)
                .where(
                    CrawlJob.run_id == other.id,
                    CrawlJob.state.in_([JobState.QUEUED, JobState.RETRY_WAIT]),
                )
                .values(
                    state=JobState.BLOCKED,
                    last_error={
                        "code": "source_blocked",
                        "message": "Source stopped after access restriction",
                        "retryable": False,
                        "details": None,
                    },
                )
            )
            refresh_run(session, other, now=instant)
    elif transient and job.attempt < _attempt_limit(job, code, status):
        rate_limited = code == "rate_limited" or status == 429
        job.state = JobState.RETRY_WAIT
        job.available_at = instant + timedelta(
            seconds=retry_delay(
                job.attempt,
                retry_after=error.retry_after if isinstance(error, FetchError) else None,
                now=instant,
                jitter=jitter,
                base=RATE_LIMIT_BASE_DELAY if rate_limited else 5,
                cap=RATE_LIMIT_MAX_DELAY if rate_limited else 300,
            )
        )
    else:
        job.state = JobState.FAILED
    if status == 404:
        product = session.scalars(
            select(MarketProduct)
            .where(
                MarketProduct.source_id == run.source_id,
                MarketProduct.canonical_url == canonical_url(job.target_url),
            )
            .with_for_update()
        ).one_or_none()
        if product:
            diagnostic(
                product,
                "availability",
                "not_found",
                "Source returned 404; previous observations and history retained",
            )
    exc_type = type(error).__name__
    exc_msg = " ".join(str(redact(str(error))).split())[:240]
    details: dict[str, object] = {"error_type": exc_type}
    if exc_msg:
        details["error_message"] = exc_msg
    if status:
        details["status"] = status
    job.last_error = {
        "code": code,
        "message": (
            "Access restricted"
            if blocked
            else f"{exc_type}: {exc_msg}"
            if exc_msg
            else f"{exc_type}: Fetch or extraction failed"
        ),
        "retryable": transient,
        "details": details,
    }
    job.lease_owner = None
    job.lease_until = None
    refresh_run(session, run, now=instant)
