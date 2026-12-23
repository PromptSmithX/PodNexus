"""Workflow orchestration engine: run lifecycle, stage execution, fencing, and drain."""

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.ai.registry import Providers, build_providers
from app.core.logging import redact
from app.core.settings import Settings
from app.imagegen.worker import process_next as process_image
from app.models import (
    BlankRevision,
    IdeaVisual,
    ImageGeneration,
    Source,
    Supplier,
    SupplierBlank,
    WorkflowRun,
    WorkflowStageJob,
    utcnow,
)
from app.schemas.enums import (
    AccessStatus,
    DataOrigin,
    PipelineKind,
    ProviderProfile,
    RunProfile,
    StageName,
    StageState,
    SupplierApproval,
    WorkflowMode,
    WorkflowStatus,
)
from app.schemas.workflow import DevelopmentRunCreate, RunCountersV2
from app.storage import ObjectStore
from app.suppliers.sync import (
    ensure_printify_fixture_supplier,
    ensure_printify_supplier,
    process_next_sync,
    request_sync,
    sync_freshness,
)
from app.workflows.contracts import ServiceRegistry
from app.workflows.errors import WorkflowControlError
from app.workflows.queue import (
    claim,
    enqueue_stage_job,
    fail_stage_job,
    heartbeat,
    record_event,
    recover_expired,
)
from app.workflows.registry import default_registry
from app.workflows.stages import StageContext, run_stage_job

TERMINAL_WORKFLOW_STATES = {
    WorkflowStatus.SUCCEEDED,
    WorkflowStatus.PARTIAL,
    WorkflowStatus.FAILED,
    WorkflowStatus.BLOCKED,
    WorkflowStatus.CANCELED,
}
TERMINAL_STAGE_STATES = {
    StageState.SUCCEEDED,
    StageState.SKIPPED,
    StageState.BLOCKED,
    StageState.FAILED,
    StageState.CANCELED,
    StageState.AMBIGUOUS,
}


def _expected_origin(mode: WorkflowMode) -> DataOrigin:
    return DataOrigin.FIXTURE if mode == WorkflowMode.FIXTURE else DataOrigin.AUTHORIZED_LIVE


def _has_approved_catalog(
    session: Session, *, mode: WorkflowMode, supplier_ids: list[UUID]
) -> bool:
    allowed_origins = (
        [DataOrigin.FIXTURE]
        if mode == WorkflowMode.FIXTURE
        else [DataOrigin.AUTHORIZED_LIVE, DataOrigin.AUTHORIZED_IMPORT]
    )
    stmt = (
        select(BlankRevision.id)
        .join(SupplierBlank, SupplierBlank.id == BlankRevision.blank_id)
        .join(Supplier, Supplier.id == SupplierBlank.supplier_id)
        .where(
            Supplier.approval_status == SupplierApproval.APPROVED,
            BlankRevision.approval_status == SupplierApproval.APPROVED,
            Supplier.data_origin.in_(allowed_origins),
        )
        .limit(1)
    )
    if supplier_ids:
        stmt = stmt.where(Supplier.id.in_(supplier_ids))
    return session.scalar(stmt) is not None


