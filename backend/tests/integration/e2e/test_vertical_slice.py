from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.ai.base import AIProviderError
from app.ai.budget import day_scope_key, reserve_budget, settle_failed_call
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.mock import MockStructuredProvider
from app.ai.providers.muse_image import MuseImageProvider
from app.ai.registry import Providers
from app.api.main import create_app
from app.cli import run_demo_phase2
from app.core.settings import Settings, get_settings
from app.creative.service import CreativeServiceImpl
from app.db import get_session
from app.imagegen.provider import MockProvider as MockImageGenProvider
from app.intelligence.vision import analyze
from app.jobs.worker import Worker
from app.models import (
    AIBudgetReservation,
    AIUsageEvent,
    AnalysisInputManifest,
    BlankRevision,
    CrawlRun,
    IdeaReference,
    IdeaReview,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    MarketProduct,
    ProductAnalysis,
    ProductIdea,
    Source,
    SourcingRequest,
    Supplier,
    SupplierBlank,
    SupplierMatch,
    WorkflowRun,
    WorkflowStageJob,
)
from app.schemas.ai import ProviderUsage, StructuredRequest, StructuredResult, VisionRequest
from app.schemas.enums import (
    AnalysisStatus,
    DataOrigin,
    IdeaPipelineStatus,
    ProviderProfile,
    ReservationStatus,
    StageName,
    StageState,
    VisualRole,
    WorkflowMode,
    WorkflowStatus,
)
from app.schemas.workflow import DevelopmentRunCreate
from app.storage import LocalObjectStore
from app.suppliers.importer import commit_import, preview_import
from app.workflows.engine import create_run as create_workflow_run
from app.workflows.engine import drain_workflow
from app.workflows.registry import default_registry
from app.workflows.visuals import VisualQARubricV1

pytestmark = pytest.mark.database


def _make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    base = get_settings()
    data = {
        "object_storage_path": tmp_path / "objects",
        "ai_live_enabled": False,
        "ai_workflow_enabled": False,
        "muse_provider": "mock",
        "ai_image_provider": "mock",
    }
    data.update(overrides)
    return base.model_copy(update=data)


