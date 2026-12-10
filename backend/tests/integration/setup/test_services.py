"""Deterministic setup integration tests; external probes use local fakes only."""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app import cli as app_cli
from app.ai.base import AIProviderError
from app.ai.budget import estimate_gemini_cost, reserve_budget
from app.core.settings import Settings, ai_live_ready
from app.models import (
    AIBudgetReservation,
    AppSetting,
    ArtworkPlan,
    ArtworkTask,
    ArtworkTaskAttempt,
    BlankRevision,
    ConceptFamily,
    CrawlRun,
    IdeaRevision,
    MarketProduct,
    ProductIdea,
    Source,
    Supplier,
    SupplierBlank,
    WorkflowRun,
    WorkflowStageJob,
    utcnow,
)
from app.schemas.ai import ProviderUsage, StructuredResult
from app.schemas.enums import (
    DataOrigin,
    ProviderProfile,
    ReservationStatus,
    RunProfile,
    StageState,
    WorkflowStatus,
)
from app.schemas.setup import AutomationScheduleV1, BudgetSettingsV1, ConnectionUpdateV1
from app.setup import doctor, runs
from app.setup.connections import (
    budget_settings,
    connection_status,
    update_budgets,
    update_connection,
)
from app.setup.errors import SetupError
from app.setup.schedule import get_schedule, put_schedule
from app.setup.service import setup_status
from app.setup.state import read_setting, save_setting
from app.setup.worker import WorkerSetupHooks
from app.workflows.scheduler import WorkflowScheduler
from tests.integration.workflows.conftest import seed_fixture_world


@pytest.fixture
def sessions(db_engine):
    return sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture
def settings(tmp_path):
    token = tmp_path / "host-token"
    token.write_text("a" * 64)
    return Settings(
        podnexus_secrets_file=tmp_path / "secrets.env",
        object_storage_path=tmp_path / "objects",
        gemini_api_key="SYNTHETIC-gemini",
        printify_api_token="SYNTHETIC-printify",
        ai_vision_model="configured-vision",
        ai_reasoning_model="configured-reasoning",
        ai_vision_provider="gemini",
        ai_reasoning_provider="gemini",
        ai_image_provider="muse",
        ai_live_enabled=True,
        ai_workflow_enabled=True,
        ai_run_budget_usd=Decimal("1"),
        ai_daily_budget_usd=Decimal("2"),
        ai_gemini_max_cost_per_call_usd=Decimal("0.1"),
        muse_max_submissions_per_run=4,
        muse_max_submissions_per_day=8,
        muse_host_token_file=token,
    )


async def test_connection_write_is_restricted_and_never_echoes(db_session, settings):
    result = await update_connection(
        db_session,
        settings,
        "gemini",
        ConnectionUpdateV1(
            secret="SYNTHETIC-new",
            settings={
                "AI_VISION_MODEL": "configured-vision",
                "AI_REASONING_MODEL": "configured-reasoning",
            },
        ),
    )
    assert result.configured and result.state == "unverified"
    assert "SYNTHETIC" not in result.model_dump_json()
    assert "SYNTHETIC-new" in settings.podnexus_secrets_file.read_text()
    assert "SYNTHETIC" not in str(list(db_session.scalars(select(AppSetting.value))))
    fresh = Settings(podnexus_secrets_file=settings.podnexus_secrets_file)
    assert fresh.gemini_api_key.get_secret_value() == "SYNTHETIC-new"
    assert fresh.ai_vision_model == "configured-vision"
    with pytest.raises(SetupError):
        await update_connection(
            db_session, settings, "gemini", ConnectionUpdateV1(settings={"DATABASE_URL": "bad"})
        )
    with pytest.raises(SetupError):
        await update_connection(db_session, settings, "printify", ConnectionUpdateV1(secret="  "))
    with pytest.raises(SetupError):
        await update_connection(
            db_session, settings, "muse", ConnectionUpdateV1(secret="SYNTHETIC-not-supported")
        )


