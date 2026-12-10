"""Supplier DTO assembly, preserving immutable revision/template provenance."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BlankRevision, PrintTemplate, SupplierBlank, SupplierImport
from app.schemas.ai import BlankDetail, BlankItem, BlankRevisionItem, TemplateReadinessV1
from app.schemas.enums import Availability
from app.schemas.suppliers import PrintRegionGeometryV1, PrintTemplateV1
from app.suppliers.importer import revision_spec
from app.suppliers.registry import supplier


def templates_for(session: Session, revision: BlankRevision) -> list[PrintTemplateV1]:
    imported = session.get(SupplierImport, revision.import_id) if revision.import_id else None
    sources = (
        imported.report.get("template_sources", {})
        if imported and isinstance(imported.report, dict)
        else {}
    )
    spec = revision_spec(revision)
    refs = sources.get(f"{spec.sku}:{spec.variant_key}", {})
    return [
        PrintTemplateV1(
            region_key=t.region_key,
            status=t.status,
            geometry=PrintRegionGeometryV1.model_validate(t.geometry) if t.geometry else None,
            source_ref=refs.get(t.region_key),
        )
        for t in session.scalars(
            select(PrintTemplate)
            .where(PrintTemplate.blank_revision_id == revision.id)
            .order_by(PrintTemplate.region_key)
        )
    ]


def blank_item(
    session: Session, blank: SupplierBlank, *, pinned: BlankRevision | None = None
) -> BlankItem:
    """Blank summary; `pinned` describes a historical revision (e.g. the one an idea used)."""
    owner = supplier(session, blank.supplier_id)
    revision = pinned or (
        session.get(BlankRevision, blank.current_revision_id) if blank.current_revision_id else None
    )
    templates = templates_for(session, revision) if revision else []
    return BlankItem(
        geometry_status=revision.geometry_status if revision else "unknown",
        url_kind=revision.url_kind if revision else "unknown",
        product_url=revision.product_url if revision else None,
        url_verified_at=revision.url_verified_at if revision else None,
        external_ids=revision.external_ids if revision else {},
        id=blank.id,
        supplier_id=blank.supplier_id,
        sku=blank.sku,
        variant_key=blank.variant_key,
        current_revision_id=blank.current_revision_id,
        spec=revision_spec(revision) if revision else None,
        supplier_code=owner.code,
        revision=revision.revision if revision else None,
        approval_status=revision.approval_status if revision else owner.approval_status,
        availability=revision.availability if revision else Availability.UNKNOWN,
        template_readiness=[
            TemplateReadinessV1(region_key=t.region_key, status=t.status) for t in templates
        ],
        data_origin=owner.data_origin,
        created_at=blank.created_at,
    )


def blank_detail(session: Session, blank: SupplierBlank) -> BlankDetail:
    item = blank_item(session, blank)
    revisions = [
        BlankRevisionItem(
            geometry_status=r.geometry_status,
            url_kind=r.url_kind,
            product_url=r.product_url,
            url_verified_at=r.url_verified_at,
            external_ids=r.external_ids,
            id=r.id,
            revision=r.revision,
            spec=revision_spec(r),
            content_hash=r.content_hash,
            import_id=r.import_id,
            effective_at=r.effective_at,
            created_at=r.created_at,
            templates=templates_for(session, r),
        )
        for r in session.scalars(
            select(BlankRevision)
            .where(BlankRevision.blank_id == blank.id)
            .order_by(BlankRevision.revision.desc())
        )
    ]
    return BlankDetail(**item.model_dump(), revisions=revisions)
