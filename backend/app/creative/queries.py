"""Read DTOs derive exclusively from pinned persisted rows."""

import base64
import binascii
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.orm import Session

from app.api.pagination import cursor_scope
from app.creative.errors import CreativeError
from app.models import (
    AnalysisInputManifest,
    BlankRevision,
    IdeaReference,
    IdeaReview,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    MarketProduct,
    ProductIdea,
    Supplier,
    SupplierBlank,
    SupplierMatch,
)
from app.schemas.ai import (
    BlankItem,
    IdeaBlankSummary,
    IdeaConceptVisual,
    IdeaDetail,
    IdeaListItem,
    IdeaMarketReference,
    IdeaPersonalizationSummary,
    IdeaReviewItem,
    IdeaRevisionItem,
    IdeaVisualItem,
)
from app.schemas.api import Page
from app.schemas.creative import ProductIdeaSpecV1, ValidationReportV1
from app.schemas.enums import IdeaReviewStatus, VisualRole
from app.schemas.suppliers import BlankRevisionV1


def require_idea(session: Session, identity: UUID) -> ProductIdea:
    idea = session.get(ProductIdea, identity)
    if idea is None:
        raise CreativeError("idea_missing", 404)
    return idea


def list_item(session: Session, idea: ProductIdea) -> IdeaListItem:
    item = IdeaListItem.model_validate(idea)
    revision = (
        session.get(IdeaRevision, idea.current_revision_id) if idea.current_revision_id else None
    )
    if revision is None:
        return item
    spec = ProductIdeaSpecV1.model_validate(revision.spec)
    item.title_en = spec.title_en
    item.summary_vi = spec.summary_vi
    item.target = spec.target
    item.complexity = spec.production.complexity
    item.personalization_summary = IdeaPersonalizationSummary(
        field_count=len(spec.personalization.fields),
        repeatable=any(f.repeat_by for f in spec.personalization.fields),
        max_repeat=max(
            (
                f.max
                for f in spec.personalization.fields
                if f.type == "integer_select" and f.max is not None
            ),
            default=None,
        ),
    )
    blank = (
        session.get(BlankRevision, revision.blank_revision_id)
        if revision.blank_revision_id
        else None
    )
    identity = session.get(SupplierBlank, blank.blank_id) if blank else None
    supplier = session.get(Supplier, identity.supplier_id) if identity else None
    if blank and identity and supplier:
        item.blank_summary = IdeaBlankSummary(
            blank_revision_id=blank.id,
            supplier_code=supplier.code,
            sku=identity.sku,
            product_type=blank.product_type,
            material=blank.material,
            shape=blank.shape,
        )
    reference = session.scalar(
        select(IdeaReference).where(IdeaReference.idea_revision_id == revision.id)
    )
    match = (
        session.get(SupplierMatch, reference.match_id) if reference and reference.match_id else None
    )
    item.match_status = match.status if match else None
    visuals = list(
        session.execute(
            select(IdeaVisual, ImageGeneration)
            .join(ImageGeneration, ImageGeneration.id == IdeaVisual.image_generation_id)
            .where(IdeaVisual.idea_revision_id == revision.id)
            .order_by(IdeaVisual.created_at.desc(), IdeaVisual.id)
        ).all()
    )
    if visuals:
        visual, generation = next(
            (row for row in visuals if row[0].role == VisualRole.PRODUCT_MOCKUP), visuals[0]
        )
        item.qa_status = visual.qa_status  # type: ignore[assignment]
        item.concept_visual = IdeaConceptVisual(
            image_generation_id=generation.id,
            output_index=0 if generation.outputs else None,
            role=visual.role,
            status=generation.status,
        )
    return item


def detail(session: Session, identity: UUID) -> IdeaDetail:
    idea = require_idea(session, identity)
    revisions = list(
        session.scalars(
            select(IdeaRevision)
            .where(IdeaRevision.idea_id == identity)
            .order_by(IdeaRevision.revision.desc())
        )
    )
    current = next((r for r in revisions if r.id == idea.current_revision_id), None)
    blank_revision = (
        session.get(BlankRevision, current.blank_revision_id)
        if current and current.blank_revision_id
        else None
    )
    blank_identity = session.get(SupplierBlank, blank_revision.blank_id) if blank_revision else None
    blank = None
    if blank_identity and blank_revision:
        blank = BlankItem(
            id=blank_identity.id,
            supplier_id=blank_identity.supplier_id,
            sku=blank_identity.sku,
            variant_key=blank_identity.variant_key,
            current_revision_id=blank_revision.id,
            spec=BlankRevisionV1.model_validate(blank_revision.spec),
            data_origin=blank_revision.data_origin,
            created_at=blank_identity.created_at,
        )
    refs = []
    if current:
        for ref, manifest, product in session.execute(
            select(IdeaReference, AnalysisInputManifest, MarketProduct)
            .join(AnalysisInputManifest, AnalysisInputManifest.id == IdeaReference.manifest_id)
            .join(MarketProduct, MarketProduct.id == AnalysisInputManifest.product_id)
            .where(IdeaReference.idea_revision_id == current.id)
        ):
            refs.append(
                IdeaMarketReference(
                    manifest_id=manifest.id,
                    product_id=product.id,
                    title=product.title,
                    source_url=product.source_url,
                    analysis_id=ref.analysis_id,
                    match_id=ref.match_id,
                    evidence_ids=ref.evidence_ids,
                )
            )
    return IdeaDetail(
        **list_item(session, idea).model_dump(),
        revisions=[IdeaRevisionItem.model_validate(r) for r in revisions],
        evidence_refs=ProductIdeaSpecV1.model_validate(current.spec).evidence_refs
        if current
        else [],
        blank=blank,
        visuals=[
            IdeaVisualItem.model_validate(v)
            for v in session.scalars(
                select(IdeaVisual)
                .join(IdeaRevision, IdeaRevision.id == IdeaVisual.idea_revision_id)
                .where(IdeaRevision.idea_id == identity)
                .order_by(IdeaVisual.created_at.desc(), IdeaVisual.id)
            )
        ],
        validation=ValidationReportV1.model_validate(current.validation) if current else None,
        reviews=[
            IdeaReviewItem.model_validate(r)
            for r in session.scalars(
                select(IdeaReview)
                .where(IdeaReview.idea_id == identity)
                .order_by(IdeaReview.created_at.desc(), IdeaReview.id.desc())
            )
        ],
        market_references=refs,
    )


