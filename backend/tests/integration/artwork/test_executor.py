import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.api.main import create_app
from app.artwork.budget import QuotaExceeded, reserve_image, settle_image
from app.artwork.contracts import GenerationPromptV1, TaskSpecV1
from app.artwork.executor import retry_task, tick_plan
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.imagegen.provider import MockProvider, ProviderError, probe_capabilities
from app.imagegen.worker import process_next
from app.models import (
    ArtworkAsset,
    ArtworkPackage,
    ArtworkPlan,
    ArtworkQARun,
    ArtworkTask,
    ArtworkTaskAttempt,
    BlankRevision,
    ConceptFamily,
    IdeaRevision,
    ImageGeneration,
    ProductIdea,
    ProviderQuotaReservation,
    Supplier,
    SupplierBlank,
    WorkflowRun,
    utcnow,
)
from app.storage import LocalObjectStore

pytestmark = pytest.mark.database


@pytest.fixture
def environment(db_engine, tmp_path):
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    settings = Settings(
        muse_provider="mock",
        muse_max_submissions_per_day=20,
        object_storage_path=tmp_path / "objects",
    )
    store = LocalObjectStore(settings.object_storage_path)
    with sessions.begin() as session:
        run = WorkflowRun(
            mode="fixture",
            provider_profile="mock",
            status="running",
            data_origin="fixture",
            params={"profile": "offline", "max_muse_submissions": 10},
            budget_usd=0,
            requested_by="SYNTHETIC",
        )
        supplier = Supplier(
            code="SYNTHETIC", name="SYNTHETIC", approval_status="candidate", data_origin="fixture"
        )
        family = ConceptFamily(
            product_type="ornament", fingerprint="a" * 64, label="SYNTHETIC", data_origin="fixture"
        )
        session.add_all([run, supplier, family])
        session.flush()
        blank = SupplierBlank(supplier_id=supplier.id, sku="SYNTHETIC", variant_key="fixture")
        idea = ProductIdea(
            concept_family_id=family.id,
            fingerprint="b" * 64,
            pipeline_status="draft",
            data_origin="fixture",
            workflow_run_id=run.id,
        )
        session.add_all([blank, idea])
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
        payload = json.loads(
            (
                Path(__file__).resolve().parents[4]
                / "docs/contracts/fixtures/ornament-plan.example.json"
            ).read_text(encoding="utf-8")
        )
        payload["idea_revision_id"] = str(ir.id)
        payload["supplier"]["blank_revision_id"] = str(revision.id)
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
        ids = run.id, plan.id, idea.id
    return sessions, settings, store, ids


def add_task(
    env,
    key,
    operation,
    *,
    depends=(),
    refs=(),
    inputs=(),
    layer="background",
    params=None,
    max_attempts=1,
):
    sessions, _, _, (_, plan_id, _) = env
    with sessions.begin() as session:
        spec = TaskSpecV1(
            task_key=key,
            operation=operation,
            provider="muse" if operation == "generate" else "cpu",
            layer_id=layer,
            output_role=key,
            depends_on=list(depends),
            input_task_keys=list(inputs),
            reference_task_keys=list(refs),
            params=params or {},
            max_attempts=max_attempts,
            budget_units=1 if operation == "generate" else 0,
            prompt=GenerationPromptV1(
                prompt="SYNTHETIC Original botanical shapes on plain #FFFFFF background",
                prompt_version="fixture",
                art_direction_hash="f" * 64,
            )
            if operation == "generate"
            else None,
        )
        task = ArtworkTask(
            plan_id=plan_id,
            task_key=key,
            operation=operation,
            provider=spec.provider,
            layer_id=layer,
            depends_on=list(depends),
            spec=spec.model_dump(mode="json"),
            request_hash=hashlib.sha256((str(plan_id) + key).encode()).hexdigest(),
            max_attempts=max_attempts,
        )
        session.add(task)
        session.flush()
        return task.id


async def tick(env):
    sessions, settings, store, (run_id, plan_id, _) = env
    return await tick_plan(
        sessions, settings, store, plan_id=plan_id, run_id=run_id, image_provider_kind="mock"
    )


async def drain(env, provider=None):
    sessions, settings, store, (run_id, _, _) = env
    for _ in range(25):
        result = await tick(env)
        if result.done:
            return result
        await process_next(
            sessions,
            settings,
            store,
            "fixture-worker",
            poll_interval=0,
            workflow_run_id=run_id,
            provider=provider,
        )
    pytest.fail("DAG did not settle")


