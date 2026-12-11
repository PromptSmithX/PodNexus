"""PostgreSQL leased queue for workflow_stage_jobs."""

import json
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.core.logging import redact
from app.models import WorkflowEvent, WorkflowRun, WorkflowStageJob, utcnow
from app.schemas.ai import ProviderUsage
from app.schemas.enums import ProviderProfile, StageName, StageState, WorkflowMode, WorkflowStatus
from app.workflows.errors import WorkflowControlError

ACTIVE_WORKFLOW_RUNS = (WorkflowStatus.QUEUED, WorkflowStatus.RUNNING)
TERMINAL_AI_CODES = {
    "auth",
    "quota",
    "content_blocked",
    "disabled",
    "budget_exceeded",
    "invalid_output",
    "output_truncated",
    "model_not_found",
    "invalid_request",
}
BLOCKING_AI_CODES = {"auth", "quota", "disabled", "budget_exceeded"}


def dedup_key_for(run_id: UUID, stage: StageName, entity_id: UUID | None) -> str:
    return json.dumps(
        [str(run_id), stage.value, str(entity_id) if entity_id is not None else "run"],
        separators=(",", ":"),
    )


def enqueue_stage_job(
    session: Session,
    run: WorkflowRun,
    stage: StageName,
    *,
    entity_type: str,
    entity_id: UUID | None,
    input_refs: dict[str, Any] | None = None,
    max_attempts: int = 3,
    available_at: datetime | None = None,
    state: StageState = StageState.QUEUED,
    now: datetime | None = None,
) -> WorkflowStageJob:
    key = dedup_key_for(run.id, stage, entity_id)
    instant = now or utcnow()
    avail = available_at or instant
    session.execute(
        insert(WorkflowStageJob)
        .values(
            run_id=run.id,
            stage=stage,
            entity_type=entity_type,
            entity_id=entity_id,
            dedup_key=key,
            state=state,
            attempt=0,
            max_attempts=max_attempts,
            available_at=avail,
            input_refs=input_refs or {},
            output_refs={},
            created_at=instant,
            updated_at=instant,
        )
        .on_conflict_do_nothing(index_elements=[WorkflowStageJob.dedup_key])
    )
    return session.scalars(select(WorkflowStageJob).where(WorkflowStageJob.dedup_key == key)).one()


def record_event(
    session: Session,
    *,
    run_id: UUID,
    event_type: str,
    stage_job_id: UUID | None = None,
    stage: StageName | None = None,
    entity_id: UUID | None = None,
    reason_code: str | None = None,
    duration_ms: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    usage: ProviderUsage | None = None,
    now: datetime | None = None,
) -> WorkflowEvent:
    event = WorkflowEvent(
        run_id=run_id,
        stage_job_id=stage_job_id,
        stage=stage,
        event_type=event_type,
        entity_id=entity_id,
        reason_code=reason_code,
        duration_ms=duration_ms,
        provider=provider,
        model=model,
        usage=usage.model_dump(mode="json") if usage is not None else None,
        created_at=now or utcnow(),
    )
    session.add(event)
    session.flush()
    return event


def heartbeat(
    session: Session,
    job_id: UUID,
    owner: str,
    *,
    now: datetime | None = None,
    lease_seconds: float = 120,
) -> bool:
    instant = now or utcnow()
    result = session.execute(
        update(WorkflowStageJob)
        .where(
            WorkflowStageJob.id == job_id,
            WorkflowStageJob.state == StageState.RUNNING,
            WorkflowStageJob.lease_owner == owner,
            WorkflowStageJob.lease_until > instant,
        )
        .values(lease_until=instant + timedelta(seconds=lease_seconds), updated_at=instant)
    )
    return bool(getattr(result, "rowcount", 0) == 1)


