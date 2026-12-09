"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Principal, authenticate, require_admin
from app.creative import queries
from app.creative.brief import markdown
from app.creative.errors import CreativeError
from app.creative.service import CreativeServiceImpl, spec_hash
from app.db import get_session
from app.models import IdeaReview, IdeaRevision, IdeaVisual, ProductIdea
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
from app.workflows.contracts import ServiceRegistry

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


def get_registry() -> ServiceRegistry:
    # Local dependency until P2E registry is merged; callers/tests can override it.
    try:
        from importlib import import_module

        return cast(ServiceRegistry, import_module("app.workflows.registry").get_registry())
    except ModuleNotFoundError:
        raise CreativeError("visual_service_unavailable", 503) from None


DatabaseSession = Annotated[Session, Depends(get_session)]
AdminPrincipal = Annotated[Principal, Depends(require_admin)]
RegistryDep = Annotated[ServiceRegistry, Depends(get_registry)]


@router.get("/ideas", response_model=Page[IdeaListItem], dependencies=[Depends(authenticate)])
def get_ideas(
    session: DatabaseSession,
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
    return queries.list_ideas(
        session,
        {
            "pipeline_status": pipeline_status,
            "review_status": review_status,
            "data_origin": data_origin,
            "product_type": product_type,
            "niche": niche,
            "supplier_id": supplier_id,
            "created_from": created_from,
            "created_to": created_to,
            "match_status": match_status,
            "concept_family_id": concept_family_id,
        },
        limit=limit,
        cursor=cursor,
        sort=sort,
        include_rejected=include_rejected,
    )


@router.get("/ideas/{id}", response_model=IdeaDetail, dependencies=[Depends(authenticate)])
def get_ideas_id(
    id: UUID,
    session: DatabaseSession,
) -> IdeaDetail:
    return queries.detail(session, id)


@router.post(
    "/ideas/{id}/revisions", response_model=IdeaRevisionItem, dependencies=[Depends(require_admin)]
)
def post_ideas_id_revisions(
    id: UUID,
    body: IdeaRevisionCreate,
    session: DatabaseSession,
    principal: AdminPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> IdeaRevisionItem:
    identity = (
        uuid5(NAMESPACE_URL, f"idea-revision:{id}:{principal.identity}:{idempotency_key}")
        if idempotency_key
        else None
    )
    idea = session.scalar(select(ProductIdea).where(ProductIdea.id == id).with_for_update())
    if idea is None:
        raise CreativeError("idea_missing", 404)
    previous = session.get(IdeaRevision, identity) if identity else None
    if previous:
        if (
            previous.idea_id != id
            or previous.spec_hash != spec_hash(body.spec)
            or previous.parent_revision_id != body.parent_revision_id
        ):
            raise CreativeError("idempotency_conflict")
        return IdeaRevisionItem.model_validate(previous)
    revision = CreativeServiceImpl().revise(
        session, id, body, actor=principal.identity, revision_id=identity
    )
    # UUID is assigned before persistence by the service; content replay is immutable.
    session.commit()
    return IdeaRevisionItem.model_validate(revision)


@router.post(
    "/ideas/{id}/reviews", response_model=IdeaReviewItem, dependencies=[Depends(require_admin)]
)
def post_ideas_id_reviews(
    id: UUID,
    body: IdeaReviewCreate,
    session: DatabaseSession,
    principal: AdminPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> IdeaReviewItem:
    identity = (
        uuid5(NAMESPACE_URL, f"idea-review:{id}:{principal.identity}:{idempotency_key}")
        if idempotency_key
        else None
    )
    # Serialize key lookup and append with the same parent row lock as review().
    idea = session.scalar(select(ProductIdea).where(ProductIdea.id == id).with_for_update())
    if idea is None:
        raise CreativeError("idea_missing", 404)
    previous = session.get(IdeaReview, identity) if identity else None
    if previous:
        if (
            previous.idea_id,
            previous.idea_revision_id,
            previous.decision,
            previous.reason_code,
            previous.reason_text,
        ) != (id, body.idea_revision_id, body.decision, body.reason_code, body.reason_text):
            raise CreativeError("idempotency_conflict")
        return IdeaReviewItem.model_validate(previous)
    review = CreativeServiceImpl().review(
        session, id, body, actor=principal.identity, review_id=identity
    )
    session.commit()
    return IdeaReviewItem.model_validate(review)


@router.post(
    "/ideas/{id}/visuals",
    response_model=Page[IdeaVisualItem],
    dependencies=[Depends(require_admin)],
)
def post_ideas_id_visuals(
    id: UUID,
    body: IdeaVisualCreate,
    session: DatabaseSession,
    registry: RegistryDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[IdeaVisualItem]:
    from app.api.pagination import cursor_scope, paginate

    queries.require_idea(session, id)
    revision = session.get(IdeaRevision, body.idea_revision_id)
    if revision is None or revision.idea_id != id:
        raise CreativeError("revision_missing", 404)
    registry.visuals.request_visuals(session, body.idea_revision_id, roles=body.roles, run_id=None)
    session.commit()
    return paginate(
        session,
        select(IdeaVisual).where(
            IdeaVisual.idea_revision_id == revision.id, IdeaVisual.role.in_(body.roles)
        ),
        IdeaVisual.created_at,
        IdeaVisual.id,
        scope=cursor_scope("idea-visuals", [id, body.model_dump(mode="json")]),
        limit=limit,
        cursor=cursor,
        descending=True,
        convert=lambda row: IdeaVisualItem.model_validate(row[0]),
    )


@router.get(
    "/ideas/{id}/brief", response_model=DesignerBriefV1, dependencies=[Depends(authenticate)]
)
def get_ideas_id_brief(
    id: UUID,
    session: DatabaseSession,
) -> DesignerBriefV1:
    return CreativeServiceImpl().brief(session, id)


@router.get(
    "/ideas/{id}/brief.md",
    response_model=str,
    response_class=Response,
    responses={200: {"content": {"text/markdown": {"schema": {"type": "string"}}}}},
    dependencies=[Depends(authenticate)],
)
def get_ideas_id_brief_md(
    id: UUID,
    session: DatabaseSession,
) -> Response:
    return Response(markdown(CreativeServiceImpl().brief(session, id)), media_type="text/markdown")
