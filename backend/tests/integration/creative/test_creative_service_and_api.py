import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.ai.base import AIProviderError, ReasoningProvider
from app.ai.providers.mock import MockStructuredProvider
from app.api.ideas import get_registry
from app.api.main import create_app
from app.creative.context import assemble
from app.creative.errors import CreativeError
from app.creative.service import CreativeServiceImpl
from app.db import get_session
from app.models import (
    AIUsageEvent,
    AnalysisInputManifest,
    BlankRevision,
    ConceptFamily,
    IdeaReference,
    IdeaRevision,
    IdeaVisual,
    ImageGeneration,
    MarketProduct,
    PrintTemplate,
    ProductAnalysis,
    ProductIdea,
    Source,
    Supplier,
    SupplierBlank,
    SupplierMatch,
)
from app.schemas.ai import ProviderUsage, StructuredRequest, StructuredResult
from app.schemas.enums import (
    AnalysisStatus,
    Availability,
    CostStatus,
    DataOrigin,
    IdeaPipelineStatus,
    IdeaReviewStatus,
    MatchReviewStatus,
    MatchStatus,
    SupplierApproval,
    TemplateStatus,
    VisualRole,
)
from app.schemas.intelligence import AnalysisInputManifestV1, CreativeFeaturesV1, ProductAnalysisV1
from app.schemas.suppliers import (
    BlankPrintV1,
    BlankRevisionV1,
    DimensionsMMV1,
    GeometryShapeV1,
    PrintRegionGeometryV1,
    PrintRegionV1,
)

NOW = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)