def claim(
    session: Session,
    owner: str,
    *,
    now: datetime | None = None,
    lease_seconds: float = 120,
    run_id: UUID | None = None,
    allow_live: bool = True,
) -> WorkflowStageJob | None:
    instant = now or utcnow()
    conditions = [
        WorkflowStageJob.state.in_([StageState.QUEUED, StageState.RETRY_WAIT]),
        WorkflowStageJob.available_at <= instant,
        WorkflowStageJob.attempt < WorkflowStageJob.max_attempts,
        WorkflowRun.status.in_(ACTIVE_WORKFLOW_RUNS),
    ]
    if run_id is not None:
        conditions.append(WorkflowStageJob.run_id == run_id)
    if not allow_live:
        conditions.append(
            (WorkflowRun.mode == WorkflowMode.FIXTURE)
            | (WorkflowRun.provider_profile == ProviderProfile.MOCK)
        )

    job = session.scalars(
        select(WorkflowStageJob)
        .join(WorkflowRun, WorkflowRun.id == WorkflowStageJob.run_id)
        .where(*conditions)
        .order_by(WorkflowStageJob.available_at, WorkflowStageJob.created_at, WorkflowStageJob.id)
        .limit(1)
        .with_for_update(of=WorkflowStageJob, skip_locked=True)
    ).one_or_none()
    if job is None:
        return None

    run = session.scalars(
        select(WorkflowRun).where(WorkflowRun.id == job.run_id).with_for_update()
    ).one()
    if run.status not in ACTIVE_WORKFLOW_RUNS:
        return None

    job.state = StageState.RUNNING
    job.attempt += 1
    job.lease_owner = owner
    job.lease_until = instant + timedelta(seconds=lease_seconds)
    job.updated_at = instant
    if run.status == WorkflowStatus.QUEUED:
        run.status = WorkflowStatus.RUNNING
        run.started_at = run.started_at or instant
    record_event(
        session,
        run_id=run.id,
        stage_job_id=job.id,
        stage=job.stage,
        entity_id=job.entity_id,
        event_type="stage_started",
        now=instant,
    )
    session.flush()
    return job


def recover_expired(session: Session, *, now: datetime | None = None) -> list[UUID]:
    instant = now or utcnow()
    expired_jobs = list(
        session.scalars(
            select(WorkflowStageJob)
            .where(
                WorkflowStageJob.state == StageState.RUNNING,
                WorkflowStageJob.lease_until <= instant,
            )
            .with_for_update(skip_locked=True)
        )
    )
    affected_runs: set[UUID] = set()
    for job in expired_jobs:
        run = session.scalars(
            select(WorkflowRun).where(WorkflowRun.id == job.run_id).with_for_update()
        ).one()
        if run.status == WorkflowStatus.CANCELED:
            job.state = StageState.CANCELED
        elif run.status == WorkflowStatus.BLOCKED:
            job.state = StageState.BLOCKED
        else:
            job.state = (
                StageState.RETRY_WAIT if job.attempt < job.max_attempts else StageState.FAILED
            )
        job.available_at = instant
        job.lease_owner = None
        job.lease_until = None
        job.updated_at = instant
        job.last_error = {
            "code": "lease_expired",
            "message": "Worker lease expired",
            "retryable": job.state == StageState.RETRY_WAIT,
            "details": None,
        }
        record_event(
            session,
            run_id=run.id,
            stage_job_id=job.id,
            stage=job.stage,
            entity_id=job.entity_id,
            event_type="stage_lease_expired",
            reason_code="lease_expired",
            now=instant,
        )
        affected_runs.add(run.id)
    session.flush()
    return list(affected_runs)


def classify_error(exc: Exception) -> tuple[str, bool, float | None, list[str] | None]:
    if isinstance(exc, AIProviderError):
        retryable = exc.retryable and exc.code not in TERMINAL_AI_CODES
        return exc.code, retryable, exc.retry_after, exc.diagnostics or None
    if isinstance(exc, WorkflowControlError):
        return exc.code, False, None, None
    return "stage_error", False, None, None


def fail_stage_job(
    session: Session,
    run: WorkflowRun,
    job: WorkflowStageJob,
    exc: Exception,
    *,
    now: datetime | None = None,
) -> StageState:
    instant = now or utcnow()
    code, retryable, retry_after, diagnostics = classify_error(exc)
    if run.status == WorkflowStatus.CANCELED:
        new_state = StageState.CANCELED
    elif code in BLOCKING_AI_CODES:
        new_state = StageState.BLOCKED
    elif retryable and job.attempt < job.max_attempts:
        new_state = StageState.RETRY_WAIT
    else:
        new_state = StageState.FAILED

    delay = retry_after if retry_after is not None and retry_after > 0 else float(2**job.attempt)
    job.state = new_state
    job.lease_owner = None
    job.lease_until = None
    job.updated_at = instant
    if new_state == StageState.RETRY_WAIT:
        job.available_at = instant + timedelta(seconds=delay)
    job.last_error = {
        "code": code,
        "message": " ".join(str(redact(str(exc))).split())[:240],
        "retryable": new_state == StageState.RETRY_WAIT,
        "diagnostics": diagnostics,
    }
    record_event(
        session,
        run_id=run.id,
        stage_job_id=job.id,
        stage=job.stage,
        entity_id=job.entity_id,
        event_type="stage_failed" if new_state != StageState.RETRY_WAIT else "stage_retry_wait",
        reason_code=code,
        now=instant,
    )
    session.flush()
    return new_state
