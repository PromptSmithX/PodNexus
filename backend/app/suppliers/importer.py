"""Typed catalog import. Preview never changes catalog; commits serialize per supplier.

CSV columns are CatalogImportRowV1 fields; dimensions_mm, print, templates,
source_evidence_refs and tolerances are JSON cells. Optional scalar blanks are null.
A dimensions_mm JSON cell may use {unit: mm|cm|in, width: ..., ...}; this import
notation is converted to the canonical DTO and retained verbatim in the report.
JSON is an array of the same rows. supplier_id may be omitted, bound by the URL.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from app.api.auth import Principal
from app.models import BlankRevision, PrintTemplate, SupplierBlank, SupplierImport
from app.schemas.enums import ImportStatus, Material, ProductType, Shape, TemplateStatus
from app.schemas.suppliers import BlankRevisionV1, CatalogImportRowV1, PrintTemplateV1
from app.suppliers.registry import CatalogError, admin, supplier

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
JSON_COLUMNS = {"dimensions_mm", "print", "source_evidence_refs", "templates", "tolerances"}


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def validate_template(template: PrintTemplateV1) -> None:
    geometry = template.geometry
    if geometry is None:
        if template.status == TemplateStatus.VERIFIED:
            raise CatalogError("verified_template_geometry_required")
        return
    if template.status == TemplateStatus.VERIFIED and (
        not template.source_ref or not geometry.safe
    ):
        raise CatalogError("verified_template_source_and_safe_area_required")
    w, h = (
        (1.0, 1.0)
        if geometry.coordinate_system == "normalized_0_1"
        else (geometry.canvas_w, geometry.canvas_h)
    )
    for shape in [*geometry.safe, *geometry.bleed, *geometry.exclusion]:
        if shape.rect:
            x, y, rw, rh = shape.rect
            points = [(x, y), (x + rw, y + rh)]
        else:
            points = shape.polygon or []
            area = sum(
                points[i][0] * points[(i + 1) % len(points)][1]
                - points[(i + 1) % len(points)][0] * points[i][1]
                for i in range(len(points))
            )
            if abs(area) < 1e-12:
                raise CatalogError("degenerate_polygon")
        if any(
            not math.isfinite(x) or not math.isfinite(y) or x < 0 or y < 0 or x > w or y > h
            for x, y in points
        ):
            raise CatalogError("geometry_outside_canvas")


def normalize(raw: dict[str, Any], supplier_id: UUID) -> CatalogImportRowV1:
    data = dict(raw)
    data.setdefault("supplier_id", str(supplier_id))
    dimensions = dict(data.get("dimensions_mm") or {})
    unit = dimensions.pop("unit", "mm")
    factor = {"mm": Decimal(1), "cm": Decimal(10), "in": Decimal("25.4")}.get(unit)
    if factor is None:
        raise CatalogError("unknown_units")
    data["dimensions_mm"] = {
        k: str(Decimal(str(v)) * factor) if v is not None else None for k, v in dimensions.items()
    }
    row = CatalogImportRowV1.model_validate(data)
    if row.supplier_id != supplier_id:
        raise CatalogError("supplier_mismatch")
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}", row.sku)
        or not row.variant_key.strip()
    ):
        raise CatalogError("invalid_sku_or_variant")
    if not row.market.strip() or not row.product_type or row.product_type == "unknown":
        raise CatalogError("product_type_and_market_required")
    for value, enum in [
        (row.product_type, ProductType),
        (row.material, Material),
        (row.shape, Shape),
    ]:
        if value is not None:
            enum(value)
    keys = [region.key for region in row.print.regions]
    if len(keys) != len(set(keys)) or any(not k.strip() for k in keys):
        raise CatalogError("duplicate_or_empty_region")
    template_keys = [t.region_key for t in row.templates]
    if len(template_keys) != len(set(template_keys)) or not set(template_keys).issubset(keys):
        raise CatalogError("invalid_template_region")
    for template in row.templates:
        validate_template(template)
    return row


def preview_import(
    session: Session,
    supplier_id: UUID,
    content: bytes,
    format: Literal["csv", "json"],
    actor: Principal,
) -> SupplierImport:
    admin(actor)
    owner = supplier(session, supplier_id, lock=True)
    if len(content) > MAX_BYTES:
        raise CatalogError("file_too_large", 413)
    file_hash = hashlib.sha256(content).hexdigest()
    existing = session.scalar(
        select(SupplierImport)
        .where(SupplierImport.supplier_id == supplier_id, SupplierImport.file_hash == file_hash)
        .order_by(SupplierImport.created_at, SupplierImport.id)
    )
    if existing:
        return existing
    try:
        text = content.decode("utf-8-sig")
        if format == "json":
            raw_rows = json.loads(text)
            if not isinstance(raw_rows, list):
                raise ValueError
        else:
            reader = csv.DictReader(io.StringIO(text))
            if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise ValueError
            raw_rows = []
            for i, values in enumerate(reader):
                if i >= MAX_ROWS:
                    raise CatalogError("row_limit_exceeded")
                raw_rows.append(values)
        if len(raw_rows) > MAX_ROWS:
            raise CatalogError("row_limit_exceeded")
    except CatalogError:
        raise
    except (UnicodeError, ValueError, csv.Error):
        raise CatalogError("invalid_catalog_file") from None
    issues: list[dict[str, Any]] = []
    normalized = []
    seen: set[tuple[str, str]] = set()
    if not raw_rows:
        issues.append({"row": None, "code": "empty_catalog", "severity": "error"})
    for index, raw in enumerate(raw_rows, 1):
        try:
            if not isinstance(raw, dict):
                raise ValueError("row_must_be_object")
            values = dict(raw)
            if format == "csv":
                values = {
                    k: (json.loads(v) if k in JSON_COLUMNS and v else v or None)
                    for k, v in values.items()
                }
                if values.get("schema_version") is None:
                    values.pop("schema_version", None)
                if values.get("supplier_id") is None:
                    values.pop("supplier_id", None)
                if values.get("templates") is None:
                    values.pop("templates", None)
            row = normalize(values, supplier_id)
            identity = (row.sku, row.variant_key)
            if identity in seen:
                raise CatalogError("duplicate_sku_variant")
            seen.add(identity)
            current = session.scalar(
                select(SupplierBlank).where(
                    SupplierBlank.supplier_id == supplier_id,
                    SupplierBlank.sku == row.sku,
                    SupplierBlank.variant_key == row.variant_key,
                )
            )
            if current:
                issues.append(
                    {
                        "row": index,
                        "code": "existing_sku_variant",
                        "severity": "info",
                        "current_revision_id": str(current.current_revision_id),
                    }
                )
            normalized.append(row.model_dump(mode="json"))
        except (ValueError, TypeError, ArithmeticError, ValidationError) as exc:
            code = exc.code if isinstance(exc, CatalogError) else "invalid_row"
            details = (
                [{"field": ".".join(map(str, e["loc"])), "type": e["type"]} for e in exc.errors()]
                if isinstance(exc, ValidationError)
                else []
            )
            issues.append({"row": index, "code": code, "severity": "error", "details": details})
    result = SupplierImport(
        supplier_id=supplier_id,
        status=ImportStatus.PREVIEWED,
        format=format,
        file_hash=file_hash,
        row_count=len(raw_rows),
        report={
            "issues": issues,
            "blocking_errors": sum(i["severity"] == "error" for i in issues),
            "raw_rows": raw_rows,
        },
        normalized_rows=normalized,
        actor=actor.identity,
        data_origin=owner.data_origin,
    )
    session.add(result)
    session.flush()
    return result


def commit_import(
    session: Session, supplier_id: UUID, import_id: UUID, actor: Principal
) -> SupplierImport:
    admin(actor)
    owner = supplier(session, supplier_id, lock=True)
    imported = session.scalar(
        select(SupplierImport)
        .where(SupplierImport.id == import_id, SupplierImport.supplier_id == supplier_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if imported is None:
        raise CatalogError("import_not_found", 404)
    if imported.status == ImportStatus.COMMITTED:
        return imported
    if (
        imported.status != ImportStatus.PREVIEWED
        or not isinstance(imported.report, dict)
        or imported.report.get("blocking_errors")
    ):
        raise CatalogError("import_has_blocking_errors", 409)
    if imported.data_origin != owner.data_origin:
        raise CatalogError("mixed_data_origin")
    rows = [
        normalize(raw, supplier_id) for raw in imported.normalized_rows if isinstance(raw, dict)
    ]
    if len(rows) != imported.row_count:
        raise CatalogError("invalid_normalized_rows")
    with session.begin_nested():
        revision_ids = []
        for row in rows:
            revision, _ = upsert_catalog_row(session, owner.id, row, imported.id)
            revision_ids.append(str(revision.id))
        imported.status = ImportStatus.COMMITTED
        imported.actor = actor.identity
        imported.committed_at = datetime.now(UTC)
        imported.report = dict(imported.report) | {
            "committed_by": actor.identity,
            "revision_ids": revision_ids,
            "template_sources": {
                f"{r.sku}:{r.variant_key}": {t.region_key: t.source_ref for t in r.templates}
                for r in rows
            },
        }
        session.flush()
    return imported


def upsert_catalog_row(
    session: Session,
    supplier_id: UUID,
    row: CatalogImportRowV1,
    import_id: UUID | None,
    *,
    evidence: dict[str, Any] | None = None,
) -> tuple[BlankRevision, bool]:
    """Shared normalized-row persistence; caller holds the supplier lock.

    Connector evidence participates in content addressing. Approval and manual
    spec overrides from the current revision survive changed connector payloads.
    """
    owner = supplier(session, supplier_id)
    blank = session.scalar(
        select(SupplierBlank).where(
            SupplierBlank.supplier_id == supplier_id,
            SupplierBlank.sku == row.sku,
            SupplierBlank.variant_key == row.variant_key,
        )
    )
    if blank is None:
        blank = SupplierBlank(supplier_id=supplier_id, sku=row.sku, variant_key=row.variant_key)
        session.add(blank)
        session.flush()
    current = (
        session.get(BlankRevision, blank.current_revision_id) if blank.current_revision_id else None
    )
    content = row.model_dump(mode="json")
    content_hash = (
        digest({"row": content, "evidence": evidence}) if evidence is not None else digest(content)
    )
    revision = session.scalar(
        select(BlankRevision).where(
            BlankRevision.blank_id == blank.id,
            BlankRevision.content_hash == content_hash,
        )
    )
    created = revision is None
    if revision is None:
        number = (
            session.scalar(
                select(func.max(BlankRevision.revision)).where(BlankRevision.blank_id == blank.id)
            )
            or 0
        )
        spec = row.model_dump(mode="json", exclude={"templates"})
        approval = row.approval_status
        if evidence is not None and current:
            approval = current.approval_status
            spec["approval_status"] = approval
            # Explicit manual overrides live on the supplier connector config.
            overrides = owner.connector_config.get("manual_overrides", {}).get(
                f"{row.sku}:{row.variant_key}", {}
            )
            spec.update(overrides)
            spec = normalize(spec, supplier_id).model_dump(mode="json", exclude={"templates"})
        revision = BlankRevision(
            blank_id=blank.id,
            revision=number + 1,
            spec=spec,
            product_type=spec["product_type"],
            material=spec["material"],
            shape=spec["shape"],
            market=spec["market"],
            approval_status=approval,
            availability=spec["availability"],
            unit_cost=row.unit_cost,
            currency=row.currency,
            content_hash=content_hash,
            import_id=import_id,
            data_origin=owner.data_origin,
        )
        if evidence is not None:
            revision.external_ids = evidence["external_ids"]
            revision.geometry_status = evidence["geometry_status"]
        session.add(revision)
        session.flush()
        by_key = {t.region_key: t for t in row.templates}
        for region in row.print.regions:
            template = by_key.get(region.key)
            geometry = template.geometry if template else None
            session.add(
                PrintTemplate(
                    blank_revision_id=revision.id,
                    region_key=region.key,
                    status=template.status
                    if template and geometry
                    else TemplateStatus.TEMPLATE_UNKNOWN,
                    geometry=geometry.model_dump(mode="json") if geometry else None,
                )
            )
    blank.current_revision_id = revision.id
    return revision, created


def revision_spec(revision: BlankRevision) -> BlankRevisionV1:
    return BlankRevisionV1.model_validate(revision.spec)
