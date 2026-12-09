"""Approval-gated immutable revision briefs."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.creative.errors import CreativeError
from app.models import (
    BlankRevision,
    IdeaReview,
    IdeaRevision,
    PrintTemplate,
    ProductIdea,
    Supplier,
    SupplierBlank,
)
from app.schemas.creative import DesignerBriefV1, ProductIdeaSpecV1, ValidationReportV1
from app.schemas.enums import IdeaReviewDecision, IdeaReviewStatus


def build_brief(session: Session, idea_id: UUID) -> DesignerBriefV1:
    idea = session.get(ProductIdea, idea_id)
    if idea is None:
        raise CreativeError("idea_missing", 404)
    revision = (
        session.get(IdeaRevision, idea.current_revision_id) if idea.current_revision_id else None
    )
    if revision is None or idea.review_status != IdeaReviewStatus.APPROVED:
        raise CreativeError("brief_requires_approved_revision")
    reviews = list(
        session.scalars(
            select(IdeaReview)
            .where(IdeaReview.idea_revision_id == revision.id)
            .order_by(IdeaReview.created_at, IdeaReview.id)
        )
    )
    if not reviews or reviews[-1].decision != IdeaReviewDecision.APPROVED:
        raise CreativeError("brief_requires_approved_revision")
    spec = ProductIdeaSpecV1.model_validate(revision.spec)
    blank = session.get(BlankRevision, spec.blank_revision_id)
    if blank is None:
        raise CreativeError("blank_missing")
    identity = session.get(SupplierBlank, blank.blank_id)
    supplier = session.get(Supplier, identity.supplier_id) if identity else None
    template = (
        session.get(PrintTemplate, spec.layout.template_revision_id)
        if spec.layout.template_revision_id
        else None
    )
    constraints = [
        "concept only - not print-ready",
        f"Supplier: {supplier.code if supplier else 'unknown'}; SKU: {identity.sku if identity else 'unknown'}; Blank revision: {blank.id}",
        f"Template: {template.id if template else 'unknown'}; Geometry: {template.geometry if template else 'unknown'}",
    ]
    constraints += [
        f"Review: {r.decision.value}; Actor: {r.actor}; Reason: {r.reason_code or 'none'}; {r.reason_text or ''}"
        for r in reviews
    ]
    constraints += spec.production.risks
    return DesignerBriefV1(
        idea_id=idea.id,
        idea_revision_id=revision.id,
        revision=revision.revision,
        spec=spec,
        validation=ValidationReportV1.model_validate(revision.validation),
        constraints=constraints,
        evidence_refs=spec.evidence_refs,
        designer_checks=spec.production.designer_checks,
    )


def markdown(brief: DesignerBriefV1) -> str:
    s = brief.spec
    lines = [
        f"# Designer Brief: {s.title_en}",
        "",
        s.summary_vi,
        "",
        f"Idea ID: {brief.idea_id}",
        f"Immutable Revision ID: {brief.idea_revision_id}",
        f"Revision: {brief.revision}",
        "",
        "## Constraints",
        "",
        *[f"- {c}" for c in brief.constraints],
        "",
        "## Required Assets",
        "",
    ]
    lines += [
        f"- {a.key}: {a.kind}; variants={a.variants}; anchor={a.anchor}; layer={a.layer_order}"
        for a in s.asset_plan
    ]
    lines += [
        "",
        "## Layout Cases",
        "",
        "Kiểm tra số lượng nhỏ nhất, lớn nhất và tên dài nhất ở kích thước thật.",
    ]
    lines += [
        f"- Count {v.count_range[0]}–{v.count_range[1]}: {v.strategy}"
        for v in s.layout.layout_variants
    ]
    lines += [f"- Zone {z.id}: {z.rect}; assets={z.asset_keys}" for z in s.layout.zones]
    lines += ["", "## Personalization Fields and Rules", ""]
    lines += [
        f"- {f.key}: type={f.type}; required={f.required}; repeat_by={f.repeat_by}; bounds={f.min}..{f.max}; max_length={f.max_length}; options={f.options}; visible_when={f.visible_when}; slots={f.layer_slots}"
        for f in s.personalization.fields
    ]
    lines += [
        f"Defaults: {s.personalization.defaults}",
        f"Dependencies: {s.personalization.dependencies}",
        f"Overflow: {s.personalization.overflow_policy}",
        "",
        "## Evidence",
        "",
    ]
    lines += [f"- Evidence ID: {e}" for e in brief.evidence_refs]
    lines += [
        "",
        "## Designer Checklist",
        "",
        *[f"- [ ] {c}" for c in brief.designer_checks],
        "",
        "concept only - not print-ready",
        "Đây là ý tưởng; nhà thiết kế phải xác minh quyền tài sản, mẫu in, tên dài và bản in thử.",
    ]
    return "\n".join(lines) + "\n"
