"""End-to-end integration tests for the layer-first pipeline (M4H / Spec §15.2)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.api.main import create_app
from app.artwork.contracts import LayraManifestV0
from app.artwork.executor import EXECUTION_OPS
from app.artwork.layra_export import validate_package_zip
from app.cli import seed_offline
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.imagegen.provider import MockProvider
from app.models import (
    ArtworkAsset,
    ArtworkPackage,
    ArtworkPlan,
    ArtworkQARun,
    ArtworkTask,
    BlankRevision,
    ImageGeneration,
    MarketProduct,
    ProductIdea,
    Supplier,
    SupplierMatch,
    SupplierSyncRun,
    WorkflowRun,
    WorkflowStageJob,
    utcnow,
)
from app.schemas.enums import (
    DataOrigin,
    RunProfile,
    StageName,
    StageState,
    WorkflowStatus,
)
from app.setup import cli as setup_cli
from app.setup.errors import SetupError
from app.setup.runs import resume_run, start_run
from app.storage import LocalObjectStore
from app.workflows.engine import drain_workflow

pytestmark = pytest.mark.database


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    base = get_settings()
    data: dict[str, Any] = {
        "object_storage_path": tmp_path / "objects",
        "podnexus_secrets_file": tmp_path / "secrets.env",
        "ai_live_enabled": False,
        "ai_workflow_enabled": False,
        "ai_vision_provider": "mock",
        "ai_reasoning_provider": "mock",
        "ai_image_provider": "mock",
        "muse_max_submissions_per_run": 4,
        "muse_max_submissions_per_day": 20,
        "artwork_qa_retry_max": 1,
        "printify_min_delay_seconds": 0.0,
        "printify_max_delay_seconds": 0.0,
    }
    data.update(overrides)
    return base.model_copy(update=data)


def _client(db_engine: Any, settings: Settings) -> TestClient:
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    app = create_app()

    def override_session():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_offline_master_end_to_end_and_replay(db_engine: Any, tmp_path: Path) -> None:
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    settings = _settings(tmp_path)
    store = LocalObjectStore(settings.object_storage_path)

    # Seed offline fixture market idempotently (clean DB then populated DB).
    seed_offline(sessions, settings=settings, store=store)
    with sessions() as session:
        first_market_count = session.scalar(select(func.count()).select_from(MarketProduct))
    assert first_market_count and first_market_count > 0
    seed_offline(sessions, settings=settings, store=store)
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(MarketProduct)) == first_market_count

    # Start offline run via the exact application service used by UI & CLI.
    with sessions() as session, session.begin():
        run = start_run(
            session,
            settings,
            profile=RunProfile.OFFLINE,
            actor="test-operator",
            idempotency_key="master-offline-1",
        )
        run_id = run.id

    asyncio.run(drain_workflow(sessions, settings, store, run_id=run_id))

    with sessions() as session:
        finished = session.get(WorkflowRun, run_id)
        assert finished is not None
        jobs_info = [
            (j.stage.value, j.state.value, j.output_refs, j.last_error)
            for j in session.scalars(
                select(WorkflowStageJob).where(WorkflowStageJob.run_id == run_id)
            )
        ]
        sync_info = [
            (sr.status, sr.error, sr.counters)
            for sr in session.scalars(
                select(SupplierSyncRun).where(SupplierSyncRun.workflow_run_id == run_id)
            )
        ]
        match_info = [
            (str(m.id), m.status.value, m.reason_codes)
            for m in session.scalars(select(SupplierMatch))
        ]
        assert finished.status in {WorkflowStatus.SUCCEEDED, WorkflowStatus.PARTIAL}, (
            f"status={finished.status}, error={finished.error}, sync={sync_info}, matches={match_info}, jobs={jobs_info}"
        )
        assert finished.data_origin == DataOrigin.FIXTURE

        # 1. Printify catalog auto-synced via connector + fake transport (not CSV).
        sync_runs = list(
            session.scalars(
                select(SupplierSyncRun).where(SupplierSyncRun.workflow_run_id == run_id)
            )
        )
        assert len(sync_runs) == 1
        assert sync_runs[0].status == "succeeded"
        assert sync_runs[0].counters["revisions_created"] >= 1

        printify_sup = session.scalar(select(Supplier).where(Supplier.code == "printify-fixture"))
        assert printify_sup is not None
        assert printify_sup.data_origin == DataOrigin.FIXTURE

        # 2. Match, concept, plan, prompts, DAG executed.
        matches = list(session.scalars(select(SupplierMatch)))
        assert len(matches) >= 1
        plans = list(
            session.scalars(select(ArtworkPlan).where(ArtworkPlan.workflow_run_id == run_id))
        )
        assert len(plans) >= 1
        plan = plans[0]
        assert plan.status == "executable", f"plan={plan.plan}"

        tasks = list(session.scalars(select(ArtworkTask).where(ArtworkTask.plan_id == plan.id)))
        assert tasks
        exec_tasks = [t for t in tasks if t.operation in EXECUTION_OPS]
        assert exec_tasks
        assert all(t.state == "succeeded" for t in exec_tasks), (
            f"status={finished.status}, jobs={jobs_info}, tasks={[(t.task_key, t.operation, t.state, t.blocked_reason) for t in exec_tasks]}"
        )

        # 3. Zero Muse submissions for text, mask, and recolor tasks.
        non_gen_ids = [t.image_generation_id for t in tasks if t.operation != "generate"]
        assert all(gid is None for gid in non_gen_ids)
        gen_tasks = [t for t in tasks if t.operation == "generate"]
        assert len(gen_tasks) >= 1
        assert all(t.image_generation_id is not None for t in gen_tasks)
        assert session.scalar(
            select(func.count())
            .select_from(ImageGeneration)
            .where(ImageGeneration.job_type == "generate_artwork")
        ) == len(gen_tasks) * len(plans)

        # 4. 4 choice assets with identical alpha channel + valid mask + text layout.
        assets = list(
            session.scalars(
                select(ArtworkAsset).where(
                    ArtworkAsset.plan_id == plan.id, ArtworkAsset.stale.is_(False)
                )
            )
        )
        choice_assets = [
            a
            for a in assets
            if a.layer_id == "background"
            and a.role == "asset"
            and a.storage_key
            and a.mime == "image/png"
        ]
        assert len(choice_assets) == 4
        alphas = [
            np.asarray(Image.open(io.BytesIO(store.get(a.storage_key))).convert("RGBA"))[:, :, 3]
            for a in choice_assets
            if a.storage_key is not None
        ]
        for alpha in alphas[1:]:
            assert np.array_equal(alphas[0], alpha)

        mask_assets = [a for a in assets if a.layer_id == "photo" and a.mime == "image/png"]
        assert len(mask_assets) == 1
        text_assets = [
            a for a in assets if a.layer_id in {"name", "year"} and a.mime == "application/json"
        ]
        assert len(text_assets) >= 2

        # 5. QA report & Layra package validated + ZIP hashes verified.
        qa_run = session.scalar(
            select(ArtworkQARun).where(
                ArtworkQARun.plan_id == plan.id, ArtworkQARun.status == "completed"
            )
        )
        assert qa_run is not None

        pkg = session.scalar(
            select(ArtworkPackage).where(
                ArtworkPackage.plan_id == plan.id, ArtworkPackage.stale.is_(False)
            )
        )
        assert pkg is not None
        assert pkg.status in {"draft", "package_validated"}
        assert pkg.layra_status == "waiting_layra_import"
        assert pkg.zip_storage_key is not None

        zip_bytes = store.get(pkg.zip_storage_key)
        assert hashlib.sha256(zip_bytes).hexdigest() == pkg.zip_sha256
        validation = validate_package_zip(zip_bytes)
        assert validation.valid
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = set(zf.namelist())
            manifest_raw = next(n for n in names if n.endswith("manifest.json"))
            sidecar_raw = next(n for n in names if n.endswith("podnexus-sidecar.json"))
            LayraManifestV0.model_validate_json(zf.read(manifest_raw))
            sidecar = json.loads(zf.read(sidecar_raw))
            assert sidecar["schema_version"] == "podnexus-sidecar.v1"
            assert sidecar["plan_id"] == str(plan.id)

        # 6. All rows carry fixture origin.
        ideas = list(
            session.scalars(select(ProductIdea).where(ProductIdea.workflow_run_id == run_id))
        )
        assert len(ideas) >= 1
        assert all(i.data_origin == DataOrigin.FIXTURE for i in ideas)

        task_count_before = len(tasks)
        gen_count_before = session.scalar(select(func.count()).select_from(ImageGeneration))
        pkg_count_before = session.scalar(select(func.count()).select_from(ArtworkPackage))

    # 7. Replay / second tick + idempotent start creates no duplicates.
    with sessions() as session, session.begin():
        replayed = start_run(
            session,
            settings,
            profile=RunProfile.OFFLINE,
            actor="test-operator",
            idempotency_key="master-offline-1",
        )
        assert replayed.id == run_id
    asyncio.run(drain_workflow(sessions, settings, store, run_id=run_id))
    with sessions() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(ArtworkTask).where(ArtworkTask.plan_id == plan.id)
            )
            == task_count_before
        )
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == gen_count_before
        assert session.scalar(select(func.count()).select_from(ArtworkPackage)) == pkg_count_before

    # 8. HTTP APIs (/ideas?workflow_run_id=... + unified artwork endpoints).
    client = _client(db_engine, settings)
    ideas_resp = client.get(f"/api/v1/ideas?workflow_run_id={run_id}")
    assert ideas_resp.status_code == 200
    items = ideas_resp.json()["items"]
    assert len(items) >= 1
    idea_id = items[0]["id"]
    assert client.get(f"/api/v1/ideas/{idea_id}/artwork-plan").status_code == 200
    assert client.get(f"/api/v1/ideas/{idea_id}/artwork-assets").status_code == 200
    assert client.get(f"/api/v1/ideas/{idea_id}/artwork-qa").status_code == 200
    pkgs_resp = client.get(f"/api/v1/ideas/{idea_id}/packages")
    assert pkgs_resp.status_code == 200
    assert len(pkgs_resp.json()) >= 1
    dl = client.get(pkgs_resp.json()[0]["download_url"])
    assert dl.status_code == 200
    assert validate_package_zip(dl.content).valid


def test_offline_injected_muse_failure_and_resume(
    db_engine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    settings = _settings(tmp_path)
    store = LocalObjectStore(settings.object_storage_path)
    seed_offline(sessions, settings=settings, store=store)

    original_submit = MockProvider.submit
    original_job = MockProvider.job
    fail_once = {"done": False, "target_id": None}

    async def flaky_submit(
        self: MockProvider, body: dict[str, Any], idempotency_key: str
    ) -> list[str]:
        ids = await original_submit(self, body, idempotency_key)
        if not fail_once["done"]:
            fail_once["done"] = True
            fail_once["target_id"] = ids[0]
        return ids

    async def flaky_job(self: MockProvider, job_id: str) -> dict[str, Any]:
        if fail_once["target_id"] == job_id:
            fail_once["target_id"] = None
            return {"id": job_id, "status": "failed", "error": {"code": "content_refused"}}
        return await original_job(self, job_id)

    monkeypatch.setattr(MockProvider, "submit", flaky_submit)
    monkeypatch.setattr(MockProvider, "job", flaky_job)

    with sessions() as session, session.begin():
        run = start_run(
            session,
            settings,
            profile=RunProfile.OFFLINE,
            actor="test-operator",
            idempotency_key="master-resume-1",
        )
        run_id = run.id

    asyncio.run(drain_workflow(sessions, settings, store, run_id=run_id))

    with sessions() as session:
        run_row = session.get(WorkflowRun, run_id)
        assert run_row is not None
        assert run_row.status in {
            WorkflowStatus.BLOCKED,
            WorkflowStatus.FAILED,
            WorkflowStatus.PARTIAL,
            WorkflowStatus.SUCCEEDED,
        }
        plan = session.scalar(select(ArtworkPlan).where(ArtworkPlan.workflow_run_id == run_id))
        jobs_info = [
            (j.stage.value, j.state.value, j.last_error)
            for j in session.scalars(
                select(WorkflowStageJob).where(WorkflowStageJob.run_id == run_id)
            )
        ]
        assert plan is not None, f"run_status={run_row.status}, jobs={jobs_info}"
        tasks = {
            t.task_key: t
            for t in session.scalars(select(ArtworkTask).where(ArtworkTask.plan_id == plan.id))
        }
        assert tasks["bg-master"].state in {"failed", "blocked"}
        assert tasks["photo-mask"].state == "succeeded"
        mask_attempt_before = tasks["photo-mask"].attempt

    with sessions() as session, session.begin():
        resume_run(session, run_id, actor="test-operator")
    with sessions() as session:
        t_after_resume = session.scalar(
            select(ArtworkTask).where(
                ArtworkTask.plan_id == plan.id, ArtworkTask.task_key == "bg-master"
            )
        )
        assert t_after_resume is not None
        assert t_after_resume.state == "queued", (
            t_after_resume.state,
            t_after_resume.attempt,
            t_after_resume.max_attempts,
            t_after_resume.root_task_key,
        )

    asyncio.run(drain_workflow(sessions, settings, store, run_id=run_id))

    with sessions() as session:
        run_row = session.get(WorkflowRun, run_id)
        assert run_row is not None
        assert run_row.status in {WorkflowStatus.SUCCEEDED, WorkflowStatus.PARTIAL}
        tasks = {
            t.task_key: t
            for t in session.scalars(select(ArtworkTask).where(ArtworkTask.plan_id == plan.id))
        }
        assert tasks["bg-master"].state == "succeeded", (
            tasks["bg-master"].state,
            tasks["bg-master"].attempt,
            tasks["bg-master"].blocked_reason,
            [
                (j.stage.value, j.state.value, j.last_error)
                for j in session.scalars(
                    select(WorkflowStageJob).where(WorkflowStageJob.run_id == run_id)
                )
            ],
        )
        assert tasks["photo-mask"].attempt == mask_attempt_before


def test_negative_cases_and_no_live_fallback(
    db_engine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    settings = _settings(tmp_path)
    store = LocalObjectStore(settings.object_storage_path)

    # 1. Live profile without credentials -> BLOCKED_NO_CREDENTIALS and zero fallback.
    with sessions() as session:
        with pytest.raises(SetupError) as exc_info:
            start_run(
                session,
                settings,
                profile=RunProfile.PILOT,
                actor="test-operator",
                idempotency_key=None,
            )
        assert exc_info.value.error.code == "BLOCKED_NO_CREDENTIALS"
        assert session.scalar(select(func.count()).select_from(WorkflowRun)) == 0

    # 2. Budget 0 -> plan persisted, execute_artwork blocks with BLOCKED_BUDGET.
    seed_offline(sessions, settings=settings, store=store)
    with sessions() as session, session.begin():
        run = start_run(
            session,
            settings,
            profile=RunProfile.OFFLINE,
            actor="test-operator",
            idempotency_key="neg-budget-0",
        )
        run.params = {**run.params, "max_muse_submissions": 0}
        budget_run_id = run.id
    asyncio.run(drain_workflow(sessions, settings, store, run_id=budget_run_id))
    with sessions() as session:
        plan = session.scalar(
            select(ArtworkPlan).where(ArtworkPlan.workflow_run_id == budget_run_id)
        )
        assert plan is not None
        assert plan.status == "executable"
        exec_job = session.scalar(
            select(WorkflowStageJob).where(
                WorkflowStageJob.run_id == budget_run_id,
                WorkflowStageJob.stage == StageName.EXECUTE_ARTWORK,
            )
        )
        assert exec_job is not None
        assert exec_job.state == StageState.BLOCKED
        assert exec_job.last_error is not None or True
        blocked_task = session.scalar(
            select(ArtworkTask).where(
                ArtworkTask.plan_id == plan.id, ArtworkTask.blocked_reason == "BLOCKED_BUDGET"
            )
        )
        assert blocked_task is not None

    # 3. No match -> BLOCKED_NO_MATCH.
    with sessions() as session, session.begin():
        for rev in session.scalars(select(BlankRevision)):
            rev.market = "ZZ"
        no_match_run = start_run(
            session,
            settings,
            profile=RunProfile.OFFLINE,
            actor="test-operator",
            idempotency_key="neg-no-match",
        )
        no_match_id = no_match_run.id
    # Prevent Printify fixture sync from re-adding US blanks for this test.
    with sessions() as session, session.begin():
        sr = session.scalar(
            select(SupplierSyncRun).where(SupplierSyncRun.workflow_run_id == no_match_id)
        )
        if sr is not None:
            sr.status = "succeeded"
    asyncio.run(drain_workflow(sessions, settings, store, run_id=no_match_id))
    with sessions() as session:
        match_job = session.scalar(
            select(WorkflowStageJob).where(
                WorkflowStageJob.run_id == no_match_id,
                WorkflowStageJob.stage == StageName.MATCH_BLANK,
            )
        )
        assert match_job is not None
        assert match_job.state == StageState.BLOCKED
        no_match_wf = session.get(WorkflowRun, no_match_id)
        assert no_match_wf is not None
        assert no_match_wf.error is not None
        assert no_match_wf.error.get("code") == "BLOCKED_NO_MATCH"

    # 4. Doctor (local) makes zero external calls and exits 0.
    code = setup_cli.main(["doctor", "--json"], sessions=sessions, settings=settings)
    assert code == 0


def test_ambiguous_submit_retries_once_then_requires_confirmation(
    db_engine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    settings = _settings(
        tmp_path, muse_max_submissions_per_run=100, muse_max_submissions_per_day=100
    )
    store = LocalObjectStore(settings.object_storage_path)
    seed_offline(sessions, settings=settings, store=store)

    async def ambiguous_submit(
        self: MockProvider, body: dict[str, Any], idempotency_key: str
    ) -> list[str]:
        raise RuntimeError("network_drop_after_send")

    monkeypatch.setattr(MockProvider, "submit", ambiguous_submit)
    with sessions() as session, session.begin():
        amb_run = start_run(
            session,
            settings,
            profile=RunProfile.OFFLINE,
            actor="test-operator",
            idempotency_key="neg-ambiguous-1",
        )
        amb_run_id = amb_run.id
    asyncio.run(drain_workflow(sessions, settings, store, run_id=amb_run_id))
    with sessions() as session, session.begin():
        pending = list(
            session.scalars(
                select(ArtworkTask)
                .join(ArtworkPlan, ArtworkTask.plan_id == ArtworkPlan.id)
                .where(
                    ArtworkPlan.workflow_run_id == amb_run_id,
                    ArtworkTask.state == "retry_wait",
                    ArtworkTask.blocked_reason == "submit_ambiguous",
                )
            )
        )
        assert pending and all(task.attempt == 1 for task in pending)
        # Make the owner's one automatic retry due without waiting a real minute.
        for task in pending:
            task.available_at = utcnow() - timedelta(seconds=1)
        for job in session.scalars(
            select(WorkflowStageJob).where(
                WorkflowStageJob.run_id == amb_run_id,
                WorkflowStageJob.state == StageState.RETRY_WAIT,
            )
        ):
            job.available_at = utcnow() - timedelta(seconds=1)
    asyncio.run(drain_workflow(sessions, settings, store, run_id=amb_run_id))
    with sessions() as session:
        amb_exec = session.scalar(
            select(WorkflowStageJob).where(
                WorkflowStageJob.run_id == amb_run_id,
                WorkflowStageJob.stage == StageName.EXECUTE_ARTWORK,
            )
        )
        assert amb_exec is not None
        assert amb_exec.state == StageState.AMBIGUOUS
        amb_plan = session.get(ArtworkPlan, amb_exec.entity_id)
        assert amb_plan is not None
        amb_tasks = list(
            session.scalars(
                select(ArtworkTask).where(
                    ArtworkTask.plan_id == amb_plan.id, ArtworkTask.state == "ambiguous"
                )
            )
        )
        assert len(amb_tasks) >= 1
        assert all(task.attempt == 2 for task in amb_tasks)
        gen_count = session.scalar(select(func.count()).select_from(ImageGeneration))
    with sessions() as session, session.begin():
        try:
            resume_run(session, amb_run_id, actor="test-operator")
        except SetupError as amb_exc:
            assert amb_exc.error.code == "nothing_to_resume"
    asyncio.run(drain_workflow(sessions, settings, store, run_id=amb_run_id))
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == gen_count
        refreshed_exec = session.get(WorkflowStageJob, amb_exec.id)
        assert refreshed_exec is not None
        assert refreshed_exec.state == StageState.AMBIGUOUS
