"""Unit tests for adaptive AIMD pacing, rolling RPM caps, and cooldown deferral."""

import random
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.settings import Settings
from app.crawlers.base.pacing import CooldownDeferred, PacingController, parse_retry_after
from app.storage import LocalObjectStore


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_adaptive_backoff_escalates_and_decays_after_successes(tmp_path):
    clock = FakeClock()
    store = LocalObjectStore(tmp_path)
    settings = Settings(
        crawl_min_delay_seconds=3.0,
        crawl_max_delay_seconds=3.0,
        crawl_rate_limit_cooldown_min_seconds=60.0,
        crawl_rate_limit_cooldown_max_seconds=60.0,
        crawl_adaptive_backoff_factor=2.0,
        crawl_adaptive_max_multiplier=4.0,
        crawl_adaptive_decay_successes=3,
    )
    pacing = PacingController(store, settings, rng=random.Random(1), clock=clock)
    source_id = uuid4()

    # First 429 -> 60s cooldown, multiplier becomes 2.0
    until_1 = pacing.record_rate_limit(source_id, None, host="pawfecthouse.com")
    assert until_1 == pytest.approx(clock.now + 60.0)
    state = pacing.load_state(pacing.source_key(source_id))
    assert state.delay_multiplier == 2.0
    assert state.consecutive_429 == 1

    # Second consecutive 429 -> 2x cooldown (120s), multiplier capped at 4.0
    until_2 = pacing.record_rate_limit(source_id, None, host="pawfecthouse.com")
    assert until_2 == pytest.approx(clock.now + 120.0)
    state = pacing.load_state(pacing.source_key(source_id))
    assert state.delay_multiplier == 4.0
    assert state.consecutive_429 == 2

    # 3 consecutive successes decay multiplier by 0.8x (4.0 -> 3.2)
    for _ in range(3):
        pacing.record_success(source_id, hosts=["pawfecthouse.com"])
    state = pacing.load_state(pacing.source_key(source_id))
    assert state.consecutive_429 == 0
    assert state.delay_multiplier == pytest.approx(3.2)


def test_rolling_rpm_cap_defers_when_window_full(tmp_path):
    clock = FakeClock()
    store = LocalObjectStore(tmp_path)
    settings = Settings(
        crawl_min_delay_seconds=0.0,
        crawl_max_delay_seconds=0.0,
        crawl_max_requests_per_minute=3,
        crawl_defer_cooldown_threshold_seconds=15.0,
    )
    pacing = PacingController(store, settings, rng=random.Random(1), clock=clock)
    source_id = uuid4()

    for _ in range(3):
        wait = pacing.reserve_slot(
            source_id, mode="live", requests_per_second=10.0, host="api.teeinblue.com"
        )
        assert wait == pytest.approx(0.0)
        clock.advance(1.0)

    # 4th request within 60s window must defer until oldest + 60s (57s remaining > 15s threshold)
    with pytest.raises(CooldownDeferred) as caught:
        pacing.reserve_slot(
            source_id, mode="live", requests_per_second=10.0, host="api.teeinblue.com"
        )
    assert caught.value.host == "api.teeinblue.com"
    assert caught.value.until == pytest.approx(1_700_000_000.0 + 60.0)

    # Advancing past the 60s window allows requests again
    clock.advance(58.0)
    assert (
        pacing.reserve_slot(
            source_id, mode="live", requests_per_second=10.0, host="api.teeinblue.com"
        )
        == 0.0
    )


def test_parse_retry_after_supports_seconds_and_http_date():
    now = datetime(2030, 1, 2, 0, 0, 0, tzinfo=UTC)
    assert parse_retry_after("45", now=now.timestamp()) == 45.0
    http_date = (now + timedelta(seconds=120)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert parse_retry_after(http_date, now=now.timestamp()) == pytest.approx(120.0)
    assert parse_retry_after("invalid", now=now.timestamp()) is None