def test_budget_write_does_not_put_keys_in_database(db_session, settings):
    body = BudgetSettingsV1(
        gemini_run_usd="0.5",
        gemini_daily_usd="2",
        gemini_max_call_usd="0.1",
        muse_max_per_run=4,
        muse_max_per_day=10,
        live_approved=True,
    )
    assert update_budgets(db_session, settings, body) == body
    assert read_setting(db_session, "live_approved") is True
    fresh = Settings(podnexus_secrets_file=settings.podnexus_secrets_file)
    assert fresh.ai_run_budget_usd == Decimal("0.5") and fresh.ai_image_provider == "muse"
    assert fresh.ai_live_enabled and fresh.ai_workflow_enabled


async def test_local_doctor_never_calls_any_provider(sessions, settings, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("local doctor called provider")

    monkeypatch.setattr(doctor, "build_providers", forbidden)
    report = await doctor.run_doctor(sessions, settings, live=False)
    assert not report.live and not report.status.can_run_pilot
    assert report.status.layra.importer == "pending"
    assert not [path for path in settings.object_storage_path.rglob("*") if path.is_file()]
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(AIBudgetReservation)) == 0


async def test_printify_probe_exactly_one_official_read_and_no_response_echo(sessions, settings):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=[{"id": 123, "title": "SYNTHETIC"}])

    result = await doctor.probe_connection(
        sessions, settings, "printify", live=True, transport=httpx.MockTransport(handler)
    )
    assert result.state == "connected"
    assert (
        len(seen) == 1 and str(seen[0].url) == "https://api.printify.com/v1/catalog/blueprints.json"
    )
    assert (
        seen[0].method == "GET" and seen[0].headers["authorization"] == "Bearer SYNTHETIC-printify"
    )
    assert "SYNTHETIC" not in result.model_dump_json()
    with sessions() as session:
        assert connection_status(session, settings, "printify").state == "connected"


@pytest.mark.parametrize("http_status", [401, 403, 429, 500])
async def test_printify_failure_is_sanitized(sessions, settings, http_status):
    result = await doctor.probe_connection(
        sessions,
        settings,
        "printify",
        live=True,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(http_status, text="SYNTHETIC-private-token")
        ),
    )
    assert result.state == "error" and "SYNTHETIC" not in result.model_dump_json()


async def test_muse_probe_checks_status_only_and_does_not_generate(sessions, settings):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"connection": "ready", "muse4ai": "running"})

    result = await doctor.probe_connection(
        sessions, settings, "muse", live=True, transport=httpx.MockTransport(handler)
    )
    assert result.state == "connected" and seen == ["/pod/status"]
    result = await doctor.probe_connection(
        sessions,
        settings,
        "muse",
        live=True,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"connection": "needs_login"})
        ),
    )
    assert result.state == "needs_login" and "BLOCKED_MUSE_AUTH" in result.detail


class FakeGemini:
    """Stands in for both configured Gemini models; records which ones were called."""

    def __init__(self, sessions, model, error=None, transient=0):
        self.sessions, self.model, self.error, self.calls = sessions, model, error, []
        self.transient = transient  # number of leading retryable 503-style failures

    async def _answer(self, request):
        self.calls.append(type(request).__name__)
        assert request.max_output_tokens == 1024
        if self.transient:
            self.transient -= 1
            raise AIProviderError("unavailable", retryable=True)
        if self.error:
            raise AIProviderError(self.error)
        with self.sessions() as session:
            assert session.scalar(
                select(AIBudgetReservation).where(
                    AIBudgetReservation.status == ReservationStatus.RESERVED,
                    AIBudgetReservation.amount_usd == Decimal("0.1"),
                )
            )
        return StructuredResult(
            parsed_json={"ok": True},
            raw_text='{"ok":true}',
            usage=ProviderUsage(input_tokens=5, output_tokens=4),
            provider="gemini",
            model=self.model,
            latency_ms=1,
            finish_reason="STOP",
        )

    analyze = _answer
    generate = _answer


async def test_gemini_probe_checks_both_models_and_reconciles(sessions, settings, monkeypatch):
    with sessions() as session, session.begin():
        save_setting(session, "live_approved", True)
    vision = FakeGemini(sessions, "configured-vision")
    reasoning = FakeGemini(sessions, "configured-reasoning")
    monkeypatch.setattr(
        doctor,
        "build_providers",
        lambda *args, **kwargs: SimpleNamespace(vision=vision, reasoning=reasoning),
    )
    result = await doctor.probe_connection(sessions, settings, "gemini", live=True)
    assert result.state == "connected"
    assert vision.calls == ["VisionRequest"] and reasoning.calls == ["StructuredRequest"]
    with sessions() as session:
        statuses = list(session.scalars(select(AIBudgetReservation.status)))
    assert statuses == [ReservationStatus.CONSUMED, ReservationStatus.CONSUMED]


