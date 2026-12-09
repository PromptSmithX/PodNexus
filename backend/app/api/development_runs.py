"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.api.auth import authenticate, require_admin
from app.schemas.ai import (
    DevelopmentRunDetail,
    DevelopmentRunItem,
    RunCancel,
    StageRetry,
    StageRetryResult,
    WorkflowEventItem,
)
from app.schemas.api import ErrorEnvelope, Page
from app.schemas.workflow import DevelopmentRunCreate

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


@router.post(
    "/development-runs", response_model=DevelopmentRunItem, dependencies=[Depends(require_admin)]
)
def post_development_runs(
    body: DevelopmentRunCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DevelopmentRunItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/development-runs",
    response_model=Page[DevelopmentRunItem],
    dependencies=[Depends(authenticate)],
)
def get_development_runs(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[DevelopmentRunItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/development-runs/{id}",
    response_model=DevelopmentRunDetail,
    dependencies=[Depends(authenticate)],
)
def get_development_runs_id(
    id: UUID,
) -> DevelopmentRunDetail:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/development-runs/{id}/events",
    response_model=Page[WorkflowEventItem],
    dependencies=[Depends(authenticate)],
)
def get_development_runs_id_events(
    id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[WorkflowEventItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/development-runs/{id}/cancel",
    response_model=DevelopmentRunItem,
    dependencies=[Depends(require_admin)],
)
def post_development_runs_id_cancel(
    id: UUID,
    body: RunCancel,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DevelopmentRunItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/development-jobs/{id}/retry",
    response_model=StageRetryResult,
    dependencies=[Depends(require_admin)],
)
def post_development_jobs_id_retry(
    id: UUID,
    body: StageRetry,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StageRetryResult:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")
