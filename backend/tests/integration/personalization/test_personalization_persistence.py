from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.settings import Settings
from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.browser import PlaywrightBrowserRunner
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.jobs.handlers import extract, persist
from app.models import (
    CrawlJob,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    Source,
    SourceEvidence,
)
from app.schemas.api import ExtractPersonalizationPayload
from app.schemas.enums import (
    Coverage,
    DataOrigin,
    JobState,
    JobType,
    RunState,
)
from app.schemas.extraction import DeepCrawlBudget

CAPTURED = datetime(2026, 2, 1, 12, 0, 0, tzinfo=UTC)


def _make_adapter(fixture_set: str, source_id, run_id) -> Adapter:
    fetcher = FixtureFetcher(fixture_set, clock=lambda: CAPTURED)
    runner = PlaywrightBrowserRunner(fixture_fetcher=fetcher)
    context = ExtractionContext(
        source_id=source_id,
        crawl_run_id=run_id,
        data_origin=DataOrigin.FIXTURE,
        parser_version="0.2.0",
        selector_version="0.1.0",
    )
    return Adapter(fetcher, context, browser_runner=runner)


@pytest.mark.database
@pytest.mark.playwright
async def test_personalization_handler_persists_versions_and_evidence(db_session):
    source = Source(
        domain=f"pawfecthouse-{uuid4().hex[:8]}.example",
        config={"allowed_hosts": ["pawfecthouse.com"]},
    )
    db_session.add(source)
    db_session.flush()

    product_url = "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
    product = MarketProduct(
        source_id=source.id,
        canonical_url=product_url,
        source_url=product_url,
        data_origin=DataOrigin.FIXTURE,
        has_personalization=None,
        first_seen_at=CAPTURED,
        last_seen_at=CAPTURED,
    )
    db_session.add(product)
    db_session.flush()

    settings = Settings(crawl_live_enabled=False)

    async def _run_job(target_url: str) -> JobState:
        run = CrawlRun(
            source_id=source.id,
            levels=["personalization"],
            trigger="manual",
            mode="fixture",
            fixture_set="pawfecthouse_dynamic",
            data_origin=DataOrigin.FIXTURE,
            status=RunState.RUNNING,
            limits={},
        )
        db_session.add(run)
        db_session.flush()

        payload = ExtractPersonalizationPayload(
            product_url=target_url,
            product_id=product.id,
            budget=DeepCrawlBudget(max_depth=3, max_interactions=15, max_branches=10, timeout_seconds=30),
        )
        job = CrawlJob(
            run_id=run.id,
            job_type=JobType.EXTRACT_PERSONALIZATION,
            target_url=target_url,
            dedup_key=f"dedup-{uuid4().hex}",
            payload=payload.model_dump(mode="json"),
            state=JobState.RUNNING,
        )
        db_session.add(job)
        db_session.flush()

        adapter = _make_adapter("pawfecthouse_dynamic", source.id, run.id)
        result = await extract(adapter, job)
        return persist(
            db_session,
            run,
            job,
            result,
            [],
            settings,
            raw_ids={},
            allow_raw=True,
        )

    # 1. First run creates version 1 + evidence + updates has_personalization.
    state1 = await _run_job(product_url)
    assert state1 == JobState.SUCCEEDED
    db_session.refresh(product)
    assert product.has_personalization is True

    configs1 = list(
        db_session.scalars(
            select(PersonalizationConfig)
            .where(PersonalizationConfig.product_id == product.id)
            .order_by(PersonalizationConfig.version.asc())
        )
    )
    assert len(configs1) == 1
    assert configs1[0].version == 1
    assert configs1[0].coverage == Coverage.COMPLETE_FOR_OBSERVED_SCOPE

    ev_count = db_session.scalar(
        select(func.count())
        .select_from(SourceEvidence)
        .where(SourceEvidence.product_id == product.id)
    )
    assert ev_count is not None and ev_count >= 5

    # 2. Unchanged rerun does NOT create a new version.
    state2 = await _run_job(product_url)
    assert state2 == JobState.SUCCEEDED
    configs2 = list(
        db_session.scalars(
            select(PersonalizationConfig)
            .where(PersonalizationConfig.product_id == product.id)
            .order_by(PersonalizationConfig.version.asc())
        )
    )
    assert len(configs2) == 1

    # 3. Changed schema (using family-with-pets-2026 fixture for the same product) creates version 2.
    state3 = await _run_job("https://pawfecthouse.com/products/family-with-pets-2026")
    assert state3 == JobState.SUCCEEDED
    configs3 = list(
        db_session.scalars(
            select(PersonalizationConfig)
            .where(PersonalizationConfig.product_id == product.id)
            .order_by(PersonalizationConfig.version.asc())
        )
    )
    assert len(configs3) == 2
    assert [c.version for c in configs3] == [1, 2]