def create_run(
    session: Session,
    body: DevelopmentRunCreate,
    *,
    actor: str,
    settings: Settings,
    idempotency_key: str | None = None,
    schedule_key: str | None = None,
    now: datetime | None = None,
) -> WorkflowRun:
    instant = now or utcnow()
    if idempotency_key is not None:
        existing = session.scalars(
            select(WorkflowRun).where(WorkflowRun.idempotency_key == idempotency_key)
        ).one_or_none()
        if existing is not None:
            return existing

    if schedule_key is not None:
        existing_sched = session.scalars(
            select(WorkflowRun).where(WorkflowRun.schedule_key == schedule_key)
        ).one_or_none()
        if existing_sched is not None:
            raise WorkflowControlError(
                409, "schedule_duplicate", "A workflow run already exists for this schedule window"
            )

    if body.mode == WorkflowMode.FIXTURE and body.provider_profile == ProviderProfile.CONFIGURED:
        raise WorkflowControlError(
            422,
            "fixture_configured_forbidden",
            "Fixture runs cannot use configured AI providers",
        )

    if body.mode == WorkflowMode.LIVE:
        if not settings.ai_workflow_enabled:
            raise WorkflowControlError(
                403,
                "workflow_disabled",
                "AI_WORKFLOW_ENABLED must be true for live workflow runs",
            )
        if body.provider_profile == ProviderProfile.CONFIGURED:
            try:
                build_providers(settings, body.provider_profile, mode=body.mode)
            except AIProviderError as exc:
                raise WorkflowControlError(
                    422,
                    "provider_not_ready",
                    "Configured AI providers are not ready",
                    {"reasons": exc.diagnostics},
                ) from exc
            if body.max_cost_usd <= 0:
                raise WorkflowControlError(
                    422,
                    "budget_missing",
                    "Configured live runs require positive max_cost_usd",
                )

    origin = _expected_origin(body.mode)
    if body.market_source_ids:
        sources = list(session.scalars(select(Source).where(Source.id.in_(body.market_source_ids))))
        if len(sources) != len(set(body.market_source_ids)):
            raise WorkflowControlError(
                404, "source_not_found", "One or more market sources not found"
            )
        if body.mode == WorkflowMode.LIVE and any(
            s.access_status != AccessStatus.APPROVED for s in sources
        ):
            raise WorkflowControlError(
                403, "source_not_approved", "Live workflow requires approved market sources"
            )

    if body.pipeline != PipelineKind.LAYER_FIRST and not _has_approved_catalog(
        session, mode=body.mode, supplier_ids=body.supplier_ids
    ):
        raise WorkflowControlError(
            409,
            "no_approved_catalog",
            "No approved supplier catalog exists for this origin",
        )

    run = WorkflowRun(
        mode=body.mode,
        provider_profile=body.provider_profile,
        status=WorkflowStatus.QUEUED,
        data_origin=origin,
        params=body.model_dump(mode="json"),
        counters=RunCountersV2().model_dump(mode="json"),
        schedule_key=schedule_key,
        budget_usd=body.max_cost_usd,
        requested_by=actor,
        idempotency_key=idempotency_key,
        created_at=instant,
    )
    session.add(run)
    session.flush()

    enqueue_stage_job(
        session,
        run,
        StageName.SELECT_CANDIDATES,
        entity_type="run",
        entity_id=run.id,
        input_refs={},
        max_attempts=settings.ai_max_attempts,
        available_at=instant,
    )
    record_event(
        session,
        run_id=run.id,
        event_type="run_created",
        reason_code=body.mode.value,
        now=instant,
    )
    if body.pipeline == PipelineKind.LAYER_FIRST:
        supplier = (
            ensure_printify_fixture_supplier(session)
            if body.profile == RunProfile.OFFLINE
            else ensure_printify_supplier(session)
        )
        # A live run reuses a catalog synced within printify_sync_interval_hours (the same
        # freshness rule as the scheduler) instead of re-syncing the whole catalog each run.
        if (
            body.profile == RunProfile.OFFLINE
            or sync_freshness(session, supplier.id, settings, now=instant)["stale"]
        ):
            request_sync(session, supplier.id, trigger="run", workflow_run_id=run.id)
    session.flush()
    return run