@pytest.mark.parametrize("always_fail", [False, True])
async def test_character_retry_option_failure_qa_and_partial_export(
    environment, monkeypatch, always_fail
):
    from PIL import Image

    from app.artwork import overlay, processors
    from app.artwork.contracts import ArtworkPlanV1, LayerSpecV1, PromptSetDraftV1
    from app.artwork.layra_export import export_package
    from app.artwork.package_validation import validate_package_zip
    from app.artwork.prompt_compiler import canonical_hash
    from app.artwork.qa import run_artwork_qa
    from app.artwork.task_graph import compile_task_graph, generation_keys, persist_task_graph

    sessions, settings, store, (run_id, plan_id, _) = environment
    with sessions.begin() as session:
        row = session.get(ArtworkPlan, plan_id)
        plan = ArtworkPlanV1.model_validate(row.plan)
        plan.layers = [
            LayerSpecV1(
                id="character",
                order=1,
                type="image",
                label="Original Character",
                framing="canvas",
                role="base_character",
            ),
            LayerSpecV1(
                id="hair",
                order=2,
                type="choice",
                label="Hair Style",
                framing="canvas",
                role="part_hair",
                default="bob",
                options=[
                    dict(key="bob", label="Bob", derivation="master"),
                    dict(key="braid", label="Braid", derivation="generate"),
                ],
            ),
        ]
        row.plan = plan.model_dump(mode="json")
        row.plan_hash = canonical_hash(row.plan)
        persist_task_graph(
            session,
            plan_id,
            compile_task_graph(
                plan,
                PromptSetDraftV1(
                    prompts=[
                        dict(task_key=k, prompt="Original SYNTHETIC character part")
                        for k in generation_keys(plan)
                    ]
                ),
            ),
        )
    fixture = processors._png(Image.new("RGBA", (256, 256), (90, 40, 20, 180)))
    mask = processors._png(Image.new("L", (256, 256), 255))
    monkeypatch.setattr(overlay, "region_mask", lambda *args: mask)
    monkeypatch.setattr(overlay, "base_cutout", lambda *args: fixture)
    calls = 0

    def extract(base, edit, **kwargs):
        nonlocal calls
        calls += 1
        # One failing option, then retry; another style remains usable.
        if calls == 1 or (always_fail and calls == 3):
            raise processors.ProcessorError("overlay_empty")
        return fixture, dict(matches=100, inliers=90, inlier_ratio=0.9, ecc=0.99, mask_fraction=0.1)

    monkeypatch.setattr(overlay, "extract_overlay", extract)
    provider = MockProvider()
    for _ in range(80):
        result = await tick(environment)
        if result.done:
            break
        await process_next(
            sessions,
            settings,
            store,
            "SYNTHETIC-worker",
            poll_interval=0,
            workflow_run_id=run_id,
            provider=provider,
        )
    assert result.done
    with sessions() as session:
        # draft + bald base + skin probe + 2 styles + 2 style probes, and the failed
        # style is redrawn once together with its probe.
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 9
        source = session.scalar(select(ArtworkTask).where(ArtworkTask.task_key == "hair-master"))
        assert source.attempt == 2
        images = list(session.scalars(select(ImageGeneration)))
        assert len({image.idempotency_key for image in images}) == 9
        assert all(image.reference_key for image in images if image.mode == "reference")
        assert len([image for image in images if image.mode == "text"]) == 1
    qa_id = await run_artwork_qa(sessions, settings, store, plan_id=plan_id, vision=None)
    package_id = export_package(sessions, settings, store, plan_id=plan_id)
    with sessions() as session:
        qa = session.get(ArtworkQARun, qa_id)
        package = session.get(ArtworkPackage, package_id)
        assert validate_package_zip(store.get(package.zip_storage_key)).valid
        assert any(c["check_id"] == "overlay_metrics" for c in qa.report["checks"])
        failed = [c for c in qa.report["checks"] if c["check_id"] == "needs_review"]
        assert bool(failed) == always_fail
        if always_fail:
            assert result.counters["needs_review"] == 2
            from io import BytesIO
            from zipfile import ZipFile

            with ZipFile(BytesIO(store.get(package.zip_storage_key))) as archive:
                assert not any(name.endswith("/bob.png") for name in archive.namelist())
                assert any(name.endswith("/braid.png") for name in archive.namelist())
    await tick(environment)
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 9


