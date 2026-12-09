"""Read models for pinned opportunities; all joins preserve data origin."""

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.pagination import cursor_scope, paginate
from app.intelligence.manifests import load_bundle
from app.intelligence.scoring import SCORING_VERSION
from app.models import (
    AnalysisInputManifest,
    IdeaReference,
    IdeaRevision,
    MarketOpportunityScore,
    ProductAnalysis,
    ProductImage,
    SourcingRequest,
    SupplierMatch,
)
from app.schemas.ai import (
    AnalysisItem,
    MatchItem,
    OpportunityDetail,
    OpportunityListItem,
    OpportunityMatchSummary,
)
from app.schemas.api import Page
from app.schemas.enums import (
    AnalysisStatus,
    DataOrigin,
    MatchStatus,
    OpportunityStatus,
    SourcingStatus,
)
from app.schemas.extraction import SalesSignal
from app.schemas.intelligence import AnalysisInputManifestV1, OpportunityScoreV1
from app.schemas.suppliers import MatchResultV1
from app.services.queries.products import image_meta

ELIGIBLE_STATUSES = (MatchStatus.EXACT_VERIFIED, MatchStatus.COMPATIBLE_WITH_CHANGES)


def require_manifest(session: Session, identity: UUID) -> AnalysisInputManifest:
    row = session.get(AnalysisInputManifest, identity)
    if row is None:
        raise HTTPException(404, "Opportunity not found")
    return row


def analysis_item(row: ProductAnalysis) -> AnalysisItem:
    return AnalysisItem.model_validate(row)


def match_item(row: SupplierMatch) -> MatchItem:
    # Result JSON may be stored as the complete DTO or column-aligned components.
    if isinstance(row.components, dict) and "status" in row.components:
        result = MatchResultV1.model_validate(row.components)
    else:
        result = MatchResultV1(
            status=row.status,
            score=row.score,
            components=row.components
            if isinstance(row.components, list)
            else row.components.get("components", []),
            comparisons=row.comparisons
            if isinstance(row.comparisons, list)
            else row.comparisons.get("comparisons", []),
            reason_codes=row.reason_codes
            if isinstance(row.reason_codes, list)
            else row.reason_codes.get("reason_codes", []),
            required_changes=row.components.get("required_changes", [])
            if isinstance(row.components, dict)
            else [],
        )
    return MatchItem(
        id=row.id,
        manifest_id=row.manifest_id,
        analysis_id=row.analysis_id,
        blank_revision_id=row.blank_revision_id,
        matcher_version=row.matcher_version,
        result=result,
        review_status=row.review_status,
        data_origin=row.data_origin,
        created_at=row.created_at,
    )


def latest_analysis(session: Session, manifest: AnalysisInputManifest) -> ProductAnalysis | None:
    return session.scalar(
        select(ProductAnalysis)
        .where(
            ProductAnalysis.manifest_id == manifest.id,
            ProductAnalysis.data_origin == manifest.data_origin,
        )
        .order_by(ProductAnalysis.created_at.desc(), ProductAnalysis.id.asc())
        .limit(1)
    )


def matches_for(session: Session, manifest: AnalysisInputManifest) -> list[SupplierMatch]:
    return list(
        session.scalars(
            select(SupplierMatch)
            .where(
                SupplierMatch.manifest_id == manifest.id,
                SupplierMatch.data_origin == manifest.data_origin,
            )
            .order_by(SupplierMatch.score.desc().nulls_last(), SupplierMatch.id)
        )
    )


def opportunity_item(session: Session, row: AnalysisInputManifest) -> OpportunityListItem:
    bundle = load_bundle(row)
    manifest = AnalysisInputManifestV1.model_validate(row.manifest)
    score = session.scalar(
        select(MarketOpportunityScore).where(
            MarketOpportunityScore.manifest_id == row.id,
            MarketOpportunityScore.scoring_version == SCORING_VERSION,
            MarketOpportunityScore.data_origin == row.data_origin,
        )
    )
    analysis = latest_analysis(session, row)
    matches = matches_for(session, row)
    eligible = [
        m for m in matches if m.status in ELIGIBLE_STATUSES and m.review_status.value != "rejected"
    ]
    best = next(
        (
            m
            for status in (
                MatchStatus.EXACT_VERIFIED,
                MatchStatus.COMPATIBLE_WITH_CHANGES,
                MatchStatus.CANDIDATE_UNVERIFIED,
                MatchStatus.INCOMPATIBLE,
            )
            for m in matches
            if m.status == status
        ),
        None,
    )
    sourcing = session.scalar(
        select(SourcingRequest.id)
        .where(
            SourcingRequest.manifest_id == row.id,
            SourcingRequest.data_origin == row.data_origin,
            SourcingRequest.status == SourcingStatus.OPEN,
        )
        .limit(1)
    )
    image = session.get(ProductImage, manifest.images[0].image_id) if manifest.images else None
    snapshot = bundle.get("snapshot") or {}
    observed = bundle["observed"]
    return OpportunityListItem(
        id=row.id,
        product_id=row.product_id,
        data_origin=row.data_origin,
        created_at=row.created_at,
        score=OpportunityScoreV1(
            scoring_version=score.scoring_version,
            components=score.components,
            score=score.score,
            coverage=score.coverage,
            status=score.status,
        )
        if score
        else None,
        title=bundle["title"],
        source_id=bundle["source_id"],
        source_domain=bundle["source_domain"],
        source_url=bundle["source_url"],
        hero_image=image_meta(image) if image else None,
        product_type=observed.get("product_type"),
        material=observed.get("material"),
        shape=observed.get("shape"),
        latest_price=snapshot.get("price"),
        currency=snapshot.get("currency"),
        review_count=snapshot.get("review_count"),
        rating_scope=snapshot.get("rating_scope"),
        merchant_claims=[SalesSignal.model_validate(s) for s in snapshot.get("sales_signals", [])],
        analysis_status=analysis.status if analysis else None,
        match_summary=OpportunityMatchSummary(
            best_status=best.status if best else None,
            eligible_count=len(eligible),
            sourcing_required=sourcing is not None,
        ),
    )


