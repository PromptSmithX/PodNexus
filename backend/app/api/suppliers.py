"""Frozen Phase 2 routes; implemented by the assigned wave B owner."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile

from app.api.auth import authenticate, require_admin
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

router = APIRouter(responses={s: {"model": ErrorEnvelope} for s in [401, 403, 422, 501]})


@router.get("/suppliers", response_model=Page[SupplierItem], dependencies=[Depends(authenticate)])
def get_suppliers(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[SupplierItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post("/suppliers", response_model=SupplierItem, dependencies=[Depends(require_admin)])
def post_suppliers(
    body: SupplierCreate,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SupplierItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/suppliers/{id}/blanks", response_model=Page[BlankItem], dependencies=[Depends(authenticate)]
)
def get_suppliers_id_blanks(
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
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/suppliers/{id}/imports/preview",
    response_model=ImportPreview,
    dependencies=[Depends(require_admin)],
)
def post_suppliers_id_imports_preview(
    id: UUID,
    file: Annotated[UploadFile, File()],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ImportPreview:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/suppliers/{id}/imports/{import_id}/commit",
    response_model=ImportPreview,
    dependencies=[Depends(require_admin)],
)
def post_suppliers_id_imports_import_id_commit(
    id: UUID,
    import_id: UUID,
    body: ImportCommit,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ImportPreview:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get("/blanks/{id}", response_model=BlankDetail, dependencies=[Depends(authenticate)])
def get_blanks_id(
    id: UUID,
) -> BlankDetail:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.post(
    "/matches/{id}/review", response_model=MatchItem, dependencies=[Depends(require_admin)]
)
def post_matches_id_review(
    id: UUID,
    body: MatchReview,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> MatchItem:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")


@router.get(
    "/sourcing-requests",
    response_model=Page[SourcingRequestItem],
    dependencies=[Depends(authenticate)],
)
def get_sourcing_requests(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[SourcingRequestItem]:
    raise HTTPException(501, "Phase 2 endpoint is not implemented")
