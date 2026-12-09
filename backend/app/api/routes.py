from datetime import datetime
from typing import Annotated, Literal, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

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

router = APIRouter(
    responses={
        status: {"model": ErrorEnvelope} for status in [400, 401, 403, 404, 409, 422, 500, 501, 503]
    }
)
Limit = Annotated[int, Query(ge=1, le=100)]
DatabaseSession = Annotated[Session, Depends(get_session)]


def foundation_only() -> NoReturn:
    raise HTTPException(501, "Not implemented in foundation")


@router.get("/health", response_model=HealthResponse)
def health(response: Response, session: DatabaseSession) -> HealthResponse:
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = 503
        return HealthResponse(status="degraded", database="unavailable")
    return HealthResponse(status="ok", database="ready")


@router.get("/sources", response_model=Page[SourceListItem])
def sources(limit: Limit = 25, cursor: str | None = None) -> NoReturn:
    foundation_only()


@router.get("/sources/{id}", response_model=SourceDetail)
def source_detail(id: UUID) -> NoReturn:
    foundation_only()


@router.patch("/sources/{id}", response_model=SourceDetail)
def source_patch(id: UUID, body: SourcePatch) -> NoReturn:
    foundation_only()


@router.get("/collections", response_model=Page[CollectionItem])
def collections(
    source_id: UUID | None = None,
    data_origin: DataOrigin | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> NoReturn:
    foundation_only()


@router.post("/crawl-runs", response_model=CrawlRunAccepted, status_code=202)
def create_run(body: CrawlRunCreate) -> NoReturn:
    foundation_only()


@router.get("/crawl-runs", response_model=Page[RunListItem])
def runs(
    source_id: UUID | None = None,
    status: RunState | None = None,
    data_origin: DataOrigin | None = None,
    mode: Literal["fixture", "live"] | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> NoReturn:
    foundation_only()


@router.get("/crawl-runs/{id}", response_model=CrawlRunDetail)
def run_detail(id: UUID, limit: Limit = 25, cursor: str | None = None) -> NoReturn:
    foundation_only()


@router.post("/crawl-runs/{id}/cancel", response_model=RunListItem)
def cancel_run(id: UUID, body: CancelRunRequest) -> NoReturn:
    foundation_only()


@router.post("/crawl-jobs/{id}/retry", response_model=JobItem, status_code=202)
def retry_job(id: UUID, body: RetryJobRequest) -> NoReturn:
    foundation_only()


@router.get("/products", response_model=Page[ProductListItem])
def products(
    source_id: UUID | None = None,
    collection_id: UUID | None = None,
    q: str | None = None,
    product_type: str | None = None,
    material: str | None = None,
    shape: str | None = None,
    has_personalization: Literal["true", "false", "unknown"] | None = None,
    extraction_status: ExtractionStatus | None = None,
    data_origin: DataOrigin | None = None,
    currency: str | None = None,
    sort: Literal[
        "last_seen_desc", "first_seen_desc", "review_count_desc", "price_asc", "title_asc"
    ] = "last_seen_desc",
    limit: Limit = 25,
    cursor: str | None = None,
) -> NoReturn:
    foundation_only()


@router.get("/products/{id}", response_model=ProductDetail)
def product_detail(id: UUID) -> NoReturn:
    foundation_only()


@router.get("/products/{id}/snapshots", response_model=Page[SnapshotItem])
def snapshots(
    id: UUID,
    country: str | None = None,
    locale: str | None = None,
    currency: str | None = None,
    variant: str | None = None,
    context_key: str | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> NoReturn:
    foundation_only()


@router.get("/products/{id}/images", response_model=Page[ImageItem])
def images(id: UUID, limit: Limit = 25, cursor: str | None = None) -> NoReturn:
    foundation_only()


@router.get("/products/{id}/personalization", response_model=PersonalizationResponse)
def personalization(id: UUID) -> NoReturn:
    foundation_only()


@router.get("/products/{id}/evidence", response_model=Page[EvidenceItem])
def evidence(
    id: UUID, field_path: str | None = None, limit: Limit = 25, cursor: str | None = None
) -> NoReturn:
    foundation_only()


@router.get("/products/{id}/export", response_model=ResearchExport)
def export(id: UUID) -> NoReturn:
    foundation_only()


@router.get("/dashboard/summary", response_model=DashboardSummary)
def summary(
    from_at: datetime | None = None, to_at: datetime | None = None, source_id: UUID | None = None
) -> NoReturn:
    foundation_only()
