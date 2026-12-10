"""Development workflow run and stage job routes."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Principal, authenticate, require_admin
from app.api.pagination import cursor_scope, paginate
from app.api.run_control import invoke
from app.api.setup import STUB_ERRORS, setup_error
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.models import (
    AIBudgetReservation,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    ProductIdea,
    WorkflowEvent,
    WorkflowRun,
    WorkflowStageJob,
)
from app.schemas.ai import (
    DevelopmentRunDetail,
    DevelopmentRunItem,
    ProviderUsage,
    RunCancel,
    StageRetry,
    StageRetryResult,
    StageStateCounts,
    WorkflowEventItem,
    WorkflowSpendSummary,
    WorkflowStageSummary,
)
from app.schemas.api import ErrorEnvelope, Page
from app.schemas.enums import ReservationStatus, StageName, StageState, WorkflowMode
from app.schemas.workflow import DevelopmentRunCreate, RunCountersV2
from app.setup.errors import SetupError
from app.setup.profiles import ensure_offline_isolated
from app.setup.runs import resume_run
from app.workflows.engine import cancel_run, create_run, retry_stage_job

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})
DB = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]
AdminPrincipal = Annotated[Principal, Depends(require_admin)]


def _to_run_item(run: WorkflowRun) -> DevelopmentRunItem:
    return DevelopmentRunItem(
        id=run.id,
        mode=run.mode,
        provider_profile=run.provider_profile,
        status=run.status,
        data_origin=run.data_origin,
        counters=RunCountersV2.model_validate(run.counters or {}),
        budget_usd=run.budget_usd,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


TERMINAL_STAGE_EVENT_TYPES = {
    "stage_succeeded",
    "stage_skipped",
    "stage_blocked",
    "stage_failed",
    "stage_canceled",
    "stage_ambiguous",
}
TERMINAL_STAGE_STATES = {
    StageState.SUCCEEDED,
    StageState.SKIPPED,
    StageState.BLOCKED,
    StageState.FAILED,
    StageState.CANCELED,
    StageState.AMBIGUOUS,
}


def _build_run_detail_metrics(
    session: Session, run_id: UUID
) -> tuple[list[WorkflowStageSummary], WorkflowSpendSummary]:
    jobs = list(session.scalars(select(WorkflowStageJob).where(WorkflowStageJob.run_id == run_id)))
    events = list(
        session.scalars(
            select(WorkflowEvent).where(
                WorkflowEvent.run_id == run_id,
                WorkflowEvent.stage.is_not(None),
            )
        )
    )
    reservations = list(
        session.execute(
            select(AIBudgetReservation, WorkflowStageJob.stage)
            .outerjoin(WorkflowStageJob, WorkflowStageJob.id == AIBudgetReservation.stage_job_id)
            .where(AIBudgetReservation.workflow_run_id == run_id)
        ).all()
    )
    image_statuses = list(
        session.scalars(
            select(ImageGeneration.status)
            .join(IdeaVisual, IdeaVisual.image_generation_id == ImageGeneration.id)
            .join(IdeaRevision, IdeaRevision.id == IdeaVisual.idea_revision_id)
            .join(ProductIdea, ProductIdea.id == IdeaRevision.idea_id)
            .where(ProductIdea.workflow_run_id == run_id)
        )
    )

    counts_by_stage: dict[StageName, dict[str, int]] = {s: {} for s in StageName}
    first_started: dict[StageName, datetime | None] = {s: None for s in StageName}
    last_finished: dict[StageName, datetime | None] = {s: None for s in StageName}

    for ev in events:
        if ev.stage is None:
            continue
        if ev.event_type == "stage_started":
            cur = first_started[ev.stage]
            if cur is None or ev.created_at < cur:
                first_started[ev.stage] = ev.created_at
        elif ev.event_type in TERMINAL_STAGE_EVENT_TYPES:
            cur_fin = last_finished[ev.stage]
            if cur_fin is None or ev.created_at > cur_fin:
                last_finished[ev.stage] = ev.created_at

    for job in jobs:
        bucket = counts_by_stage[job.stage]
        key = job.state.value
        bucket[key] = bucket.get(key, 0) + 1
        if first_started[job.stage] is None and job.attempt > 0:
            first_started[job.stage] = job.created_at
        if last_finished[job.stage] is None and job.state in TERMINAL_STAGE_STATES:
            last_finished[job.stage] = job.updated_at

    stage_reserved: dict[StageName, Decimal] = {s: Decimal(0) for s in StageName}
    stage_consumed: dict[StageName, Decimal] = {s: Decimal(0) for s in StageName}
    stage_uncertain: dict[StageName, Decimal] = {s: Decimal(0) for s in StageName}
    total_reserved = Decimal(0)
    total_consumed = Decimal(0)
    total_uncertain = Decimal(0)

    for res, stage in reservations:
        if res.status == ReservationStatus.RESERVED:
            total_reserved += res.amount_usd
            if stage is not None:
                stage_reserved[stage] += res.amount_usd
        elif res.status == ReservationStatus.CONSUMED:
            val = res.actual_usd if res.actual_usd is not None else Decimal(0)
            total_consumed += val
            if stage is not None:
                stage_consumed[stage] += val
        elif res.status == ReservationStatus.UNCERTAIN:
            total_uncertain += res.amount_usd
            if stage is not None:
                stage_uncertain[stage] += res.amount_usd

    stages = [
        WorkflowStageSummary(
            stage=stage,
            counts=StageStateCounts(**counts_by_stage[stage]),
            first_started_at=first_started[stage],
            last_finished_at=last_finished[stage],
            reserved_usd=stage_reserved[stage],
            consumed_usd=stage_consumed[stage],
            uncertain_usd=stage_uncertain[stage],
        )
        for stage in StageName
    ]
    spend = WorkflowSpendSummary(
        reserved_usd=total_reserved,
        consumed_usd=total_consumed,
        uncertain_usd=total_uncertain,
        images_requested=len(image_statuses),
        images_succeeded=sum(1 for st in image_statuses if st == "succeeded"),
    )
    return stages, spend


def _to_run_detail(session: Session, run: WorkflowRun) -> DevelopmentRunDetail:
    stages, spend = _build_run_detail_metrics(session, run.id)
    return DevelopmentRunDetail(
        id=run.id,
        mode=run.mode,
        provider_profile=run.provider_profile,
        status=run.status,
        data_origin=run.data_origin,
        counters=RunCountersV2.model_validate(run.counters or {}),
        budget_usd=run.budget_usd,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        params=DevelopmentRunCreate.model_validate(run.params),
        error=run.error if isinstance(run.error, dict) else None,
        cancel_requested_at=run.cancel_requested_at,
        stages=stages,
        spend=spend,
    )


def _to_event_item(ev: WorkflowEvent) -> WorkflowEventItem:
    return WorkflowEventItem(
        id=ev.id,
        run_id=ev.run_id,
        stage_job_id=ev.stage_job_id,
        stage=ev.stage,
        event_type=ev.event_type,
        entity_id=ev.entity_id,
        reason_code=ev.reason_code,
        duration_ms=ev.duration_ms,
        provider=ev.provider,
        model=ev.model,
        usage=ProviderUsage.model_validate(ev.usage) if isinstance(ev.usage, dict) else None,
        created_at=ev.created_at,
    )


@router.post(
    "/development-runs", response_model=DevelopmentRunItem, dependencies=[Depends(require_admin)]
)
def post_development_runs(
    body: DevelopmentRunCreate,
    response: Response,
    session: DB,
    settings: Config,
    admin: AdminPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DevelopmentRunItem | JSONResponse:
    if body.mode == WorkflowMode.FIXTURE:
        try:
            ensure_offline_isolated(session)
        except SetupError as exc:
            return setup_error(exc)
    run = invoke(
        session,
        lambda: create_run(
            session,
            body,
            actor=admin.identity,
            settings=settings,
            idempotency_key=idempotency_key,
        ),
    )
    response.status_code = 202
    return _to_run_item(run)


@router.get(
    "/development-runs",
    response_model=Page[DevelopmentRunItem],
    dependencies=[Depends(authenticate)],
)
def get_development_runs(
    session: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[DevelopmentRunItem]:
    return paginate(
        session,
        select(WorkflowRun),
        WorkflowRun.created_at,
        WorkflowRun.id,
        scope=cursor_scope("development_runs"),
        limit=limit,
        cursor=cursor,
        convert=lambda row: _to_run_item(row[0]),
        descending=True,
    )


@router.get(
    "/development-runs/{id}",
    response_model=DevelopmentRunDetail,
    dependencies=[Depends(authenticate)],
)
def get_development_runs_id(
    id: UUID,
    session: DB,
) -> DevelopmentRunDetail:
    run = session.get(WorkflowRun, id)
    if run is None:
        raise HTTPException(404, "Development run not found")
    return _to_run_detail(session, run)


@router.get(
    "/development-runs/{id}/events",
    response_model=Page[WorkflowEventItem],
    dependencies=[Depends(authenticate)],
)
def get_development_runs_id_events(
    id: UUID,
    session: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[WorkflowEventItem]:
    if session.get(WorkflowRun, id) is None:
        raise HTTPException(404, "Development run not found")
    return paginate(
        session,
        select(WorkflowEvent).where(WorkflowEvent.run_id == id),
        WorkflowEvent.created_at,
        WorkflowEvent.id,
        scope=cursor_scope("development_run_events", {"run_id": str(id)}),
        limit=limit,
        cursor=cursor,
        convert=lambda row: _to_event_item(row[0]),
        descending=True,
    )


@router.post(
    "/development-runs/{id}/cancel",
    response_model=DevelopmentRunItem,
    dependencies=[Depends(require_admin)],
)
def post_development_runs_id_cancel(
    id: UUID,
    body: RunCancel,
    session: DB,
    admin: AdminPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DevelopmentRunItem:
    del idempotency_key
    run = invoke(
        session,
        lambda: cancel_run(session, id, reason=body.reason, actor=admin.identity),
    )
    return _to_run_item(run)


@router.post(
    "/development-jobs/{id}/retry",
    response_model=StageRetryResult,
    dependencies=[Depends(require_admin)],
)
def post_development_jobs_id_retry(
    id: UUID,
    body: StageRetry,
    session: DB,
    admin: AdminPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StageRetryResult:
    del idempotency_key
    job: WorkflowStageJob = invoke(
        session,
        lambda: retry_stage_job(
            session,
            id,
            confirm_ambiguous=body.confirm_ambiguous,
            actor=admin.identity,
        ),
    )
    return StageRetryResult(id=job.id, run_id=job.run_id, state=job.state.value)


@router.post(
    "/development-runs/{id}/resume",
    status_code=202,
    response_model=DevelopmentRunItem,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def resume_development_run(
    id: UUID, session: DB, admin: AdminPrincipal
) -> DevelopmentRunItem | JSONResponse:
    try:
        run = resume_run(session, id, actor=admin.identity)
        session.commit()
        return _to_run_item(run)
    except SetupError as exc:
        session.rollback()
        return setup_error(exc)
