"""Live crawl pacing: random 3-8 s spacing, async wait outside HTTP timeout, and cooldown deferral."""

import asyncio
import json
import random
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.crawlers.base.access import RateLimit, SourcePolicy
from app.crawlers.base.fetcher import HttpFetcher
from app.crawlers.base.url_guard import UrlGuard
from app.crawlers.pipeline.registry import register
from app.jobs.service import create_run
from app.jobs.worker import Worker
from app.models import CrawlJob, CrawlRun, Source
from app.schemas.api import CrawlLimits, CrawlRunCreate
from app.schemas.enums import JobState, RunState
from tests.fakes.adapter import FakeAdapter


@pytest.fixture
def worker(db_session, tmp_path):
    sessions = sessionmaker(
        bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    return Worker(
        sessions, settings=Settings(object_storage_path=tmp_path), rng=random.Random(1234)
    )


def policy(rps: float) -> SourcePolicy:
    return SourcePolicy(rate_limit=RateLimit(requests_per_second=rps, max_requests_per_run=10))


def test_live_interval_is_random_within_configured_range(worker):
    live = SimpleNamespace(mode="live")
    intervals = [worker._pace_interval(live, policy(0.5)) for _ in range(200)]
    assert all(3 <= value <= 8 for value in intervals)
    assert len({round(value, 3) for value in intervals}) > 150  # genuinely random
    assert min(intervals) < 4 and max(intervals) > 7


def test_slow_source_rate_still_wins_and_fixture_runs_are_not_delayed(worker):
    assert worker._pace_interval(SimpleNamespace(mode="live"), policy(0.05)) == 20
    assert worker._pace_interval(SimpleNamespace(mode="fixture"), policy(0.5)) == 2


def test_rate_limit_cooldown_pushes_source_pacing(worker, db_session):
    source = Source(domain="pace.example", config={})
    db_session.add(source)
    db_session.flush()
    before = time.time()
    worker._rate_limit_cooldown(source.id, None)
    next_at = json.loads(worker.store.get(f"jobs/pacing/{source.id}.json"))["next_at"]
    assert before + 60 <= next_at <= time.time() + 180

    worker._rate_limit_cooldown(source.id, "600")  # Retry-After longer than the range wins
    later = json.loads(worker.store.get(f"jobs/pacing/{source.id}.json"))["next_at"]
    assert later >= before + 600


def test_cooldown_never_shortens_an_existing_wait(worker, db_session):
    source = Source(domain="pace2.example", config={})
    db_session.add(source)
    db_session.flush()
    far = time.time() + 10_000
    worker.store.put(f"jobs/pacing/{source.id}.json", json.dumps({"next_at": far}).encode())
    worker._rate_limit_cooldown(source.id, None)
    assert json.loads(worker.store.get(f"jobs/pacing/{source.id}.json"))["next_at"] == far


def test_rate_limit_defers_queued_jobs_and_short_pacing_never_triggers_http_timeout(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.jobs.service.get_settings", lambda: Settings(crawl_live_enabled=True))
    register("pace-live.example", FakeAdapter)
    source = Source(
        domain="pace-live.example",
        config={
            "seed_collection_urls": [
                "https://pace-live.example/c1",
                "https://pace-live.example/c2",
            ],
            "allowed_hosts": ["pace-live.example"],
        },
        rate_limit={"requests_per_second": 10.0, "max_requests_per_run": 10},
    )
    db_session.add(source)
    db_session.flush()
    sessions = sessionmaker(
        bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    run = create_run(
        db_session,
        CrawlRunCreate(
            source_id=source.id,
            mode="live",
            levels=["discovery"],
            limits=CrawlLimits(max_pages=1, max_products=1),
        ),
        actor="test",
    )
    # Force short pacing sleep (1.2s) > crawl_timeout_seconds (0.5s): pacing must run outside timeout!
    settings = Settings(
        crawl_live_enabled=True,
        crawl_timeout_seconds=0.5,
        crawl_min_delay_seconds=1.2,
        crawl_max_delay_seconds=1.2,
        crawl_rate_limit_cooldown_min_seconds=60.0,
        crawl_rate_limit_cooldown_max_seconds=60.0,
        crawl_defer_cooldown_threshold_seconds=15.0,
        object_storage_path=tmp_path,
    )
    worker = Worker(sessions, settings=settings, rng=random.Random(1))

    async def fake_dns(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/c2":
            return httpx.Response(429, headers={"retry-after": "60"})
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=json.dumps({"products": [], "next": None}).encode(),
        )

    worker.fetcher_factory = lambda _run, provider: HttpFetcher(
        settings,
        provider,
        guard=UrlGuard(fake_dns),
        transport=httpx.MockTransport(handler),
    )

    # /c1 succeeds (0s wait), /c2 waits 1.2s (> 0.5s HTTP timeout -> no timeout!) then hits 429.
    processed = asyncio.run(worker.drain(run_id=run.id))
    assert processed == 2
    assert calls == ["/c1", "/c2"]
    db_session.expire_all()
    jobs = {
        j.target_url: j
        for j in db_session.scalars(select(CrawlJob).where(CrawlJob.run_id == run.id))
    }
    assert jobs["https://pace-live.example/c1"].state == JobState.SUCCEEDED
    c2 = jobs["https://pace-live.example/c2"]
    assert c2.state == JobState.RETRY_WAIT
    assert c2.last_error["code"] == "rate_limited"
    assert c2.available_at >= datetime.now(UTC)

    # Simulate another queued job claimed while cooldown is active: it defers without burning attempt!
    c2.state = JobState.QUEUED
    c2.available_at = datetime(2020, 1, 1, tzinfo=UTC)
    before_attempt = c2.attempt
    db_session.flush()
    processed2 = asyncio.run(worker.drain(run_id=run.id))
    assert processed2 == 1
    db_session.expire_all()
    c2_after = db_session.get(CrawlJob, c2.id)
    assert c2_after.state == JobState.RETRY_WAIT
    assert c2_after.attempt == before_attempt
    assert c2_after.last_error["code"] == "rate_limited"
    assert db_session.get(CrawlRun, run.id).status == RunState.RUNNING
