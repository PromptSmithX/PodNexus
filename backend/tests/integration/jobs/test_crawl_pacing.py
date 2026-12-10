"""Live crawl pacing: random 3-8 s spacing and a source-wide cooldown after HTTP 429."""

import json
import random
import time
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.crawlers.base.access import RateLimit, SourcePolicy
from app.jobs.worker import Worker
from app.models import Source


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
