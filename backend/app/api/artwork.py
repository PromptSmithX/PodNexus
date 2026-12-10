from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Admin, authenticate, require_admin
from app.api.setup import STUB_ERRORS, artwork_not_implemented
from app.artwork.assets import asset_view, task_view
from app.artwork.contracts import ArtworkPlanV1
from app.artwork.executor import retry_task
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.models import ArtworkAsset, ArtworkPlan, ArtworkTask, IdeaRevision
from app.schemas.artwork_api import (
    ArtworkAssetViewV1,
    ArtworkPackageViewV1,
    ArtworkPlanViewV1,
    ArtworkPreviewV1,
    ArtworkRetryV1,
    ArtworkTaskViewV1,
    QAReportViewV1,
)
from app.storage import LocalObjectStore

router = APIRouter(tags=["artwork"], dependencies=[Depends(authenticate)])
DB = Annotated[Session, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


def _error(code: str, status: int = 404) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "code": code,
            "message": "Không tìm thấy dữ liệu hoặc chưa thể thực hiện thao tác.",
            "action": "Kiểm tra kế hoạch và trạng thái tác vụ rồi thử lại.",
            "run_id": None,
            "task_id": None,
            "retryable": False,
        },
    )


def _plan(session: Session, idea_id: UUID) -> ArtworkPlan | None:
    return session.scalar(
        select(ArtworkPlan)
        .join(IdeaRevision, IdeaRevision.id == ArtworkPlan.idea_revision_id)
        .where(IdeaRevision.idea_id == idea_id, ArtworkPlan.status != "superseded")
        .order_by(ArtworkPlan.created_at.desc(), ArtworkPlan.revision.desc())
        .limit(1)
    )


@router.get("/ideas/{id}/artwork-plan", response_model=ArtworkPlanViewV1, responses=STUB_ERRORS)
def get_artwork_plan(id: UUID, session: DB) -> ArtworkPlanViewV1 | JSONResponse:
    plan = _plan(session, id)
    if plan is None:
        return _error("plan_missing")
    tasks = session.scalars(
        select(ArtworkTask)
        .where(ArtworkTask.plan_id == plan.id, ArtworkTask.revision == plan.revision)
        .order_by(ArtworkTask.created_at, ArtworkTask.task_key)
    )
    return ArtworkPlanViewV1.model_validate(
        {
            "plan": ArtworkPlanV1.model_validate(plan.plan),
            "plan_id": plan.id,
            "revision": plan.revision,
            "status": plan.status,
            "tasks": [task_view(session, t) for t in tasks],
        }
    )


@router.get(
    "/ideas/{id}/artwork-assets", response_model=list[ArtworkAssetViewV1], responses=STUB_ERRORS
)
def get_artwork_assets(id: UUID, session: DB) -> list[ArtworkAssetViewV1] | JSONResponse:
    plan = _plan(session, id)
    if plan is None:
        return _error("plan_missing")
    return [
        asset_view(a)
        for a in session.scalars(
            select(ArtworkAsset)
            .where(ArtworkAsset.plan_id == plan.id)
            .order_by(ArtworkAsset.created_at, ArtworkAsset.id)
        )
    ]


@router.get(
    "/artwork-assets/{asset_id}/content",
    response_class=Response,
    responses={
        **STUB_ERRORS,
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
    },
)
def get_artwork_content(asset_id: UUID, session: DB, settings: Config) -> Response:
    asset = session.get(ArtworkAsset, asset_id)
    if asset is None or asset.stale:
        return _error("asset_missing")
    try:
        data = LocalObjectStore(settings.object_storage_path).get(asset.storage_key)
    except FileNotFoundError:
        return _error("asset_missing")
    return Response(data, media_type=asset.mime, headers={"X-Content-Type-Options": "nosniff"})


@router.post(
    "/ideas/{id}/artwork-tasks/{task_key}/retry",
    response_model=ArtworkTaskViewV1,
    status_code=202,
    responses=STUB_ERRORS,
    dependencies=[Depends(require_admin)],
)
def retry_artwork_task(
    id: UUID, task_key: str, body: ArtworkRetryV1, session: DB, admin: Admin
) -> ArtworkTaskViewV1 | JSONResponse:
    plan = _plan(session, id)
    if plan is None:
        return _error("plan_missing")
    try:
        retry_task(
            session,
            plan.id,
            task_key,
            confirm_ambiguous=body.confirm_ambiguous,
            actor=admin.identity,
        )
    except ValueError as exc:
        session.rollback()
        return _error(str(exc), 409)
    task = session.scalars(
        select(ArtworkTask).where(
            ArtworkTask.plan_id == plan.id,
            ArtworkTask.task_key == task_key,
            ArtworkTask.revision == plan.revision,
        )
    ).one()
    result = task_view(session, task)
    session.commit()
    return result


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