@pytest.mark.parametrize(
    "code,expected",
    [
        ("output_truncated", "không đúng định dạng (configured-reasoning). [output_truncated]"),
        ("auth", "Khóa Gemini sai"),
        ("model_not_found", "Tên model không tồn tại hoặc không hỗ trợ (configured-reasoning)"),
    ],
)
async def test_gemini_probe_names_the_real_reason_and_model(
    sessions, settings, monkeypatch, code, expected
):
    with sessions() as session, session.begin():
        save_setting(session, "live_approved", True)
    monkeypatch.setattr(
        doctor,
        "build_providers",
        lambda *args, **kwargs: SimpleNamespace(
            vision=FakeGemini(sessions, "configured-vision"),
            reasoning=FakeGemini(sessions, "configured-reasoning", error=code),
        ),
    )
    result = await doctor.probe_connection(sessions, settings, "gemini", live=True)
    assert result.state == "error" and expected in result.detail
    assert "BLOCKED_NO_CREDENTIALS" not in result.detail


async def test_gemini_probe_rejects_zero_budget_before_registry(sessions, settings, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("zero budget reached provider registry")

    monkeypatch.setattr(doctor, "build_providers", forbidden)
    result = await doctor.probe_connection(
        sessions, settings.model_copy(update={"ai_run_budget_usd": Decimal(0)}), "gemini", live=True
    )
    assert result.state == "error" and "BLOCKED_BUDGET" in result.detail


async def test_gemini_timeout_keeps_uncertain_reservation(sessions, settings, monkeypatch):
    with sessions() as session, session.begin():
        save_setting(session, "live_approved", True)

    monkeypatch.setattr(
        doctor,
        "build_providers",
        lambda *args, **kwargs: SimpleNamespace(
            vision=FakeGemini(sessions, "configured-vision", error="timeout"),
            reasoning=FakeGemini(sessions, "configured-reasoning"),
        ),
    )
    result = await doctor.probe_connection(sessions, settings, "gemini", live=True)
    assert result.state == "error"
    with sessions() as session:
        assert session.scalar(select(AIBudgetReservation.status)) == ReservationStatus.UNCERTAIN


def test_offline_profile_and_idempotent_start_use_engine(db_session, settings, monkeypatch):
    seed_fixture_world(db_session, num_manifests=1)
    bodies = []
    original = runs.engine.create_run

    def create(session, body, **kwargs):
        bodies.append(body)
        return original(session, body, **kwargs)

    monkeypatch.setattr(runs.engine, "create_run", create)
    first = runs.start_run(
        db_session, settings, profile="offline", actor="test", idempotency_key="SYNTHETIC-once"
    )
    second = runs.start_run(
        db_session, settings, profile="offline", actor="test", idempotency_key="SYNTHETIC-once"
    )
    assert first.id == second.id and len(bodies) == 1
    assert bodies[0].profile == RunProfile.OFFLINE and bodies[0].provider_profile == "mock"
    assert bodies[0].pipeline == "layer_first" and bodies[0].max_muse_submissions == 4
    assert bodies[0].max_cost_usd == 0


def test_live_profile_never_falls_back(db_session, settings):
    with pytest.raises(SetupError) as caught:
        runs.start_run(
            db_session,
            settings.model_copy(update={"gemini_api_key": None}),
            profile="pilot",
            actor="test",
            idempotency_key=None,
        )
    assert caught.value.error.code == "BLOCKED_NO_CREDENTIALS"
    assert db_session.scalar(select(func.count()).select_from(WorkflowRun)) == 0


def test_resume_preserves_success_and_ambiguous(db_session, settings):
    seed_fixture_world(db_session, num_manifests=1)
    run = runs.start_run(
        db_session, settings, profile="offline", actor="test", idempotency_key=None
    )
    first = db_session.scalar(select(WorkflowStageJob).where(WorkflowStageJob.run_id == run.id))
    first.state = StageState.FAILED
    first.last_error = {"code": "transient", "retryable": True}
    run.status = WorkflowStatus.FAILED
    result = runs.resume_run(db_session, run.id, actor="test")
    assert result.status == WorkflowStatus.RUNNING and first.state == StageState.QUEUED
    first.state = StageState.AMBIGUOUS
    run.status = WorkflowStatus.BLOCKED
    with pytest.raises(SetupError) as caught:
        runs.resume_run(db_session, run.id, actor="test")
    assert caught.value.status == 409 and first.state == StageState.AMBIGUOUS
    first.state = StageState.SUCCEEDED
    run.status = WorkflowStatus.SUCCEEDED
    with pytest.raises(SetupError):
        runs.resume_run(db_session, run.id, actor="test")
    assert first.state == StageState.SUCCEEDED


def test_schedule_validation_gate_and_persistence(db_session):
    default = get_schedule(db_session)
    assert not default.enabled and default.cron == "0 2 * * *" and default.profile == "daily"
    with pytest.raises(SetupError):
        put_schedule(db_session, default.model_copy(update={"enabled": True}), actor="test")
    save_setting(db_session, "live_pilot_passed", True)
    saved = put_schedule(db_session, default.model_copy(update={"enabled": True}), actor="test")
    assert get_schedule(db_session) == saved
    with pytest.raises(SetupError):
        put_schedule(db_session, default.model_copy(update={"timezone": "bad/zone"}), actor="test")


def test_scheduler_persisted_slot_and_missed_slot(sessions, settings, monkeypatch):
    now = utcnow().replace(second=0, microsecond=0)
    schedule = AutomationScheduleV1(
        enabled=True,
        profile="daily",
        cron="* * * * *",
        timezone="UTC",
        daily_idea_target=2,
        production_quota=1,
    )
    with sessions() as session, session.begin():
        save_setting(session, "automation_schedule", schedule.model_dump(mode="json"))
        save_setting(session, "live_pilot_passed", True)
    calls = []

    def start(session, cfg, **kwargs):
        calls.append(kwargs)
        assert cfg.daily_idea_target == 2
        row = WorkflowRun(
            mode="fixture",
            provider_profile="mock",
            status="queued",
            data_origin="fixture",
            params={},
            counters={},
            budget_usd=0,
            requested_by="test",
            idempotency_key=kwargs["idempotency_key"],
        )
        session.add(row)
        session.flush()
        return row

    monkeypatch.setattr("app.workflows.scheduler.start_run", start)
    scheduler = WorkflowScheduler(sessions, settings=settings, clock=lambda: now)
    assert scheduler.tick() is not None and scheduler.tick() is None and len(calls) == 1
    with sessions() as session, session.begin():
        schedule.cron = "0 2 * * *"
        save_setting(session, "automation_schedule", schedule.model_dump(mode="json"))
    late = now.replace(hour=8, minute=0)
    assert WorkflowScheduler(sessions, settings=settings, clock=lambda: late).tick() is None


def test_worker_hooks_throttle_and_readiness_staleness(sessions, settings, monkeypatch):
    calls = []
    monkeypatch.setattr(WorkflowScheduler, "tick", lambda self: calls.append("tick"))
    clock = [0.0]
    hooks = WorkerSetupHooks(clock=lambda: clock[0])
    hooks.tick(sessions, settings, "SYNTHETIC-worker")
    with sessions() as session:
        at = session.get(AppSetting, "worker_heartbeat").updated_at
        assert next(r for r in setup_status(session, settings).readiness if r.key == "worker").ok
    for i in range(1, 15):
        clock[0] = float(i)
        hooks.tick(sessions, settings, "SYNTHETIC-worker")
    with sessions() as session:
        assert session.get(AppSetting, "worker_heartbeat").updated_at == at
    clock[0] = 30
    hooks.tick(sessions, settings, "SYNTHETIC-worker")
    assert len(calls) == 2
    with sessions() as session, session.begin():
        save_setting(
            session,
            "worker_heartbeat",
            {"owner": "old", "at": (utcnow() - timedelta(seconds=61)).isoformat()},
        )
        assert (
            next(r for r in setup_status(session, settings).readiness if r.key == "worker").ok
            is False
        )


def _live_product(session):
    source = session.scalars(select(Source).where(Source.domain == "pawfecthouse.com")).one()
    session.add(
        MarketProduct(
            source_id=source.id,
            external_product_id="live-1",
            canonical_url="https://pawfecthouse.com/products/live-1",
            source_url="https://pawfecthouse.com/products/live-1",
            title="Live product",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
    )
    session.flush()


def _live_crawl(session):
    source = session.scalars(select(Source).where(Source.domain == "pawfecthouse.com")).one()
    session.add(
        CrawlRun(
            source_id=source.id,
            levels=["discovery"],
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            mode="live",
        )
    )
    session.flush()


def _counts(session):
    return tuple(
        session.scalar(select(func.count()).select_from(m))
        for m in (WorkflowRun, MarketProduct, CrawlRun, Source)
    )


@pytest.mark.parametrize("live", [_live_product, _live_crawl])
def test_offline_refuses_live_data_and_writes_nothing(db_session, settings, live):
    seed_fixture_world(db_session, num_manifests=1)
    live(db_session)
    before = _counts(db_session)
    with pytest.raises(SetupError) as caught:
        runs.start_run(db_session, settings, profile="offline", actor="test", idempotency_key=None)
    assert caught.value.error.code == "BLOCKED_SOURCE_PERMISSION"
    with pytest.raises(SetupError) as caught:
        app_cli.seed_offline(
            lambda: Session(bind=db_session.get_bind(), join_transaction_mode="create_savepoint"),
            settings=settings,
        )
    assert caught.value.error.code == "BLOCKED_SOURCE_PERMISSION"
    assert _counts(db_session) == before
    item = next(
        r for r in setup_status(db_session, settings).readiness if r.key == "offline_isolation"
    )
    assert item.ok is False and "live" in item.message


def test_readiness_offline_isolation_ok_on_fixture_only(db_session, settings):
    seed_fixture_world(db_session, num_manifests=1)
    items = {r.key: r for r in setup_status(db_session, settings).readiness}
    assert items["offline_isolation"].ok is True


def test_pilot_refuses_fixture_origin_market_data(db_session, settings):
    seed_fixture_world(db_session, num_manifests=1)
    save_setting(db_session, "live_approved", True)
    with pytest.raises(SetupError) as caught:
        runs.start_run(db_session, settings, profile="pilot", actor="test", idempotency_key=None)
    assert caught.value.error.code == "BLOCKED_SOURCE_PERMISSION"
    assert "FIXTURE" in caught.value.error.message
    assert db_session.scalar(select(func.count()).select_from(WorkflowRun)) == 0


def test_offline_seeds_fixtures_only_when_missing(db_session, settings, monkeypatch):
    calls = []
    monkeypatch.setattr(app_cli, "seed_offline", lambda factory, **kw: calls.append(kw))
    with pytest.raises(SetupError):  # nothing was really seeded by the stub
        runs.start_run(db_session, settings, profile="offline", actor="test", idempotency_key=None)
    assert len(calls) == 1
    seed_fixture_world(db_session, num_manifests=1)
    runs.start_run(db_session, settings, profile="offline", actor="test", idempotency_key=None)
    assert len(calls) == 1


def _failed_artwork_task(session, run, *, attempt, max_attempts, retryable, state="failed"):
    payload = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "docs/contracts/fixtures/ornament-plan.example.json"
        ).read_text(encoding="utf-8")
    )
    family = ConceptFamily(
        product_type="ornament",
        fingerprint=uuid4().hex * 2,
        label="SYNTHETIC",
        data_origin="fixture",
    )
    session.add(family)
    session.flush()
    idea = ProductIdea(
        concept_family_id=family.id,
        fingerprint=uuid4().hex * 2,
        pipeline_status="draft",
        data_origin="fixture",
        workflow_run_id=run.id,
    )
    session.add(idea)
    session.flush()
    supplier = Supplier(
        code=uuid4().hex[:10], name="RESUME", approval_status="candidate", data_origin="fixture"
    )
    session.add(supplier)
    session.flush()
    blank = SupplierBlank(supplier_id=supplier.id, sku="RESUME", variant_key="fixture")
    session.add(blank)
    session.flush()
    revision = BlankRevision(
        blank_id=blank.id,
        revision=1,
        spec={},
        market="US",
        approval_status="candidate",
        availability="unknown",
        content_hash="c" * 64,
        data_origin="fixture",
        effective_at=utcnow(),
    )
    session.add(revision)
    session.flush()
    ir = IdeaRevision(
        idea_id=idea.id,
        revision=1,
        spec={},
        spec_hash="d" * 64,
        blank_revision_id=revision.id,
        validation_status="needs_review",
        validation={},
        provider="mock",
        prompt_version="fixture",
        created_by="SYNTHETIC",
    )
    session.add(ir)
    session.flush()
    plan = ArtworkPlan(
        idea_revision_id=ir.id,
        blank_revision_id=revision.id,
        revision=1,
        plan=payload,
        plan_hash="e" * 64,
        status="executable",
        workflow_run_id=run.id,
    )
    session.add(plan)
    session.flush()
    task = ArtworkTask(
        plan_id=plan.id,
        task_key="t1",
        operation="cpu",
        provider="cpu",
        depends_on=[],
        spec={},
        request_hash="f" * 64,
        state=state,
        attempt=attempt,
        max_attempts=max_attempts,
        root_task_key="t1",
    )
    session.add(task)
    session.flush()
    session.add(
        ArtworkTaskAttempt(
            task_id=task.id,
            attempt=attempt,
            state=state,
            request_hash="f" * 64,
            error={"code": "x", "retryable": retryable},
        )
    )
    session.flush()
    return task


