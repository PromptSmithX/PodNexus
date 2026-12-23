"""Adaptive per-source and per-host pacing with AIMD rate-limit backoff."""

from __future__ import annotations

import json
import math
import random
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from uuid import UUID

from app.core.settings import Settings
from app.storage import ObjectStore

_SAFE_HOST_RE = re.compile(r"[^a-z0-9._-]+")


class CooldownDeferred(Exception):
    """Raised when remaining cooldown/window wait exceeds inline sleep threshold."""

    def __init__(self, until: float, *, host: str | None = None) -> None:
        self.until = until
        self.host = host
        super().__init__(f"deferred until {until:.1f}")


@dataclass
class PacingState:
    next_at: float = 0.0
    cooldown_until: float = 0.0
    delay_multiplier: float = 1.0
    consecutive_429: int = 0
    consecutive_ok: int = 0
    recent_requests: list[float] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: object) -> PacingState:
        if not isinstance(raw, dict):
            return cls()
        recent_raw = raw.get("recent_requests")
        recent: list[float] = []
        if isinstance(recent_raw, list):
            for item in recent_raw[-120:]:
                if isinstance(item, (int, float)) and math.isfinite(float(item)):
                    recent.append(float(item))
        try:
            next_at = float(raw.get("next_at", 0.0) or 0.0)
        except (TypeError, ValueError):
            next_at = 0.0
        try:
            cooldown_until = float(raw.get("cooldown_until", 0.0) or 0.0)
        except (TypeError, ValueError):
            cooldown_until = 0.0
        try:
            multiplier = max(1.0, float(raw.get("delay_multiplier", 1.0) or 1.0))
        except (TypeError, ValueError):
            multiplier = 1.0
        try:
            c429 = max(0, int(raw.get("consecutive_429", 0) or 0))
        except (TypeError, ValueError):
            c429 = 0
        try:
            cok = max(0, int(raw.get("consecutive_ok", 0) or 0))
        except (TypeError, ValueError):
            cok = 0
        return cls(
            next_at=next_at if math.isfinite(next_at) else 0.0,
            cooldown_until=cooldown_until if math.isfinite(cooldown_until) else 0.0,
            delay_multiplier=multiplier if math.isfinite(multiplier) else 1.0,
            consecutive_429=c429,
            consecutive_ok=cok,
            recent_requests=recent,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "next_at": self.next_at,
            "cooldown_until": self.cooldown_until,
            "delay_multiplier": self.delay_multiplier,
            "consecutive_429": self.consecutive_429,
            "consecutive_ok": self.consecutive_ok,
            "recent_requests": self.recent_requests[-120:],
        }


def host_from_url(url: str | None) -> str | None:
    if not url:
        return None
    host = (urlsplit(url).hostname or "").strip().lower().rstrip(".")
    return host or None


def parse_retry_after(value: str | None, *, now: float | None = None) -> float | None:
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
        return max(0.0, seconds) if math.isfinite(seconds) else None
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(raw)
        if target.tzinfo is None:
            target = target.replace(tzinfo=UTC)
        ref = now if now is not None else time.time()
        delta = target.timestamp() - ref
        return max(0.0, delta) if math.isfinite(delta) else None
    except (TypeError, ValueError, OverflowError):
        return None