async def test_restart_no_duplicates_cpu_layers_and_multi_reference(environment):
    env = environment
    add_task(env, "master", "generate")
    add_task(env, "second-master", "generate", layer="frame")
    add_task(env, "normalized", "normalize", depends=["master"], inputs=["master"])
    add_task(
        env,
        "blush",
        "recolor",
        depends=["normalized"],
        inputs=["normalized"],
        params={"target_hex": "#eaa7ad"},
    )
    add_task(env, "photo-mask", "mask", layer="photo")
    add_task(env, "text-layout", "layout_only", layer="name")
    add_task(
        env,
        "referenced",
        "generate",
        depends=["normalized", "second-master"],
        refs=["normalized", "second-master"],
        layer="frame",
    )

    class Recording(MockProvider):
        bodies = []

        async def submit(self, body, key):
            self.bodies.append(body)
            return await super().submit(body, key)

    provider = Recording()
    assert (await drain(env, provider)).done
    sessions = env[0]
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 3
        assert session.scalar(select(func.count()).select_from(ArtworkAsset)) == 7
        assert session.scalar(select(func.count()).select_from(ArtworkTaskAttempt)) == 7
        assert all(
            r.status == "consumed" for r in session.scalars(select(ProviderQuotaReservation))
        )
        assert all(t.state == "succeeded" for t in session.scalars(select(ArtworkTask)))
        original = {a.id: a.sha256 for a in session.scalars(select(ArtworkAsset))}
    assert len(provider.bodies) == 3
    assert len(provider.bodies[-1]["reference_ids"]) == 2
    await drain(env, provider)
    with sessions() as session:
        assert {a.id: a.sha256 for a in session.scalars(select(ArtworkAsset))} == original
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 3


async def test_ambiguous_resubmits_once_then_needs_confirmation(environment):
    env = environment
    master_id = add_task(env, "master", "generate")
    add_task(env, "child", "normalize", depends=["master"], inputs=["master"])
    other_id = add_task(env, "photo-mask", "mask", layer="photo")

    class Ambiguous(MockProvider):
        calls = 0

        async def submit(self, body, key):
            self.calls += 1
            raise ProviderError("submit_ambiguous")

    provider = Ambiguous()
    sessions, _, _, (_, plan_id, idea_id) = env
    # Unattended runs resubmit an ambiguous image once (after a pause), then stop.
    for _ in range(25):
        result = await tick(env)
        with sessions.begin() as session:
            master = session.get(ArtworkTask, master_id)
            if master.state == "retry_wait":
                master.available_at = utcnow()
        if result.done:
            break
        await process_next(
            sessions,
            env[1],
            env[2],
            "fixture-worker",
            poll_interval=0,
            workflow_run_id=env[3][0],
            provider=provider,
        )
    assert result.ambiguous and result.done
    await drain(env, provider)
    assert provider.calls == 2
    with sessions.begin() as session:
        assert session.get(ArtworkTask, other_id).state == "succeeded"
        assert session.get(ArtworkTask, master_id).state == "ambiguous"
        assert session.scalars(select(ProviderQuotaReservation)).one().status == "uncertain"
        session.add(
            ArtworkQARun(
                plan_id=plan_id,
                input_hash="1" * 64,
                rules_version="fixture",
                report={},
                overall="unknown",
                status="complete",
            )
        )
        session.add(
            ArtworkPackage(
                plan_id=plan_id, idea_id=idea_id, export_key="2" * 64, version=1, manifest={}
            )
        )
        with pytest.raises(ValueError, match="confirm_ambiguous"):
            retry_task(session, plan_id, "master", confirm_ambiguous=False, actor="fixture")
        assert retry_task(session, plan_id, "master", confirm_ambiguous=True, actor="fixture") == [
            "child",
            "master",
        ]
        assert session.scalars(select(ArtworkPackage)).one().stale
        assert session.scalars(select(ArtworkQARun)).one().status == "stale"
    assert (await drain(env)).done
    with sessions() as session:
        quota = session.scalars(select(ProviderQuotaReservation)).one()
        assert quota.units == 3 and quota.status == "uncertain"
        assert session.get(ArtworkTask, master_id).attempt == 3
        assert session.get(ArtworkTask, other_id).attempt == 1


