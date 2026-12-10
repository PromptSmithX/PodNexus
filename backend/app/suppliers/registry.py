"""Registry is independent of market sources; caller owns the transaction."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from app.api.auth import Principal
from app.models import Supplier
from app.schemas.ai import SupplierCreate
from app.schemas.enums import SupplierApproval


class CatalogError(ValueError):
    def __init__(self, code: str, status: int = 422) -> None:
        self.code = code
        self.status = status
        super().__init__(code)


def admin(actor: Principal) -> None:
    if actor.role != "admin":
        raise CatalogError("admin_required", 403)


def supplier(session: Session, supplier_id: UUID, *, lock: bool = False) -> Supplier:
    query = select(Supplier).where(Supplier.id == supplier_id)
    if lock:
        query = query.with_for_update()
    result = session.scalar(query.execution_options(populate_existing=True))
    if result is None:
        raise CatalogError("supplier_not_found", 404)
    return result


def create_supplier(session: Session, body: SupplierCreate, actor: Principal) -> Supplier:
    admin(actor)
    code, name = body.code.strip(), body.name.strip()
    if not code or not name:
        raise CatalogError("supplier_identity_required")
    existing = session.scalar(select(Supplier).where(Supplier.code == code))
    if existing:
        if (existing.name, existing.data_origin, existing.source_ref) == (
            name,
            body.data_origin,
            body.source_ref,
        ):
            return existing
        raise CatalogError("supplier_code_conflict", 409)
    row = Supplier(
        code=code,
        name=name,
        approval_status=SupplierApproval.CANDIDATE,
        data_origin=body.data_origin,
        source_ref=body.source_ref,
        notes=body.notes,
    )
    session.add(row)
    session.flush()
    if body.approval_status != SupplierApproval.CANDIDATE:
        change_approval(session, row.id, body.approval_status, actor, body.notes or "")
    return row


def change_approval(
    session: Session, supplier_id: UUID, status: SupplierApproval, actor: Principal, reason: str
) -> Supplier:
    admin(actor)
    if not reason.strip():
        raise CatalogError("approval_reason_required")
    row = supplier(session, supplier_id, lock=True)
    audit = {
        "actor": actor.identity,
        "reason": reason,
        "from": row.approval_status.value,
        "to": status.value,
        "at": datetime.now(UTC).isoformat(),
    }
    row.notes = (row.notes + "\n" if row.notes else "") + json.dumps(audit, ensure_ascii=False)
    row.approval_status = status
    row.updated_at = datetime.now(UTC)
    session.flush()
    return row
