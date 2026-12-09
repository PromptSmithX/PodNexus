import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker
from structlog.testing import capture_logs

from app.core.settings import Settings
from app.crawlers.base.errors import AccessDenied, FetchError
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.pipeline.normalize import canonical_url
from app.crawlers.pipeline.registry import register
from app.jobs import service
from app.jobs.errors import RunConflict, RunInvalid, RunNotFound, RunNotPermitted
from app.jobs.queue import claim, enqueue, fail, heartbeat, recover_expired, retry_delay
from app.jobs.service import cancel_run, create_run, retry_job
from app.jobs.worker import Worker
from app.models import (
    Collection,
    CollectionObservation,
    CrawlJob,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    ProductSnapshot,
    ProductSpec,
    Source,
    SourceEvidence,
)
from app.schemas.api import CrawlLimits, CrawlRunCreate, DiscoverCollectionPayload
from app.schemas.enums import AccessStatus, DataOrigin, JobState, JobType, RunState
from app.schemas.extraction import FieldDiagnostic
from tests.fakes.adapter import FakeAdapter

ROOT = Path(__file__).resolve().parents[2] / "fakes"
NOW = datetime(2030, 1, 2, tzinfo=UTC)


@pytest.fixture
def setup(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(service, "FIXTURES_ROOT", ROOT)
    register("fake.example", FakeAdapter)
    source = Source(
        domain="fake.example",
        config={
            "seed_collection_urls": ["https://fake.example/collection"],
            "allowed_hosts": ["fake.example"],
        },
    )
    db_session.add(source)
    db_session.flush()
    sessions = sessionmaker(
        bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    worker = Worker(
        sessions,
        settings=Settings(object_storage_path=tmp_path),
        fixtures_root=ROOT,
        clock=lambda: NOW,
    )
    return source, sessions, worker


def request(source, **values):
    return CrawlRunCreate(source_id=source.id, fixture_set="tiny", **values)


@pytest.fixture
def pagination_fixture(setup, monkeypatch, tmp_path):
    source, _, worker = setup

    def configure(pages):
        fixture_root = tmp_path / "pagination"
        fixture_set = fixture_root / "tiny"
        fixture_set.mkdir(parents=True)
        urls = {}
        for index, (url, payload) in enumerate(pages.items()):
            filename = f"page{index}.json"
            (fixture_set / filename).write_text(json.dumps(payload), encoding="utf-8")
            urls[url] = {"file": filename, "content_type": "application/json"}
        (fixture_set / "manifest.json").write_text(
            json.dumps({"data_origin": "fixture", "urls": urls}), encoding="utf-8"
        )
        monkeypatch.setattr(service, "FIXTURES_ROOT", fixture_root)
        fetcher = FixtureFetcher("tiny", fixtures_root=fixture_root, clock=lambda: NOW)
        calls = []

        class RecordingFetcher:
            async def fetch(self, url, **kwargs):
                calls.append(url)
                return await fetcher.fetch(url, **kwargs)

        worker.fetcher_factory = lambda run, provider: RecordingFetcher()
        return calls

    return source, worker, configure


@pytest.mark.parametrize("select_collections", [False, True])
def test_page_budget_is_per_collection_and_all_seeds_run(
    pagination_fixture, db_session, select_collections
):
    source, worker, configure = pagination_fixture
    seeds = [f"https://fake.example/collection/{index}" for index in range(5)]
    pages = {}
    for seed in seeds:
        pages[seed] = {"products": [], "next": seed + "?page=2"}
        # Page 3 is deliberately unmapped: a budget violation fails the run.
        pages[seed + "?page=2"] = {"products": [], "next": seed + "?page=3"}
    calls = configure(pages)
    source.config = {**source.config, "seed_collection_urls": seeds}
    collection_ids = []
    if select_collections:
        collections = [
            Collection(source_id=source.id, canonical_url=seed, data_origin=DataOrigin.FIXTURE)
            for seed in seeds
        ]
        db_session.add_all(collections)
        db_session.flush()
        collection_ids = [collection.id for collection in collections]
    run = create_run(
        db_session,
        request(source, levels=["discovery"], collection_ids=collection_ids),
        actor="test",
    )
    assert db_session.scalar(select(func.count()).select_from(CrawlJob)) == 5
    with capture_logs() as logs:
        assert asyncio.run(worker.drain(run_id=run.id)) == 10
    db_session.expire_all()
    assert set(calls) == set(pages) and len(calls) == 10
    jobs = list(db_session.scalars(select(CrawlJob)))
    for seed in seeds:
        assert sorted(job.payload["page"] for job in jobs if job.target_url == seed) == [1, 2]
    assert all(job.state == JobState.SUCCEEDED and job.last_error is None for job in jobs)
    saved = db_session.get(CrawlRun, run.id)
    assert saved.status == RunState.SUCCEEDED and saved.counters["partial"] == 0
    stops = [entry for entry in logs if entry["event"] == "discovery_stopped"]
    assert len(stops) == 5
    assert all(
        entry["stop_reason"] == "budget_exhausted" and entry["budget"] == "max_pages"
        for entry in stops
    )


@pytest.mark.parametrize("stop", ["first_page", "current_page", "no_next_page"])
def test_normal_pagination_stops_succeed_without_refetching(pagination_fixture, db_session, stop):
    source, worker, configure = pagination_fixture
    seed = "https://fake.example/collection?locale=en&variant=small"
    second = "https://fake.example/collection?locale=en&page=2&variant=small"
    next_page = {
        "first_page": "HTTPS://FAKE.EXAMPLE/collection?variant=small&utm_source=loop&locale=en#top",
        "current_page": "https://FAKE.EXAMPLE/collection?variant=small&page=2&locale=en&utm_source=loop#top",
        "no_next_page": None,
    }[stop]
    calls = configure(
        {
            seed: {"products": [], "next": second},
            second: {"products": [], "next": next_page},
        }
    )
    source.config = {**source.config, "seed_collection_urls": [seed]}
    run = create_run(
        db_session,
        request(source, levels=["discovery"], limits=CrawlLimits(max_pages=5)),
        actor="test",
    )
    seed_job = db_session.scalars(select(CrawlJob)).one()
    assert seed_job.payload["visited_cursors"] == [canonical_url(seed)]
    with capture_logs() as logs:
        assert asyncio.run(worker.drain(run_id=run.id)) == 2
    db_session.expire_all()
    assert calls == [seed, second]
    assert db_session.get(CrawlRun, run.id).status == RunState.SUCCEEDED
    assert all(
        job.state == JobState.SUCCEEDED and job.last_error is None
        for job in db_session.scalars(select(CrawlJob))
    )
    stops = [entry for entry in logs if entry["event"] == "discovery_stopped"]
    assert len(stops) == 1
    assert stops[0]["stop_reason"] == ("no_next_page" if stop == "no_next_page" else "cursor_loop")


def test_product_budget_remains_run_wide_and_stops_normally(pagination_fixture, db_session):
    source, worker, configure = pagination_fixture
    seeds = [f"https://fake.example/collection/{index}" for index in range(3)]
    calls = configure(
        {
            seed: {
                "products": [{"url": f"https://fake.example/product/{index}", "id": str(index)}],
                "next": seed + "?page=2",
            }
            for index, seed in enumerate(seeds)
        }
    )
    source.config = {**source.config, "seed_collection_urls": seeds}
    run = create_run(
        db_session,
        request(source, levels=["discovery"], limits=CrawlLimits(max_pages=5, max_products=1)),
        actor="test",
    )
    with capture_logs() as logs:
        assert asyncio.run(worker.drain(run_id=run.id)) == 3
    db_session.expire_all()
    assert set(calls) == set(seeds) and len(calls) == 3
    assert db_session.scalar(select(func.count()).select_from(MarketProduct)) == 1
    saved = db_session.get(CrawlRun, run.id)
    assert saved.status == RunState.SUCCEEDED and saved.counters["discovered"] == 1
    assert saved.counters["partial"] == 0
    stops = [entry for entry in logs if entry["event"] == "discovery_stopped"]
    assert len(stops) == 3
    assert all(
        entry["stop_reason"] == "budget_exhausted" and entry["budget"] == "max_products"
        for entry in stops
    )


def test_genuine_discovery_diagnostics_still_make_run_partial(setup, db_session):
    source, _, worker = setup

    class MissingSelector(FakeAdapter):
        async def discover(self, collection_url, cursor):
            page = await super().discover(collection_url, cursor)
            return page.model_copy(
                update={
                    "diagnostics": [
                        FieldDiagnostic(
                            field="title",
                            code="missing_selector",
                            message="Synthetic missing selector",
                        )
                    ]
                }
            )

    register(source.domain, MissingSelector)
    run = create_run(db_session, request(source, levels=["discovery"]), actor="test")
    assert asyncio.run(worker.drain(run_id=run.id)) == 2
    db_session.expire_all()
    assert db_session.get(CrawlRun, run.id).status == RunState.PARTIAL
    assert set(db_session.scalars(select(CrawlJob.state))) == {JobState.PARTIAL}


def test_offline_end_to_end_counts_snapshots_evidence_specs(setup, db_session):
    source, sessions, worker = setup
    run = create_run(
        db_session,
        request(
            source,
            levels=["discovery", "detail", "personalization"],
            limits=CrawlLimits(max_pages=3),
        ),
        actor="test",
    )
    assert asyncio.run(worker.drain(run_id=run.id)) == 6
    db_session.expire_all()
    saved = db_session.get(CrawlRun, run.id)
    assert saved.status == RunState.PARTIAL
    assert saved.finished_at == NOW
    assert saved.counters["discovered"] == 2
    assert saved.counters["extracted"] == 2
    assert saved.counters["partial"] == 1
    assert saved.counters["succeeded"] == 5
    assert saved.counters["running"] == saved.counters["queued"] == 0
    assert db_session.scalar(select(func.count()).select_from(MarketProduct)) == 2
    assert db_session.scalar(select(func.count()).select_from(ProductSnapshot)) == 2
    assert db_session.scalar(select(func.count()).select_from(ProductSpec)) == 2
    assert db_session.scalar(select(func.count()).select_from(PersonalizationConfig)) == 2
    assert db_session.scalar(select(func.count()).select_from(SourceEvidence)) == 4
    assert all(item.captured_at == NOW for item in db_session.scalars(select(ProductSnapshot)))
    assert all(
        item.data_origin == DataOrigin.FIXTURE for item in db_session.scalars(select(MarketProduct))
    )


def test_limit_products_pages_and_no_personalization_unless_requested(setup, db_session):
    source, _, worker = setup
    run = create_run(
        db_session, request(source, limits=CrawlLimits(max_products=1, max_pages=1)), actor="test"
    )
    assert asyncio.run(worker.drain(run_id=run.id)) == 2
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(MarketProduct)) == 1
    assert db_session.scalar(select(func.count()).select_from(CollectionObservation)) == 1
    assert db_session.scalar(select(func.count()).select_from(PersonalizationConfig)) == 0
    assert db_session.get(CrawlRun, run.id).status == RunState.SUCCEEDED


@pytest.mark.parametrize(
    "error",
    [
        AccessDenied("restricted"),
        FetchError("access_restricted", status=403),
        FetchError("captcha_suspected"),
    ],
)
def test_restriction_blocks_run_and_stops_more_fetches(setup, db_session, error):
    source, _, worker = setup
    source.config = {
        **source.config,
        "seed_collection_urls": ["https://fake.example/collection", "https://fake.example/other"],
    }
    run = create_run(db_session, request(source), actor="test")
    calls = []

    class Restricted:
        async def fetch(self, url, **kwargs):
            calls.append(url)
            raise error

    worker.fetcher_factory = lambda run, provider: Restricted()
    assert asyncio.run(worker.drain(run_id=run.id)) == 1
    db_session.expire_all()
    assert len(calls) == 1
    assert db_session.get(CrawlRun, run.id).status == RunState.BLOCKED
    assert set(db_session.scalars(select(CrawlJob.state))) == {JobState.BLOCKED}


def test_cancel_prevents_new_fetches(setup, db_session):
    source, sessions, worker = setup
    run = create_run(db_session, request(source), actor="test")
    inner = FixtureFetcher("tiny", fixtures_root=ROOT, clock=lambda: NOW)
    calls = []

    class CancelDuringFetch:
        async def fetch(self, url, **kwargs):
            calls.append(url)
            with sessions() as session, session.begin():
                cancel_run(session, run.id, actor="test", reason="stop")
            return await inner.fetch(url, **kwargs)

    worker.fetcher_factory = lambda run, provider: CancelDuringFetch()
    asyncio.run(worker.drain(run_id=run.id))
    db_session.expire_all()
    assert len(calls) == 1
    assert db_session.get(CrawlRun, run.id).status == RunState.CANCELED
    assert db_session.scalar(select(func.count()).select_from(CrawlJob)) == 1


def test_live_pending_never_constructs_or_calls_transport(setup, db_session, monkeypatch):
    source, _, worker = setup
    # A stale queued run created before revocation still cannot reach the HTTP layer.
    run = create_run(db_session, request(source), actor="test")
    run.mode = "live"
    run.fixture_set = None
    run.data_origin = DataOrigin.AUTHORIZED_LIVE
    db_session.flush()
    worker.settings = Settings(crawl_live_enabled=True)

    async def forbidden(*args, **kwargs):
        pytest.fail("pending policy must deny before HTTP")

    monkeypatch.setattr("httpx.AsyncClient.stream", forbidden)
    asyncio.run(worker.drain(run_id=run.id))
    db_session.expire_all()
    assert db_session.get(CrawlRun, run.id).status == RunState.BLOCKED


def test_queue_retry_after_lease_recovery_heartbeat(setup, db_session):
    source, _, _ = setup
    run = create_run(db_session, request(source), actor="test")
    job = claim(db_session, "one", now=NOW, lease_seconds=10)
    assert job is not None and job.attempt == 1
    assert heartbeat(db_session, job.id, "wrong", now=NOW) is False
    assert heartbeat(db_session, job.id, "one", now=NOW, lease_seconds=10)
    assert claim(db_session, "two", now=NOW) is None
    assert recover_expired(db_session, now=NOW + timedelta(seconds=11)) == 1
    job = claim(db_session, "two", now=NOW + timedelta(seconds=11))
    assert job.attempt == 2
    fail(
        db_session,
        run,
        job,
        FetchError("rate_limited", status=429, retry_after="60"),
        now=NOW,
        jitter=lambda: 0,
    )
    assert job.state == JobState.RETRY_WAIT and job.available_at == NOW + timedelta(seconds=60)
    assert claim(db_session, "three", now=NOW + timedelta(seconds=59)) is None
    job = claim(db_session, "three", now=NOW + timedelta(seconds=60))
    assert job.attempt == 3
    fail(db_session, run, job, FetchError("timeout", retryable=True), now=NOW)
    assert job.state == JobState.FAILED and run.status == RunState.FAILED


@pytest.mark.parametrize(
    "error",
    [FetchError("network_error"), FetchError("upstream_error", status=503), FetchError("timeout")],
)
def test_transient_codes_retry_bounded(setup, db_session, error):
    source, _, _ = setup
    run = create_run(db_session, request(source), actor="test")
    job = claim(db_session, "one", now=NOW)
    fail(db_session, run, job, error, now=NOW, jitter=lambda: 1)
    assert job.state == JobState.RETRY_WAIT and job.available_at == NOW + timedelta(seconds=5)


def test_retry_delay_bounds_and_http_date():
    assert retry_delay(1, now=NOW, jitter=lambda: 0) == 2.5
    assert retry_delay(30, now=NOW, jitter=lambda: 1) == 300
    assert retry_delay(1, retry_after="Wed, 02 Jan 2030 00:02:00 GMT", now=NOW) == 120
    assert retry_delay(1, retry_after="invalid", now=NOW, jitter=lambda: 1) == 5
    assert retry_delay(1, retry_after="inf", now=NOW, jitter=lambda: 1) == 5


def test_service_errors_and_explicit_retry(setup, db_session):
    source, _, worker = setup
    with pytest.raises(RunNotPermitted):
        create_run(db_session, CrawlRunCreate(source_id=source.id, mode="live"), actor="test")
    with pytest.raises(RunInvalid):
        create_run(
            db_session, CrawlRunCreate(source_id=source.id, fixture_set="missing"), actor="test"
        )
    with pytest.raises(RunInvalid):
        create_run(db_session, request(source, collection_ids=[uuid4()]), actor="test")
    with pytest.raises(RunNotFound):
        create_run(db_session, CrawlRunCreate(source_id=uuid4(), fixture_set="tiny"), actor="test")
    with pytest.raises(RunNotFound):
        retry_job(db_session, uuid4(), actor="test")
    with pytest.raises(RunNotFound):
        cancel_run(db_session, uuid4(), actor="test")
    run = create_run(db_session, request(source), actor="test")
    with pytest.raises(RunConflict):
        create_run(db_session, request(source), actor="test")
    job = db_session.scalars(select(CrawlJob)).one()
    with pytest.raises(RunConflict):
        retry_job(db_session, job.id, actor="test")
    job.state = JobState.FAILED
    run.status = RunState.FAILED
    db_session.flush()
    assert retry_job(db_session, job.id, actor="test", reason="fixed").state == JobState.QUEUED
    assert job.attempt == 0
    job.state = JobState.BLOCKED
    run.status = RunState.BLOCKED
    db_session.flush()
    with pytest.raises(RunNotPermitted):
        retry_job(db_session, job.id, actor="test")


def test_cli_tiny_fixture(setup, db_session, monkeypatch, capsys):
    source, sessions, worker = setup
    from app import cli

    monkeypatch.setattr(cli, "session_factory", lambda: sessions)
    monkeypatch.setattr(cli, "Worker", lambda sessions: worker)
    cli.main(
        [
            "run-fixture",
            "--fixture-set",
            "tiny",
            "--source-domain",
            source.domain,
            "--max-products",
            "1",
        ]
    )
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert summary["status"] == "succeeded" and summary["data_origin"] == "fixture"
    assert summary["counters"]["extracted"] == 1


def test_404_preserves_history_and_marks_stale(setup, db_session):
    source, _, worker = setup
    first = create_run(
        db_session, request(source, limits=CrawlLimits(max_products=1)), actor="test"
    )
    asyncio.run(worker.drain(run_id=first.id))
    second = create_run(
        db_session, request(source, limits=CrawlLimits(max_products=1)), actor="test"
    )
    inner = FixtureFetcher("tiny", fixtures_root=ROOT, clock=lambda: NOW)

    class MissingDetail:
        async def fetch(self, url, **kwargs):
            if "/product/" in url:
                raise FetchError("not_found", status=404)
            return await inner.fetch(url, **kwargs)

    worker.fetcher_factory = lambda run, provider: MissingDetail()
    asyncio.run(worker.drain(run_id=second.id))
    db_session.expire_all()
    product = db_session.scalars(select(MarketProduct)).one()
    assert product.title == "Synthetic product" or product.title == "Synthetic detail"
    assert product.extraction_status.value == "complete"
    assert any(item["code"] == "not_found" for item in product.field_diagnostics)
    assert db_session.scalar(select(func.count()).select_from(ProductSnapshot)) == 2
    assert db_session.get(CrawlRun, second.id).status == RunState.PARTIAL


@pytest.mark.parametrize("extra_fetch", [False, True])
def test_revocation_between_fetches_and_durable_request_budget(setup, db_session, extra_fetch):
    import httpx

    from app.crawlers.base.fetcher import HttpFetcher
    from app.crawlers.base.url_guard import UrlGuard

    source, sessions, worker = setup
    run = create_run(db_session, request(source), actor="test")
    run.mode = "live"
    run.fixture_set = None
    run.data_origin = DataOrigin.AUTHORIZED_LIVE
    source.access_status = AccessStatus.APPROVED
    source.permission_ref = "synthetic-approval"
    source.approved_by = "test-admin"
    source.permission_scope = {"levels": ["discovery", "detail"]}
    source.rate_limit = {"requests_per_second": 10000, "max_requests_per_run": 10}
    db_session.flush()
    worker.settings = Settings(crawl_live_enabled=True)
    calls = []

    async def resolver(host, port):
        return ["8.8.8.8"]

    def transport(request):
        calls.append(str(request.url))
        with sessions() as session, session.begin():
            session.get(Source, source.id).access_status = AccessStatus.REVOKED
        return httpx.Response(200, json={"products": []})

    class TwoFetches(FakeAdapter):
        async def discover(self, collection_url, cursor):
            page = await super().discover(collection_url, cursor)
            if extra_fetch:
                await self.fetcher.fetch(collection_url)
            return page

    register(source.domain, TwoFetches)
    worker.fetcher_factory = lambda run, provider: HttpFetcher(
        worker.settings,
        provider,
        guard=UrlGuard(resolver),
        transport=httpx.MockTransport(transport),
    )
    asyncio.run(worker.drain(run_id=run.id))
    db_session.expire_all()
    assert len(calls) == 1
    assert db_session.get(CrawlRun, run.id).status == RunState.BLOCKED
    assert json.loads(worker.store.get(f"jobs/budget/{run.id}.json"))["reserved"] == 1


def test_request_budget_survives_worker_recreation(setup, db_session):
    import httpx

    from app.crawlers.base.fetcher import HttpFetcher
    from app.crawlers.base.url_guard import UrlGuard

    source, sessions, worker = setup
    run = create_run(db_session, request(source), actor="test")
    run.mode = "live"
    run.fixture_set = None
    run.data_origin = DataOrigin.AUTHORIZED_LIVE
    source.access_status = AccessStatus.APPROVED
    source.permission_ref = "synthetic-approval"
    source.approved_by = "test-admin"
    source.permission_scope = {"levels": ["discovery", "detail"]}
    source.rate_limit = {"requests_per_second": 10000, "max_requests_per_run": 1}
    db_session.flush()
    worker.store.put(f"jobs/budget/{run.id}.json", b'{"reserved": 1}')
    replacement = Worker(
        sessions, settings=Settings(crawl_live_enabled=True), store=worker.store, clock=lambda: NOW
    )

    async def resolver(host, port):
        pytest.fail("budget denied before DNS")

    replacement.fetcher_factory = lambda run, provider: HttpFetcher(
        replacement.settings,
        provider,
        guard=UrlGuard(resolver),
        transport=httpx.MockTransport(lambda req: pytest.fail("no transport")),
    )
    asyncio.run(replacement.drain(run_id=run.id))
    db_session.expire_all()
    assert db_session.get(CrawlRun, run.id).status == RunState.BLOCKED


def test_worker_heartbeats_during_slow_adapter(setup, db_session):
    from app.models import utcnow

    source, _, worker = setup
    worker.clock = utcnow
    worker.lease_seconds = 0.15

    class SlowAdapter(FakeAdapter):
        async def discover(self, collection_url, cursor):
            await asyncio.sleep(0.35)
            return await super().discover(collection_url, cursor)

    register(source.domain, SlowAdapter)
    run = create_run(db_session, request(source, limits=CrawlLimits(max_products=1)), actor="test")
    asyncio.run(worker.drain(run_id=run.id))
    db_session.expire_all()
    assert db_session.get(CrawlRun, run.id).status == RunState.SUCCEEDED


def test_parse_failure_rolls_back_detail_and_records_diagnostic(setup, db_session):
    source, _, worker = setup

    class InvalidEvidence(FakeAdapter):
        async def extract_product(self, product_url):
            data = await super().extract_product(product_url)
            return data.model_copy(
                update={"evidence": [data.evidence[0].model_copy(update={"crawl_run_id": uuid4()})]}
            )

    register(source.domain, InvalidEvidence)
    run = create_run(db_session, request(source, limits=CrawlLimits(max_products=1)), actor="test")
    asyncio.run(worker.drain(run_id=run.id))
    db_session.expire_all()
    assert db_session.get(CrawlRun, run.id).status == RunState.PARTIAL
    assert db_session.scalar(select(func.count()).select_from(ProductSpec)) == 0
    assert db_session.scalar(select(func.count()).select_from(SourceEvidence)) == 1
    assert db_session.scalars(select(MarketProduct)).one().extraction_status.value == "discovered"
    failed = db_session.scalars(select(CrawlJob).where(CrawlJob.state == JobState.FAILED)).one()
    assert failed.last_error["code"] == "parse_error"


def test_cancel_before_claim_is_idempotent(setup, db_session):
    source, _, worker = setup
    run = create_run(db_session, request(source), actor="test")
    assert cancel_run(db_session, run.id, actor="test").status == RunState.CANCELED
    assert cancel_run(db_session, run.id, actor="test").status == RunState.CANCELED
    assert asyncio.run(worker.drain(run_id=run.id)) == 0
    with pytest.raises(RunConflict):
        retry_job(db_session, db_session.scalars(select(CrawlJob.id)).one(), actor="test")


def test_priority_and_idempotent_enqueue(setup, db_session):
    source, _, _ = setup
    run = create_run(db_session, request(source), actor="test")
    payload = DiscoverCollectionPayload(collection_url="https://fake.example/other")
    first = enqueue(
        db_session,
        run,
        JobType.DISCOVER_COLLECTION,
        payload.collection_url,
        payload,
        priority=100,
        now=NOW,
    )
    repeated = enqueue(
        db_session,
        run,
        JobType.DISCOVER_COLLECTION,
        payload.collection_url + "?utm_source=ignored",
        payload,
        now=NOW,
    )
    assert repeated.id == first.id
    assert claim(db_session, "test", now=NOW).id == first.id


def test_blocked_job_retry_requires_current_approval(setup, db_session, monkeypatch):
    source, _, _ = setup
    run = create_run(db_session, request(source), actor="test")
    job = db_session.scalars(select(CrawlJob)).one()
    job.state = JobState.BLOCKED
    run.status = RunState.BLOCKED
    db_session.flush()
    with pytest.raises(RunNotPermitted):
        retry_job(db_session, job.id, actor="test")
    monkeypatch.setattr(service, "get_settings", lambda: Settings(crawl_live_enabled=True))
    source.access_status = AccessStatus.APPROVED
    source.permission_ref = "synthetic approval"
    source.approved_by = "test"
    source.permission_scope = {"levels": ["discovery"]}
    source.rate_limit = {"requests_per_second": 1, "max_requests_per_run": 10}
    db_session.flush()
    assert retry_job(db_session, job.id, actor="test").state == JobState.QUEUED


def test_invalid_configuration_and_foreign_collection(setup, db_session):
    source, _, _ = setup
    other = Source(domain="other.example", config={})
    db_session.add(other)
    db_session.flush()
    foreign = Collection(
        source_id=other.id,
        canonical_url="https://other.example/collection",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(foreign)
    db_session.flush()
    with pytest.raises(RunInvalid):
        create_run(db_session, request(source, collection_ids=[foreign.id]), actor="test")
    source.config = {"seed_collection_urls": ["https://unapproved.example/collection"]}
    db_session.flush()
    with pytest.raises(RunInvalid):
        create_run(db_session, request(source), actor="test")


def test_concurrent_claimers_skip_locked(db_engine):
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    ids = []
    with sessions() as session, session.begin():
        for _index in range(2):
            source = Source(domain=f"{uuid4()}.example", config={})
            session.add(source)
            session.flush()
            ids.append(source.id)
            run = CrawlRun(
                source_id=source.id,
                mode="fixture",
                fixture_set="tiny",
                levels=["discovery"],
                data_origin=DataOrigin.FIXTURE,
            )
            session.add(run)
            session.flush()
            enqueue(
                session,
                run,
                JobType.DISCOVER_COLLECTION,
                "https://fake.example/collection",
                DiscoverCollectionPayload(collection_url="https://fake.example/collection"),
                now=NOW,
            )
    first = sessions()
    try:
        a = claim(first, "one", now=NOW)
        assert a is not None

        # Hold the row locks while a separate connection claims another source.
        def second_claim():
            with sessions() as session, session.begin():
                job = claim(session, "two", now=NOW)
                return job.id if job else None

        with ThreadPoolExecutor(1) as pool:
            second = pool.submit(second_claim).result(timeout=5)
        assert second is not None and second != a.id
        first.commit()
    finally:
        first.close()
        with sessions() as session, session.begin():
            runs = select(CrawlRun.id).where(CrawlRun.source_id.in_(ids))
            session.execute(delete(CrawlJob).where(CrawlJob.run_id.in_(runs)))
            session.execute(delete(CrawlRun).where(CrawlRun.source_id.in_(ids)))
            session.execute(delete(Source).where(Source.id.in_(ids)))
