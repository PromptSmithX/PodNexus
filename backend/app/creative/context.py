from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.creative.errors import CreativeError
from app.models import (
    AnalysisInputManifest,
    BlankRevision,
    IdeaRevision,
    PersonalizationConfig,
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


class SourceFieldV1(Contract):
    """Structure of one source personalization option (what the buyer can change)."""

    key: str
    type: str
    option_count: int
    # Short attribute labels of image options only (e.g. "Blonde"); never quotes/text.
    option_labels: list[str] = []


IMAGE_FIELD_TYPES = {"image_choice", "swatch", "select", "dropdown", "color"}


def source_fields(schema: object) -> list[SourceFieldV1]:
    fields = schema.get("fields", []) if isinstance(schema, dict) else []
    out: dict[str, SourceFieldV1] = {}
    for field in fields if isinstance(fields, list) else []:
        if not isinstance(field, dict) or not field.get("key") or field["key"] in out:
            continue
        raw = field.get("options")
        options: list[Any] = raw if isinstance(raw, list) else []
        kind = str(field.get("type") or "unknown")
        labels = (
            [
                str(o.get("label_raw") or o.get("label") or "")[:30]
                for o in options[:12]
                if isinstance(o, dict)
            ]
            if kind in IMAGE_FIELD_TYPES
            else []
        )
        out[field["key"]] = SourceFieldV1(
            key=str(field["key"])[:60],
            type=kind,
            option_count=len(options),
            option_labels=[label for label in labels if label],
        )
    return list(out.values())[:12]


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
    # The source listing's personalization structure; mirror it with original artwork.
    source_personalization: list[SourceFieldV1] = []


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
    config = (
        session.get(PersonalizationConfig, manifest.personalization_config_id)
        if manifest.personalization_config_id
        else None
    )
    return CreativeContext(
        source_personalization=source_fields(config.schema if config else None),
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
