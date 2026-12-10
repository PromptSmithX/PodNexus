from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse

from app.api.auth import authenticate, require_admin
from app.api.setup import STUB_ERRORS, artwork_not_implemented
from app.schemas.artwork_api import (
    ArtworkAssetViewV1,
    ArtworkPackageViewV1,
    ArtworkPlanViewV1,
    ArtworkPreviewV1,
    ArtworkRetryV1,
    ArtworkTaskViewV1,
    QAReportViewV1,
)

router = APIRouter(tags=["artwork"], dependencies=[Depends(authenticate)])


@router.get("/ideas/{id}/artwork-plan", response_model=ArtworkPlanViewV1, responses=STUB_ERRORS)
def get_artwork_plan(id: UUID) -> JSONResponse:
    return artwork_not_implemented()


@router.get(
    "/ideas/{id}/artwork-assets", response_model=list[ArtworkAssetViewV1], responses=STUB_ERRORS
)
def get_artwork_assets(id: UUID) -> JSONResponse:
    return artwork_not_implemented()


@router.get(
    "/artwork-assets/{asset_id}/content",
    response_class=Response,
    responses={
        **STUB_ERRORS,
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
    },
)
def get_artwork_content(asset_id: UUID) -> JSONResponse:
    return artwork_not_implemented()


@router.post(
    "/ideas/{id}/artwork-tasks/{task_key}/retry",
    response_model=ArtworkTaskViewV1,
    status_code=202,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def retry_artwork_task(id: UUID, task_key: str, body: ArtworkRetryV1) -> JSONResponse:
    return artwork_not_implemented()


@router.get("/ideas/{id}/artwork-qa", response_model=QAReportViewV1, responses=STUB_ERRORS)
def get_artwork_qa(id: UUID) -> JSONResponse:
    return artwork_not_implemented()


@router.post(
    "/ideas/{id}/artwork-preview",
    response_class=Response,
    responses={
        **STUB_ERRORS,
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
    },
)
def post_artwork_preview(id: UUID, body: ArtworkPreviewV1) -> JSONResponse:
    return artwork_not_implemented()


@router.get(
    "/ideas/{id}/packages", response_model=list[ArtworkPackageViewV1], responses=STUB_ERRORS
)
def get_artwork_packages(id: UUID) -> JSONResponse:
    return artwork_not_implemented()


@router.get(
    "/ideas/{id}/packages/{package_id}/download",
    response_class=Response,
    responses={
        **STUB_ERRORS,
        200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}},
    },
)
def download_artwork_package(id: UUID, package_id: UUID) -> JSONResponse:
    return artwork_not_implemented()