def list_ideas(
    session: Session,
    filters: dict[str, Any],
    *,
    limit: int,
    cursor: str | None,
    sort: Literal["score", "created_at"],
    include_rejected: bool,
) -> Page[IdeaListItem]:
    statement = (
        select(ProductIdea)
        .outerjoin(IdeaRevision, IdeaRevision.id == ProductIdea.current_revision_id)
        .outerjoin(BlankRevision, BlankRevision.id == IdeaRevision.blank_revision_id)
        .outerjoin(SupplierBlank, SupplierBlank.id == BlankRevision.blank_id)
    )
    for key in ("pipeline_status", "review_status", "data_origin", "concept_family_id"):
        if filters.get(key) is not None:
            statement = statement.where(getattr(ProductIdea, key) == filters[key])
    if not include_rejected and filters.get("review_status") is None:
        statement = statement.where(ProductIdea.review_status != IdeaReviewStatus.REJECTED)
    for key, column in [
        ("supplier_id", SupplierBlank.supplier_id),
        ("product_type", BlankRevision.product_type),
        ("niche", IdeaRevision.spec["target"]["niche"].astext),
    ]:
        if filters.get(key) is not None:
            statement = statement.where(column == filters[key])
    if filters.get("match_status") is not None:
        statement = statement.where(
            select(IdeaReference.idea_revision_id)
            .join(SupplierMatch, SupplierMatch.id == IdeaReference.match_id)
            .where(
                IdeaReference.idea_revision_id == ProductIdea.current_revision_id,
                SupplierMatch.status == filters["match_status"],
            )
            .exists()
        )
    for key, after in [("created_from", True), ("created_to", False)]:
        date = filters.get(key)
        if date is not None:
            if date.tzinfo is None:
                raise CreativeError("timezone_required", 422)
            statement = statement.where(
                ProductIdea.created_at >= date if after else ProductIdea.created_at <= date
            )
    scope = cursor_scope("ideas", [filters, sort, include_rejected])
    if cursor:
        try:
            if len(cursor) > 4096:
                raise ValueError()
            payload = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
            if not isinstance(payload, list) or len(payload) != 4 or payload[0] != scope:
                raise ValueError()
            score = Decimal(payload[1]) if payload[1] is not None else None
            created = datetime.fromisoformat(payload[2])
            identity = UUID(payload[3])
            if created.tzinfo is None or (score is not None and not score.is_finite()):
                raise ValueError()
            tail = tuple_(ProductIdea.created_at, ProductIdea.id) < tuple_(created, identity)
            if sort == "created_at":
                statement = statement.where(tail)
            elif score is None:
                statement = statement.where(ProductIdea.score.is_(None), tail)
            else:
                statement = statement.where(
                    or_(
                        ProductIdea.score.is_(None),
                        ProductIdea.score < score,
                        and_(ProductIdea.score == score, tail),
                    )
                )
        except (ValueError, TypeError, KeyError, InvalidOperation, binascii.Error):
            raise CreativeError("invalid_cursor", 422) from None
    order: list[Any] = [ProductIdea.created_at.desc(), ProductIdea.id.desc()]
    if sort == "score":
        order.insert(0, ProductIdea.score.desc().nulls_last())
    rows = list(session.scalars(statement.order_by(*order).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if more:
        last = rows[-1]
        next_cursor = base64.urlsafe_b64encode(
            json.dumps(
                [
                    scope,
                    str(last.score) if last.score is not None else None,
                    last.created_at.isoformat(),
                    str(last.id),
                ]
            ).encode()
        ).decode()
    return Page[IdeaListItem](
        items=[list_item(session, r) for r in rows],
        next_cursor=next_cursor,
        has_more=more,
        limit=limit,
    )