def opportunity_detail(session: Session, identity: UUID) -> OpportunityDetail:
    row = require_manifest(session, identity)
    item = opportunity_item(session, row)
    analysis = latest_analysis(session, row)
    idea_ids = session.scalars(
        select(IdeaRevision.idea_id)
        .join(IdeaReference, IdeaReference.idea_revision_id == IdeaRevision.id)
        .where(IdeaReference.manifest_id == row.id)
        .distinct()
        .order_by(IdeaRevision.idea_id)
    )
    return OpportunityDetail(
        **item.model_dump(),
        manifest=AnalysisInputManifestV1.model_validate(row.manifest),
        latest_analysis=analysis_item(analysis) if analysis else None,
        matches=[match_item(m) for m in matches_for(session, row)],
        related_idea_ids=list(idea_ids),
    )


def list_opportunities(
    session: Session,
    limit: int,
    cursor: str | None,
    *,
    data_origin: DataOrigin | None = None,
    source_id: UUID | None = None,
    market: str | None = None,
    product_type: str | None = None,
    material: str | None = None,
    status: OpportunityStatus | None = None,
    analysis_status: AnalysisStatus | None = None,
    has_eligible_match: bool | None = None,
    min_coverage: float | None = None,
    sort: str = "score",
) -> Page[OpportunityListItem]:
    origin = data_origin or DataOrigin.FIXTURE
    # Filter pinned inputs rather than joining mutable product/spec facts.
    ids = []
    for row in session.scalars(
        select(AnalysisInputManifest).where(AnalysisInputManifest.data_origin == origin)
    ):
        bundle = load_bundle(row)
        snapshot = bundle.get("snapshot") or {}
        if source_id is not None and bundle["source_id"] != str(source_id):
            continue
        if market is not None and (snapshot.get("market_context") or {}).get("country") != market:
            continue
        if product_type is not None and bundle["observed"].get("product_type") != product_type:
            continue
        if material is not None and bundle["observed"].get("material") != material:
            continue
        analysis = latest_analysis(session, row)
        if analysis_status is not None and (analysis is None or analysis.status != analysis_status):
            continue
        if has_eligible_match is not None:
            eligible = any(
                m.status in ELIGIBLE_STATUSES and m.review_status.value != "rejected"
                for m in matches_for(session, row)
            )
            if eligible != has_eligible_match:
                continue
        ids.append(row.id)
    statement = (
        select(AnalysisInputManifest)
        .outerjoin(
            MarketOpportunityScore,
            (MarketOpportunityScore.manifest_id == AnalysisInputManifest.id)
            & (MarketOpportunityScore.scoring_version == SCORING_VERSION),
        )
        .where(AnalysisInputManifest.id.in_(ids))
    )
    if status is not None:
        statement = statement.where(MarketOpportunityScore.status == status)
    if min_coverage is not None:
        statement = statement.where(MarketOpportunityScore.coverage >= Decimal(str(min_coverage)))
    key = MarketOpportunityScore.score if sort == "score" else AnalysisInputManifest.created_at
    filters: dict[str, Any] = {
        "origin": origin,
        "source": source_id,
        "market": market,
        "type": product_type,
        "material": material,
        "status": status,
        "analysis": analysis_status,
        "eligible": has_eligible_match,
        "coverage": min_coverage,
        "sort": sort,
    }
    return paginate(
        session,
        statement,
        key,
        AnalysisInputManifest.id,
        scope=cursor_scope("opportunities", filters),
        limit=limit,
        cursor=cursor,
        convert=lambda row: opportunity_item(session, row[0]),
        descending=True,
    )