async def test_budget_zero_auth_and_cancellation(environment):
    env = environment
    task_id = add_task(env, "master", "generate")
    sessions, _, _, (run_id, plan_id, _) = env
    with sessions.begin() as session:
        session.get(WorkflowRun, run_id).params = {"max_muse_submissions": 0}
    result = await tick(env)
    assert result.blocked == "BLOCKED_BUDGET"
    with sessions.begin() as session:
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 0
        run = session.get(WorkflowRun, run_id)
        run.params = {"max_muse_submissions": 3}
        retry_task(session, plan_id, "master", confirm_ambiguous=False, actor="fixture")

    class Login(MockProvider):
        async def submit(self, body, key):
            raise ProviderError("needs_login")

    result = await drain(env, Login())
    assert result.blocked == "BLOCKED_MUSE_AUTH"
    with sessions.begin() as session:
        assert session.scalars(select(ProviderQuotaReservation)).one().status == "released"
        retry_task(session, plan_id, "master", confirm_ambiguous=False, actor="fixture")
        session.get(WorkflowRun, run_id).cancel_requested_at = utcnow()
    assert (await tick(env)).done
    with sessions() as session:
        assert session.get(ArtworkTask, task_id).state == "canceled"
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 1


async def test_concurrent_ticks_and_quota_caps(environment):
    env = environment
    task_id = add_task(env, "master", "generate")
    with ThreadPoolExecutor(max_workers=2) as pool:
        await asyncio.gather(
            *(asyncio.wrap_future(pool.submit(asyncio.run, tick(env))) for _ in range(2))
        )
    sessions, settings, _, (run_id, _, _) = env
    with sessions.begin() as session:
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 1
        task = session.get(ArtworkTask, task_id)
        reservation = reserve_image(session, settings, task, run_id)
        assert reservation.units == 1
        settle_image(session, task, "uncertain")
        session.get(WorkflowRun, run_id).params = {"max_muse_submissions": 1}
        with pytest.raises(QuotaExceeded):
            reserve_image(session, settings, task, run_id)


async def test_capability_unknown_false_and_login():
    class Unknown(MockProvider):
        async def action(self, action):
            return {
                "connection": "ready",
                "capabilities": {"image_from_text": "true", "transparent_output": True},
            }

    caps = await probe_capabilities(Unknown())
    assert not caps.text_to_image and not caps.reference_image and not caps.transparent_output

    class Login(MockProvider):
        async def action(self, action):
            return {"connection": "needs_login"}

    with pytest.raises(ProviderError, match="đăng nhập"):
        await probe_capabilities(Login())


async def test_owned_api_reads_content_and_retry_auth(environment, monkeypatch):
    env = environment
    add_task(env, "master", "generate")
    await drain(env)
    sessions, settings, _, (_, plan_id, idea_id) = env
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("API_KEYS", "reader:researcher:fixture,admin:admin:fixture")
    app = create_app()

    def session_dep():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = session_dep
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        base = f"/api/v1/ideas/{idea_id}"
        assert client.get(base + "/artwork-plan").status_code == 401
        reader = {"X-API-Key": "reader"}
        response = client.get(base + "/artwork-plan", headers=reader)
        assert response.status_code == 200 and response.json()["plan_id"] == str(plan_id)
        asset = client.get(base + "/artwork-assets", headers=reader).json()[0]
        content = client.get(asset["download_url"], headers=reader)
        assert hashlib.sha256(content.content).hexdigest() == asset["sha256"]
        retry = base + "/artwork-tasks/master/retry"
        assert client.post(retry, json={}, headers=reader).status_code == 403
        assert client.post(retry, json={}, headers={"X-API-Key": "admin"}).status_code == 409
        assert (
            client.get(f"/api/v1/artwork-assets/{uuid4()}/content", headers=reader).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/ideas/{uuid4()}/artwork-plan", headers=reader).status_code == 404
        )


