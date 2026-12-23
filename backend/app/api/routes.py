from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import Admin, authenticate
from app.api.run_control import Controller, invoke
from app.api.source_permissions import patch_source
from app.db import get_session
from app.schemas.api import (
    CancelRunRequest,
    CollectionItem,
    CrawlRunAccepted,
    CrawlRunCreate,
    CrawlRunDetail,
    DashboardSummary,
    ErrorEnvelope,
    HealthResponse,
    ImageItem,
    JobItem,
    Page,
    PersonalizationResponse,
    ProductDetail,
    ProductListItem,
    RetryJobRequest,
    RunListItem,
    SnapshotItem,
    SourceDetail,
    SourceListItem,
    SourcePatch,
)
from app.schemas.enums import DataOrigin, ExtractionStatus, RunState
from app.schemas.extraction import EvidenceItem, ResearchExport
from app.services.queries import operations as ops
from app.services.queries import products as research

router = APIRouter(
    responses={
        status: {"model": ErrorEnvelope} for status in [400, 401, 403, 404, 409, 422, 500, 501, 503]
    }
)
Limit = Annotated[int, Query(ge=1, le=100)]
DatabaseSession = Annotated[Session, Depends(get_session)]


@router.get("/health", response_model=HealthResponse)
def health(response: Response, session: DatabaseSession) -> HealthResponse:
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = 503
        return HealthResponse(status="degraded", database="unavailable")
    return HealthResponse(status="ok", database="ready")


@router.get("/sources", response_model=Page[SourceListItem], dependencies=[Depends(authenticate)])
def sources(
    session: DatabaseSession, limit: Limit = 25, cursor: str | None = None
) -> Page[SourceListItem]:
    return ops.list_sources(session, limit, cursor)


@router.get("/sources/{id}", response_model=SourceDetail, dependencies=[Depends(authenticate)])
def source_detail(id: UUID, session: DatabaseSession) -> SourceDetail:
    return ops.source_item(session, ops.require_source(session, id))


@router.patch("/sources/{id}", response_model=SourceDetail)
def source_patch(
    id: UUID, body: SourcePatch, session: DatabaseSession, admin: Admin
) -> SourceDetail:
    return patch_source(session, id, body, admin.identity)


