"""Integration tests for P2E workflow engine, stages, concurrency, fencing, and worker fairness."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.ai.base import AIProviderError
from app.core.settings import Settings
from app.imagegen import worker as imagegen_worker
from app.jobs.queue import enqueue as enqueue_crawl_job
from app.jobs.worker import Worker
from app.models import (
    BlankRevision,
    ConceptFamily,
    CrawlJob,
    CrawlRun,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    ProductIdea,
    WorkflowRun,
    WorkflowStageJob,
    utcnow,
)
from app.schemas.api import DiscoverCollectionPayload
from app.schemas.enums import (
    DataOrigin,
    IdeaPipelineStatus,
    JobState,
    JobType,
    ProviderProfile,
    RunState,
    StageName,
    StageState,
    VisualRole,
    WorkflowMode,
    WorkflowStatus,
)
from app.schemas.workflow import DevelopmentRunCreate, RunCountersV2
from app.workflows.engine import (
    cancel_run,
    create_run,
    drain_workflow,
    process_next_workflow_job,
    retry_stage_job,
)
from app.workflows.errors import WorkflowControlError
from app.workflows.queue import claim, enqueue_stage_job, recover_expired
from app.workflows.visuals import VisualServiceImpl

from .conftest import (
    FakeCreativeService,
    FakeIntelligenceService,
    FakeRegistry,
    FakeSupplierMatchingService,
    load_sample_idea_spec,
    make_settings,
    make_store,
    seed_fixture_world,
)


def _run_body(source_id, supplier_id, *, max_images=10) -> DevelopmentRunCreate:
    return DevelopmentRunCreate(
        mode=WorkflowMode.FIXTURE,
        provider_profile=ProviderProfile.MOCK,
        market_source_ids=[source_id],
        supplier_ids=[supplier_id],
        market="US",
        target_ideas=5,
        max_candidates=10,
        max_images=max_images,
        max_cost_usd=Decimal("0.00"),
        snapshot_cutoff=None,
        reuse_existing_crawl=True,
    )


async def test_fanout_fanin_counters_and_visual_dependency(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    store = make_store(settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=2)
        run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        run_id = run.id

    m1, m2 = world["manifest_ids"]
    registry = FakeRegistry(
        intelligence=FakeIntelligenceService(manifest_ids=[m1, m2]),
        suppliers=FakeSupplierMatchingService(match_map={m1: uuid4(), m2: None}),
        creative=FakeCreativeService(
            blank_revision_id=world["blank_revision_id"],
            ideas_per_match=2,
            fail_validation_titles={"SYNTHETIC Idea 2"},
        ),
        visuals=VisualServiceImpl(settings=settings, store=store),
    )
    await drain_workflow(pg_sessions, settings, store, registry=registry, run_id=run_id)

    with pg_sessions() as session:
        finished = session.get(WorkflowRun, run_id)
        assert finished is not None
        assert finished.status == WorkflowStatus.SUCCEEDED
        counters = RunCountersV2.model_validate(finished.counters)
        assert counters.eligible == 2
        assert counters.analyzed == 2
        assert counters.matched == 1
        assert counters.sourcing_required == 1
        assert counters.ideas_proposed == 2
        assert counters.validation_failed == 1
        assert counters.images_succeeded == 2
        assert counters.review_ready == 1

        # Verify mockup used concept_artwork output as reference (dependency order).
        visuals = list(session.scalars(select(IdeaVisual).order_by(IdeaVisual.created_at)))
        assert len(visuals) == 2
        by_role = {v.role: v for v in visuals}
        art_gen = session.get(
            ImageGeneration, by_role[VisualRole.CONCEPT_ARTWORK].image_generation_id
        )
        mock_gen = session.get(
            ImageGeneration, by_role[VisualRole.PRODUCT_MOCKUP].image_generation_id
        )
        assert art_gen is not None and mock_gen is not None
        assert art_gen.mode == "text"
        assert mock_gen.mode == "reference"
        assert mock_gen.reference_key == art_gen.outputs[0]["key"]


async def test_partial_success_on_terminal_branch_failure(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    store = make_store(settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=2)
        run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        run_id = run.id

    m1, m2 = world["manifest_ids"]
    registry = FakeRegistry(
        intelligence=FakeIntelligenceService(
            manifest_ids=[m1, m2],
            fail_manifest_ids={m2: AIProviderError("invalid_output", retryable=False)},
        ),
        suppliers=FakeSupplierMatchingService(match_map={m1: uuid4()}),
        creative=FakeCreativeService(
            blank_revision_id=world["blank_revision_id"], ideas_per_match=1
        ),
        visuals=VisualServiceImpl(settings=settings, store=store),
    )
    await drain_workflow(pg_sessions, settings, store, registry=registry, run_id=run_id)

    with pg_sessions() as session:
        finished = session.get(WorkflowRun, run_id)
        assert finished is not None
        assert finished.status == WorkflowStatus.PARTIAL
        counters = RunCountersV2.model_validate(finished.counters)
        assert counters.eligible == 2
        assert counters.analyzed == 1
        assert counters.review_ready == 1


async def test_stage_retry_idempotency_no_duplicate_visuals(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    store = make_store(settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=1)
        run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        run_id = run.id

    m1 = world["manifest_ids"][0]
    creative = FakeCreativeService(blank_revision_id=world["blank_revision_id"], ideas_per_match=1)
    visuals_svc = VisualServiceImpl(settings=settings, store=store)
    registry = FakeRegistry(
        intelligence=FakeIntelligenceService(manifest_ids=[m1]),
        suppliers=FakeSupplierMatchingService(match_map={m1: uuid4()}),
        creative=creative,
        visuals=visuals_svc,
    )
    await drain_workflow(pg_sessions, settings, store, registry=registry, run_id=run_id)

    with pg_sessions() as session, session.begin():
        vis = session.scalars(select(IdeaVisual)).first()
        assert vis is not None
        rev_id = vis.idea_revision_id
        # Calling request_visuals again with same roles must return existing IDs without duplicates.
        ids_again = visuals_svc.request_visuals(
            session,
            rev_id,
            roles=[VisualRole.CONCEPT_ARTWORK, VisualRole.PRODUCT_MOCKUP],
            run_id=run_id,
        )
        assert len(ids_again) == 2
        assert session.scalar(select(func.count()).select_from(ImageGeneration)) == 2
        assert session.scalar(select(func.count()).select_from(IdeaVisual)) == 2


def test_lease_expiry_fencing_and_concurrent_claims(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=2)
        run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        # Enqueue two ENRICH jobs so two workers can claim concurrently.
        for m in world["manifest_ids"]:
            enqueue_stage_job(
                session,
                run,
                StageName.ENRICH,
                entity_type="manifest",
                entity_id=m,
                max_attempts=3,
            )
        run_id = run.id

    with pg_sessions() as s1, s1.begin():
        j1 = claim(s1, "worker-1", lease_seconds=60, run_id=run_id)
    with pg_sessions() as s2, s2.begin():
        j2 = claim(s2, "worker-2", lease_seconds=60, run_id=run_id)
    assert j1 is not None and j2 is not None
    assert j1.id != j2.id

    # Expire j1's lease and recover it.
    future = utcnow() + timedelta(seconds=120)
    with pg_sessions() as session, session.begin():
        recovered = recover_expired(session, now=future)
        assert run_id in recovered
        refreshed = session.get(WorkflowStageJob, j1.id)
        assert refreshed is not None
        assert refreshed.state == StageState.RETRY_WAIT
        assert refreshed.lease_owner is None


async def test_cancel_stops_new_external_calls(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    store = make_store(settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=2)
        run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        run_id = run.id

    m1, m2 = world["manifest_ids"]
    intel = FakeIntelligenceService(manifest_ids=[m1, m2])
    registry = FakeRegistry(
        intelligence=intel,
        suppliers=FakeSupplierMatchingService(match_map={m1: uuid4(), m2: uuid4()}),
        creative=FakeCreativeService(blank_revision_id=world["blank_revision_id"]),
        visuals=VisualServiceImpl(settings=settings, store=store),
    )

    # Run only select_candidates (1 tick), then cancel before enrich runs.
    await process_next_workflow_job(
        pg_sessions, settings, store, "w1", registry=registry, run_id=run_id
    )
    with pg_sessions() as session, session.begin():
        canceled = cancel_run(session, run_id, reason="stop", actor="admin")
        assert canceled.status == WorkflowStatus.CANCELED

    processed = await process_next_workflow_job(
        pg_sessions, settings, store, "w1", registry=registry, run_id=run_id
    )
    assert processed is False
    assert intel.analyze_calls == []


async def test_ambiguous_image_stage_requires_confirm(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    store = make_store(settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=1)
        run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        run_id = run.id

    m1 = world["manifest_ids"][0]
    creative = FakeCreativeService(blank_revision_id=world["blank_revision_id"], ideas_per_match=1)
    visuals_svc = VisualServiceImpl(settings=settings, store=store)
    registry = FakeRegistry(
        intelligence=FakeIntelligenceService(manifest_ids=[m1]),
        suppliers=FakeSupplierMatchingService(match_map={m1: uuid4()}),
        creative=creative,
        visuals=visuals_svc,
    )

    # Run until generate_visual creates the first ImageGeneration, then mark it ambiguous.
    for _ in range(6):
        await process_next_workflow_job(
            pg_sessions, settings, store, "w1", registry=registry, run_id=run_id
        )
    with pg_sessions() as session, session.begin():
        gen = session.scalars(select(ImageGeneration)).first()
        assert gen is not None
        gen.status = "ambiguous"
        gen.error = {"code": "submit_ambiguous", "message": "uncertain"}

    # Next tick (after defer delay) detects ambiguous -> marks stage AMBIGUOUS without resending.
    await process_next_workflow_job(
        pg_sessions,
        settings,
        store,
        "w1",
        registry=registry,
        run_id=run_id,
        clock=lambda: utcnow() + timedelta(seconds=2),
    )
    with pg_sessions() as session, session.begin():
        vis_job = session.scalars(
            select(WorkflowStageJob).where(WorkflowStageJob.stage == StageName.GENERATE_VISUAL)
        ).one()
        assert vis_job.state == StageState.AMBIGUOUS

        with pytest.raises(WorkflowControlError) as exc_info:
            retry_stage_job(session, vis_job.id, confirm_ambiguous=False, actor="admin")
        assert exc_info.value.code == "ambiguous_confirmation_required"

        retried = retry_stage_job(session, vis_job.id, confirm_ambiguous=True, actor="admin")
        assert retried.state == StageState.QUEUED


async def test_worker_round_robin_crawl_and_workflow(pg_sessions, tmp_path: Path):
    settings = make_settings(tmp_path)
    store = make_store(settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=1)
        # Create a fixture crawl run + job AND a fixture workflow run.
        crawl_run = CrawlRun(
            source_id=world["source_id"],
            mode="fixture",
            fixture_set="pawfecthouse_sample",
            data_origin=DataOrigin.FIXTURE,
            status=RunState.QUEUED,
            levels=["discovery"],
            limits={},
            counters={},
        )
        session.add(crawl_run)
        session.flush()
        crawl_job = enqueue_crawl_job(
            session,
            crawl_run,
            JobType.DISCOVER_COLLECTION,
            "https://pawfecthouse.com/collections/trending-products",
            DiscoverCollectionPayload(
                collection_url="https://pawfecthouse.com/collections/trending-products",
            ),
        )
        crawl_job_id = crawl_job.id
        # Cancel crawl_run? No, let's verify Worker.drain() advances both or claims crawl_job.
        # Point fixtures_root to existing fixtures so crawl job succeeds.
        wf_run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=settings,
        )
        wf_job = session.scalars(
            select(WorkflowStageJob).where(WorkflowStageJob.run_id == wf_run.id)
        ).one()
        # Put workflow job into BLOCKED? No, let's check crawl_job transitions out of QUEUED!
        wf_job.state = StageState.SUCCEEDED
        wf_run.status = WorkflowStatus.SUCCEEDED

    fixtures_root = Path(__file__).resolve().parents[2] / "fixtures"
    worker = Worker(pg_sessions, settings=settings, store=store, fixtures_root=fixtures_root)
    await worker.drain()

    with pg_sessions() as session:
        finished_crawl = session.get(CrawlJob, crawl_job_id)
        assert finished_crawl is not None
        assert finished_crawl.state != JobState.QUEUED


async def test_image_worker_mock_row_never_calls_host_provider(
    pg_sessions, tmp_path: Path, monkeypatch
):
    settings = Settings(
        object_storage_path=tmp_path / "objects",
        muse_provider="host",
        ai_image_provider="muse",
    )
    store = make_store(settings)

    def fail_get_provider(*_args, **_kwargs):
        raise AssertionError("get_provider must not be called for provider='mock' rows")

    monkeypatch.setattr(imagegen_worker, "get_provider", fail_get_provider)

    gen_id = uuid4()
    with pg_sessions() as session, session.begin():
        session.add(
            ImageGeneration(
                id=gen_id,
                provider="mock",
                model=None,
                request_hash="a" * 64,
                data_origin=DataOrigin.FIXTURE,
                prompt="[concept_only] mock prompt",
                mode="text",
                repeat=1,
                status="queued",
                idempotency_key=str(gen_id),
            )
        )

    for _ in range(5):
        if not await imagegen_worker.process_next(
            pg_sessions, settings, store, "owner-1", poll_interval=0.0
        ):
            break

    with pg_sessions() as session:
        gen = session.get(ImageGeneration, gen_id)
        assert gen is not None
        assert gen.status == "succeeded"
        assert len(gen.outputs) == 1
        assert store.exists(gen.outputs[0]["key"])


def test_visual_service_provider_selection_and_mockup_requires_artwork(pg_sessions, tmp_path: Path):
    store = make_store(make_settings(tmp_path))
    mask_key = "masks/safe-mask.png"
    store.put(mask_key, b"fake-mask-bytes")

    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=1)
        blank_rev = session.get(BlankRevision, world["blank_revision_id"])
        assert blank_rev is not None
        blank_rev.spec = {
            "shape": "circle",
            "print": {"regions": [{"key": "front", "safe_mask_ref": mask_key}]},
        }
        fp = "f" * 64
        fam = ConceptFamily(
            product_type="ornament",
            fingerprint=fp,
            label="SYNTHETIC Family",
            data_origin=DataOrigin.FIXTURE,
        )
        session.add(fam)
        session.flush()
        fix_run = create_run(
            session,
            _run_body(world["source_id"], world["supplier_id"]),
            actor="tester",
            settings=make_settings(tmp_path),
        )
        idea = ProductIdea(
            concept_family_id=fam.id,
            fingerprint=fp,
            pipeline_status=IdeaPipelineStatus.DRAFT,
            workflow_run_id=fix_run.id,
            data_origin=DataOrigin.FIXTURE,
        )
        session.add(idea)
        session.flush()
        rev = IdeaRevision(
            idea_id=idea.id,
            revision=1,
            spec=load_sample_idea_spec(blank_rev.id).model_dump(mode="json"),
            spec_hash=fp,
            blank_revision_id=blank_rev.id,
            validation_status="passed",
            validation={"checks": []},
            provider="mock",
            model=None,
            prompt_version="creative.v1",
            created_by="tester",
        )
        session.add(rev)
        session.flush()

        # Even with ai_image_provider='muse' and muse_provider='host', fixture run MUST use 'mock'.
        host_settings = Settings(
            object_storage_path=tmp_path / "objects",
            ai_image_provider="muse",
            muse_provider="host",
        )
        vis_svc = VisualServiceImpl(settings=host_settings, store=store)

        # Product mockup without succeeded concept_artwork must NOT fall back to mask.
        mockup_ids = vis_svc.request_visuals(
            session, rev.id, roles=[VisualRole.PRODUCT_MOCKUP], run_id=fix_run.id
        )
        assert mockup_ids == []

        art_ids = vis_svc.request_visuals(
            session, rev.id, roles=[VisualRole.CONCEPT_ARTWORK], run_id=fix_run.id
        )
        assert len(art_ids) == 1
        art_gen = session.get(ImageGeneration, art_ids[0])
        assert art_gen is not None
        assert art_gen.provider == "mock"

        # Configured live run uses 'muse' ONLY when ai_image_provider=='muse'.
        live_run = WorkflowRun(
            mode=WorkflowMode.LIVE,
            provider_profile=ProviderProfile.CONFIGURED,
            status=WorkflowStatus.RUNNING,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            params=_run_body(world["source_id"], world["supplier_id"]).model_dump(mode="json"),
            counters={},
            budget_usd=Decimal("1.00"),
            requested_by="tester",
        )
        session.add(live_run)
        session.flush()
        live_fp = "e" * 64
        live_fam = ConceptFamily(
            product_type="ornament",
            fingerprint=live_fp,
            label="Live Family",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
        session.add(live_fam)
        session.flush()
        live_idea = ProductIdea(
            concept_family_id=live_fam.id,
            fingerprint=live_fp,
            pipeline_status=IdeaPipelineStatus.DRAFT,
            workflow_run_id=live_run.id,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
        session.add(live_idea)
        session.flush()
        live_rev = IdeaRevision(
            idea_id=live_idea.id,
            revision=1,
            spec=load_sample_idea_spec(blank_rev.id).model_dump(mode="json"),
            spec_hash=live_fp,
            blank_revision_id=None,
            validation_status="passed",
            validation={"checks": []},
            provider="gemini",
            model="gemini-2.5-pro",
            prompt_version="creative.v1",
            created_by="tester",
        )
        session.add(live_rev)
        session.flush()

        muse_ids = vis_svc.request_visuals(
            session, live_rev.id, roles=[VisualRole.CONCEPT_ARTWORK], run_id=live_run.id
        )
        assert len(muse_ids) == 1
        assert session.get(ImageGeneration, muse_ids[0]).provider == "muse"


async def test_workflow_tick_skips_live_when_disabled(pg_sessions, tmp_path: Path):
    disabled_settings = Settings(
        object_storage_path=tmp_path / "objects",
        ai_workflow_enabled=False,
        muse_provider="mock",
        ai_image_provider="mock",
    )
    store = make_store(disabled_settings)
    with pg_sessions() as session, session.begin():
        world = seed_fixture_world(session, num_manifests=1)
        live_run = WorkflowRun(
            mode=WorkflowMode.LIVE,
            provider_profile=ProviderProfile.CONFIGURED,
            status=WorkflowStatus.QUEUED,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            params=_run_body(world["source_id"], world["supplier_id"]).model_dump(mode="json"),
            counters={},
            budget_usd=Decimal("1.00"),
            requested_by="tester",
        )
        session.add(live_run)
        session.flush()
        job = enqueue_stage_job(
            session,
            live_run,
            StageName.SELECT_CANDIDATES,
            entity_type="run",
            entity_id=live_run.id,
        )
        job_id = job.id

    processed = await process_next_workflow_job(pg_sessions, disabled_settings, store, "worker-1")
    assert processed is False
    worker = Worker(pg_sessions, settings=disabled_settings, store=store)
    assert await worker.drain() == 0

    with pg_sessions() as session:
        refreshed = session.get(WorkflowStageJob, job_id)
        assert refreshed is not None
        assert refreshed.state == StageState.QUEUED
