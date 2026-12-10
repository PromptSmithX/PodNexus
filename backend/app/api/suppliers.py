"""Authenticated supplier catalog, import and match-review API."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import Principal, authenticate, require_admin
from app.api.pagination import cursor_scope, paginate
from app.api.setup import STUB_ERRORS
from app.core.settings import get_settings
from app.db import get_session
from app.models import (
    BlankRevision,
    PrintTemplate,
    SourcingRequest,
    Supplier,
    SupplierBlank,
    SupplierSyncRun,
)
from app.schemas.ai import (
    BlankDetail,
    BlankItem,
    ImportCommit,
    ImportPreview,
    MatchItem,
    MatchReview,
    SourcingRequestItem,
    SupplierCreate,
    SupplierItem,
)
from app.schemas.api import ErrorEnvelope, Page
from app.schemas.enums import Availability, SupplierApproval, TemplateStatus
from app.schemas.setup import SupplierSyncRunV1
from app.suppliers.importer import MAX_BYTES, commit_import, preview_import
from app.suppliers.matching import match_item, review_match
from app.suppliers.queries import blank_detail, blank_item
from app.suppliers.registry import CatalogError, create_supplier, supplier
from app.suppliers.sync import request_sync, sync_freshness


def operation[T](session: Session, action: Callable[[], T], *, write: bool = False) -> T:
    try:
        result = action()
        if write:
            session.commit()
        return result
    except CatalogError as exc:
        if write:
            session.rollback()
        raise HTTPException(exc.status, exc.code) from None
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "Catalog changed concurrently; retry the operation") from None


router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


@router.get("/suppliers", response_model=Page[SupplierItem], dependencies=[Depends(authenticate)])
def get_suppliers(
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[SupplierItem]:
    return paginate(
        session,
        select(Supplier),
        Supplier.created_at,
        Supplier.id,
        scope=cursor_scope("suppliers"),
        limit=limit,
        cursor=cursor,
        convert=lambda row: SupplierItem(
            **SupplierItem.model_validate(row[0], from_attributes=True).model_dump(
                exclude={"last_sync_at", "stale"}
            ),
            **sync_freshness(session, row[0].id, get_settings()),
        ),
    )


@router.post("/suppliers", response_model=SupplierItem, dependencies=[Depends(require_admin)])
def post_suppliers(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_admin)],
    body: SupplierCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierItem:
    return operation(
        session,
        lambda: SupplierItem.model_validate(
            create_supplier(session, body, principal), from_attributes=True
        ),
        write=True,
    )


@router.get(
    "/suppliers/{id}/blanks", response_model=Page[BlankItem], dependencies=[Depends(authenticate)]
)
def get_suppliers_id_blanks(
    session: Annotated[Session, Depends(get_session)],
    id: UUID,
    product_type: str | None = None,
    material: str | None = None,
    shape: str | None = None,
    market: str | None = None,
    approval_status: SupplierApproval | None = None,
    availability: Availability | None = None,
    template_status: TemplateStatus | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[BlankItem]:
    operation(session, lambda: supplier(session, id))
    query = (
        select(SupplierBlank)
        .outerjoin(BlankRevision, SupplierBlank.current_revision_id == BlankRevision.id)
        .where(SupplierBlank.supplier_id == id)
    )
    filters = {
        "product_type": product_type,
        "material": material,
        "shape": shape,
        "market": market,
        "approval_status": approval_status,
        "availability": availability,
    }
    for field, value in filters.items():
        if value is not None:
            query = query.where(getattr(BlankRevision, field) == value)
    if q is not None:
        query = query.where(SupplierBlank.sku.contains(q, autoescape=True))
    if template_status is not None:
        query = query.where(
            select(PrintTemplate.id)
            .where(
                PrintTemplate.blank_revision_id == BlankRevision.id,
                PrintTemplate.status == template_status,
            )
            .exists()
        )
    return paginate(
        session,
        query,
        SupplierBlank.sku,
        SupplierBlank.id,
        scope=cursor_scope("supplier-blanks", [id, filters, q, template_status]),
        limit=limit,
        cursor=cursor,
        convert=lambda row: blank_item(session, row[0]),
    )


@router.post(
    "/suppliers/{id}/imports/preview",
    response_model=ImportPreview,
    dependencies=[Depends(require_admin)],
)
def post_suppliers_id_imports_preview(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_admin)],
    id: UUID,
    file: Annotated[UploadFile, File()],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ImportPreview:
    suffix = (file.filename or "").rsplit(".", 1)[-1].lower()
    if suffix not in {"csv", "json"}:
        raise HTTPException(422, "Expected a CSV or JSON file")
    content = file.file.read(MAX_BYTES + 1)
    return operation(
        session,
        lambda: ImportPreview.model_validate(
            preview_import(session, id, content, "csv" if suffix == "csv" else "json", principal),
            from_attributes=True,
        ),
        write=True,
    )


@router.post(
    "/suppliers/{id}/imports/{import_id}/commit",
    response_model=ImportPreview,
    dependencies=[Depends(require_admin)],
)
def post_suppliers_id_imports_import_id_commit(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_admin)],
    id: UUID,
    import_id: UUID,
    body: ImportCommit,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ImportPreview:
    if not body.confirm:
        raise HTTPException(422, "Explicit import confirmation is required")
    return operation(
        session,
        lambda: ImportPreview.model_validate(
            commit_import(session, id, import_id, principal), from_attributes=True
        ),
        write=True,
    )


@router.get("/blanks/{id}", response_model=BlankDetail, dependencies=[Depends(authenticate)])
def get_blanks_id(
    session: Annotated[Session, Depends(get_session)],
    id: UUID,
) -> BlankDetail:
    blank = session.get(SupplierBlank, id)
    if blank is None:
        raise HTTPException(404, "Blank not found")
    return operation(session, lambda: blank_detail(session, blank))


@router.post(
    "/matches/{id}/review", response_model=MatchItem, dependencies=[Depends(require_admin)]
)
def post_matches_id_review(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(require_admin)],
    id: UUID,
    body: MatchReview,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> MatchItem:
    return operation(
        session,
        lambda: match_item(review_match(session, id, body.review_status, principal, body.reason)),
        write=True,
    )


@router.get(
    "/sourcing-requests",
    response_model=Page[SourcingRequestItem],
    dependencies=[Depends(authenticate)],
)
def get_sourcing_requests(
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[SourcingRequestItem]:
    return paginate(
        session,
        select(SourcingRequest),
        SourcingRequest.created_at,
        SourcingRequest.id,
        scope=cursor_scope("sourcing-requests"),
        limit=limit,
        cursor=cursor,
        convert=lambda row: SourcingRequestItem.model_validate(row[0], from_attributes=True),
    )


@router.post(
    "/suppliers/{id}/sync-runs",
    status_code=202,
    response_model=SupplierSyncRunV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def post_supplier_sync(
    id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> SupplierSyncRunV1 | JSONResponse:
    return sync_operation(
        session,
        lambda: SupplierSyncRunV1.model_validate(
            request_sync(session, id, trigger="manual"),
            from_attributes=True,
        ),
        write=True,
    )


@router.get(
    "/suppliers/{id}/sync-runs",
    response_model=list[SupplierSyncRunV1],
    responses=STUB_ERRORS,
    dependencies=[Depends(authenticate)],
)
def get_supplier_syncs(
    id: UUID,
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SupplierSyncRunV1] | JSONResponse:
    if session.get(Supplier, id) is None:
        return sync_error(404, "supplier_not_found")
    return [
        SupplierSyncRunV1.model_validate(row, from_attributes=True)
        for row in session.scalars(
            select(SupplierSyncRun)
            .where(SupplierSyncRun.supplier_id == id)
            .order_by(SupplierSyncRun.created_at.desc(), SupplierSyncRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ]


@router.get(
    "/suppliers/{id}/sync-runs/{run_id}",
    response_model=SupplierSyncRunV1,
    responses=STUB_ERRORS,
    dependencies=[Depends(authenticate)],
)
def get_supplier_sync(
    id: UUID,
    run_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> SupplierSyncRunV1 | JSONResponse:
    if session.get(Supplier, id) is None:
        return sync_error(404, "supplier_not_found", run_id)
    row = session.get(SupplierSyncRun, run_id)
    if row is None or row.supplier_id != id:
        return sync_error(404, "sync_run_not_found", run_id)
    return SupplierSyncRunV1.model_validate(row, from_attributes=True)


def sync_error(status: int, code: str, run_id: UUID | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "code": code,
            "message": "Không thể xử lý yêu cầu đồng bộ nhà cung cấp.",
            "action": "Kiểm tra nhà cung cấp và thử lại yêu cầu.",
            "run_id": str(run_id) if run_id else None,
            "task_id": None,
            "retryable": status == 409,
        },
    )


def sync_operation[T](
    session: Session, action: Callable[[], T], *, write: bool = False
) -> T | JSONResponse:
    try:
        result = action()
        if write:
            session.commit()
        return result
    except CatalogError as exc:
        session.rollback()
        return sync_error(exc.status, exc.code)
    except IntegrityError:
        session.rollback()
        return sync_error(409, "sync_conflict")
