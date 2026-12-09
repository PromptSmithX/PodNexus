"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import authenticate, require_admin
from app.api.pagination import cursor_scope, paginate
from app.core.settings import ai_live_ready, get_settings
from app.db import get_session
from app.intelligence import queries
from app.intelligence.service import IntelligenceServiceImpl
from app.intelligence.vision import enqueue_analysis
from app.models import ProductAnalysis, SupplierMatch
from app.schemas.ai import (
    AnalysisCreate,
    AnalysisItem,
    MatchCreate,
    MatchItem,
    OpportunityDetail,
    OpportunityListItem,
)
from app.schemas.api import ErrorEnvelope, Page
from app.schemas.enums import AnalysisStatus, DataOrigin, OpportunityStatus, ProviderProfile
from app.services.queries.products import require_product
from app.workflows.contracts import ServiceRegistry

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})
DatabaseSession = Annotated[Session, Depends(get_session)]


def get_registry() -> ServiceRegistry:
    # P2E supplies the shared registry after integration; no parallel-owner edits.
    raise HTTPException(503, "Supplier matching service is not installed")


@router.get(
    "/opportunities", response_model=Page[OpportunityListItem], dependencies=[Depends(authenticate)]
)
def get_opportunities(
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
    data_origin: DataOrigin | None = None,
    source_id: UUID | None = None,
    market: str | None = None,
    product_type: str | None = None,
    material: str | None = None,
    status: OpportunityStatus | None = None,
    analysis_status: AnalysisStatus | None = None,
    has_eligible_match: bool | None = None,
    min_coverage: Annotated[float | None, Query(ge=0, le=1)] = None,
    sort: Literal["score", "created_at"] = "score",
) -> Page[OpportunityListItem]:
    return queries.list_opportunities(
        session,
        limit,
        cursor,
        data_origin=data_origin,
        source_id=source_id,
        market=market,
        product_type=product_type,
        material=material,
        status=status,
        analysis_status=analysis_status,
        has_eligible_match=has_eligible_match,
        min_coverage=min_coverage,
        sort=sort,
    )


@router.get(
    "/opportunities/{id}", response_model=OpportunityDetail, dependencies=[Depends(authenticate)]
)
def get_opportunities_id(
    id: UUID,
    session: DatabaseSession,
) -> OpportunityDetail:
    return queries.opportunity_detail(session, id)


@router.post(
    "/products/{id}/analyses",
    response_model=AnalysisItem,
    status_code=202,
    dependencies=[Depends(require_admin)],
)
def post_products_id_analyses(
    id: UUID,
    body: AnalysisCreate,
    session: DatabaseSession,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AnalysisItem:
    product = require_product(session, id)
    provider, model = "mock", None
    if body.provider_profile == ProviderProfile.CONFIGURED:
        settings = get_settings()
        ready, _ = ai_live_ready(settings)
        if (
            not ready
            or product.data_origin == DataOrigin.FIXTURE
            or settings.ai_vision_provider != "gemini"
        ):
            raise HTTPException(
                409, "Configured vision is disabled or incompatible with fixture origin"
            )
        provider, model = "gemini", settings.ai_vision_model
    service = IntelligenceServiceImpl()
    manifest_id = service.build_manifest(session, id, policy_version=body.policy_version)
    service.score(session, manifest_id)
    identity = enqueue_analysis(session, manifest_id, provider, model)
    session.commit()
    row = session.get(ProductAnalysis, identity)
    assert row is not None
    return queries.analysis_item(row)


@router.get(
    "/products/{id}/analyses",
    response_model=Page[AnalysisItem],
    dependencies=[Depends(authenticate)],
)
def get_products_id_analyses(
    id: UUID,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[AnalysisItem]:
    product = require_product(session, id)
    from app.models import AnalysisInputManifest

    statement = (
        select(ProductAnalysis)
        .join(AnalysisInputManifest)
        .where(
            AnalysisInputManifest.product_id == id,
            ProductAnalysis.data_origin == product.data_origin,
        )
    )
    return paginate(
        session,
        statement,
        ProductAnalysis.created_at,
        ProductAnalysis.id,
        scope=cursor_scope("product_analyses", id),
        limit=limit,
        cursor=cursor,
        convert=lambda row: queries.analysis_item(row[0]),
        descending=True,
    )


@router.post(
    "/opportunities/{id}/matches",
    response_model=Page[MatchItem],
    status_code=202,
    dependencies=[Depends(require_admin)],
)
def post_opportunities_id_matches(
    id: UUID,
    body: MatchCreate,
    session: DatabaseSession,
    registry: Annotated[ServiceRegistry, Depends(get_registry)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[MatchItem]:
    manifest = queries.require_manifest(session, id)
    analysis_id = body.analysis_id
    if analysis_id is not None:
        analysis = session.get(ProductAnalysis, analysis_id)
        if (
            analysis is None
            or analysis.manifest_id != id
            or analysis.data_origin != manifest.data_origin
            or analysis.status != AnalysisStatus.SUCCEEDED
        ):
            raise HTTPException(422, "Analysis must be succeeded and belong to this opportunity")
    else:
        analysis = queries.latest_analysis(session, manifest)
        analysis_id = (
            analysis.id if analysis and analysis.status == AnalysisStatus.SUCCEEDED else None
        )
    registry.suppliers.match(session, id, analysis_id)
    session.commit()
    return get_opportunities_id_matches(id, session, limit, cursor)


@router.get(
    "/opportunities/{id}/matches",
    response_model=Page[MatchItem],
    dependencies=[Depends(authenticate)],
)
def get_opportunities_id_matches(
    id: UUID,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[MatchItem]:
    manifest = queries.require_manifest(session, id)
    return paginate(
        session,
        select(SupplierMatch).where(
            SupplierMatch.manifest_id == id, SupplierMatch.data_origin == manifest.data_origin
        ),
        SupplierMatch.score,
        SupplierMatch.id,
        scope=cursor_scope("opportunity_matches", id),
        limit=limit,
        cursor=cursor,
        convert=lambda row: queries.match_item(row[0]),
        descending=True,
    )
