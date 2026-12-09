"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.api.auth import authenticate, require_admin
from app.schemas.ai import (
    AnalysisCreate,
    AnalysisItem,
    MatchCreate,
    MatchItem,
    OpportunityDetail,
    OpportunityListItem,
)
from app.schemas.api import ErrorEnvelope, Page

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


@router.get(
    "/opportunities", response_model=Page[OpportunityListItem], dependencies=[Depends(authenticate)]
)
def get_opportunities(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[OpportunityListItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/opportunities/{id}", response_model=OpportunityDetail, dependencies=[Depends(authenticate)]
)
def get_opportunities_id(
    id: UUID,
) -> OpportunityDetail:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/products/{id}/analyses", response_model=AnalysisItem, dependencies=[Depends(require_admin)]
)
def post_products_id_analyses(
    id: UUID,
    body: AnalysisCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AnalysisItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/products/{id}/analyses",
    response_model=Page[AnalysisItem],
    dependencies=[Depends(authenticate)],
)
def get_products_id_analyses(
    id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[AnalysisItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/opportunities/{id}/matches",
    response_model=Page[MatchItem],
    dependencies=[Depends(require_admin)],
)
def post_opportunities_id_matches(
    id: UUID,
    body: MatchCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[MatchItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/opportunities/{id}/matches",
    response_model=Page[MatchItem],
    dependencies=[Depends(authenticate)],
)
def get_opportunities_id_matches(
    id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[MatchItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")
