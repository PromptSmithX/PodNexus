"""Persist one adapter result and follow-up work atomically."""

from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.crawlers.base.adapter import SourceAdapter
from app.crawlers.base.fetcher import FetchResult
from app.crawlers.pipeline.normalize import canonical_url, cursor_key
from app.jobs.queue import enqueue
from app.jobs.runs import add_events
from app.models import CollectionObservation, CrawlJob, CrawlRun, MarketProduct
from app.repositories.catalog import CatalogRepository, IdentityConflict
from app.schemas.api import (
    CrawlLimits,
    DiscoverCollectionPayload,
    ExtractPersonalizationPayload,
    ExtractProductPayload,
)
from app.schemas.enums import ExtractionStatus, JobState, JobType, RunState
from app.schemas.extraction import (
    DiscoveryPage,
    ExtractedProduct,
    PersonalizationResult,
    PersonalizationSchema,
)

Result = DiscoveryPage | ExtractedProduct | PersonalizationSchema


async def extract(adapter: SourceAdapter, job: CrawlJob) -> Result:
    if job.job_type == JobType.DISCOVER_COLLECTION:
        payload = DiscoverCollectionPayload.model_validate(job.payload)
        return await adapter.discover(payload.collection_url, payload.cursor)
    if job.job_type == JobType.EXTRACT_PRODUCT:
        detail = ExtractProductPayload.model_validate(job.payload)
        return await adapter.extract_product(detail.product_url)
    personal = ExtractPersonalizationPayload.model_validate(job.payload)
    return await adapter.extract_personalization(personal.product_url, personal.budget)


