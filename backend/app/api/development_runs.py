"""Development workflow run and stage job routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Principal, authenticate, require_admin
from app.api.pagination import cursor_scope, paginate
from app.api.run_control import invoke
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.models import WorkflowEvent, WorkflowRun, WorkflowStageJob
from app.schemas.ai import (
    DevelopmentRunDetail,
    DevelopmentRunItem,
    ProviderUsage,
    RunCancel,
    StageRetry,
    StageRetryResult,
    WorkflowEventItem,
)
from app.schemas.api import ErrorEnvelope, Page
from app.schemas.workflow import DevelopmentRunCreate, RunCountersV2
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


def _to_run_detail(run: WorkflowRun) -> DevelopmentRunDetail:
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
) -> DevelopmentRunItem:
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
    return _to_run_detail(run)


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
