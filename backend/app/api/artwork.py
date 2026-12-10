from io import BytesIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Admin, authenticate, require_admin
from app.api.setup import STUB_ERRORS
from app.artwork.assets import asset_view, task_view
from app.artwork.composer import compose
from app.artwork.contracts import ArtworkPlanV1, QAReportV1
from app.artwork.executor import retry_task
from app.artwork.qa import load_layers
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.models import (
    ArtworkAsset,
    ArtworkPackage,
    ArtworkPlan,
    ArtworkQARun,
    ArtworkTask,
    IdeaRevision,
    ProductIdea,
)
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


def artwork_error(code: str, message: str, status: int = 404) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content=dict(
            code=code,
            message=message,
            action="Kiểm tra kế hoạch và chạy lại tác vụ artwork.",
            run_id=None,
            task_id=None,
            retryable=False,
        ),
    )


def idea_plan(session: Session, idea_id: UUID) -> ArtworkPlan | None:
    idea = session.get(ProductIdea, idea_id)
    if idea is not None and idea.current_revision_id is not None:
        current = session.scalar(
            select(ArtworkPlan)
            .where(
                ArtworkPlan.idea_revision_id == idea.current_revision_id,
                ArtworkPlan.status != "superseded",
            )
            .order_by(ArtworkPlan.revision.desc())
            .limit(1)
        )
        if current is not None:
            return current
    return session.scalar(
        select(ArtworkPlan)
        .join(IdeaRevision, IdeaRevision.id == ArtworkPlan.idea_revision_id)
        .where(IdeaRevision.idea_id == idea_id, ArtworkPlan.status != "superseded")
        .order_by(ArtworkPlan.created_at.desc(), ArtworkPlan.revision.desc())
        .limit(1)
    )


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


@router.get("/ideas/{id}/artwork-plan", response_model=ArtworkPlanViewV1, responses=STUB_ERRORS)
def get_artwork_plan(id: UUID, session: DB) -> ArtworkPlanViewV1 | JSONResponse:
    plan = idea_plan(session, id)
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
    plan = idea_plan(session, id)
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
    plan = idea_plan(session, id)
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
def get_artwork_qa(id: UUID, session: DB) -> QAReportViewV1 | JSONResponse:
    plan = idea_plan(session, id)
    qa = (
        session.scalar(
            select(ArtworkQARun)
            .where(ArtworkQARun.plan_id == plan.id, ArtworkQARun.status == "completed")
            .order_by(ArtworkQARun.created_at.desc())
            .limit(1)
        )
        if plan
        else None
    )
    if qa is None:
        return artwork_error("qa_not_found", "Chưa có kết quả QA hiện hành.")
    return QAReportViewV1(
        id=qa.id,
        plan_id=qa.plan_id,
        input_hash=qa.input_hash,
        rules_version=qa.rules_version,
        report=QAReportV1.model_validate(qa.report),
    )


@router.post(
    "/ideas/{id}/artwork-preview",
    response_class=Response,
    responses={
        **STUB_ERRORS,
        200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}},
    },
)
def post_artwork_preview(
    id: UUID, body: ArtworkPreviewV1, session: DB, settings: Config
) -> Response:
    plan = idea_plan(session, id)
    if plan is None:
        return artwork_error("plan_not_found", "Chưa có kế hoạch artwork.")
    try:
        _, parsed, _, layers = load_layers(
            session, LocalObjectStore(settings.object_storage_path), plan.id
        )
        data = compose(
            layers, parsed.canvas, choices=body.choices, texts=body.texts, photo=body.photo
        )
    except (ValueError, OSError, KeyError, ModuleNotFoundError):
        return artwork_error(
            "invalid_preview", "Lựa chọn, văn bản hoặc tài nguyên không hợp lệ.", 422
        )
    return Response(
        data,
        media_type="image/png",
        headers={"X-Artwork-Preview-Kind": "qa_preview", "Cache-Control": "no-store"},
    )


@router.get(
    "/ideas/{id}/packages", response_model=list[ArtworkPackageViewV1], responses=STUB_ERRORS
)
def get_artwork_packages(id: UUID, session: DB) -> list[ArtworkPackageViewV1]:
    rows = session.scalars(
        select(ArtworkPackage)
        .where(ArtworkPackage.idea_id == id)
        .order_by(ArtworkPackage.version.desc())
    )
    return [
        ArtworkPackageViewV1.model_validate(
            dict(
                id=p.id,
                plan_id=p.plan_id,
                idea_id=p.idea_id,
                version=p.version,
                status=p.status,
                layra_status=p.layra_status,
                manifest=p.manifest,
                manifest_sha256=p.manifest_sha256,
                zip_sha256=p.zip_sha256,
                size_bytes=p.size_bytes,
                validation=p.validation,
                stale=p.stale,
                download_url=f"/api/v1/ideas/{id}/packages/{p.id}/download"
                if p.zip_storage_key
                else None,
            )
        )
        for p in rows
    ]


@router.get(
    "/ideas/{id}/packages/{package_id}/download",
    response_class=Response,
    responses={
        **STUB_ERRORS,
        200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}},
    },
)
def download_artwork_package(id: UUID, package_id: UUID, session: DB, settings: Config) -> Response:
    package = session.scalar(
        select(ArtworkPackage).where(ArtworkPackage.id == package_id, ArtworkPackage.idea_id == id)
    )
    if package is None or not package.zip_storage_key:
        return artwork_error("package_not_found", "Không tìm thấy gói artwork.")
    try:
        data = LocalObjectStore(settings.object_storage_path).get(package.zip_storage_key)
    except OSError:
        return artwork_error("package_unavailable", "Tệp gói artwork chưa sẵn sàng.")
    return StreamingResponse(
        BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="artwork-{package.id}.zip"'},
    )