def _resume_env(db_session, settings, monkeypatch):
    seed_fixture_world(db_session, num_manifests=1)
    run = runs.start_run(
        db_session, settings, profile="offline", actor="test", idempotency_key=None
    )
    run.status = WorkflowStatus.FAILED
    for job in db_session.scalars(
        select(WorkflowStageJob).where(WorkflowStageJob.run_id == run.id)
    ):
        job.state = StageState.SUCCEEDED
    retried = []

    def fake_retry(session, plan_id, key, **kwargs):
        task = session.scalar(select(ArtworkTask).where(ArtworkTask.task_key == key))
        task.state, task.attempt = "failed", task.attempt + 1  # models the next failed attempt
        session.add(
            ArtworkTaskAttempt(
                task_id=task.id,
                attempt=task.attempt,
                state="failed",
                request_hash="f" * 64,
                error={"code": "x", "retryable": True},
            )
        )
        retried.append(key)

    monkeypatch.setattr("app.artwork.executor.retry_task", fake_retry)
    return run, retried


def test_resume_grants_exactly_one_extra_attempt(db_session, settings, monkeypatch):
    run, retried = _resume_env(db_session, settings, monkeypatch)
    _failed_artwork_task(db_session, run, attempt=2, max_attempts=2, retryable=True)
    runs.resume_run(db_session, run.id, actor="test")
    assert retried == ["t1"]
    with pytest.raises(SetupError) as caught:
        runs.resume_run(db_session, run.id, actor="test")
    assert caught.value.error.code == "nothing_to_resume" and retried == ["t1"]