def refresh_run(session: Session, run: WorkflowRun, *, now: datetime | None = None) -> WorkflowRun:
    instant = now or utcnow()
    jobs = list(session.scalars(select(WorkflowStageJob).where(WorkflowStageJob.run_id == run.id)))
    if run.status == WorkflowStatus.CANCELED:
        if not any(j.state == StageState.RUNNING for j in jobs):
            run.finished_at = run.finished_at or instant
        session.flush()
        return run

    if not jobs:
        return run

    if any(j.state in {StageState.QUEUED, StageState.RUNNING, StageState.RETRY_WAIT} for j in jobs):
        if run.status == WorkflowStatus.QUEUED and any(j.state == StageState.RUNNING for j in jobs):
            run.status = WorkflowStatus.RUNNING
            run.started_at = run.started_at or instant
        session.flush()
        return run

    # All jobs are terminal.
    run.finished_at = run.finished_at or instant
    states = {j.state for j in jobs}
    if states <= {StageState.SUCCEEDED, StageState.SKIPPED}:
        run.status = WorkflowStatus.SUCCEEDED
    elif StageState.BLOCKED in states and StageState.SUCCEEDED not in states:
        run.status = WorkflowStatus.BLOCKED
    elif (
        len(jobs) == 1
        and jobs[0].stage == StageName.SELECT_CANDIDATES
        and jobs[0].state == StageState.BLOCKED
    ):
        run.status = WorkflowStatus.BLOCKED
    elif StageState.SUCCEEDED in states and (
        states & {StageState.FAILED, StageState.BLOCKED, StageState.AMBIGUOUS}
    ):
        # If only select_candidates succeeded and everything else failed/blocked, check counters.
        other_succeeded = any(
            j.state == StageState.SUCCEEDED and j.stage != StageName.SELECT_CANDIDATES for j in jobs
        )
        run.status = WorkflowStatus.PARTIAL if other_succeeded else WorkflowStatus.FAILED
    elif StageState.BLOCKED in states:
        run.status = WorkflowStatus.BLOCKED
    else:
        run.status = WorkflowStatus.FAILED
    session.flush()
    return run


def cancel_run(
    session: Session,
    run_id: UUID,
    *,
    reason: str | None,
    actor: str,
    now: datetime | None = None,
) -> WorkflowRun:
    instant = now or utcnow()
    run = session.scalars(
        select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()
    ).one_or_none()
    if run is None:
        raise WorkflowControlError(404, "not_found", f"Development run {run_id} not found")
    if run.status == WorkflowStatus.CANCELED:
        return run
    if run.status in TERMINAL_WORKFLOW_STATES:
        raise WorkflowControlError(
            409, "invalid_state", f"Cannot cancel run in state {run.status.value}"
        )

    run.status = WorkflowStatus.CANCELED
    run.cancel_requested_at = instant
    run.error = {"code": "canceled", "message": reason or "Canceled", "actor": actor}

    jobs = list(
        session.scalars(
            select(WorkflowStageJob).where(WorkflowStageJob.run_id == run.id).with_for_update()
        )
    )
    for job in jobs:
        if job.state in {StageState.QUEUED, StageState.RETRY_WAIT}:
            job.state = StageState.CANCELED
            job.updated_at = instant

    if not any(j.state == StageState.RUNNING for j in jobs):
        run.finished_at = instant

    record_event(
        session,
        run_id=run.id,
        event_type="run_canceled",
        reason_code="canceled",
        now=instant,
    )
    session.flush()
    return run


