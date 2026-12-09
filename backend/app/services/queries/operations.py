"""Source policy, run inspection and origin-separated dashboard queries."""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import JSON, func, select
from sqlalchemy.orm import Session

from app.api.pagination import cursor_scope, paginate
from app.core.settings import get_settings
from app.models import (
    CrawlJob,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    Source,
)
from app.schemas.api import (
    CrawlRunDetail,
    DashboardSummary,
    JobError,
    JobItem,
    OriginSummary,
    Page,
    RunCounters,
    RunListItem,
    SourceDetail,
    SourceListItem,
)
from app.schemas.enums import Coverage, DataOrigin, ExtractionStatus, JobState, RunState


def require_source(session: Session, identity: UUID, *, lock: bool = False) -> Source:
    statement = select(Source).where(Source.id == identity)
    if lock:
        statement = statement.with_for_update()
    source = session.scalars(statement.execution_options(populate_existing=True)).first()
    if source is None:
        raise HTTPException(404, "Source not found")
    return source


def require_run(session: Session, identity: UUID) -> CrawlRun:
    run = session.get(CrawlRun, identity)
    if run is None:
        raise HTTPException(404, "Crawl run not found")
    return run


def run_item(session: Session, run: CrawlRun) -> RunListItem:
    counts = dict(
        session.execute(
            select(CrawlJob.state, func.count())
            .where(CrawlJob.run_id == run.id)
            .group_by(CrawlJob.state)
        ).all()
    )
    counters = RunCounters.model_validate(run.counters)
    for state in JobState:
        setattr(counters, state.value, counts.get(state, 0))
    return RunListItem.model_validate(run).model_copy(update={"counters": counters})


def job_item(job: CrawlJob, origin: DataOrigin) -> JobItem:
    return JobItem(
        **{key: getattr(job, key) for key in JobItem.model_fields if key != "data_origin"},
        data_origin=origin,
    )


def error_item(job: CrawlJob, origin: DataOrigin) -> JobError:
    """Global/source error lists retain provenance within the frozen details field."""
    error = JobError.model_validate(job.last_error)
    return error.model_copy(
        update={
            "details": {
                "data_origin": origin.value,
                "run_id": str(job.run_id),
                "job_id": str(job.id),
                "service_details": error.details,
            }
        }
    )


def source_item(session: Session, source: Source) -> SourceDetail:
    latest_run = session.scalars(
        select(CrawlRun)
        .where(CrawlRun.source_id == source.id)
        .order_by(CrawlRun.created_at.desc(), CrawlRun.id)
        .limit(1)
    ).first()
    latest_success = session.scalar(
        select(CrawlRun.finished_at)
        .where(
            CrawlRun.source_id == source.id,
            CrawlRun.status == RunState.SUCCEEDED,
            CrawlRun.finished_at.is_not(None),
        )
        .order_by(CrawlRun.finished_at.desc(), CrawlRun.id)
        .limit(1)
    )
    error = session.execute(
        select(CrawlJob, CrawlRun.data_origin)
        .join(CrawlRun, CrawlRun.id == CrawlJob.run_id)
        .where(
            CrawlRun.source_id == source.id,
            CrawlJob.last_error.is_not(None),
            CrawlJob.last_error != JSON.NULL,
        )
        .order_by(CrawlJob.updated_at.desc(), CrawlJob.id)
        .limit(1)
    ).first()
    return SourceDetail(
        **{
            key: getattr(source, key)
            for key in (
                "id",
                "domain",
                "access_status",
                "permission_scope",
                "expires_at",
                "config",
                "permission_ref",
                "approved_by",
                "rate_limit",
                "retention_policy",
                "created_at",
                "updated_at",
            )
        },
        selector_version=source.config.get("selector_version"),
        latest_run=run_item(session, latest_run) if latest_run else None,
        latest_success_at=latest_success,
        last_error=error_item(error[0], error[1]) if error else None,
        live_enabled=get_settings().crawl_live_enabled,
    )


def source_list_item(session: Session, source: Source) -> SourceListItem:
    detail = source_item(session, source)
    return SourceListItem(**{key: getattr(detail, key) for key in SourceListItem.model_fields})


def list_sources(session: Session, limit: int, cursor: str | None) -> Page[SourceListItem]:
    return paginate(
        session,
        select(Source),
        Source.domain,
        Source.id,
        scope=cursor_scope("sources"),
        limit=limit,
        cursor=cursor,
        convert=lambda row: source_list_item(session, row[0]),
    )


def list_runs(
    session: Session, filters: dict[str, Any], limit: int, cursor: str | None
) -> Page[RunListItem]:
    statement = select(CrawlRun)
    for key, value in filters.items():
        if value is not None:
            statement = statement.where(getattr(CrawlRun, key) == value)
    return paginate(
        session,
        statement,
        CrawlRun.created_at,
        CrawlRun.id,
        scope=cursor_scope("runs", filters),
        limit=limit,
        cursor=cursor,
        descending=True,
        convert=lambda row: run_item(session, row[0]),
    )