def _seed_inputs(
    session: Session,
    *,
    match_status: MatchStatus = MatchStatus.EXACT_VERIFIED,
    match_review_status: MatchReviewStatus = MatchReviewStatus.PENDING,
    reviewed_by: str | None = None,
    reviewed_at: datetime | None = None,
    with_template: bool = True,
    story_suffix: str = "",
) -> dict[str, Any]:
    uid = uuid4().hex[:12]
    source = Source(domain=f"{uid}.invalid", config={"selector_version": "fixture-v1"})
    session.add(source)
    session.flush()

    product = MarketProduct(
        source_id=source.id,
        source_url=f"https://{source.domain}/p/{uid}",
        canonical_url=f"https://{source.domain}/p/{uid}",
        title=f"[MOCK] Product {uid}",
        data_origin=DataOrigin.FIXTURE,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    session.add(product)
    session.flush()

    evidence_id = uuid4()
    manifest_id = uuid4()
    manifest_payload = AnalysisInputManifestV1(
        product_id=product.id,
        snapshot_id=None,
        snapshot_captured_at=NOW,
        personalization_config_id=None,
        personalization_hash=None,
        evidence_ids=[evidence_id],
        images=[],
        data_origin=DataOrigin.FIXTURE,
        policy_version="manifest.v1",
        diagnostics=[],
    ).model_dump(mode="json")
    manifest = AnalysisInputManifest(
        id=manifest_id,
        product_id=product.id,
        data_origin=DataOrigin.FIXTURE,
        policy_version="manifest.v1",
        input_hash=hashlib.sha256(uid.encode()).hexdigest(),
        manifest=manifest_payload,
        created_at=NOW,
    )
    session.add(manifest)
    session.flush()

    analysis_payload = ProductAnalysisV1(
        product_id=product.id,
        input_manifest_id=manifest_id,
        physical_hypotheses=[],
        creative_features=CreativeFeaturesV1(
            niche=f"friendship_{uid}" if not story_suffix else "friendship",
            recipients=["best_friend"],
            occasions=["birthday", "christmas"],
            emotional_value="shared_rituals",
            art_style="watercolor",
            pattern="botanical",
            layout="centered",
            palette=["#F4E8D8", "#426A68"],
            personalization_mechanisms=["count", "name"],
            selling_angle_hypothesis="Shared keepsake",
        ),
        uncertainties=[],
        evidence_refs=[evidence_id],
        prompt_version="vision.v1",
    ).model_dump(mode="json")
    analysis = ProductAnalysis(
        id=uuid4(),
        manifest_id=manifest_id,
        cache_key=f"cache:{uid}",
        provider="mock",
        model="mock-v1",
        prompt_version="vision.v1",
        schema_version="1.0",
        status=AnalysisStatus.SUCCEEDED,
        result=analysis_payload,
        cost_status=CostStatus.ACTUAL,
        data_origin=DataOrigin.FIXTURE,
        created_at=NOW,
    )
    session.add(analysis)
    session.flush()

    supplier = Supplier(
        id=uuid4(),
        code=f"SUP-{uid}",
        name="SYNTHETIC Supplier",
        approval_status=SupplierApproval.APPROVED,
        data_origin=DataOrigin.FIXTURE,
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(supplier)
    session.flush()

    blank_identity = SupplierBlank(
        id=uuid4(),
        supplier_id=supplier.id,
        sku=f"DEMO-CERAMIC-{uid}",
        variant_key="3in",
        created_at=NOW,
    )
    session.add(blank_identity)
    session.flush()

    template_id = uuid4()
    blank_spec = BlankRevisionV1(
        supplier_id=supplier.id,
        sku=blank_identity.sku,
        variant_key="3in",
        product_type="ornament",
        material="ceramic",
        shape="circle",
        shape_mode="fixed",
        dimensions_mm=DimensionsMMV1(diameter=Decimal("75")),
        print=BlankPrintV1(
            technology="sublimation",
            sides=1,
            regions=[
                PrintRegionV1(
                    key="front",
                    template_id=template_id if with_template else None,
                    required_dpi=300,
                    bleed_mm=Decimal("2"),
                    safe_mask_ref=None,
                    exclusion_mask_ref=None,
                    allowed_formats=["png"],
                )
            ],
        ),
        market="US",
        unit_cost=Decimal("2.50"),
        currency="USD",
        shipping_cost=Decimal("1.50"),
        lead_time_days=5,
        availability=Availability.AVAILABLE,
        approval_status=SupplierApproval.APPROVED,
        source_evidence_refs=[],
    )
    blank_rev = BlankRevision(
        id=uuid4(),
        blank_id=blank_identity.id,
        revision=1,
        spec=blank_spec.model_dump(mode="json"),
        product_type="ornament",
        material="ceramic",
        shape="circle",
        market="US",
        approval_status=SupplierApproval.APPROVED,
        availability=Availability.AVAILABLE,
        unit_cost=Decimal("2.50"),
        currency="USD",
        content_hash=hashlib.sha256(f"blank:{uid}".encode()).hexdigest(),
        data_origin=DataOrigin.FIXTURE,
        effective_at=NOW,
        created_at=NOW,
    )
    session.add(blank_rev)
    session.flush()
    blank_identity.current_revision_id = blank_rev.id

    if with_template:
        tpl_geom = PrintRegionGeometryV1(
            coordinate_system="normalized_0_1",
            canvas_w=1.0,
            canvas_h=1.0,
            safe=[GeometryShapeV1(rect=(0.1, 0.16, 0.8, 0.74))],
            bleed=[GeometryShapeV1(rect=(0.05, 0.05, 0.9, 0.9))],
            exclusion=[GeometryShapeV1(rect=(0.45, 0.04, 0.10, 0.10))],
            side="front",
        )
        session.add(
            PrintTemplate(
                id=template_id,
                blank_revision_id=blank_rev.id,
                region_key="front",
                status=TemplateStatus.VERIFIED,
                geometry=tpl_geom.model_dump(mode="json"),
                created_at=NOW,
            )
        )
        session.flush()

    match = SupplierMatch(
        id=uuid4(),
        manifest_id=manifest_id,
        analysis_id=analysis.id,
        blank_revision_id=blank_rev.id,
        matcher_version="match.v1",
        status=match_status,
        score=Decimal("0.9000"),
        components={},
        comparisons={},
        reason_codes=[],
        review_status=match_review_status,
        reviewed_by=reviewed_by,
        review_reason="accepted" if reviewed_by else None,
        reviewed_at=reviewed_at,
        data_origin=DataOrigin.FIXTURE,
        created_at=NOW,
    )
    session.add(match)
    session.flush()

    return {
        "uid": uid,
        "source_id": source.id,
        "product_id": product.id,
        "manifest_id": manifest_id,
        "analysis_id": analysis.id,
        "match_id": match.id,
        "blank_id": blank_identity.id,
        "blank_revision_id": blank_rev.id,
        "supplier_id": supplier.id,
        "evidence_id": evidence_id,
        "template_id": template_id if with_template else None,
    }


def _cleanup_committed(
    db_engine: Any,
    seeded: list[dict[str, Any]],
    revision_ids: list[UUID],
) -> None:
    manifest_ids = [s["manifest_id"] for s in seeded]
    blank_ids = [s["blank_id"] for s in seeded]
    blank_rev_ids = [s["blank_revision_id"] for s in seeded]
    supplier_ids = [s["supplier_id"] for s in seeded]
    product_ids = [s["product_id"] for s in seeded]
    source_ids = [s["source_id"] for s in seeded]
    with Session(db_engine) as s, s.begin():
        idea_ids = list(
            s.scalars(
                select(IdeaRevision.idea_id).where(IdeaRevision.id.in_(revision_ids))
            )
            if revision_ids
            else []
        )
        family_ids = (
            list(
                s.scalars(
                    select(ProductIdea.concept_family_id).where(ProductIdea.id.in_(idea_ids))
                )
            )
            if idea_ids
            else []
        )
        s.execute(delete(AIUsageEvent).where(AIUsageEvent.entity_id.in_(manifest_ids)))
        if revision_ids:
            s.execute(
                delete(IdeaReference).where(IdeaReference.idea_revision_id.in_(revision_ids))
            )
        if idea_ids:
            s.execute(
                update(ProductIdea)
                .where(ProductIdea.id.in_(idea_ids))
                .values(current_revision_id=None)
            )
            s.execute(delete(IdeaRevision).where(IdeaRevision.idea_id.in_(idea_ids)))
            s.execute(delete(ProductIdea).where(ProductIdea.id.in_(idea_ids)))
        if family_ids:
            s.execute(delete(ConceptFamily).where(ConceptFamily.id.in_(family_ids)))
        s.execute(delete(SupplierMatch).where(SupplierMatch.manifest_id.in_(manifest_ids)))
        s.execute(delete(PrintTemplate).where(PrintTemplate.blank_revision_id.in_(blank_rev_ids)))
        s.execute(
            update(SupplierBlank)
            .where(SupplierBlank.id.in_(blank_ids))
            .values(current_revision_id=None)
        )
        s.execute(delete(BlankRevision).where(BlankRevision.id.in_(blank_rev_ids)))
        s.execute(delete(SupplierBlank).where(SupplierBlank.id.in_(blank_ids)))
        s.execute(delete(Supplier).where(Supplier.id.in_(supplier_ids)))
        s.execute(delete(ProductAnalysis).where(ProductAnalysis.manifest_id.in_(manifest_ids)))
        s.execute(delete(AnalysisInputManifest).where(AnalysisInputManifest.id.in_(manifest_ids)))
        s.execute(delete(MarketProduct).where(MarketProduct.id.in_(product_ids)))
        s.execute(delete(Source).where(Source.id.in_(source_ids)))


def _valid_candidate(
    *,
    title: str = "[MOCK] Trail Markers",
    story: str = "[MOCK] Original trail markers connecting personal milestones",
    zone_rect: list[float] | None = None,
    max_count: int = 2,
    extra_mech: bool = False,
) -> dict[str, Any]:
    fields: list[dict[str, Any]] = [
        {
            "key": "count",
            "type": "integer_select",
            "required": True,
            "options": list(range(1, max_count + 1)),
            "min": 1,
            "max": max_count,
        },
        {
            "key": "name",
            "type": "text",
            "required": True,
            "repeat_by": "count",
            "max_length": 8,
            "layer_slots": ["name_text"],
        },
    ]
    if extra_mech:
        fields.append({"key": "gift_wrap", "type": "boolean", "required": False})
    return {
        "title_en": title,
        "summary_vi": "[MOCK] Moi ten la mot dau moc tren hanh trinh chung.",
        "target": {
            "niche": "friendship",
            "recipient": "best_friend",
            "occasion": ["birthday"],
            "emotion": "shared_journey",
        },
        "concept": {
            "story": story,
            "selling_angle": "[MOCK] Celebrate a shared journey",
            "difference": "[MOCK] Stacked trail markers rather than back-view characters",
        },
        "art_direction": {
            "style": "[MOCK] original line art",
            "pattern": "[MOCK] trail dots",
            "palette": ["#345678"],
            "typography": "[MOCK] open-license readable sans",
        },
        "layout": {
            "coordinate_system": "normalized_0_1",
            "print_region": "front",
            "zones": [
                {
                    "id": "markers",
                    "rect": zone_rect or [0.20, 0.35, 0.60, 0.40],
                    "asset_keys": ["marker", "name_text"],
                }
            ],
            "layout_variants": [
                {"count_range": [1, max_count], "strategy": "stacked trail marker rows"}
            ],
        },
        "personalization": {
            "fields": fields,
            "dependencies": [],
            "overflow_policy": "reject",
            "defaults": {"count": 1},
        },
        "asset_plan": [
            {
                "key": "marker",
                "kind": "original illustration",
                "variants": [],
                "anchor": "center",
                "layer_order": 1,
            },
            {
                "key": "name_text",
                "kind": "editable text",
                "variants": [],
                "anchor": "center",
                "layer_order": 2,
            },
        ],
        "visual_requests": [
            {"role": "concept_artwork", "reference_policy": "blank_geometry_only"},
            {"role": "product_mockup", "reference_policy": "original_artwork_plus_blank"},
        ],
        "production": {
            "status": "concept_only",
            "complexity": "low",
            "risks": ["[MOCK] Verify physical text size"],
            "designer_checks": ["[MOCK] font rights, supplier print proof"],
        },
    }


def test_ineligible_blank_refused_and_accepted_compatible_allowed(db_session: Session) -> None:
    incompatible = _seed_inputs(db_session, match_status=MatchStatus.INCOMPATIBLE)
    with pytest.raises(CreativeError) as exc:
        assemble(db_session, incompatible["manifest_id"], incompatible["match_id"])
    assert exc.value.code == "blank_not_eligible"

    unaccepted = _seed_inputs(
        db_session,
        match_status=MatchStatus.COMPATIBLE_WITH_CHANGES,
        match_review_status=MatchReviewStatus.PENDING,
    )
    with pytest.raises(CreativeError) as exc2:
        assemble(db_session, unaccepted["manifest_id"], unaccepted["match_id"])
    assert exc2.value.code == "blank_not_eligible"

    accepted = _seed_inputs(
        db_session,
        match_status=MatchStatus.COMPATIBLE_WITH_CHANGES,
        match_review_status=MatchReviewStatus.ACCEPTED,
        reviewed_by="admin",
        reviewed_at=NOW,
    )
    ctx = assemble(db_session, accepted["manifest_id"], accepted["match_id"])
    assert ctx.blank_revision_id == accepted["blank_revision_id"]


@pytest.mark.asyncio
async def test_propose_no_txn_during_provider_call_and_idempotent_replay(db_engine) -> None:
    SessionFactory = sessionmaker(bind=db_engine, expire_on_commit=False)
    with SessionFactory() as s, s.begin():
        ids = _seed_inputs(s)

    active_sessions: list[Session] = []

    def tracked_sessions() -> Session:
        sess = SessionFactory()
        active_sessions.append(sess)
        return sess

    class TrackingMockProvider(MockStructuredProvider):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        async def generate(self, request: StructuredRequest) -> StructuredResult:
            # Verify no open session holds an active DB transaction during external provider call
            assert all(not s.in_transaction() for s in active_sessions)
            self.calls += 1
            return await super().generate(request)

    provider = TrackingMockProvider()
    service = CreativeServiceImpl()
    rev_ids: list[UUID] = []
    try:
        rev_ids = await service.propose(
            tracked_sessions,
            ids["manifest_id"],
            ids["match_id"],
            provider,
            max_ideas=2,
            run_id=None,
        )
        assert len(rev_ids) == 1
        assert provider.calls == 1

        # Idempotent replay: same inputs -> same revision IDs, zero new provider calls
        replay_ids = await service.propose(
            tracked_sessions,
            ids["manifest_id"],
            ids["match_id"],
            provider,
            max_ideas=2,
            run_id=None,
        )
        assert replay_ids == rev_ids
        assert provider.calls == 1

        with SessionFactory() as s:
            rev = s.get(IdeaRevision, rev_ids[0])
            assert rev is not None
            assert rev.blank_revision_id == ids["blank_revision_id"]
            usage_count = s.scalar(
                select(func.count())
                .select_from(AIUsageEvent)
                .where(AIUsageEvent.entity_id == ids["manifest_id"])
            )
            assert usage_count == 1
    finally:
        _cleanup_committed(db_engine, [ids], rev_ids)


@pytest.mark.asyncio
async def test_invalid_ai_output_bounded_repair_and_drop_with_reason(db_engine) -> None:
    SessionFactory = sessionmaker(bind=db_engine, expire_on_commit=False)
    with SessionFactory() as s, s.begin():
        ids1 = _seed_inputs(s)
        ids2 = _seed_inputs(s)
        ids3 = _seed_inputs(s)

    class ScriptedProvider(ReasoningProvider):
        def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
            self._responses = list(responses)
            self.calls = 0

        async def generate(self, request: StructuredRequest) -> StructuredResult:
            self.calls += 1
            item = self._responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return StructuredResult(
                provider="mock",
                model="mock-v1",
                raw_text=json.dumps(item),
                parsed_json=item,
                usage=ProviderUsage(input_tokens=10, output_tokens=20),
                latency_ms=1,
                finish_reason="stop",
            )

    service = CreativeServiceImpl()
    out1: list[UUID] = []
    try:
        # Case 1: Invalid candidate repaired on bounded 2nd attempt
        bad_zone = _valid_candidate(
            title=f"[MOCK] Repaired {ids1['uid']}",
            story=f"[MOCK] Unique repaired story {ids1['uid']}",
            zone_rect=[0.45, 0.04, 0.10, 0.10],  # Inside exclusion hole
        )
        good_cand = _valid_candidate(
            title=f"[MOCK] Repaired {ids1['uid']}",
            story=f"[MOCK] Unique repaired story {ids1['uid']}",
        )
        p1 = ScriptedProvider([{"candidates": [bad_zone]}, {"candidates": [good_cand]}])
        out1 = await service.propose(
            lambda: SessionFactory(),
            ids1["manifest_id"],
            ids1["match_id"],
            p1,
            max_ideas=1,
            run_id=None,
        )
        assert len(out1) == 1
        assert p1.calls == 2

        # Case 2: Invalid candidate fails both attempts -> dropped with recorded reason
        p2 = ScriptedProvider([{"candidates": [bad_zone]}, {"candidates": [bad_zone]}])
        out2 = await service.propose(
            lambda: SessionFactory(),
            ids2["manifest_id"],
            ids2["match_id"],
            p2,
            max_ideas=1,
            run_id=None,
        )
        assert out2 == []
        assert p2.calls == 2
        with SessionFactory() as s:
            events = list(
                s.scalars(
                    select(AIUsageEvent.operation).where(
                        AIUsageEvent.entity_id == ids2["manifest_id"]
                    )
                )
            )
            assert "creative.candidate_dropped.validation_failed" in events

        # Case 3: Provider raises invalid_output twice -> dropped with invalid_envelope
        err = AIProviderError("invalid_output", retryable=False)
        p3 = ScriptedProvider([err, err])
        out3 = await service.propose(
            lambda: SessionFactory(),
            ids3["manifest_id"],
            ids3["match_id"],
            p3,
            max_ideas=1,
            run_id=None,
        )
        assert out3 == []
        assert p3.calls == 2
        with SessionFactory() as s:
            events3 = list(
                s.scalars(
                    select(AIUsageEvent.operation).where(
                        AIUsageEvent.entity_id == ids3["manifest_id"]
                    )
                )
            )
            assert "creative.candidate_dropped.invalid_envelope" in events3
    finally:
        _cleanup_committed(db_engine, [ids1, ids2, ids3], out1)


@pytest.mark.asyncio
async def test_exact_dup_reuse_and_near_dup_family_link(db_engine) -> None:
    SessionFactory = sessionmaker(bind=db_engine, expire_on_commit=False)
    with SessionFactory() as s, s.begin():
        ids1 = _seed_inputs(s)
        ids2 = _seed_inputs(s)
        ids3 = _seed_inputs(s)

    class SingleProvider(ReasoningProvider):
        def __init__(self, cand: dict[str, Any]) -> None:
            self.cand = cand

        async def generate(self, request: StructuredRequest) -> StructuredResult:
            return StructuredResult(
                provider="mock",
                model="mock-v1",
                raw_text=json.dumps({"candidates": [self.cand]}),
                parsed_json={"candidates": [self.cand]},
                usage=ProviderUsage(input_tokens=5, output_tokens=5),
                latency_ms=1,
                finish_reason="stop",
            )

    service = CreativeServiceImpl(near_threshold=0.6)
    revs1: list[UUID] = []
    revs3: list[UUID] = []
    try:
        tag = uuid4().hex[:8]
        base_story = f"Stargazing lanterns {tag} floating across midnight lake"
        c1 = _valid_candidate(title=f"Lantern Lake {tag}", story=base_story)
        revs1 = await service.propose(
            lambda: SessionFactory(),
            ids1["manifest_id"],
            ids1["match_id"],
            SingleProvider(c1),
            max_ideas=1,
            run_id=None,
        )
        assert len(revs1) == 1

        # Exact duplicate from different manifest -> reuses existing revision, records duplicate_rejected
        revs2 = await service.propose(
            lambda: SessionFactory(),
            ids2["manifest_id"],
            ids2["match_id"],
            SingleProvider(c1),
            max_ideas=1,
            run_id=None,
        )
        assert revs2 == revs1
        with SessionFactory() as s:
            ops = list(
                s.scalars(
                    select(AIUsageEvent.operation).where(
                        AIUsageEvent.entity_id == ids2["manifest_id"]
                    )
                )
            )
            assert "creative.duplicate_rejected" in ops

        # Near duplicate (same story words + extra mechanism so fingerprint differs, Jaccard >= 0.6)
        c3 = _valid_candidate(
            title=f"Lantern Lake {tag}",
            story=f"Stargazing lanterns {tag} floating across calm midnight lake",
            extra_mech=True,
        )
        revs3 = await service.propose(
            lambda: SessionFactory(),
            ids3["manifest_id"],
            ids3["match_id"],
            SingleProvider(c3),
            max_ideas=1,
            run_id=None,
        )
        assert len(revs3) == 1
        assert revs3[0] != revs1[0]
        with SessionFactory() as s:
            r1 = s.get(IdeaRevision, revs1[0])
            r3 = s.get(IdeaRevision, revs3[0])
            assert r1 is not None and r3 is not None
            i1 = s.get(ProductIdea, r1.idea_id)
            i3 = s.get(ProductIdea, r3.idea_id)
            assert i1 is not None and i3 is not None
            assert i1.concept_family_id == i3.concept_family_id
            assert i3.pipeline_status == IdeaPipelineStatus.NEEDS_REVIEW
            codes = {c["code"] for c in r3.validation["checks"]}
            assert "near_duplicate" in codes
            assert "dedup_comparison" in codes
    finally:
        _cleanup_committed(db_engine, [ids1, ids2, ids3], revs1 + revs3)


def test_revisions_reviews_brief_and_api_auth_pagination(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _seed_inputs(db_session, with_template=False)
    # Create an idea with needs_review (template missing)
    family = ConceptFamily(
        id=uuid4(),
        product_type="ornament",
        fingerprint=hashlib.sha256(f"fam:{ids['uid']}".encode()).hexdigest(),
        label="[MOCK] Family",
        data_origin=DataOrigin.FIXTURE,
        created_at=NOW,
    )
    db_session.add(family)
    db_session.flush()

    idea = ProductIdea(
        id=uuid4(),
        concept_family_id=family.id,
        fingerprint=hashlib.sha256(f"idea:{ids['uid']}".encode()).hexdigest(),
        pipeline_status=IdeaPipelineStatus.NEEDS_REVIEW,
        review_status=IdeaReviewStatus.PENDING,
        data_origin=DataOrigin.FIXTURE,
        score=Decimal("0.8500"),
        created_at=NOW,
        updated_at=NOW,
    )
    db_session.add(idea)
    db_session.flush()

    spec_dict = _valid_candidate(title=f"[MOCK] Brief Test {ids['uid']}")
    spec_dict["market_reference_ids"] = [str(ids["manifest_id"])]
    spec_dict["evidence_refs"] = [str(ids["evidence_id"])]
    spec_dict["blank_revision_id"] = str(ids["blank_revision_id"])
    spec_dict["layout"]["template_revision_id"] = None

    rev1 = IdeaRevision(
        id=uuid4(),
        idea_id=idea.id,
        revision=1,
        spec=spec_dict,
        spec_hash=hashlib.sha256(json.dumps(spec_dict, sort_keys=True).encode()).hexdigest(),
        blank_revision_id=ids["blank_revision_id"],
        validation_status="needs_review",
        validation={
            "checks": [
                {
                    "code": "template_missing",
                    "passed": False,
                    "severity": "warning",
                    "message": "missing",
                    "path": "layout.template_revision_id",
                }
            ]
        },
        provider="mock",
        model="mock-v1",
        prompt_version="creative.v1",
        created_by="test",
        created_at=NOW,
    )
    db_session.add(rev1)
    db_session.flush()
    db_session.add(
        IdeaReference(
            idea_revision_id=rev1.id,
            manifest_id=ids["manifest_id"],
            analysis_id=ids["analysis_id"],
            match_id=ids["match_id"],
            evidence_ids=[str(ids["evidence_id"])],
        )
    )
    idea.current_revision_id = rev1.id
    db_session.flush()

    # Auth enforcement test
    monkeypatch.setenv("API_KEYS", "read-key:researcher:reader,admin-key:admin:admin")
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session

    class FakeVisualService:
        def __init__(self) -> None:
            self.called_with: tuple[UUID, list[VisualRole]] | None = None

        def request_visuals(
            self,
            session: Session,
            idea_revision_id: UUID,
            *,
            roles: list[VisualRole],
            run_id: UUID | None,
        ) -> list[UUID]:
            self.called_with = (idea_revision_id, roles)
            gen = ImageGeneration(
                id=uuid4(),
                prompt="[MOCK] concept",
                mode="text",
                repeat=1,
                provider="muse",
                status="queued",
                data_origin=DataOrigin.FIXTURE,
                idempotency_key=f"vis:{uuid4().hex}",
            )
            session.add(gen)
            session.flush()
            vis = IdeaVisual(
                id=uuid4(),
                idea_revision_id=idea_revision_id,
                image_generation_id=gen.id,
                role=roles[0],
                qa_status="pending",
                data_origin=DataOrigin.FIXTURE,
            )
            session.add(vis)
            session.flush()
            return [vis.id]

    fake_visuals = FakeVisualService()

    class FakeRegistry:
        visuals = fake_visuals

    app.dependency_overrides[get_registry] = lambda: FakeRegistry()

    with TestClient(app, raise_server_exceptions=False) as client:
        # Unauthenticated -> 401
        assert client.get("/api/v1/ideas").status_code == 401
        # Researcher cannot POST -> 403
        assert (
            client.post(
                f"/api/v1/ideas/{idea.id}/reviews",
                headers={"X-API-Key": "read-key"},
                json={"idea_revision_id": str(rev1.id), "decision": "saved"},
            ).status_code
            == 403
        )

        admin_h = {"X-API-Key": "admin-key"}
        # List & Detail
        listed = client.get("/api/v1/ideas?limit=1", headers=admin_h)
        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 1

        detail_resp = client.get(f"/api/v1/ideas/{idea.id}", headers=admin_h)
        assert detail_resp.status_code == 200
        assert detail_resp.json()["id"] == str(idea.id)

        # Stale review -> 409
        stale = client.post(
            f"/api/v1/ideas/{idea.id}/reviews",
            headers=admin_h,
            json={
                "idea_revision_id": str(rev1.id),
                "expected_revision_id": str(uuid4()),
                "decision": "saved",
            },
        )
        assert stale.status_code == 409

        # Reject without reason -> 422
        no_reason = client.post(
            f"/api/v1/ideas/{idea.id}/reviews",
            headers=admin_h,
            json={"idea_revision_id": str(rev1.id), "decision": "rejected"},
        )
        assert no_reason.status_code == 422

        # Approve non-ready -> 409
        not_ready = client.post(
            f"/api/v1/ideas/{idea.id}/reviews",
            headers=admin_h,
            json={"idea_revision_id": str(rev1.id), "decision": "approved"},
        )
        assert not_ready.status_code == 409

        # Brief before approval -> 409
        assert client.get(f"/api/v1/ideas/{idea.id}/brief", headers=admin_h).status_code == 409

        # Add verified template & newer blank revision; revision 2 must still pin rev1's blank_revision_id!
        tpl_id = uuid4()
        db_session.add(
            PrintTemplate(
                id=tpl_id,
                blank_revision_id=ids["blank_revision_id"],
                region_key="front",
                status=TemplateStatus.VERIFIED,
                geometry=PrintRegionGeometryV1(
                    coordinate_system="normalized_0_1",
                    canvas_w=1.0,
                    canvas_h=1.0,
                    safe=[GeometryShapeV1(rect=(0.1, 0.16, 0.8, 0.74))],
                    bleed=[GeometryShapeV1(rect=(0.05, 0.05, 0.9, 0.9))],
                    exclusion=[GeometryShapeV1(rect=(0.45, 0.04, 0.10, 0.10))],
                    side="front",
                ).model_dump(mode="json"),
                created_at=NOW,
            )
        )
        db_session.flush()

        new_spec = json.loads(json.dumps(spec_dict))
        new_spec["layout"]["template_revision_id"] = str(tpl_id)
        rev2_resp = client.post(
            f"/api/v1/ideas/{idea.id}/revisions",
            headers={**admin_h, "Idempotency-Key": "rev2-key"},
            json={"parent_revision_id": str(rev1.id), "spec": new_spec},
        )
        assert rev2_resp.status_code == 200, rev2_resp.text
        rev2_id = rev2_resp.json()["id"]
        assert rev2_resp.json()["revision"] == 2
        assert rev2_resp.json()["spec"]["blank_revision_id"] == str(ids["blank_revision_id"])

        # Idempotent replay on revisions
        rev2_replay = client.post(
            f"/api/v1/ideas/{idea.id}/revisions",
            headers={**admin_h, "Idempotency-Key": "rev2-key"},
            json={"parent_revision_id": str(rev1.id), "spec": new_spec},
        )
        assert rev2_replay.status_code == 200
        assert rev2_replay.json()["id"] == rev2_id

        # Approve rev2 -> 200
        approved = client.post(
            f"/api/v1/ideas/{idea.id}/reviews",
            headers={**admin_h, "Idempotency-Key": "approve-key"},
            json={
                "idea_revision_id": rev2_id,
                "expected_revision_id": rev2_id,
                "decision": "approved",
            },
        )
        assert approved.status_code == 200, approved.text

        # Brief JSON & Markdown now succeed
        brief_json = client.get(f"/api/v1/ideas/{idea.id}/brief", headers=admin_h)
        assert brief_json.status_code == 200
        assert brief_json.json()["idea_revision_id"] == rev2_id

        brief_md = client.get(f"/api/v1/ideas/{idea.id}/brief.md", headers=admin_h)
        assert brief_md.status_code == 200
        assert "text/markdown" in brief_md.headers["content-type"]
        assert rev2_id in brief_md.text
        assert "concept only - not print-ready" in brief_md.text
        assert "nhà thiết kế" in brief_md.text

        # Visuals endpoint calls registry.visuals.request_visuals
        vis_resp = client.post(
            f"/api/v1/ideas/{idea.id}/visuals",
            headers=admin_h,
            json={"idea_revision_id": rev2_id, "roles": ["concept_artwork"]},
        )
        assert vis_resp.status_code == 200
        assert len(vis_resp.json()["items"]) == 1
        assert fake_visuals.called_with == (UUID(rev2_id), [VisualRole.CONCEPT_ARTWORK])