def retry_stage_job(
    session: Session,
    job_id: UUID,
    *,
    confirm_ambiguous: bool,
    actor: str,
    now: datetime | None = None,
) -> WorkflowStageJob:
    instant = now or utcnow()
    job = session.scalars(
        select(WorkflowStageJob).where(WorkflowStageJob.id == job_id).with_for_update()
    ).one_or_none()
    if job is None:
        raise WorkflowControlError(404, "not_found", f"Stage job {job_id} not found")
    run = session.scalars(
        select(WorkflowRun).where(WorkflowRun.id == job.run_id).with_for_update()
    ).one()

    if job.state == StageState.AMBIGUOUS and not confirm_ambiguous:
        raise WorkflowControlError(
            422,
            "ambiguous_confirmation_required",
            "Retrying an ambiguous stage job requires confirm_ambiguous=true",
        )
    if job.state not in {
        StageState.FAILED,
        StageState.BLOCKED,
        StageState.AMBIGUOUS,
        StageState.CANCELED,
    }:
        raise WorkflowControlError(
            409,
            "invalid_state",
            f"Cannot retry stage job in state {job.state.value}",
        )

    if job.state == StageState.AMBIGUOUS and job.entity_id is not None:
        # Reset ambiguous ImageGeneration rows for this idea revision only after explicit confirm.
        ambiguous_gens = list(
            session.scalars(
                select(ImageGeneration)
                .join(IdeaVisual, IdeaVisual.image_generation_id == ImageGeneration.id)
                .where(
                    IdeaVisual.idea_revision_id == job.entity_id,
                    ImageGeneration.status == "ambiguous",
                )
                .with_for_update()
            )
        )
        for gen in ambiguous_gens:
            gen.status = "queued"
            gen.error = None
            gen.finished_at = None
            gen.available_at = instant
            gen.lease_owner = None
            gen.lease_until = None

    job.state = StageState.QUEUED
    job.attempt = 0
    job.available_at = instant
    job.lease_owner = None
    job.lease_until = None
    job.last_error = None
    job.updated_at = instant

    if run.status in {WorkflowStatus.FAILED, WorkflowStatus.BLOCKED, WorkflowStatus.PARTIAL}:
        run.status = WorkflowStatus.RUNNING
        run.finished_at = None

    record_event(
        session,
        run_id=run.id,
        stage_job_id=job.id,
        stage=job.stage,
        entity_id=job.entity_id,
        event_type="stage_retried",
        reason_code="confirm_ambiguous" if confirm_ambiguous else "manual_retry",
        now=instant,
    )
    session.flush()
    return job


async def _heartbeat_loop(
    sessions: Callable[[], Session],
    job_id: UUID,
    owner: str,
    clock: Callable[[], datetime],
    lease_seconds: float,
) -> None:
    while True:
        await asyncio.sleep(max(0.05, lease_seconds / 3))
        with sessions() as session, session.begin():
            if not heartbeat(session, job_id, owner, now=clock(), lease_seconds=lease_seconds):
                return


