"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response

from app.api.auth import authenticate, require_admin
from app.schemas.ai import (
    IdeaDetail,
    IdeaListItem,
    IdeaReviewCreate,
    IdeaReviewItem,
    IdeaRevisionCreate,
    IdeaRevisionItem,
    IdeaVisualCreate,
    IdeaVisualItem,
)
from app.schemas.api import ErrorEnvelope, Page
from app.schemas.creative import DesignerBriefV1
from app.schemas.enums import DataOrigin, IdeaPipelineStatus, IdeaReviewStatus, MatchStatus

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


@router.get("/ideas", response_model=Page[IdeaListItem], dependencies=[Depends(authenticate)])
def get_ideas(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    pipeline_status: IdeaPipelineStatus | None = None,
    review_status: IdeaReviewStatus | None = None,
    data_origin: DataOrigin | None = None,
    product_type: str | None = None,
    niche: str | None = None,
    supplier_id: UUID | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    match_status: MatchStatus | None = None,
    concept_family_id: UUID | None = None,
    sort: Literal["score", "created_at"] = "score",
    include_rejected: bool = False,
) -> Page[IdeaListItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get("/ideas/{id}", response_model=IdeaDetail, dependencies=[Depends(authenticate)])
def get_ideas_id(
    id: UUID,
) -> IdeaDetail:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/ideas/{id}/revisions", response_model=IdeaRevisionItem, dependencies=[Depends(require_admin)]
)
def post_ideas_id_revisions(
    id: UUID,
    body: IdeaRevisionCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> IdeaRevisionItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/ideas/{id}/reviews", response_model=IdeaReviewItem, dependencies=[Depends(require_admin)]
)
def post_ideas_id_reviews(
    id: UUID,
    body: IdeaReviewCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> IdeaReviewItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/ideas/{id}/visuals",
    response_model=Page[IdeaVisualItem],
    dependencies=[Depends(require_admin)],
)
def post_ideas_id_visuals(
    id: UUID,
    body: IdeaVisualCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[IdeaVisualItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/ideas/{id}/brief", response_model=DesignerBriefV1, dependencies=[Depends(authenticate)]
)
def get_ideas_id_brief(
    id: UUID,
) -> DesignerBriefV1:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/ideas/{id}/brief.md",
    response_model=str,
    response_class=Response,
    responses={200: {"content": {"text/markdown": {"schema": {"type": "string"}}}}},
    dependencies=[Depends(authenticate)],
)
def get_ideas_id_brief_md(
    id: UUID,
) -> str:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")
