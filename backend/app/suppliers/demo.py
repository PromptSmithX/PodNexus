"""Explicit fixture bootstrap through the real typed CSV importer."""

from pathlib import Path

from sqlalchemy.orm import Session

from app.api.auth import Principal
from app.models import Supplier
from app.schemas.ai import SupplierCreate
from app.schemas.enums import DataOrigin, SupplierApproval
from app.suppliers.importer import commit_import, preview_import
from app.suppliers.registry import CatalogError, create_supplier


def seed_demo_catalog(
    session: Session, actor: Principal | str, *, data_origin: DataOrigin = DataOrigin.FIXTURE
) -> Supplier:
    if data_origin != DataOrigin.FIXTURE:
        raise CatalogError("demo_catalog_fixture_only")
    principal = actor if isinstance(actor, Principal) else Principal("admin", actor)
    owner = create_supplier(
        session,
        SupplierCreate(
            code="DEMO-SUPPLIER",
            name="SYNTHETIC demo supplier",
            approval_status=SupplierApproval.APPROVED,
            data_origin=DataOrigin.FIXTURE,
            source_ref="SYNTHETIC fixture catalog",
            notes="SYNTHETIC approved for offline tests only",
        ),
        principal,
    )
    content = (
        Path(__file__).resolve().parents[2] / "tests/fixtures/suppliers/demo_catalog.csv"
    ).read_bytes()
    imported = preview_import(session, owner.id, content, "csv", principal)
    commit_import(session, owner.id, imported.id, principal)
    return owner