async def process_next_workflow_job(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    owner: str,
    *,
    registry: ServiceRegistry | None = None,
    providers: Providers | None = None,
    run_id: UUID | None = None,
    clock: Callable[[], datetime] = utcnow,
    lease_seconds: float = 120,
) -> bool:
    """Claim and execute at most one due workflow stage job."""
    with sessions() as session, session.begin():
        for affected_run_id in recover_expired(session, now=clock()):
            locked = session.scalars(
                select(WorkflowRun).where(WorkflowRun.id == affected_run_id).with_for_update()
            ).one()
            refresh_run(session, locked, now=clock())

        job = claim(
            session,
            owner,
            now=clock(),
            lease_seconds=lease_seconds,
            run_id=run_id,
            allow_live=settings.ai_workflow_enabled,
        )
        if job is None:
            return False
        run = session.get(WorkflowRun, job.run_id)
        assert run is not None
        job_id = job.id
        run_uuid = run.id
        session.expunge_all()

    started = time.monotonic()
    resolved_registry = registry or default_registry()
    resolved_providers = providers or build_providers(settings, run.provider_profile, mode=run.mode)
    ctx = StageContext(
        sessions=sessions,
        settings=settings,
        store=store,
        registry=resolved_registry,
        providers=resolved_providers,
        owner=owner,
        clock=clock,
    )

    hb_task = asyncio.create_task(_heartbeat_loop(sessions, job_id, owner, clock, lease_seconds))
    error: Exception | None = None
    try:
        result = await run_stage_job(ctx, run, job)
        instant = clock()
        duration_ms = round((time.monotonic() - started) * 1000)
        with sessions() as session, session.begin():
            current_run = session.scalars(
                select(WorkflowRun).where(WorkflowRun.id == run_uuid).with_for_update()
            ).one()
            current_job = session.scalars(
                select(WorkflowStageJob).where(WorkflowStageJob.id == job_id).with_for_update()
            ).one()
            # Owner fencing: stale owner cannot finalize.
            if (
                current_job.state != StageState.RUNNING
                or current_job.lease_owner != owner
                or current_job.lease_until is None
                or current_job.lease_until <= instant
            ):
                return True

            current_job.output_refs = result.output_refs
            current_job.lease_owner = None
            current_job.lease_until = None
            current_job.updated_at = instant

            if current_run.status == WorkflowStatus.CANCELED:
                current_job.state = StageState.CANCELED
            elif result.ambiguous:
                current_job.state = StageState.AMBIGUOUS
                current_job.last_error = {
                    "code": result.reason_code or "submit_ambiguous",
                    "message": "Ambiguous image generation requires manual confirmation",
                    "retryable": False,
                }
            elif result.deferred:
                current_job.state = StageState.RETRY_WAIT
                current_job.attempt = max(0, current_job.attempt - 1)
                current_job.available_at = instant + timedelta(seconds=result.defer_seconds)
            elif result.blocked_reason:
                current_job.state = StageState.BLOCKED
                current_run.error = {
                    "code": result.blocked_reason,
                    "message": result.blocked_reason,
                }
            else:
                current_job.state = StageState.SUCCEEDED

            if not result.deferred:
                record_event(
                    session,
                    run_id=current_run.id,
                    stage_job_id=current_job.id,
                    stage=current_job.stage,
                    entity_id=current_job.entity_id,
                    event_type=f"stage_{current_job.state.value}",
                    reason_code=result.reason_code,
                    duration_ms=duration_ms,
                    now=instant,
                )
            refresh_run(session, current_run, now=instant)
    except Exception as exc:
        error = exc
        instant = clock()
        with sessions() as session, session.begin():
            failed_run = session.scalars(
                select(WorkflowRun).where(WorkflowRun.id == run_uuid).with_for_update()
            ).one()
            failed_job = session.scalars(
                select(WorkflowStageJob).where(WorkflowStageJob.id == job_id).with_for_update()
            ).one()
            if (
                failed_job.state == StageState.RUNNING
                and failed_job.lease_owner == owner
                and failed_job.lease_until is not None
                and failed_job.lease_until > instant
            ):
                fail_stage_job(session, failed_run, failed_job, exc, now=instant)
                refresh_run(session, failed_run, now=instant)
    finally:
        hb_task.cancel()
        await asyncio.gather(hb_task, return_exceptions=True)
        structlog.get_logger().info(
            "workflow_stage_finished",
            run_id=str(run_uuid),
            job_id=str(job_id),
            stage=job.stage.value,
            timing_ms=round((time.monotonic() - started) * 1000),
            error_code=getattr(error, "code", None) if error else None,
            error_message=(" ".join(str(redact(str(error))).split())[:240] if error else None),
        )
    return True


async def drain_workflow(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    *,
    owner: str = "cli-drain",
    registry: ServiceRegistry | None = None,
    providers: Providers | None = None,
    run_id: UUID | None = None,
    clock: Callable[[], datetime] = utcnow,
    max_ticks: int = 500,
) -> int:
    """Drain a workflow run (interleaving image ticks) until terminal or no due work."""
    processed = 0
    for _ in range(max_ticks):
        sync_done = await process_next_sync(sessions, settings, store, owner)
        img = await process_image(
            sessions, settings, store, owner, poll_interval=0.05, workflow_run_id=run_id
        )
        wf = await process_next_workflow_job(
            sessions,
            settings,
            store,
            owner,
            registry=registry,
            providers=providers,
            run_id=run_id,
            clock=clock,
        )
        if sync_done or img or wf:
            processed += int(sync_done) + int(img) + int(wf)
            continue
        if run_id is not None:
            with sessions() as session:
                run = session.get(WorkflowRun, run_id)
                if run is not None and run.status not in TERMINAL_WORKFLOW_STATES:
                    has_pending = session.scalar(
                        select(WorkflowStageJob.id)
                        .where(
                            WorkflowStageJob.run_id == run_id,
                            WorkflowStageJob.state == StageState.RETRY_WAIT,
                        )
                        .limit(1)
                    )
                    if has_pending is not None:
                        await asyncio.sleep(0.05)
                        continue
        break
    return processed