def test_resume_skips_non_retryable_and_ambiguous(db_session, settings, monkeypatch):
    run, retried = _resume_env(db_session, settings, monkeypatch)
    _failed_artwork_task(db_session, run, attempt=1, max_attempts=2, retryable=False)
    with pytest.raises(SetupError):
        runs.resume_run(db_session, run.id, actor="test")
    ambiguous = _failed_artwork_task(
        db_session, run, attempt=1, max_attempts=2, retryable=True, state="ambiguous"
    )
    with pytest.raises(SetupError):
        runs.resume_run(db_session, run.id, actor="test")
    assert retried == [] and ambiguous.state == "ambiguous"


async def test_saving_gemini_approves_live_without_spending_caps(db_session, tmp_path):
    bare = Settings(podnexus_secrets_file=tmp_path / "bare.env")
    await update_connection(
        db_session,
        bare,
        "gemini",
        ConnectionUpdateV1(
            secret="SYNTHETIC-key",
            settings={"AI_VISION_MODEL": "vision-x", "AI_REASONING_MODEL": "reasoning-x"},
        ),
    )
    fresh = Settings(podnexus_secrets_file=bare.podnexus_secrets_file)
    assert fresh.ai_live_enabled and fresh.ai_workflow_enabled and fresh.ai_budget_unlimited
    assert ai_live_ready(fresh) == (True, [])
    assert read_setting(db_session, "live_approved", False) is True
    budget = budget_settings(db_session, fresh)
    assert budget.live_approved and budget.muse_max_per_run == 400


