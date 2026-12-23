import re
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
    # Branch lists folded into this field (e.g. one breed list per pet kind): the buyer
    # picks within them through this field, so they need no layer of their own.
    nested_keys: list[str] = []


IMAGE_FIELD_TYPES = {"image_choice", "swatch", "select", "dropdown", "color"}
TEXT_FIELD_TYPES = {"text", "textarea"}
# Above this many choice fields the form is folded; every field is still shown, with
# fewer example labels each so a long form stays compact.
MAX_CHOICE_FIELDS = 12
MAX_LABELS = 16
# Example labels across all choice fields together.
LABEL_BUDGET = 192
# "Golden Retriever 3", "Long hair 6A": the variant number is not part of the kind.
_VARIANT = re.compile(r"\s+\d+[A-Za-z]?$")


def _parent(field: dict[str, Any]) -> str | None:
    """The field this one is shown under, and only for some of its options."""
    when = field.get("visible_when")
    if isinstance(when, dict) and len(when) == 1:
        return str(next(iter(when)))
    return None


def _branches(fields: list[dict[str, Any]]) -> dict[str, str]:
    """Child key -> parent key, for parents that switch between two or more branch lists
    (each child shown for a different option of the parent)."""
    children: dict[str, list[dict[str, Any]]] = {}
    for field in fields:
        parent = _parent(field)
        if parent:
            children.setdefault(parent, []).append(field)
    folded: dict[str, str] = {}
    for parent, kids in children.items():
        conditions = [
            frozenset(str(v) for v in (kid["visible_when"][parent] or []))
            for kid in kids
            if isinstance(kid["visible_when"][parent], list)
        ]
        disjoint = len(conditions) == len(kids) and all(
            not (a & b) for i, a in enumerate(conditions) for b in conditions[i + 1 :]
        )
        if len(kids) >= 2 and disjoint:
            for kid in kids:
                folded[str(kid["key"])] = parent
    return folded


def _labels(field: dict[str, Any]) -> list[str]:
    raw = field.get("options")
    options: list[Any] = raw if isinstance(raw, list) else []
    labels = [
        _VARIANT.sub("", str(o.get("label_raw") or o.get("label") or "")).strip()[:30]
        for o in options
        if isinstance(o, dict)
    ]
    return [label for label in dict.fromkeys(labels) if label]


def source_fields(schema: object) -> list[SourceFieldV1]:
    raw_fields = schema.get("fields", []) if isinstance(schema, dict) else []
    fields = [
        f
        for f in (raw_fields if isinstance(raw_fields, list) else [])
        if isinstance(f, dict) and f.get("key")
    ]
    folded = _branches(fields)
    # Fold only deep cascades (branch lists holding branch lists, e.g. pet -> breed group ->
    # breed) or a form too long to show whole; a single level (hair colour -> styles of
    # that colour) stays as separate fields, as the part pipeline expects.
    deep = any(child in set(folded.values()) for child in folded)
    raw_choices = [f for f in fields if str(f.get("type") or "") not in TEXT_FIELD_TYPES]
    if not deep and len(raw_choices) <= MAX_CHOICE_FIELDS:
        folded = {}

    def root(key: str) -> str:
        seen = set()
        while key in folded and key not in seen:
            seen.add(key)
            key = folded[key]
        return key

    by_key: dict[str, dict[str, Any]] = {}
    for field in fields:
        by_key.setdefault(str(field["key"]), field)
    # Each root with its folded descendants, in schema order.
    members: dict[str, list[str]] = {}
    for key in by_key:
        members.setdefault(root(key), []).append(key)
    roots = [k for k in members if k in by_key]
    choice_roots = sum(1 for k in roots if str(by_key[k].get("type") or "") not in TEXT_FIELD_TYPES)
    max_labels = max(4, min(MAX_LABELS, LABEL_BUDGET // max(1, choice_roots)))
    out: list[SourceFieldV1] = []
    for key, group in members.items():
        if key not in by_key:
            continue
        field = by_key[key]
        kind = str(field.get("type") or "unknown")
        nested = [k for k in group if k != key]
        count = sum(
            len(by_key[m]["options"]) if isinstance(by_key[m].get("options"), list) else 0
            for m in [key, *nested]
        )
        own = _labels(field) if kind in IMAGE_FIELD_TYPES else []
        if not nested:
            labels = own[:max_labels]
        else:
            # The root's own labels (e.g. Dog, Cat), then the final lists (not the group
            # pickers in between) taken in turn, so every branch is represented.
            parents = set(folded.values())
            leaves = [
                _labels(by_key[m])
                for m in nested
                if m not in parents and str(by_key[m].get("type") or "") in IMAGE_FIELD_TYPES
            ]
            labels = own[:4]
            while any(leaves) and len(labels) < max_labels * 3:
                for queue in leaves:
                    if queue:
                        labels.append(queue.pop(0))
            labels = list(dict.fromkeys(labels))[:max_labels]
        out.append(
            SourceFieldV1(
                key=key[:60],
                type=kind,
                option_count=count,
                option_labels=labels,
                nested_keys=[k[:60] for k in nested],
            )
        )
    # Every field: one dropped here is one the planner can never give a layer.
    return out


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