def run_detail(session: Session, identity: UUID, limit: int, cursor: str | None) -> CrawlRunDetail:
    run = require_run(session, identity)
    statement = select(CrawlJob).where(CrawlJob.run_id == identity)
    page = paginate(
        session,
        statement,
        CrawlJob.created_at,
        CrawlJob.id,
        scope=cursor_scope("jobs", identity),
        limit=limit,
        cursor=cursor,
        descending=True,
        convert=lambda row: job_item(row[0], run.data_origin),
    )
    errors: Sequence[dict[str, Any] | None] = session.scalars(
        select(CrawlJob.last_error)
        .where(
            CrawlJob.run_id == identity,
            CrawlJob.last_error.is_not(None),
            CrawlJob.last_error != JSON.NULL,
        )
        .order_by(CrawlJob.updated_at.desc(), CrawlJob.id)
    ).all()
    return CrawlRunDetail(
        **run_item(session, run).model_dump(),
        limits=run.limits,
        collection_ids=run.collection_ids,
        jobs=page,
        errors=[JobError.model_validate(error) for error in errors],
        total_jobs=session.scalar(
            select(func.count()).select_from(CrawlJob).where(CrawlJob.run_id == identity)
        ),
    )


def summary(
    session: Session, from_at: datetime | None, to_at: datetime | None, source_id: UUID | None
) -> DashboardSummary:
    for value in (from_at, to_at):
        if value is not None and value.tzinfo is None:
            raise HTTPException(422, "Dashboard timestamps must include a timezone")
    if from_at is not None and to_at is not None and from_at > to_at:
        raise HTTPException(422, "from_at must be before or equal to to_at")
    product_query = select(MarketProduct)
    run_query = select(CrawlRun)
    source_query = select(Source)
    if source_id is not None:
        product_query = product_query.where(MarketProduct.source_id == source_id)
        run_query = run_query.where(CrawlRun.source_id == source_id)
        source_query = source_query.where(Source.id == source_id)
    products = session.scalars(product_query).all()
    runs = session.scalars(run_query.order_by(CrawlRun.created_at.desc(), CrawlRun.id)).all()
    jobs_query = select(CrawlJob, CrawlRun.data_origin).join(
        CrawlRun, CrawlRun.id == CrawlJob.run_id
    )
    if source_id is not None:
        jobs_query = jobs_query.where(CrawlRun.source_id == source_id)
    jobs = session.execute(jobs_query.order_by(CrawlJob.updated_at.desc(), CrawlJob.id)).all()
    latest_config = (
        select(PersonalizationConfig.id)
        .where(PersonalizationConfig.product_id == MarketProduct.id)
        .order_by(PersonalizationConfig.version.desc(), PersonalizationConfig.id)
        .limit(1)
        .correlate(MarketProduct)
        .scalar_subquery()
    )
    observed_query = (
        select(MarketProduct.id)
        .join(PersonalizationConfig, PersonalizationConfig.id == latest_config)
        .where(
            PersonalizationConfig.coverage.in_(
                [Coverage.PARTIAL, Coverage.COMPLETE_FOR_OBSERVED_SCOPE]
            )
        )
    )
    if source_id is not None:
        observed_query = observed_query.where(MarketProduct.source_id == source_id)
    observed = set(session.scalars(observed_query).all())
    origins = {item.data_origin for item in products} | {item.data_origin for item in runs}
    groups = []
    for origin in sorted(origins):
        members = [item for item in products if item.data_origin == origin]
        origin_jobs = [row[0] for row in jobs if row[1] == origin]
        counters: Counter[str] = Counter()
        for run in runs:
            if run.data_origin == origin:
                counters.update(run.counters)
        for state in JobState:
            counters[state.value] = sum(job.state == state for job in origin_jobs)
        timestamps = [item.last_seen_at for item in members]
        timestamps.extend(job.updated_at for job in origin_jobs)
        timestamps.extend(
            run.finished_at or run.started_at or run.created_at
            for run in runs
            if run.data_origin == origin
        )
        groups.append(
            OriginSummary(
                data_origin=origin,
                unique_products=len(members),
                newly_discovered=sum(
                    (from_at is None or item.first_seen_at >= from_at)
                    and (to_at is None or item.first_seen_at <= to_at)
                    for item in members
                ),
                detail_complete=sum(
                    item.extraction_status == ExtractionStatus.COMPLETE for item in members
                ),
                detail_partial=sum(
                    item.extraction_status == ExtractionStatus.PARTIAL for item in members
                ),
                personalization_observed=sum(item.id in observed for item in members),
                jobs_failed=counters["failed"],
                jobs_blocked=counters["blocked"],
                counters=RunCounters.model_validate(dict(counters)),
                missing_fields=dict(
                    Counter(field for item in members for field in set(item.missing_fields))
                ),
                last_updated_at=max(timestamps) if timestamps else None,
            )
        )
    return DashboardSummary(
        from_at=from_at,
        to_at=to_at,
        by_origin=groups,
        sources=[
            source_list_item(session, item)
            for item in session.scalars(source_query.order_by(Source.domain, Source.id)).all()
        ],
        recent_runs=[run_item(session, run) for run in runs[:10]],
        errors=[error_item(row[0], row[1]) for row in jobs if row[0].last_error is not None][:25],
    )
