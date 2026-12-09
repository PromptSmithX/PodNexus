from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from structlog.testing import capture_logs

from app.core.settings import Settings, get_settings
from app.jobs import service
from app.jobs.scheduler import Scheduler, prev_scheduled_instant
from app.models import CrawlRun, Source
from app.schemas.api import CrawlRunCreate
from app.schemas.enums import AccessStatus, RunState

pytestmark = pytest.mark.database


def _approved_source(
    *,
    domain: str = "sched.example",
    schedule: str | None = "0 6 * * *",
    timezone: str = "Asia/Ho_Chi_Minh",
    access_status: AccessStatus = AccessStatus.APPROVED,
) -> Source:
    return Source(
        domain=domain,
        access_status=access_status,
        permission_ref="PERM-1",
        approved_by="admin@example",
        expires_at=datetime(2035, 1, 1, tzinfo=UTC),
        permission_scope={"levels": ["discovery", "detail"]},
        rate_limit={"requests_per_second": 1.0, "max_requests_per_run": 10},
        config={
            "seed_collection_urls": [f"https://{domain}/collections/all"],
            "allowed_hosts": [domain],
            "schedule": schedule,
            "timezone": timezone,
        },
    )


def _sessions(db_session):
    return sessionmaker(
        bind=db_session.bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


@pytest.fixture
def live_enabled(monkeypatch):
    monkeypatch.setenv("CRAWL_LIVE_ENABLED", "true")
    get_settings.cache_clear()
    yield
    monkeypatch.delenv("CRAWL_LIVE_ENABLED", raising=False)
    get_settings.cache_clear()


def test_timezone_conversion_asia_hcm():
    # 06:00 Asia/Ho_Chi_Minh (UTC+7) == 23:00 UTC previous day
    before = datetime(2026, 12, 8, 22, 59, 59, tzinfo=UTC)
    exact = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    after = datetime(2026, 12, 8, 23, 5, 0, tzinfo=UTC)

    assert prev_scheduled_instant("0 6 * * *", "Asia/Ho_Chi_Minh", before) == datetime(
        2026, 12, 7, 23, 0, 0, tzinfo=UTC
    )
    assert prev_scheduled_instant("0 6 * * *", "Asia/Ho_Chi_Minh", exact) == datetime(
        2026, 12, 8, 23, 0, 0, tzinfo=UTC
    )
    assert prev_scheduled_instant("0 6 * * *", "Asia/Ho_Chi_Minh", after) == datetime(
        2026, 12, 8, 23, 0, 0, tzinfo=UTC
    )


@pytest.mark.asyncio
async def test_disabled_scheduler_does_nothing(db_session):
    source = _approved_source()
    db_session.add(source)
    db_session.flush()

    now = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    scheduler = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=False, crawl_live_enabled=True),
        clock=lambda: now,
    )

    with capture_logs() as logs:
        created = scheduler.tick()
        await scheduler.run(once=False)

    assert created == []
    assert db_session.scalars(select(CrawlRun)).all() == []
    assert any(entry.get("event") == "scheduler_disabled" for entry in logs)


def test_unapproved_or_live_disabled_skips_and_logs_blocked(db_session):
    pending_source = _approved_source(domain="pending.example", access_status=AccessStatus.PENDING)
    db_session.add(pending_source)
    db_session.flush()

    now = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    scheduler = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=True, crawl_live_enabled=True),
        clock=lambda: now,
    )

    with capture_logs() as logs:
        created = scheduler.tick()

    assert created == []
    assert db_session.scalars(select(CrawlRun)).all() == []
    assert any(entry.get("event") == "blocked: source not approved" for entry in logs)

    # Approved source when global crawl_live_enabled=False also skips and logs blocked
    approved_source = _approved_source(domain="approved.example", access_status=AccessStatus.APPROVED)
    db_session.add(approved_source)
    db_session.flush()

    scheduler_no_live = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=True, crawl_live_enabled=False),
        clock=lambda: now,
    )
    with capture_logs() as logs2:
        created2 = scheduler_no_live.tick()

    assert created2 == []
    assert any(entry.get("event") == "blocked: source not approved" for entry in logs2)