def test_vertical_slice_demo_phase2_idempotent_and_review_brief(
    db_engine: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")
    monkeypatch.setenv("MUSE_PROVIDER", "mock")
    monkeypatch.setenv("AI_IMAGE_PROVIDER", "mock")
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path / "objects"))
    get_settings.cache_clear()

    SessionFactory = sessionmaker(bind=db_engine, expire_on_commit=False)
    settings = _make_settings(tmp_path)
    store = LocalObjectStore(settings.object_storage_path)

    first = run_demo_phase2(SessionFactory, target_ideas=5, settings=settings, store=store)
    assert first["status"] == WorkflowStatus.SUCCEEDED.value
    assert first["data_origin"] == DataOrigin.FIXTURE.value
    assert first["blocked_reasons"] == []
    assert first["counters"]["review_ready"] == 6
    assert first["counters"]["ideas_proposed"] == 6
    assert first["counters"]["matched"] == 6
    assert first["counters"]["sourcing_required"] == 5
    assert first["counters"]["images_succeeded"] == 12
    assert len(first["idea_ids"]) == 6

    with SessionFactory() as session:
        # Exact DB counts & fixture-only provenance
        ideas = list(session.scalars(select(ProductIdea).order_by(ProductIdea.created_at)))
        assert len(ideas) == 6
        assert all(i.data_origin == DataOrigin.FIXTURE for i in ideas)
        assert all(i.pipeline_status == IdeaPipelineStatus.REVIEW_READY for i in ideas)
        assert (
            session.scalar(
                select(func.count())
                .select_from(MarketProduct)
                .where(MarketProduct.data_origin != DataOrigin.FIXTURE)
            )
            == 0
        )

        # At least one open sourcing request (e.g. plaque with no blank)
        sourcing = list(session.scalars(select(SourcingRequest)))
        assert len(sourcing) >= 1
        assert all(sr.data_origin == DataOrigin.FIXTURE for sr in sourcing)

        # Every idea has evidence refs inside its manifest, pinned blank revision,
        # concept_artwork + product_mockup with provider='mock' and real stored bytes, and QA rows
        for idea in ideas:
            assert idea.current_revision_id is not None
            rev = session.get(IdeaRevision, idea.current_revision_id)
            assert rev is not None
            assert rev.blank_revision_id is not None
            refs = list(
                session.scalars(
                    select(IdeaReference).where(IdeaReference.idea_revision_id == rev.id)
                )
            )
            assert len(refs) >= 1
            for ref in refs:
                manifest = session.get(AnalysisInputManifest, ref.manifest_id)
                assert manifest is not None
                allowed_ev = set(manifest.manifest["evidence_ids"])
                assert set(rev.spec["evidence_refs"]).issubset(allowed_ev)

            visuals = list(
                session.scalars(select(IdeaVisual).where(IdeaVisual.idea_revision_id == rev.id))
            )
            roles = {v.role for v in visuals}
            assert roles == {VisualRole.CONCEPT_ARTWORK, VisualRole.PRODUCT_MOCKUP}
            for v in visuals:
                assert v.qa_status == "passed"
                assert v.qa is not None
                VisualQARubricV1.model_validate(
                    {k: val for k, val in v.qa.items() if k != "prompt_version"}
                )
                gen = session.get(ImageGeneration, v.image_generation_id)
                assert gen is not None
                assert gen.provider == "mock"
                assert gen.data_origin == DataOrigin.FIXTURE
                assert gen.outputs and isinstance(gen.outputs[0]["key"], str)
                assert store.exists(gen.outputs[0]["key"])
                assert len(store.get(gen.outputs[0]["key"])) > 0

        # Snapshot counts before replay
        counts_before = {
            "products": session.scalar(select(func.count()).select_from(MarketProduct)),
            "ideas": session.scalar(select(func.count()).select_from(ProductIdea)),
            "visuals": session.scalar(select(func.count()).select_from(IdeaVisual)),
            "images": session.scalar(select(func.count()).select_from(ImageGeneration)),
            "reviews": session.scalar(select(func.count()).select_from(IdeaReview)),
            "reservations": session.scalar(select(func.count()).select_from(AIBudgetReservation)),
        }

    # Replay demo-phase2: must not duplicate products, ideas, visuals, charges, or reviews
    second = run_demo_phase2(SessionFactory, target_ideas=5, settings=settings, store=store)
    assert second["status"] == WorkflowStatus.SUCCEEDED.value
    with SessionFactory() as session:
        assert (
            session.scalar(select(func.count()).select_from(MarketProduct))
            == counts_before["products"]
        )
        assert (
            session.scalar(select(func.count()).select_from(ProductIdea)) == counts_before["ideas"]
        )
        assert (
            session.scalar(select(func.count()).select_from(IdeaVisual)) == counts_before["visuals"]
        )
        assert (
            session.scalar(select(func.count()).select_from(ImageGeneration))
            == counts_before["images"]
        )
        assert (
            session.scalar(select(func.count()).select_from(IdeaReview)) == counts_before["reviews"]
        )
        assert all(row.amount_usd == 0 for row in session.scalars(select(AIBudgetReservation)))

    # API checks: approve one idea, brief JSON + .md available, brief refused for unapproved idea
    app = create_app()

    def _override_session():
        with SessionFactory() as s:
            yield s

    app.dependency_overrides[get_session] = _override_session
    approved_id = first["idea_ids"][0]
    unapproved_id = first["idea_ids"][1]

    with TestClient(app) as client:
        # Brief refused for unapproved idea
        refused = client.get(f"/api/v1/ideas/{unapproved_id}/brief")
        assert refused.status_code == 409

        detail = client.get(f"/api/v1/ideas/{approved_id}")
        assert detail.status_code == 200
        rev_id = detail.json()["current_revision_id"]

        # Approve via API with expected_revision_id
        review_resp = client.post(
            f"/api/v1/ideas/{approved_id}/reviews",
            json={
                "expected_revision_id": rev_id,
                "idea_revision_id": rev_id,
                "decision": "approved",
                "reason_code": "approved_for_design",
                "reason_text": "SYNTHETIC E2E approval",
            },
        )
        assert review_resp.status_code == 200
        assert review_resp.json()["decision"] == "approved"

        # Brief JSON + .md now available
        brief_json = client.get(f"/api/v1/ideas/{approved_id}/brief")
        assert brief_json.status_code == 200
        assert "concept only" in json.dumps(brief_json.json()).lower()
        brief_md = client.get(f"/api/v1/ideas/{approved_id}/brief.md")
        assert brief_md.status_code == 200
        assert "concept only" in brief_md.text.lower()

        # POST /opportunities/{id}/matches and POST /ideas/{id}/visuals work end-to-end via real registry
        opps = client.get("/api/v1/opportunities?limit=5").json()["items"]
        assert len(opps) >= 1
        opp_id = opps[0]["id"]
        match_resp = client.post(f"/api/v1/opportunities/{opp_id}/matches", json={})
        assert match_resp.status_code == 202

        vis_resp = client.post(
            f"/api/v1/ideas/{approved_id}/visuals",
            json={"idea_revision_id": rev_id, "roles": ["concept_artwork"]},
        )
        assert vis_resp.status_code == 200
        assert len(vis_resp.json()["items"]) >= 1

        # POST /products/{id}/analyses queues a row and Worker.drain() processes it
        prod_id = opps[0]["product_id"]
        ana_resp = client.post(
            f"/api/v1/products/{prod_id}/analyses",
            json={"provider_profile": "mock", "policy_version": "manifest.worker-e2e"},
        )
        assert ana_resp.status_code == 202
        assert ana_resp.json()["status"] == "queued"
        queued_id = UUID(ana_resp.json()["id"])

    asyncio.run(Worker(SessionFactory, settings=settings, store=store).drain())
    with SessionFactory() as session:
        ana_row = session.get(ProductAnalysis, queued_id)
        assert ana_row is not None
        assert ana_row.status == AnalysisStatus.SUCCEEDED

    # Re-import DEMO-CERAMIC-CIRCLE with a changed spec -> new BlankRevision,
    # new match validation, and old idea stays pinned to old BlankRevision
    with SessionFactory() as session, session.begin():
        old_rev = session.get(IdeaRevision, UUID(rev_id))
        assert old_rev is not None
        old_blank_rev_id = old_rev.blank_revision_id
        supplier = session.scalars(select(Supplier).where(Supplier.code == "DEMO-SUPPLIER")).one()
        updated_json = json.dumps(
            [
                {
                    "sku": "DEMO-CERAMIC-CIRCLE",
                    "variant_key": "default",
                    "product_type": "ornament",
                    "material": "ceramic",
                    "shape": "circle",
                    "shape_mode": "fixed",
                    "dimensions_mm": {
                        "width": "74",
                        "height": "74",
                        "diameter": "74",
                        "thickness": "3",
                    },
                    "print": {
                        "technology": "uv_print",
                        "sides": 1,
                        "regions": [
                            {
                                "key": "front",
                                "template_id": None,
                                "required_dpi": None,
                                "bleed_mm": None,
                                "safe_mask_ref": None,
                                "exclusion_mask_ref": None,
                                "allowed_formats": ["PNG"],
                            }
                        ],
                    },
                    "market": "US",
                    "unit_cost": None,
                    "currency": None,
                    "shipping_cost": None,
                    "lead_time_days": None,
                    "availability": "available",
                    "approval_status": "approved",
                    "source_evidence_refs": ["SYNTHETIC updated revision"],
                    "tolerances": {"size_mm": "0.5", "notes": "SYNTHETIC updated tolerance"},
                    "templates": [
                        {
                            "region_key": "front",
                            "status": "verified",
                            "geometry": {
                                "coordinate_system": "mm",
                                "canvas_w": 74,
                                "canvas_h": 74,
                                "safe": [{"rect": [8, 8, 58, 58]}],
                                "bleed": [],
                                "exclusion": [{"rect": [34, 1, 6, 6]}],
                                "side": "front",
                            },
                            "source_ref": "SYNTHETIC updated template",
                        }
                    ],
                }
            ]
        ).encode()
        from app.api.auth import Principal

        principal = Principal("admin", "admin")
        imp = preview_import(session, supplier.id, updated_json, "json", principal)
        commit_import(session, supplier.id, imp.id, principal)
        blank = session.scalars(
            select(SupplierBlank).where(
                SupplierBlank.supplier_id == supplier.id,
                SupplierBlank.sku == "DEMO-CERAMIC-CIRCLE",
            )
        ).one()
        assert blank.current_revision_id != old_blank_rev_id
        approved_ref = session.scalars(
            select(IdeaReference).where(IdeaReference.idea_revision_id == old_rev.id)
        ).first()
        assert approved_ref is not None
        new_match = default_registry().suppliers.match(session, approved_ref.manifest_id, None)
        assert new_match.match_ids
        assert any(
            (m := session.get(SupplierMatch, mid)) is not None
            and m.blank_revision_id == blank.current_revision_id
            for mid in new_match.match_ids
        )
        old_rev_after = session.get(IdeaRevision, UUID(rev_id))
        assert old_rev_after is not None
        assert old_rev_after.blank_revision_id == old_blank_rev_id