class PacingController:
    """Persistent pacing, rolling RPM cap, and adaptive AIMD backoff over ObjectStore."""

    def __init__(
        self,
        store: ObjectStore,
        settings: Settings,
        *,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.settings = settings
        self.rng = rng or random.Random()
        self.clock = clock

    @staticmethod
    def source_key(source_id: UUID) -> str:
        return f"jobs/pacing/{source_id}.json"

    @staticmethod
    def host_key(host: str) -> str:
        safe = _SAFE_HOST_RE.sub("_", host.strip().lower())
        return f"jobs/pacing/hosts/{safe}.json"

    def load_state(self, key: str) -> PacingState:
        if not self.store.exists(key):
            return PacingState()
        try:
            return PacingState.from_dict(json.loads(self.store.get(key)))
        except (ValueError, TypeError, UnicodeDecodeError):
            return PacingState()

    def save_state(self, key: str, state: PacingState) -> None:
        self.store.put(key, json.dumps(state.to_dict()).encode())

    def pace_interval(
        self, mode: str, requests_per_second: float, *, multiplier: float = 1.0
    ) -> float:
        minimum = 1.0 / requests_per_second
        if mode != "live":
            return minimum
        scale = max(1.0, multiplier)
        low = self.settings.crawl_min_delay_seconds * scale
        high = max(low, self.settings.crawl_max_delay_seconds * scale)
        return max(minimum, self.rng.uniform(low, high))

    def _window_ready_at(self, state: PacingState, now: float, effective_rpm: int) -> float:
        if effective_rpm <= 0:
            return 0.0
        cutoff = now - 60.0
        state.recent_requests = [ts for ts in state.recent_requests if ts > cutoff]
        if len(state.recent_requests) < effective_rpm:
            return 0.0
        oldest_in_cap = state.recent_requests[-effective_rpm]
        return oldest_in_cap + 60.0

    def effective_rpm(self, multiplier: float) -> int:
        cap = self.settings.crawl_max_requests_per_minute
        if cap <= 0:
            return 0
        if multiplier <= 1.0:
            return cap
        return max(2, int(cap / multiplier))

    def reserve_slot(
        self,
        source_id: UUID,
        *,
        mode: str,
        requests_per_second: float,
        host: str | None = None,
        defer_threshold: float | None = None,
    ) -> float:
        now = self.clock()
        threshold = (
            self.settings.crawl_defer_cooldown_threshold_seconds
            if defer_threshold is None
            else defer_threshold
        )
        s_key = self.source_key(source_id)
        s_state = self.load_state(s_key)
        h_key = self.host_key(host) if host else None
        h_state = self.load_state(h_key) if h_key else None

        cooldown_until = max(s_state.cooldown_until, h_state.cooldown_until if h_state else 0.0)
        if cooldown_until > now and (cooldown_until - now) > threshold:
            raise CooldownDeferred(cooldown_until, host=host)

        multiplier = max(s_state.delay_multiplier, h_state.delay_multiplier if h_state else 1.0)
        window_at = 0.0
        if mode == "live":
            rpm = self.effective_rpm(multiplier)
            window_at = max(
                self._window_ready_at(s_state, now, rpm),
                self._window_ready_at(h_state, now, rpm) if h_state else 0.0,
            )

        scheduled_at = max(
            now,
            s_state.next_at,
            h_state.next_at if h_state else 0.0,
            cooldown_until,
            window_at,
        )
        wait = max(0.0, scheduled_at - now)
        if wait > threshold and threshold > 0:
            raise CooldownDeferred(scheduled_at, host=host)

        interval = self.pace_interval(mode, requests_per_second, multiplier=multiplier)
        next_at = scheduled_at + interval
        s_state.next_at = next_at
        if mode == "live":
            s_state.recent_requests.append(scheduled_at)
        self.save_state(s_key, s_state)

        if h_key and h_state is not None:
            h_state.next_at = next_at
            if mode == "live":
                h_state.recent_requests.append(scheduled_at)
            self.save_state(h_key, h_state)
        return wait

    def _apply_rate_limit(self, state: PacingState, wait: float, now: float) -> None:
        state.consecutive_429 += 1
        state.consecutive_ok = 0
        state.delay_multiplier = min(
            self.settings.crawl_adaptive_max_multiplier,
            max(1.0, state.delay_multiplier) * self.settings.crawl_adaptive_backoff_factor,
        )
        # First 429 uses configured range (60-180s); consecutive 429s escalate up to 4x.
        scale = min(4.0, float(2 ** min(state.consecutive_429 - 1, 2)))
        scaled_wait = wait * scale
        if scale > 1.0:
            cap = max(self.settings.crawl_rate_limit_cooldown_max_seconds * 4.0, 720.0)
            scaled_wait = min(cap, scaled_wait)
        candidate = now + scaled_wait
        state.cooldown_until = max(state.cooldown_until, candidate)
        state.next_at = max(state.next_at, state.cooldown_until)

    def record_rate_limit(
        self,
        source_id: UUID,
        retry_after: str | None = None,
        *,
        host: str | None = None,
    ) -> float:
        now = self.clock()
        low = self.settings.crawl_rate_limit_cooldown_min_seconds
        high = max(low, self.settings.crawl_rate_limit_cooldown_max_seconds)
        base_wait = self.rng.uniform(low, high)
        parsed = parse_retry_after(retry_after, now=now)

        s_key = self.source_key(source_id)
        s_state = self.load_state(s_key)
        self._apply_rate_limit(s_state, base_wait, now)
        if parsed is not None:
            s_state.cooldown_until = max(s_state.cooldown_until, now + parsed)
            s_state.next_at = max(s_state.next_at, s_state.cooldown_until)
        self.save_state(s_key, s_state)

        until = s_state.cooldown_until
        if host:
            h_key = self.host_key(host)
            h_state = self.load_state(h_key)
            self._apply_rate_limit(h_state, base_wait, now)
            if parsed is not None:
                h_state.cooldown_until = max(h_state.cooldown_until, now + parsed)
                h_state.next_at = max(h_state.next_at, h_state.cooldown_until)
            self.save_state(h_key, h_state)
            until = max(until, h_state.cooldown_until)
        return until

    def _apply_success(self, state: PacingState) -> None:
        state.consecutive_429 = 0
        state.consecutive_ok += 1
        if state.consecutive_ok >= self.settings.crawl_adaptive_decay_successes:
            state.delay_multiplier = max(1.0, round(state.delay_multiplier * 0.8, 3))
            state.consecutive_ok = 0

    def record_success(self, source_id: UUID, *, hosts: Iterable[str] = ()) -> None:
        s_key = self.source_key(source_id)
        s_state = self.load_state(s_key)
        self._apply_success(s_state)
        self.save_state(s_key, s_state)
        for host in dict.fromkeys(h.strip().lower() for h in hosts if h and h.strip()):
            h_key = self.host_key(host)
            h_state = self.load_state(h_key)
            self._apply_success(h_state)
            self.save_state(h_key, h_state)