def persist(
    session: Session,
    run: CrawlRun,
    job: CrawlJob,
    result: Result,
    fetches: list[FetchResult],
    settings: Settings,
    *,
    raw_ids: dict[str, UUID],
    allow_raw: bool,
) -> JobState:
    repository = CatalogRepository(session)
    limits = CrawlLimits.model_validate(run.limits)
    captured_at: datetime | None = fetches[-1].fetched_at if fetches else None
    state = JobState.SUCCEEDED
    if isinstance(result, DiscoveryPage):
        payload = DiscoverCollectionPayload.model_validate(job.payload)
        if result.data_origin != run.data_origin:
            raise ValueError("discovery origin differs from run")
        collection = repository.collection(run, result.collection_url, captured_at=captured_at)
        seen = set(
            session.scalars(
                select(CollectionObservation.product_id).where(
                    CollectionObservation.crawl_run_id == run.id
                )
            )
        )
        for data in result.products:
            url = canonical_url(data.canonical_url or data.source_url)
            identity_match = MarketProduct.canonical_url == url
            if data.external_product_id:
                identity_match = or_(
                    identity_match, MarketProduct.external_product_id == data.external_product_id
                )
            known = session.scalars(
                select(MarketProduct).where(
                    MarketProduct.source_id == run.source_id, identity_match
                )
            ).first()
            if len(seen) >= limits.max_products and (known is None or known.id not in seen):
                continue
            try:
                product, created, observed = repository.discovery(
                    run, collection, data, page=payload.page
                )
            except IdentityConflict:
                state = JobState.PARTIAL
                continue
            seen.add(product.id)
            if observed:
                add_events(run, discovered=1, deduped=0 if created else 1)
            if "detail" in run.levels and run.status not in {RunState.CANCELED, RunState.BLOCKED}:
                enqueue(
                    session,
                    run,
                    JobType.EXTRACT_PRODUCT,
                    data.source_url,
                    ExtractProductPayload(
                        product_url=data.source_url,
                        product_id=product.id,
                        collection_id=collection.id,
                        market_context=data.market_context,
                    ),
                    max_attempts=settings.crawl_max_attempts,
                )
            elif "personalization" in run.levels and run.status not in {
                RunState.CANCELED,
                RunState.BLOCKED,
            }:
                enqueue(
                    session,
                    run,
                    JobType.EXTRACT_PERSONALIZATION,
                    data.source_url,
                    ExtractPersonalizationPayload(
                        product_url=data.source_url,
                        product_id=product.id,
                        budget=limits.deep_crawl_budget,
                    ),
                    max_attempts=settings.crawl_max_attempts,
                )
        if run.status not in {RunState.CANCELED, RunState.BLOCKED}:
            for linked_url in result.collection_urls:
                if (
                    urlsplit(payload.collection_url).path != "/collections"
                    and "ornament" not in urlsplit(linked_url).path.lower()
                ):
                    continue
                target = canonical_url(linked_url)
                enqueue(
                    session,
                    run,
                    JobType.DISCOVER_COLLECTION,
                    target,
                    DiscoverCollectionPayload(collection_url=target, visited_cursors=[target]),
                    priority=10,
                    max_attempts=settings.crawl_max_attempts,
                )
        session.flush()
        pages = (
            session.scalar(
                select(func.count())
                .select_from(CrawlJob)
                .where(
                    CrawlJob.run_id == run.id,
                    CrawlJob.job_type == JobType.DISCOVER_COLLECTION,
                    CrawlJob.target_url == canonical_url(payload.collection_url),
                )
            )
            or 0
        )
        visited = list(
            dict.fromkeys(
                [
                    canonical_url(payload.collection_url),
                    *(cursor_key(cursor) for cursor in payload.visited_cursors),
                    *([cursor_key(payload.cursor)] if payload.cursor else []),
                ]
            )
        )
        next_cursor = cursor_key(result.next_cursor) if result.next_cursor else None
        stop_reason: str | None = None
        budget: str | None = None
        if next_cursor is not None and next_cursor in visited:
            stop_reason = "cursor_loop"
        elif len(seen) >= limits.max_products:
            stop_reason, budget = "budget_exhausted", "max_products"
        elif next_cursor is None:
            stop_reason = "no_next_page"
        elif pages >= limits.max_pages:
            stop_reason, budget = "budget_exhausted", "max_pages"
        elif run.status in {RunState.CANCELED, RunState.BLOCKED}:
            stop_reason = "run_stopped"
        else:
            enqueue(
                session,
                run,
                JobType.DISCOVER_COLLECTION,
                payload.collection_url,
                DiscoverCollectionPayload(
                    collection_url=payload.collection_url,
                    collection_id=collection.id,
                    cursor=next_cursor,
                    page=payload.page + 1,
                    visited_cursors=visited,
                ),
                priority=10,
                max_attempts=settings.crawl_max_attempts,
            )
        if stop_reason is not None:
            job.last_error = None
            structlog.get_logger().info(
                "discovery_stopped",
                run_id=str(run.id),
                job_id=str(job.id),
                source=str(run.source_id),
                collection_id=str(collection.id),
                level="discovery",
                page=payload.page,
                stop_reason=stop_reason,
                budget=budget,
            )
        if result.diagnostics:
            state = JobState.PARTIAL
    elif isinstance(result, ExtractedProduct):
        if captured_at is None:
            captured_at = (
                result.market_signals.captured_at
                if result.market_signals
                else next((item.captured_at for item in result.evidence), None)
            )
        if captured_at is None:
            raise ValueError("adapter did not provide a capture time")
        product = repository.detail(
            run,
            result,
            captured_at=captured_at,
            raw_document_id=raw_ids.get(job.target_url),
            excerpt_limit=settings.evidence_max_excerpt_chars,
            allow_raw=allow_raw,
        )
        if result.extraction_status in {ExtractionStatus.PARTIAL, ExtractionStatus.DISCOVERED}:
            state = JobState.PARTIAL
        elif result.extraction_status == ExtractionStatus.FAILED:
            state = JobState.FAILED
        if "personalization" in run.levels and run.status not in {
            RunState.CANCELED,
            RunState.BLOCKED,
        }:
            enqueue(
                session,
                run,
                JobType.EXTRACT_PERSONALIZATION,
                product.source_url,
                ExtractPersonalizationPayload(
                    product_url=product.source_url,
                    product_id=product.id,
                    budget=limits.deep_crawl_budget,
                ),
                max_attempts=settings.crawl_max_attempts,
            )
    else:
        payload_personal = ExtractPersonalizationPayload.model_validate(job.payload)
        product_personal = session.get(MarketProduct, payload_personal.product_id)
        if product_personal is None or product_personal.source_id != run.source_id:
            raise ValueError("personalization product does not belong to run source")
        if isinstance(result, PersonalizationResult):
            if result.captured_at is not None:
                captured_at = result.captured_at
            if captured_at is None:
                raise ValueError("personalization extraction must fetch its observation")
            if result.evidence:
                repository.evidence(
                    run,
                    result.evidence,
                    product_id=product_personal.id,
                    raw_document_id=raw_ids.get(job.target_url),
                    excerpt_limit=settings.evidence_max_excerpt_chars,
                )
        elif captured_at is None:
            raise ValueError("personalization extraction must fetch its observation")
        repository.personalization(product_personal, result, captured_at=captured_at)
        if result.coverage.value in {"partial", "not_attempted"}:
            state = JobState.PARTIAL
        elif result.coverage.value == "failed":
            state = JobState.FAILED
            job.last_error = {
                "code": "personalization_unreadable",
                "message": "Personalization form could not be read",
                "retryable": False,
                "details": {"reasons": list(result.unexplored_paths)[:5]},
            }
    return state