def test_unlimited_gemini_reservations_ignore_daily_and_run_caps(db_session, tmp_path):
    capped = Settings(
        podnexus_secrets_file=tmp_path / "none.env",
        ai_budget_unlimited=True,
        ai_daily_budget_usd=Decimal("1"),
        ai_run_budget_usd=Decimal("1"),
    )
    for _ in range(3):
        row = reserve_budget(
            db_session,
            settings=capped,
            profile=ProviderProfile.CONFIGURED,
            amount_usd=Decimal("100"),
        )
        assert row.amount_usd == Decimal("100")  # still recorded for visibility
    assert estimate_gemini_cost(capped, ProviderProfile.CONFIGURED) == Decimal(0)
    with pytest.raises(AIProviderError):
        reserve_budget(
            db_session,
            settings=Settings(
                podnexus_secrets_file=tmp_path / "none.env",
                ai_daily_budget_usd=Decimal("1"),
                ai_run_budget_usd=Decimal("1"),
            ),
            profile=ProviderProfile.CONFIGURED,
            amount_usd=Decimal("100"),
        )


async def test_gemini_probe_retries_transient_503_then_connects(sessions, settings, monkeypatch):
    with sessions() as session, session.begin():
        save_setting(session, "live_approved", True)
    waits = []

    async def no_wait(seconds):
        waits.append(seconds)

    monkeypatch.setattr(doctor, "probe_sleep", no_wait)
    reasoning = FakeGemini(sessions, "configured-reasoning", transient=2)
    monkeypatch.setattr(
        doctor,
        "build_providers",
        lambda *args, **kwargs: SimpleNamespace(
            vision=FakeGemini(sessions, "configured-vision"), reasoning=reasoning
        ),
    )
    result = await doctor.probe_connection(sessions, settings, "gemini", live=True)
    assert result.state == "connected" and len(reasoning.calls) == 3 and waits == [2.0, 4.0]


