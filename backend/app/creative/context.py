from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.creative.errors import CreativeError
from app.models import (
    AnalysisInputManifest,
    BlankRevision,
    IdeaRevision,
    PrintTemplate,
    ProductAnalysis,
    ProductIdea,
    SupplierMatch,
)
from app.schemas.enums import (
    AnalysisStatus,
    DataOrigin,
    MatchReviewStatus,
    MatchStatus,
    TemplateStatus,
)
from app.schemas.extraction import Contract
from app.schemas.intelligence import AnalysisInputManifestV1, CreativeFeaturesV1, ProductAnalysisV1
from app.schemas.suppliers import BlankRevisionV1, PrintRegionGeometryV1


class TemplateContext(Contract):
    id: UUID
    region_key: str
    status: TemplateStatus
    geometry: PrintRegionGeometryV1 | None


class CreativeContext(Contract):
    manifest_id: UUID
    analysis_id: UUID
    match_id: UUID
    blank_revision_id: UUID
    data_origin: DataOrigin
    evidence_refs: list[UUID]
    features: CreativeFeaturesV1
    blank: BlankRevisionV1
    templates: list[TemplateContext]
    prior_summaries: list[str]


def eligible(match: SupplierMatch) -> bool:
    return match.review_status != MatchReviewStatus.REJECTED and (
        match.status == MatchStatus.EXACT_VERIFIED
        or (
            match.status in {MatchStatus.COMPATIBLE_WITH_CHANGES, MatchStatus.CANDIDATE_UNVERIFIED}
            and match.review_status == MatchReviewStatus.ACCEPTED
            and bool(match.reviewed_by)
            and match.reviewed_at is not None
        )
    )


def assemble(session: Session, manifest_id: UUID, match_id: UUID) -> CreativeContext:
    manifest = session.get(AnalysisInputManifest, manifest_id)
    match = session.get(SupplierMatch, match_id)
    if manifest is None or match is None:
        raise CreativeError("creative_input_missing", 404)
    if match.manifest_id != manifest_id or not eligible(match):
        raise CreativeError("blank_not_eligible")
    blank = session.get(BlankRevision, match.blank_revision_id)
    analysis = session.scalar(
        select(ProductAnalysis)
        .where(
            ProductAnalysis.manifest_id == manifest_id,
            ProductAnalysis.status == AnalysisStatus.SUCCEEDED,
        )
        .order_by(ProductAnalysis.created_at.desc(), ProductAnalysis.id.desc())
    )
    if blank is None or analysis is None:
        raise CreativeError("analysis_or_blank_missing")
    if len({manifest.data_origin, match.data_origin, blank.data_origin, analysis.data_origin}) != 1:
        raise CreativeError("mixed_origin")
    data = AnalysisInputManifestV1.model_validate(manifest.manifest)
    result = ProductAnalysisV1.model_validate(analysis.result)
    if result.input_manifest_id != manifest_id or result.product_id != data.product_id:
        raise CreativeError("analysis_manifest_mismatch")
    if not set(result.evidence_refs) <= set(data.evidence_ids):
        raise CreativeError("analysis_evidence_mismatch")
    templates = list(
        session.scalars(
            select(PrintTemplate)
            .where(PrintTemplate.blank_revision_id == blank.id)
            .order_by(PrintTemplate.region_key)
        )
    )
    prior = session.execute(
        select(IdeaRevision)
        .join(ProductIdea, ProductIdea.current_revision_id == IdeaRevision.id)
        .where(ProductIdea.data_origin == manifest.data_origin)
        .order_by(ProductIdea.created_at.desc())
        .limit(40)
    ).scalars()
    return CreativeContext(
        manifest_id=manifest_id,
        analysis_id=analysis.id,
        match_id=match_id,
        blank_revision_id=blank.id,
        data_origin=manifest.data_origin,
        evidence_refs=result.evidence_refs,
        features=result.creative_features,
        blank=BlankRevisionV1.model_validate(blank.spec),
        templates=[
            TemplateContext(
                id=t.id,
                region_key=t.region_key,
                status=t.status,
                geometry=PrintRegionGeometryV1.model_validate(t.geometry) if t.geometry else None,
            )
            for t in templates
        ],
        prior_summaries=[
            str(s.spec.get("title_en", "")) for s in prior if isinstance(s.spec, dict)
        ],
    )