async def test_retry_stales_only_descendant_assets(environment):
    env = environment
    master_id = add_task(env, "master", "generate")
    add_task(env, "child", "normalize", depends=["master"], inputs=["master"])
    other_id = add_task(env, "photo-mask", "mask", layer="photo")
    await drain(env)
    sessions, _, _, (_, plan_id, _) = env
    with sessions.begin() as session:
        assets = {a.id: a.task_id for a in session.scalars(select(ArtworkAsset))}
        session.get(ArtworkTask, master_id).state = "failed"
        invalidated = retry_task(
            session, plan_id, "master", confirm_ambiguous=False, actor="fixture"
        )
        assert invalidated == ["child", "master"]
        assert all(
            a.stale == (a.task_id != other_id) for a in session.scalars(select(ArtworkAsset))
        )
    await drain(env)
    with sessions() as session:
        for asset_id, task_id in assets.items():
            assert session.get(ArtworkAsset, asset_id).stale == (task_id != other_id)
        assert session.get(ArtworkTask, other_id).attempt == 1
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 2


async def test_cancel_between_reference_upload_and_submit(environment):
    env = environment
    add_task(env, "master", "generate")
    await drain(env)
    add_task(env, "referenced", "generate", depends=["master"], refs=["master"], layer="frame")
    await tick(env)
    sessions, settings, store, (run_id, _, _) = env

    class CancelDuringUpload(MockProvider):
        async def reference(self, data, mime):
            with sessions.begin() as session:
                session.get(WorkflowRun, run_id).cancel_requested_at = utcnow()
            return await super().reference(data, mime)

        async def submit(self, body, key):
            pytest.fail("must not submit after cancellation")

    await process_next(
        sessions, settings, store, "cancel-worker", provider=CancelDuringUpload(), poll_interval=0
    )
    with sessions() as session:
        generation = session.scalars(
            select(ImageGeneration).where(ImageGeneration.status == "canceled")
        ).one()
        assert generation.muse_job_ids == []


async def test_cpu_retry_and_snapshot_history(environment, monkeypatch):
    env = environment
    add_task(env, "master", "generate")
    await drain(env)
    task_id = add_task(
        env, "normalized", "normalize", depends=["master"], inputs=["master"], max_attempts=2
    )
    sessions, _, store, _ = env
    real_get = store.get

    def missing(key):
        raise FileNotFoundError("fixture injected")

    monkeypatch.setattr(store, "get", missing)
    result = await tick(env)
    assert not result.done
    with sessions.begin() as session:
        task = session.get(ArtworkTask, task_id)
        assert task.state == "retry_wait" and task.available_at > utcnow()
        task.available_at = utcnow()
    monkeypatch.setattr(store, "get", real_get)
    assert (await tick(env)).done
    with sessions() as session:
        attempts = list(
            session.scalars(
                select(ArtworkTaskAttempt)
                .where(ArtworkTaskAttempt.task_id == task_id)
                .order_by(ArtworkTaskAttempt.attempt)
            )
        )
        assert [(a.attempt, a.state) for a in attempts] == [(1, "failed"), (2, "succeeded")]


@pytest.mark.parametrize("daily,cap", [(0, 5), (1, 5), (5, 1)])
async def test_run_and_day_caps(environment, daily, cap):
    env = environment
    add_task(env, "master", "generate")
    add_task(env, "second", "generate", layer="frame")
    sessions, settings, _, (run_id, _, _) = env
    settings.muse_max_submissions_per_day = daily
    with sessions.begin() as session:
        session.get(WorkflowRun, run_id).params = {"max_muse_submissions": cap}
    result = await tick(env)
    assert result.blocked == "BLOCKED_BUDGET"
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == (
            0 if daily == 0 else 1
        )


async def test_untrusted_reference_and_missing_asset_are_blocked(environment):
    env = environment
    master_id = add_task(env, "master", "generate")
    await drain(env)
    add_task(env, "referenced", "generate", depends=["master"], refs=["master"], layer="frame")
    sessions = env[0]
    with sessions.begin() as session:
        asset = session.scalars(select(ArtworkAsset).where(ArtworkAsset.task_id == master_id)).one()
        asset.rights = {"source": "competitor"}
    assert (await tick(env)).blocked == "BLOCKED_RIGHTS"
    with sessions.begin() as session:
        task = session.scalars(
            select(ArtworkTask).where(ArtworkTask.task_key == "referenced")
        ).one()
        retry_task(session, task.plan_id, task.task_key, confirm_ambiguous=False, actor="fixture")
        session.scalars(
            select(ArtworkAsset).where(ArtworkAsset.task_id == master_id)
        ).one().stale = True
    assert (await tick(env)).blocked == "BLOCKED_RIGHTS"