async def test_gemini_probe_reports_overload_not_missing_model(sessions, settings, monkeypatch):
    with sessions() as session, session.begin():
        save_setting(session, "live_approved", True)

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(doctor, "probe_sleep", no_wait)
    reasoning = FakeGemini(sessions, "configured-reasoning", transient=5)
    monkeypatch.setattr(
        doctor,
        "build_providers",
        lambda *args, **kwargs: SimpleNamespace(
            vision=FakeGemini(sessions, "configured-vision"), reasoning=reasoning
        ),
    )
    result = await doctor.probe_connection(sessions, settings, "gemini", live=True)
    assert result.state == "error" and "quá tải tạm thời" in result.detail
    assert "không tồn tại" not in result.detail and len(reasoning.calls) == 3


async def test_gemini_probe_does_not_retry_unknown_model(sessions, settings, monkeypatch):
    with sessions() as session, session.begin():
        save_setting(session, "live_approved", True)
    reasoning = FakeGemini(sessions, "configured-reasoning", error="model_not_found")
    monkeypatch.setattr(
        doctor,
        "build_providers",
        lambda *args, **kwargs: SimpleNamespace(
            vision=FakeGemini(sessions, "configured-vision"), reasoning=reasoning
        ),
    )
    result = await doctor.probe_connection(sessions, settings, "gemini", live=True)
    assert "không tồn tại" in result.detail and len(reasoning.calls) == 1


def test_offline_isolation_does_not_block_the_pilot(db_session, settings):
    seed_fixture_world(db_session, num_manifests=1)
    _live_product(db_session)
    status = setup_status(db_session, settings)
    items = {r.key: r for r in status.readiness}
    assert items["offline_isolation"].ok is False
    blockers = [r.key for r in status.readiness if r.ok is not True]
    assert "offline_isolation" in blockers
    assert not (status.run_disabled_reason or "").startswith("offline_isolation")
    assert "offline_isolation" not in (status.run_disabled_reason or "")