@router.get(
    "/collections", response_model=Page[CollectionItem], dependencies=[Depends(authenticate)]
)
def collections(
    session: DatabaseSession,
    source_id: UUID | None = None,
    data_origin: DataOrigin | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> Page[CollectionItem]:
    return research.list_collections(session, source_id, data_origin, limit, cursor)


@router.post("/crawl-runs", response_model=CrawlRunAccepted, status_code=202)
def create_run(
    body: CrawlRunCreate, session: DatabaseSession, admin: Admin, control: Controller
) -> CrawlRunAccepted:
    run = invoke(session, lambda: control.create_run(session, body, actor=admin.identity))
    return CrawlRunAccepted(id=run.id)


@router.get("/crawl-runs", response_model=Page[RunListItem], dependencies=[Depends(authenticate)])
def runs(
    session: DatabaseSession,
    source_id: UUID | None = None,
    status: RunState | None = None,
    data_origin: DataOrigin | None = None,
    mode: Literal["fixture", "live"] | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> Page[RunListItem]:
    return ops.list_runs(
        session,
        {"source_id": source_id, "status": status, "data_origin": data_origin, "mode": mode},
        limit,
        cursor,
    )


@router.get("/crawl-runs/{id}", response_model=CrawlRunDetail, dependencies=[Depends(authenticate)])
def run_detail(
    id: UUID, session: DatabaseSession, limit: Limit = 25, cursor: str | None = None
) -> CrawlRunDetail:
    return ops.run_detail(session, id, limit, cursor)


@router.post("/crawl-runs/{id}/cancel", response_model=RunListItem)
def cancel_run(
    id: UUID, body: CancelRunRequest, session: DatabaseSession, admin: Admin, control: Controller
) -> RunListItem:
    run = invoke(
        session, lambda: control.cancel_run(session, id, reason=body.reason, actor=admin.identity)
    )
    return ops.run_item(session, run)


@router.post("/crawl-jobs/{id}/retry", response_model=JobItem, status_code=202)
def retry_job(
    id: UUID, body: RetryJobRequest, session: DatabaseSession, admin: Admin, control: Controller
) -> JobItem:
    job = invoke(
        session, lambda: control.retry_job(session, id, reason=body.reason, actor=admin.identity)
    )
    return ops.job_item(job, ops.require_run(session, job.run_id).data_origin)


@router.get("/products", response_model=Page[ProductListItem], dependencies=[Depends(authenticate)])
def products(
    session: DatabaseSession,
    source_id: UUID | None = None,
    collection_id: UUID | None = None,
    q: str | None = None,
    product_type: str | None = None,
    material: str | None = None,
    shape: str | None = None,
    has_personalization: Literal["true", "false", "unknown"] | None = None,
    has_photo_upload: bool | None = None,
    is_prompt_eligible: bool | None = None,
    personalization_kind: Literal[
        "choices_and_text", "text_only", "choices_only", "photo_upload", "none"
    ]
    | None = None,
    tag: str | None = None,
    extraction_status: ExtractionStatus | None = None,
    data_origin: DataOrigin | None = None,
    currency: str | None = None,
    sort: Literal[
        "last_seen_desc", "first_seen_desc", "review_count_desc", "price_asc", "title_asc"
    ] = "last_seen_desc",
    limit: Limit = 25,
    cursor: str | None = None,
) -> Page[ProductListItem]:
    return research.list_products(
        session,
        {
            "source_id": source_id,
            "collection_id": collection_id,
            "q": q,
            "product_type": product_type,
            "material": material,
            "shape": shape,
            "has_personalization": has_personalization,
            "has_photo_upload": has_photo_upload,
            "is_prompt_eligible": is_prompt_eligible,
            "personalization_kind": personalization_kind,
            "tag": tag,
            "extraction_status": extraction_status,
            "data_origin": data_origin,
            "currency": currency,
        },
        sort,
        limit,
        cursor,
    )


@router.get("/products/{id}", response_model=ProductDetail, dependencies=[Depends(authenticate)])
def product_detail(id: UUID, session: DatabaseSession) -> ProductDetail:
    return research.detail(session, id)


@router.get(
    "/products/{id}/snapshots",
    response_model=Page[SnapshotItem],
    dependencies=[Depends(authenticate)],
)
def snapshots(
    id: UUID,
    session: DatabaseSession,
    country: str | None = None,
    locale: str | None = None,
    currency: str | None = None,
    variant: str | None = None,
    context_key: str | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> Page[SnapshotItem]:
    return research.list_snapshots(
        session,
        id,
        {
            "country": country,
            "locale": locale,
            "currency": currency,
            "variant": variant,
            "context_key": context_key,
        },
        limit,
        cursor,
    )


@router.get(
    "/products/{id}/images", response_model=Page[ImageItem], dependencies=[Depends(authenticate)]
)
def images(
    id: UUID, session: DatabaseSession, limit: Limit = 25, cursor: str | None = None
) -> Page[ImageItem]:
    return research.list_images(session, id, limit, cursor)


@router.get(
    "/products/{id}/personalization",
    response_model=PersonalizationResponse,
    dependencies=[Depends(authenticate)],
)
def personalization(id: UUID, session: DatabaseSession) -> PersonalizationResponse:
    return research.latest_personalization(session, id)


@router.get(
    "/products/{id}/evidence",
    response_model=Page[EvidenceItem],
    dependencies=[Depends(authenticate)],
)
def evidence(
    id: UUID,
    session: DatabaseSession,
    field_path: str | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> Page[EvidenceItem]:
    return research.list_evidence(session, id, field_path, limit, cursor)


@router.get(
    "/products/{id}/export", response_model=ResearchExport, dependencies=[Depends(authenticate)]
)
def export(id: UUID, session: DatabaseSession) -> ResearchExport:
    return research.research_export(session, id)


@router.get(
    "/dashboard/summary", response_model=DashboardSummary, dependencies=[Depends(authenticate)]
)
def summary(
    session: DatabaseSession,
    from_at: datetime | None = None,
    to_at: datetime | None = None,
    source_id: UUID | None = None,
) -> DashboardSummary:
    return ops.summary(session, from_at, to_at, source_id)
