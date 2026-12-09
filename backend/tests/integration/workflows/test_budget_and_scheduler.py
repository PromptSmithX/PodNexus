"""Integration tests for AI budget caps, concurrency race, and workflow scheduler."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.ai.base import AIProviderError
from app.ai.budget import (
    _advisory_lock_key,
    compute_gemini_cost,
    day_scope_key,
    mark_reservation_uncertain,
    reconcile_reservation,
    release_reservation,
    reserve_budget,
)
from app.core.settings import Settings
from app.models import AIBudgetReservation, WorkflowRun
from app.schemas.ai import ProviderUsage
from app.schemas.enums import CostStatus, ProviderProfile, ReservationStatus
from app.workflows.scheduler import WorkflowScheduler

from .conftest import seed_fixture_world


def _budget_settings(tmp_path: Path, *, daily: str = "1.00", run_cap: str = "0.50") -> Settings:
    return Settings(
        object_storage_path=tmp_path / "objects",
        ai_daily_budget_usd=Decimal(daily),
        ai_run_budget_usd=Decimal(run_cap),
        ai_gemini_max_cost_per_call_usd=Decimal("0.30"),
        ai_gemini_price_input_per_mtok_usd=Decimal("0.50"),
        ai_gemini_price_output_per_mtok_usd=Decimal("1.50"),
    )


def test_budget_caps_release_reconcile_and_uncertain(pg_sessions, tmp_path: Path):
    settings = _budget_settings(tmp_path, daily="0.70", run_cap="0.50")
    now = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    assert day_scope_key(settings, now) == "day:2026-12-10"
    assert _advisory_lock_key("day:2026-12-10") != _advisory_lock_key("day:2026-12-11")

    with pg_sessions() as session, session.begin():
        r1 = reserve_budget(
            session,
            settings=settings,
            profile=ProviderProfile.CONFIGURED,
            amount_usd=Decimal("0.30"),
            now=now,
        )
        r2 = reserve_budget(
            session,
            settings=settings,
            profile=ProviderProfile.CONFIGURED,
            amount_usd=Decimal("0.30"),
            now=now,
        )
        # 0.30 + 0.30 + 0.30 = 0.90 > 0.70 daily cap -> budget_exceeded
        with pytest.raises(AIProviderError) as exc_info:
            reserve_budget(
                session,
                settings=settings,
                profile=ProviderProfile.CONFIGURED,
                amount_usd=Decimal("0.30"),
                now=now,
            )
        assert exc_info.value.code == "budget_exceeded"

        # Release r2 -> frees 0.30, reconcile r1 to actual 0.05 -> total is 0.05
        release_reservation(session, r2.id, now=now)
        reconcile_reservation(session, r1.id, actual_usd=Decimal("0.05"), now=now)
        r3 = reserve_budget(
            session,
            settings=settings,
            profile=ProviderProfile.CONFIGURED,
            amount_usd=Decimal("0.30"),
            now=now,
        )
        mark_reservation_uncertain(session, r3.id, now=now)
        assert session.get(AIBudgetReservation, r3.id).status == ReservationStatus.UNCERTAIN

    cost, status = compute_gemini_cost(
        settings,
        ProviderUsage(input_tokens=1000, output_tokens=2000),
        ProviderProfile.CONFIGURED,
    )
    assert status == CostStatus.ESTIMATED
    assert cost is not None and cost > 0


def test_budget_concurrent_race(pg_sessions, tmp_path: Path):
    # Daily cap 0.50, each call reserves 0.30 -> only 1 of 2 concurrent callers can succeed.
    settings = _budget_settings(tmp_path, daily="0.50", run_cap="0.50")
    now = datetime(2026, 12, 10, 11, 0, tzinfo=UTC)

    def attempt_reserve() -> str:
        with pg_sessions() as session, session.begin():
            try:
                reserve_budget(
                    session,
                    settings=settings,
                    profile=ProviderProfile.CONFIGURED,
                    amount_usd=Decimal("0.30"),
                    now=now,
                )
                return "ok"
            except AIProviderError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(attempt_reserve)
        f2 = pool.submit(attempt_reserve)
        results = sorted([f1.result(), f2.result()])

    assert results == ["budget_exceeded", "ok"]


def test_scheduler_unique_window_prevents_duplicates(pg_sessions, tmp_path: Path):
    with pg_sessions() as session, session.begin():
        seed_fixture_world(session, num_manifests=1)

    settings = Settings(
        object_storage_path=tmp_path / "objects",
        workflow_scheduler_enabled=True,
        workflow_schedule_cron="0 2 * * *",
        app_timezone="Asia/Ho_Chi_Minh",
    )
    fixed_now = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
    scheduler = WorkflowScheduler(pg_sessions, settings=settings, clock=lambda: fixed_now)

    first = scheduler.tick()
    second = scheduler.tick()
    assert first is not None
    assert second is None

    with pg_sessions() as session:
        assert session.scalar(select(func.count()).select_from(WorkflowRun)) == 1