def test_due_tick_creates_one_run_and_is_idempotent(db_session, live_enabled):
    source = _approved_source()
    db_session.add(source)
    db_session.flush()

    current_time = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    scheduler = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=True, crawl_live_enabled=True),
        clock=lambda: current_time,
    )

    first = scheduler.tick()
    assert len(first) == 1

    runs = db_session.scalars(select(CrawlRun).where(CrawlRun.source_id == source.id)).all()
    assert len(runs) == 1
    assert runs[0].trigger == "schedule"
    assert runs[0].mode == "live"
    assert runs[0].status == RunState.QUEUED
    assert runs[0].created_at == current_time

    # Second tick at same instant does not duplicate
    second = scheduler.tick()
    assert second == []

    # Tick 5 minutes later (still before next 06:00 ICT) does not duplicate
    current_time = current_time + timedelta(minutes=5)
    third = scheduler.tick()
    assert third == []

    # Mark first run finished so the next day's tick is not blocked by an active run
    runs[0].status = RunState.SUCCEEDED
    db_session.flush()

    # Next day at 06:00 ICT (23:00 UTC) creates a new scheduled run
    current_time = datetime(2026, 12, 9, 23, 0, 0, tzinfo=UTC)
    fourth = scheduler.tick()
    assert len(fourth) == 1
    all_runs = db_session.scalars(select(CrawlRun).where(CrawlRun.source_id == source.id)).all()
    assert len(all_runs) == 2


def test_due_tick_respects_timezone_boundary(db_session, live_enabled):
    source = _approved_source(schedule="0 6 * * *", timezone="Asia/Ho_Chi_Minh")
    db_session.add(source)
    db_session.flush()

    # Seed a prior scheduled run at 2026-12-07 23:00 UTC (2026-12-08 06:00 ICT)
    prior_time = datetime(2026, 12, 7, 23, 0, 0, tzinfo=UTC)
    prior_run = service.create_run(
        db_session,
        CrawlRunCreate(source_id=source.id, mode="live"),
        actor="scheduler",
    )
    prior_run.trigger = "schedule"
    prior_run.created_at = prior_time
    prior_run.status = RunState.SUCCEEDED
    db_session.flush()

    # At 22:59:59 UTC (05:59:59 ICT), 06:00 ICT has not arrived yet -> no new run
    current_time = datetime(2026, 12, 8, 22, 59, 59, tzinfo=UTC)
    scheduler = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=True, crawl_live_enabled=True),
        clock=lambda: current_time,
    )
    assert scheduler.tick() == []

    # At 23:00:00 UTC (06:00:00 ICT), due -> creates run
    current_time = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    created = scheduler.tick()
    assert len(created) == 1


def test_active_run_conflict_skips(db_session, live_enabled):
    source = _approved_source()
    db_session.add(source)
    db_session.flush()

    # Existing manual active run
    service.create_run(
        db_session,
        CrawlRunCreate(source_id=source.id, mode="live"),
        actor="admin",
    )
    db_session.flush()

    now = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    scheduler = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=True, crawl_live_enabled=True),
        clock=lambda: now,
    )

    with capture_logs() as logs:
        created = scheduler.tick()

    assert created == []
    assert any(entry.get("event") == "schedule_skipped_conflict" for entry in logs)


def test_invalid_schedule_skips_gracefully(db_session, live_enabled):
    bad_source = _approved_source(domain="bad.example", schedule="not-a-cron")
    good_source = _approved_source(domain="good.example", schedule="0 6 * * *")
    db_session.add_all([bad_source, good_source])
    db_session.flush()

    now = datetime(2026, 12, 8, 23, 0, 0, tzinfo=UTC)
    scheduler = Scheduler(
        _sessions(db_session),
        settings=Settings(crawl_scheduler_enabled=True, crawl_live_enabled=True),
        clock=lambda: now,
    )

    with capture_logs() as logs:
        created = scheduler.tick()

    assert len(created) == 1
    assert any(entry.get("event") == "schedule_invalid" for entry in logs)