def test_invalid_mock_repair_and_ambiguous_image_stage(
    db_engine: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    SessionFactory = sessionmaker(bind=db_engine, expire_on_commit=False)
    settings = _make_settings(tmp_path)
    store = LocalObjectStore(settings.object_storage_path)

    with SessionFactory() as session, session.begin():
        from app.models import ProductSnapshot, ProductSpec, SourceEvidence
        from app.schemas.enums import AccessStatus, EvidenceMethod, RatingScope

        now = datetime.now(UTC)
        src = Source(
            id=uuid4(),
            domain=f"fix-{uuid4().hex[:6]}.example",
            access_status=AccessStatus.APPROVED,
            config={},
            permission_scope={"images": False},
            rate_limit={},
            retention_policy={},
        )
        session.add(src)
        session.flush()
        src_id = src.id
        sup = Supplier(
            id=uuid4(),
            code=f"ISO-{uuid4().hex[:6]}",
            name="SYNTHETIC Isolated Supplier",
            approval_status="approved",
            data_origin=DataOrigin.FIXTURE,
        )
        session.add(sup)
        session.flush()
        sup_id = sup.id
        iso_blk = SupplierBlank(
            id=uuid4(), supplier_id=sup_id, sku="ISO-CERAMIC", variant_key="default"
        )
        session.add(iso_blk)
        session.flush()
        iso_rev = BlankRevision(
            id=uuid4(),
            blank_id=iso_blk.id,
            revision=1,
            spec={
                "schema_version": "1.0",
                "supplier_id": str(sup_id),
                "sku": "ISO-CERAMIC",
                "variant_key": "default",
                "product_type": "ornament",
                "material": "ceramic",
                "shape": "circle",
                "shape_mode": "fixed",
                "dimensions_mm": {
                    "width": "72",
                    "height": "72",
                    "diameter": "72",
                    "thickness": "3",
                },
                "print": {
                    "technology": "uv_print",
                    "sides": 1,
                    "regions": [
                        {
                            "key": "front",
                            "template_id": None,
                            "required_dpi": None,
                            "bleed_mm": None,
                            "safe_mask_ref": None,
                            "exclusion_mask_ref": None,
                            "allowed_formats": ["PNG"],
                        }
                    ],
                },
                "market": "US",
                "unit_cost": None,
                "currency": None,
                "shipping_cost": None,
                "lead_time_days": None,
                "availability": "available",
                "approval_status": "approved",
                "source_evidence_refs": ["SYNTHETIC isolated"],
                "tolerances": {"size_mm": "0.5", "notes": None},
            },
            product_type="ornament",
            material="ceramic",
            shape="circle",
            market="US",
            approval_status="approved",
            availability="available",
            content_hash=uuid4().hex * 2,
            data_origin=DataOrigin.FIXTURE,
            effective_at=now,
        )
        session.add(iso_rev)
        session.flush()
        iso_blk.current_revision_id = iso_rev.id
        from app.models import PrintTemplate
        from app.schemas.enums import TemplateStatus

        session.add(
            PrintTemplate(
                id=uuid4(),
                blank_revision_id=iso_rev.id,
                region_key="front",
                status=TemplateStatus.VERIFIED,
                geometry={
                    "coordinate_system": "mm",
                    "canvas_w": 72,
                    "canvas_h": 72,
                    "safe": [{"rect": [8, 8, 56, 56]}],
                    "bleed": [],
                    "exclusion": [{"rect": [33, 1, 6, 6]}],
                    "side": "front",
                },
            )
        )
        c_run = CrawlRun(
            id=uuid4(),
            source_id=src_id,
            status="succeeded",
            data_origin=DataOrigin.FIXTURE,
            mode="fixture",
            levels=["discovery", "detail"],
            limits={},
            counters={},
        )
        session.add(c_run)
        session.flush()
        url = f"https://example.com/iso-{uuid4().hex[:6]}"
        prod = MarketProduct(
            id=uuid4(),
            source_id=src_id,
            external_product_id=f"iso-{uuid4().hex[:6]}",
            source_url=url,
            canonical_url=url,
            title="SYNTHETIC Isolated Ceramic Ornament",
            data_origin=DataOrigin.FIXTURE,
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(prod)
        session.flush()
        ev = SourceEvidence(
            id=uuid4(),
            source_id=src_id,
            product_id=prod.id,
            crawl_run_id=c_run.id,
            url=prod.canonical_url,
            field_path="spec",
            method=EvidenceMethod.HTML,
            selector_or_json_path="[data-description]",
            raw_excerpt="ceramic ornament 72mm",
            parser_version="p1",
            data_origin=DataOrigin.FIXTURE,
            captured_at=now,
        )
        session.add(ev)
        session.add(
            ProductSnapshot(
                id=uuid4(),
                product_id=prod.id,
                crawl_run_id=c_run.id,
                context_key='["US","en-us","USD","unknown"]',
                price=Decimal("18.99"),
                currency="USD",
                review_count=500,
                rating_scope=RatingScope.PRODUCT,
                sales_signals=[
                    {
                        "type": "displayed_purchase_claim",
                        "lower_bound": 500,
                        "period_days": 30,
                        "scope": "product",
                        "verification": "source_displayed_claim",
                        "raw_text": "500+ bought in past month",
                        "evidence_id": str(ev.id),
                    }
                ],
                evidence_ids=[str(ev.id)],
                market_context={
                    "country": "US",
                    "locale": "en-US",
                    "currency": "USD",
                    "variant": None,
                },
                captured_at=now,
            )
        )
        session.add(
            ProductSpec(
                id=uuid4(),
                product_id=prod.id,
                product_type="ornament",
                material="ceramic",
                shape="circle",
                shape_mode="fixed",
                diameter_mm=Decimal("72"),
                thickness_mm=Decimal("3"),
                print_technology="uv_print",
                print_sides=1,
                field_evidence={
                    "product_type": {"observation": "observed", "evidence_ids": [str(ev.id)]},
                    "material": {"observation": "observed", "evidence_ids": [str(ev.id)]},
                    "shape": {"observation": "observed", "evidence_ids": [str(ev.id)]},
                    "diameter_mm": {"observation": "observed", "evidence_ids": [str(ev.id)]},
                    "print_technology": {"observation": "observed", "evidence_ids": [str(ev.id)]},
                    "print_sides": {"observation": "observed", "evidence_ids": [str(ev.id)]},
                },
                parser_version="p1",
            )
        )

    # 1. Invalid mock AI output -> 1 repair -> explicit failure counted
    class AlwaysBadReasoningProvider:
        def __init__(self) -> None:
            self.calls = 0

        async def generate(self, request: StructuredRequest) -> StructuredResult:
            self.calls += 1
            return StructuredResult(
                parsed_json={"not_candidates": []},
                raw_text='{"not_candidates": []}',
                usage=ProviderUsage(),
                provider="mock",
                model=None,
                latency_ms=0,
                finish_reason="[MOCK] bad",
            )

    with SessionFactory() as session, session.begin():
        wf1 = create_workflow_run(
            session,
            DevelopmentRunCreate(
                mode=WorkflowMode.FIXTURE,
                provider_profile=ProviderProfile.MOCK,
                market_source_ids=[src_id],
                supplier_ids=[sup_id],
                market="US",
                target_ideas=1,
                max_candidates=2,
                max_images=2,
                max_cost_usd=Decimal("0.00"),
                snapshot_cutoff=None,
                reuse_existing_crawl=True,
            ),
            actor="test",
            settings=settings,
        )
        wf1_id = wf1.id

    bad_reasoning = AlwaysBadReasoningProvider()
    providers1 = Providers(
        vision=MockStructuredProvider(),
        reasoning=bad_reasoning,  # type: ignore[arg-type]
        image=MuseImageProvider(MockImageGenProvider()),
    )
    asyncio.run(
        drain_workflow(SessionFactory, settings, store, providers=providers1, run_id=wf1_id)
    )
    assert bad_reasoning.calls == 2  # initial + 1 repair
    with SessionFactory() as session:
        events = list(
            session.scalars(
                select(AIUsageEvent).where(
                    AIUsageEvent.workflow_run_id == wf1_id,
                    AIUsageEvent.operation == "creative.candidate_dropped.invalid_envelope",
                )
            )
        )
        assert len(events) >= 1
        failed_run = session.get(WorkflowRun, wf1_id)
        assert failed_run is not None
        assert failed_run.counters["validation_failed"] == 1

    # 2. Ambiguous image -> stage ambiguous, no resend
    from app.imagegen.provider import ProviderError as ImageGenProviderError

    class AmbiguousImageGenProvider:
        def __init__(self) -> None:
            self.calls = 0

        async def submit(self, body: dict[str, Any], idempotency_key: str) -> list[str]:
            self.calls += 1
            raise ImageGenProviderError("submit_ambiguous")

    with SessionFactory() as session, session.begin():
        wf2 = create_workflow_run(
            session,
            DevelopmentRunCreate(
                mode=WorkflowMode.FIXTURE,
                provider_profile=ProviderProfile.MOCK,
                market_source_ids=[src_id],
                supplier_ids=[sup_id],
                market="US",
                target_ideas=1,
                max_candidates=1,
                max_images=2,
                max_cost_usd=Decimal("0.00"),
                snapshot_cutoff=None,
                reuse_existing_crawl=True,
            ),
            actor="test",
            settings=settings,
        )
        wf2_id = wf2.id

    ambig_img = AmbiguousImageGenProvider()
    monkeypatch.setattr("app.imagegen.worker.MockProvider", lambda: ambig_img)

    def _unique_cand_fixture(digest: str, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "candidates": [
                {
                    "title_en": "[MOCK] SYNTHETIC Ambiguous Visual Test",
                    "summary_vi": "[MOCK] SYNTHETIC Kiểm tra trạng thái ảnh không rõ kết quả.",
                    "target": {
                        "niche": "[MOCK] SYNTHETIC unique-ambig",
                        "recipient": "[MOCK] SYNTHETIC tester",
                        "occasion": [],
                        "emotion": "[MOCK] SYNTHETIC curiosity",
                    },
                    "concept": {
                        "story": "[MOCK] SYNTHETIC Unique lantern harbor compass story for ambiguous visual test",
                        "selling_angle": "[MOCK] SYNTHETIC Unique angle",
                        "difference": "[MOCK] SYNTHETIC Unique diff",
                    },
                    "art_direction": {
                        "style": "[MOCK] SYNTHETIC line art",
                        "pattern": "[MOCK] SYNTHETIC dots",
                        "palette": ["#123456"],
                        "typography": "[MOCK] SYNTHETIC sans",
                    },
                    "layout": {
                        "coordinate_system": "normalized_0_1",
                        "print_region": "front",
                        "zones": [
                            {"id": "z1", "rect": [0.2, 0.2, 0.5, 0.5], "asset_keys": ["a1", "t1"]}
                        ],
                        "layout_variants": [
                            {"count_range": [1, 2], "strategy": "unique ambiguous test layout"}
                        ],
                    },
                    "personalization": {
                        "fields": [
                            {
                                "key": "count",
                                "type": "integer_select",
                                "required": True,
                                "options": [1, 2],
                                "min": 1,
                                "max": 2,
                            },
                            {
                                "key": "name",
                                "type": "text",
                                "required": True,
                                "repeat_by": "count",
                                "max_length": 8,
                                "layer_slots": ["t1"],
                            },
                        ],
                        "dependencies": [],
                        "overflow_policy": "reject",
                        "defaults": {"count": 1},
                    },
                    "asset_plan": [
                        {
                            "key": "a1",
                            "kind": "original illustration",
                            "variants": [],
                            "anchor": "center",
                            "layer_order": 1,
                        },
                        {
                            "key": "t1",
                            "kind": "editable text",
                            "variants": [],
                            "anchor": "center",
                            "layer_order": 2,
                        },
                    ],
                    "visual_requests": [
                        {"role": "concept_artwork", "reference_policy": "blank_geometry_only"}
                    ],
                    "production": {
                        "status": "concept_only",
                        "complexity": "low",
                        "risks": ["[MOCK] test"],
                        "designer_checks": ["[MOCK] test"],
                    },
                }
            ]
        }

    class CustomReasoningProvider:
        async def generate(self, request: StructuredRequest) -> StructuredResult:
            payload = _unique_cand_fixture("ambig", request.response_json_schema)
            return StructuredResult(
                parsed_json=payload,
                raw_text=json.dumps(payload),
                usage=ProviderUsage(),
                provider="mock",
                model=None,
                latency_ms=0,
                finish_reason="[MOCK] stop",
            )

    providers2 = Providers(
        vision=MockStructuredProvider(),
        reasoning=CustomReasoningProvider(),  # type: ignore[arg-type]
        image=MuseImageProvider(MockImageGenProvider()),
    )
    asyncio.run(
        drain_workflow(SessionFactory, settings, store, providers=providers2, run_id=wf2_id)
    )
    assert ambig_img.calls == 1  # no resend after submit_ambiguous
    with SessionFactory() as session:
        ambig_jobs = list(
            session.scalars(
                select(WorkflowStageJob).where(
                    WorkflowStageJob.run_id == wf2_id,
                    WorkflowStageJob.stage == StageName.GENERATE_VISUAL,
                    WorkflowStageJob.state == StageState.AMBIGUOUS,
                )
            )
        )
        assert len(ambig_jobs) >= 1
        assert all(j.attempt == 1 for j in ambig_jobs)  # no resend


def test_unified_budget_shared_cap_across_vision_creative_and_workflow(
    db_engine: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Vision + creative + workflow share app.ai.budget daily cap; mock profile reserves 0."""
    SessionFactory = sessionmaker(bind=db_engine, expire_on_commit=False)
    settings = _make_settings(
        tmp_path,
        ai_live_enabled=True,
        gemini_api_key=SecretStr("test-key"),
        ai_vision_model="gemini-test-vision",
        ai_reasoning_model="gemini-test-reasoning",
        ai_daily_budget_usd=Decimal("0.20"),
        ai_run_budget_usd=Decimal("0.20"),
        ai_gemini_max_cost_per_call_usd=Decimal("0.10"),
        app_timezone="Asia/Ho_Chi_Minh",
    )
    monkeypatch.setattr("app.intelligence.vision.get_settings", lambda: settings)
    monkeypatch.setattr("app.creative.service.get_settings", lambda: settings)

    # Seed one AUTHORIZED_LIVE manifest + match
    with SessionFactory() as session, session.begin():
        from app.intelligence.manifests import build_manifest
        from app.models import (
            MarketProduct,
            ProductSnapshot,
            ProductSpec,
            SourceEvidence,
        )
        from app.schemas.enums import AccessStatus, EvidenceMethod

        now = datetime.now(UTC)
        src = Source(
            id=uuid4(),
            domain=f"live-{uuid4().hex[:6]}.example",
            access_status=AccessStatus.APPROVED,
            config={},
            permission_scope={"images": False},
            rate_limit={},
            retention_policy={},
        )
        session.add(src)
        session.flush()
        c_run = CrawlRun(
            id=uuid4(),
            source_id=src.id,
            status="succeeded",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            mode="live",
            levels=["discovery", "detail"],
            limits={},
            counters={},
        )
        session.add(c_run)
        session.flush()
        url = f"https://example.com/{uuid4().hex[:6]}"
        prod = MarketProduct(
            id=uuid4(),
            source_id=src.id,
            external_product_id=f"p-{uuid4().hex[:6]}",
            source_url=url,
            canonical_url=url,
            title="Live Test Ornament",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(prod)
        session.flush()
        ev = SourceEvidence(
            id=uuid4(),
            source_id=src.id,
            product_id=prod.id,
            crawl_run_id=c_run.id,
            url=prod.canonical_url,
            field_path="spec",
            method=EvidenceMethod.HTML,
            selector_or_json_path="[data-description]",
            raw_excerpt="ornament",
            parser_version="p1",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            captured_at=now,
        )
        session.add(ev)
        session.add(
            ProductSnapshot(
                id=uuid4(),
                product_id=prod.id,
                crawl_run_id=c_run.id,
                context_key='["US","en-us","USD","unknown"]',
                evidence_ids=[str(ev.id)],
                market_context={
                    "country": "US",
                    "locale": "en-US",
                    "currency": "USD",
                    "variant": None,
                },
                captured_at=now,
            )
        )
        session.add(
            ProductSpec(
                id=uuid4(),
                product_id=prod.id,
                product_type="ornament",
                material="ceramic",
                shape="circle",
                shape_mode="fixed",
                diameter_mm=Decimal("72"),
                field_evidence={"shape": {"observation": "observed", "evidence_ids": [str(ev.id)]}},
                parser_version="p1",
            )
        )
        session.flush()
        manifest_id = build_manifest(
            session,
            prod.id,
            policy_version="manifest.v1",
            store=LocalObjectStore(settings.object_storage_path),
        )

    # 1. Mock profile reserves 0 and does not consume daily cap
    with SessionFactory() as session, session.begin():
        mock_res = reserve_budget(
            session,
            settings=settings,
            profile=ProviderProfile.MOCK,
            amount_usd=Decimal("0.10"),
        )
        assert mock_res.amount_usd == Decimal(0)

    # 2. Vision (Gemini) call #1 consumes $0.10 of $0.20 daily cap
    class FakeGeminiVision(GeminiProvider):
        async def analyze(self, request: VisionRequest) -> StructuredResult:
            from app.intelligence.prompts import vision_v1
            from app.schemas.intelligence import CreativeFeaturesV1, ProductAnalysisV1

            payload = ProductAnalysisV1(
                product_id=prod.id,
                input_manifest_id=manifest_id,
                physical_hypotheses=[],
                creative_features=CreativeFeaturesV1(
                    niche=None,
                    recipients=[],
                    occasions=[],
                    emotional_value=None,
                    art_style=None,
                    pattern=None,
                    layout=None,
                    palette=[],
                    personalization_mechanisms=[],
                    selling_angle_hypothesis=None,
                ),
                uncertainties=[],
                evidence_refs=[ev.id],
                prompt_version=vision_v1.PROMPT_VERSION,
            ).model_dump(mode="json")
            return StructuredResult(
                parsed_json=payload,
                raw_text=json.dumps(payload),
                usage=ProviderUsage(input_tokens=100, output_tokens=100),
                provider="gemini",
                model="gemini-test-vision",
                latency_ms=5,
                finish_reason="STOP",
            )

    vision = FakeGeminiVision(api_key="test-key", model="gemini-test-vision", client=object())
    ana_id = asyncio.run(
        analyze(
            SessionFactory,
            manifest_id,
            vision,
            store=LocalObjectStore(settings.object_storage_path),
        )
    )
    with SessionFactory() as session:
        ana_row = session.get(ProductAnalysis, ana_id)
        assert ana_row is not None and ana_row.status == AnalysisStatus.SUCCEEDED, (
            ana_row.error if ana_row else None
        )

    # 3. Workflow reservation consumes the remaining $0.10 of $0.20 daily cap
    with SessionFactory() as session, session.begin():
        wf_res = reserve_budget(
            session,
            settings=settings,
            profile=ProviderProfile.CONFIGURED,
            amount_usd=Decimal("0.10"),
        )
        assert wf_res.scope_key == day_scope_key(settings)
        assert wf_res.status == ReservationStatus.RESERVED

    # 4. Creative (Gemini) call now sees daily cap exhausted ($0.20 / $0.20) -> budget_exceeded
    class FakeGeminiReasoning(GeminiProvider):
        async def generate(self, request: StructuredRequest) -> StructuredResult:
            raise AssertionError("Should not reach provider when daily cap is exhausted")

    with SessionFactory() as session, session.begin():
        sup = Supplier(
            id=uuid4(),
            code=f"LIVE-{uuid4().hex[:6]}",
            name="Live Sup",
            approval_status="approved",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
        session.add(sup)
        session.flush()
        blk = SupplierBlank(id=uuid4(), supplier_id=sup.id, sku="L1", variant_key="d")
        session.add(blk)
        session.flush()
        bre = BlankRevision(
            id=uuid4(),
            blank_id=blk.id,
            revision=1,
            spec={
                "schema_version": "1.0",
                "supplier_id": str(sup.id),
                "sku": "L1",
                "variant_key": "d",
                "product_type": "ornament",
                "material": "ceramic",
                "shape": "circle",
                "shape_mode": "fixed",
                "dimensions_mm": {"diameter": "72"},
                "print": {
                    "technology": "uv_print",
                    "sides": 1,
                    "regions": [
                        {
                            "key": "front",
                            "template_id": None,
                            "required_dpi": None,
                            "bleed_mm": None,
                            "safe_mask_ref": None,
                            "exclusion_mask_ref": None,
                            "allowed_formats": ["PNG"],
                        }
                    ],
                },
                "market": "US",
                "unit_cost": None,
                "currency": None,
                "shipping_cost": None,
                "lead_time_days": None,
                "availability": "available",
                "approval_status": "approved",
                "source_evidence_refs": ["ref"],
            },
            product_type="ornament",
            material="ceramic",
            shape="circle",
            market="US",
            approval_status="approved",
            availability="available",
            content_hash=uuid4().hex * 2,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            effective_at=datetime.now(UTC),
        )
        session.add(bre)
        session.flush()
        mat = SupplierMatch(
            id=uuid4(),
            manifest_id=manifest_id,
            blank_revision_id=bre.id,
            matcher_version="match.v1",
            status="exact_verified",
            score=Decimal("1.0"),
            components={},
            comparisons=[],
            reason_codes=[],
            review_status="pending",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
        session.add(mat)
        session.flush()
        match_id = mat.id

    with pytest.raises(AIProviderError) as exc_info:
        asyncio.run(
            CreativeServiceImpl().propose(
                SessionFactory,
                manifest_id,
                match_id,
                FakeGeminiReasoning(
                    api_key="test-key", model="gemini-test-reasoning", client=object()
                ),
                max_ideas=1,
                run_id=None,
            )
        )
    assert exc_info.value.code == "budget_exceeded"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("timeout", "uncertain"),
        ("network", "uncertain"),
        ("invalid_output", "consumed"),
        ("auth", "released"),
    ],
)
def test_failed_calls_retain_potential_charges(
    db_session: Any, tmp_path: Path, code: str, expected: str
) -> None:
    settings = _make_settings(tmp_path, ai_daily_budget_usd=Decimal("0.10"))
    reservation = reserve_budget(
        db_session,
        settings=settings,
        profile=ProviderProfile.CONFIGURED,
        amount_usd=Decimal("0.10"),
    )
    settle_failed_call(
        db_session, reservation.id, AIProviderError(code), profile=ProviderProfile.CONFIGURED
    )
    assert reservation.status == expected
    if expected != "released":
        with pytest.raises(AIProviderError, match="budget_exceeded"):
            reserve_budget(
                db_session,
                settings=settings,
                profile=ProviderProfile.CONFIGURED,
                amount_usd=Decimal("0.01"),
            )


def test_run_scoped_image_tick_leaves_unrelated_work_untouched(
    db_engine: Any, tmp_path: Path
) -> None:
    from app.imagegen.worker import process_next

    sessions = sessionmaker(bind=db_engine, expire_on_commit=False)
    settings = _make_settings(tmp_path)
    with sessions() as session, session.begin():
        generation = ImageGeneration(
            prompt="SYNTHETIC unrelated image",
            provider="muse",
            mode="text",
            repeat=1,
            status="queued",
            idempotency_key=str(uuid4()),
        )
        session.add(generation)
        session.flush()
        generation_id = generation.id
    assert not asyncio.run(
        process_next(
            sessions,
            settings,
            LocalObjectStore(settings.object_storage_path),
            "test",
            workflow_run_id=uuid4(),
        )
    )
    with sessions() as session:
        assert session.get(ImageGeneration, generation_id).status == "queued"
