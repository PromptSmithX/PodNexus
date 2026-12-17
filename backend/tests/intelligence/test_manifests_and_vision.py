import asyncio
import hashlib
import io
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers.mock import MockStructuredProvider
from app.ai.registry import Providers
from app.intelligence.manifests import build_manifest, bundle_key, load_bundle
from app.intelligence.prompts import vision_v1
from app.intelligence.runner import run_pending_analyses
from app.intelligence.service import IntelligenceServiceImpl
from app.intelligence.vision import analyze, enqueue_analysis
from app.models import (
    AIUsageEvent,
    AnalysisInputManifest,
    CrawlRun,
    MarketOpportunityScore,
    MarketProduct,
    PersonalizationConfig,
    ProductAnalysis,
    ProductImage,
    ProductSnapshot,
    ProductSpec,
    Source,
    SourceEvidence,
)
from app.schemas.ai import ProviderUsage, StructuredResult, VisionRequest
from app.schemas.enums import (
    AnalysisStatus,
    DataOrigin,
    DownloadStatus,
    EvidenceMethod,
    ImageRole,
    ObservationBasis,
    RatingScope,
    RunState,
)
from app.schemas.intelligence import (
    AnalysisInputManifestV1,
    CreativeFeaturesV1,
    PhysicalHypothesisV1,
    ProductAnalysisV1,
)
from app.storage import LocalObjectStore


def _png_bytes(width: int = 1200, height: int = 1200) -> bytes:
    img = Image.new("RGB", (width, height), color=(200, 120, 80))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _seed_product(
    session: Session,
    store: LocalObjectStore,
    *,
    with_image: bool = True,
    allowed_image: bool = True,
    title: str = "SYNTHETIC Best Friends Ornament test@example.com +1 555-123-4567",
) -> tuple[UUID, UUID, UUID]:
    now = datetime.now(UTC)
    source = Source(
        id=uuid4(),
        domain=f"pawfecthouse-{uuid4().hex[:8]}.example",
        permission_scope={"images": True, "levels": ["detail"]},
        config={"allowed_hosts": ["pawfecthouse.com"], "image_cdn_hosts": ["cdn.pawfecthouse.com"]},
    )
    run = CrawlRun(
        id=uuid4(),
        source_id=source.id,
        levels=["detail"],
        mode="fixture",
        status=RunState.SUCCEEDED,
        data_origin=DataOrigin.FIXTURE,
        started_at=now - timedelta(minutes=5),
        finished_at=now,
    )
    product = MarketProduct(
        id=uuid4(),
        source_id=source.id,
        external_product_id=f"ext-{uuid4().hex[:8]}",
        source_url=f"https://pawfecthouse.com/products/{uuid4().hex[:8]}",
        canonical_url=f"https://pawfecthouse.com/products/{uuid4().hex[:8]}",
        title=title,
        data_origin=DataOrigin.FIXTURE,
        first_seen_at=now,
        last_seen_at=now,
    )
    ev_spec = SourceEvidence(
        id=uuid4(),
        source_id=source.id,
        crawl_run_id=run.id,
        product_id=product.id,
        field_path="physical_spec.shape",
        method=EvidenceMethod.HTML,
        selector_or_json_path="[data-description]",
        url=product.source_url,
        raw_excerpt="Shape: Circle; Material: Ceramic",
        parser_version="p1",
        data_origin=DataOrigin.FIXTURE,
        captured_at=now,
    )
    ev_pii = SourceEvidence(
        id=uuid4(),
        source_id=source.id,
        crawl_run_id=run.id,
        product_id=product.id,
        field_path="reviews.customer_email",
        method=EvidenceMethod.HTML,
        selector_or_json_path=".review",
        url=product.source_url,
        raw_excerpt="customer@example.com",
        parser_version="p1",
        data_origin=DataOrigin.FIXTURE,
        captured_at=now,
    )
    snapshot = ProductSnapshot(
        id=uuid4(),
        product_id=product.id,
        crawl_run_id=run.id,
        context_key='["US","en-us","USD","unknown"]',
        market_context={"country": "US", "locale": "en-US", "currency": "USD", "variant": None},
        price=Decimal("18.99"),
        currency="USD",
        review_count=1204,
        rating_scope=RatingScope.PRODUCT,
        sales_signals=[
            {
                "type": "displayed_purchase_claim",
                "lower_bound": 500,
                "period_days": 30,
                "scope": "product",
                "verification": "source_displayed_claim",
                "raw_text": "500+ bought in past month",
                "evidence_id": str(ev_spec.id),
            }
        ],
        evidence_ids=[str(ev_spec.id)],
        captured_at=now,
    )
    spec = ProductSpec(
        id=uuid4(),
        product_id=product.id,
        product_type="ornament",
        material="ceramic",
        shape="circle",
        shape_mode="fixed",
        diameter_mm=Decimal("72.0"),
        description_raw="<script>alert(1)</script> raw html",
        specification_raw="raw spec html",
        field_evidence={"shape": {"observation": "observed", "evidence_ids": [str(ev_spec.id)]}},
        parser_version="p1",
    )
    p_config = PersonalizationConfig(
        id=uuid4(),
        product_id=product.id,
        version=1,
        content_hash=hashlib.sha256(b"p1").hexdigest(),
        schema={"has_personalization": True, "fields": [{"key": "name", "type": "text"}]},
        captured_at=now,
    )
    session.add(source)
    session.flush()
    session.add(run)
    session.flush()
    session.add(product)
    session.flush()
    session.add_all([ev_spec, ev_pii, snapshot, spec, p_config])
    session.flush()
    if with_image:
        png = _png_bytes(1200, 1200)
        sha = hashlib.sha256(png).hexdigest()
        key = bundle_key(sha)
        store.put(key, png)
        # Larger hero + smaller duplicate thumbnail with same source base URL
        session.add(
            ProductImage(
                id=uuid4(),
                product_id=product.id,
                source_url="https://cdn.pawfecthouse.com/hero.png?width=1200",
                position=0,
                width=1200,
                height=1200,
                sha256=sha,
                storage_key=key,
                image_role=ImageRole.HERO,
                download_status=DownloadStatus.DOWNLOADED,
                metadata_json={"outbound_ai_allowed": allowed_image},
                captured_at=now,
            )
        )
        session.add(
            ProductImage(
                id=uuid4(),
                product_id=product.id,
                source_url="https://cdn.pawfecthouse.com/hero.png?width=200",
                position=1,
                width=200,
                height=200,
                sha256=sha,
                storage_key=key,
                image_role=ImageRole.LIFESTYLE,
                download_status=DownloadStatus.DOWNLOADED,
                metadata_json={"outbound_ai_allowed": allowed_image},
                captured_at=now,
            )
        )
    session.commit()
    return product.id, ev_spec.id, ev_pii.id


def _cleanup_product(session: Session, product_id: UUID) -> None:
    product = session.get(MarketProduct, product_id)
    if product is None:
        return
    source_id = product.source_id
    manifest_ids = list(
        session.scalars(
            select(AnalysisInputManifest.id).where(AnalysisInputManifest.product_id == product_id)
        )
    )
    if manifest_ids:
        analysis_ids = list(
            session.scalars(
                select(ProductAnalysis.id).where(ProductAnalysis.manifest_id.in_(manifest_ids))
            )
        )
        if analysis_ids:
            session.execute(delete(AIUsageEvent).where(AIUsageEvent.entity_id.in_(analysis_ids)))
            session.execute(delete(ProductAnalysis).where(ProductAnalysis.id.in_(analysis_ids)))
        session.execute(
            delete(MarketOpportunityScore).where(
                MarketOpportunityScore.manifest_id.in_(manifest_ids)
            )
        )
        session.execute(
            delete(AnalysisInputManifest).where(AnalysisInputManifest.id.in_(manifest_ids))
        )
    session.execute(
        delete(PersonalizationConfig).where(PersonalizationConfig.product_id == product_id)
    )
    session.execute(delete(ProductImage).where(ProductImage.product_id == product_id))
    session.execute(delete(ProductSpec).where(ProductSpec.product_id == product_id))
    session.execute(delete(ProductSnapshot).where(ProductSnapshot.product_id == product_id))
    session.execute(delete(SourceEvidence).where(SourceEvidence.product_id == product_id))
    session.execute(delete(MarketProduct).where(MarketProduct.id == product_id))
    session.execute(delete(CrawlRun).where(CrawlRun.source_id == source_id))
    session.execute(delete(Source).where(Source.id == source_id))
    session.commit()


def _session_tracker(db_engine):
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    state = {"open": 0}

    @contextmanager
    def _sessions():
        state["open"] += 1
        session = factory()
        try:
            yield session
        finally:
            session.close()
            state["open"] -= 1

    return _sessions, state


@pytest.fixture
def track_products(db_engine):
    ids: list[UUID] = []
    yield ids
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    with factory() as s:
        for pid in ids:
            _cleanup_product(s, pid)


def test_manifest_idempotent_sanitized_and_pinned(db_engine, tmp_path: Path, track_products):
    store = LocalObjectStore(tmp_path)
    sessions, _ = _session_tracker(db_engine)
    with sessions() as s:
        product_id, ev_spec_id, ev_pii_id = _seed_product(s, store, allowed_image=False)
        track_products.append(product_id)
        m1 = build_manifest(s, product_id, policy_version="manifest.v1", store=store)
        s.commit()
        m2 = build_manifest(s, product_id, policy_version="manifest.v1", store=store)
        s.commit()
        assert m1 == m2
        row = s.get(AnalysisInputManifest, m1)
        assert row is not None
        dto = AnalysisInputManifestV1.model_validate(row.manifest)
        assert ev_spec_id in dto.evidence_ids
        assert ev_pii_id not in dto.evidence_ids
        assert dto.physical_spec is not None
        assert dto.physical_spec.product_type == "ornament"
        assert dto.physical_spec.description_raw is None
        assert dto.physical_spec.specification_raw is None
        assert dto.market_context is not None
        assert dto.market_context.country == "US"
        # Disallowed image -> metadata_only with null content_key_hash + diagnostic
        assert len(dto.images) == 1
        assert dto.images[0].content_key_hash is None
        assert any(d.code == "metadata_only" for d in dto.diagnostics)
        bundle = load_bundle(row, store)
        serialized = json.dumps(bundle)
        assert "test@example.com" not in serialized
        assert "555-123-4567" not in serialized
        assert "<script>" not in serialized


def test_manifest_prefers_downloaded_photos_over_larger_missing_ones(
    db_engine, tmp_path: Path, track_products
):
    store = LocalObjectStore(tmp_path)
    sessions, _ = _session_tracker(db_engine)
    with sessions() as s:
        product_id, _, _ = _seed_product(s, store, with_image=True, allowed_image=True)
        track_products.append(product_id)
        # Four bigger photos that were listed but never downloaded.
        for n in range(4):
            s.add(
                ProductImage(
                    id=uuid4(),
                    product_id=product_id,
                    source_url=f"https://cdn.pawfecthouse.com/big-{n}.png",
                    position=10 + n,
                    width=2048,
                    height=2048,
                    image_role=ImageRole.HERO,
                    metadata_json={"outbound_ai_allowed": True},
                    captured_at=datetime.now(UTC),
                )
            )
        s.commit()
        row = s.get(
            AnalysisInputManifest,
            build_manifest(s, product_id, policy_version="manifest.v1", store=store),
        )
        assert row is not None
        dto = AnalysisInputManifestV1.model_validate(row.manifest)
        # The downloaded hero keeps its slot and is the first, pinned image.
        assert dto.images[0].content_key_hash is not None
        assert dto.images[0].width == 1200


def test_vision_no_txn_open_cache_hit_and_conflict(db_engine, tmp_path: Path, track_products):
    store = LocalObjectStore(tmp_path)
    sessions, state = _session_tracker(db_engine)
    with sessions() as s:
        product_id, ev_spec_id, _ = _seed_product(s, store, with_image=True, allowed_image=True)
        track_products.append(product_id)
        manifest_id = build_manifest(s, product_id, policy_version="manifest.v1", store=store)
        s.commit()

    calls = {"count": 0}

    class FakeVisionProvider:
        provider = "fake-vision"
        model = "fake-v1"

        async def analyze(self, request: VisionRequest) -> StructuredResult:
            calls["count"] += 1
            # Hard invariant: no DB session/transaction open during provider network call.
            assert state["open"] == 0
            assert len(request.images) == 1
            payload = ProductAnalysisV1(
                product_id=product_id,
                input_manifest_id=manifest_id,
                physical_hypotheses=[
                    PhysicalHypothesisV1(
                        field="shape",
                        value="heart",  # contradicts observed "circle"
                        confidence="high",
                        evidence_refs=[ev_spec_id],
                        basis=ObservationBasis.INFERRED,
                    )
                ],
                creative_features=CreativeFeaturesV1(
                    niche="friendship",
                    recipients=["best_friend"],
                    occasions=["christmas"],
                    emotional_value="memories",
                    art_style="watercolor",
                    pattern=None,
                    layout=None,
                    palette=["#FFFFFF"],
                    personalization_mechanisms=["name_text"],
                    selling_angle_hypothesis="gift",
                ),
                uncertainties=[],
                evidence_refs=[ev_spec_id],
                prompt_version=vision_v1.PROMPT_VERSION,
            ).model_dump(mode="json")
            return StructuredResult(
                parsed_json=payload,
                raw_text=json.dumps(payload),
                usage=ProviderUsage(input_tokens=10, output_tokens=20),
                provider="fake-vision",
                model="fake-v1",
                latency_ms=15,
                finish_reason="STOP",
            )

    provider = FakeVisionProvider()
    a1 = asyncio.run(analyze(sessions, manifest_id, provider, store=store))
    a2 = asyncio.run(analyze(sessions, manifest_id, provider, store=store))
    assert a1 == a2
    assert calls["count"] == 1  # Cache hit did not call provider a second time!

    with sessions() as s:
        row = s.get(ProductAnalysis, a1)
        assert row is not None
        assert row.status == AnalysisStatus.SUCCEEDED
        parsed = ProductAnalysisV1.model_validate(row.result)
        assert parsed.physical_hypotheses[0].basis == ObservationBasis.CONFLICT
        # Observed ProductSpec must remain untouched!
        spec = s.scalar(select(ProductSpec).where(ProductSpec.product_id == product_id))
        assert spec is not None and spec.shape == "circle"

        # Model/config change creates a new analysis row
        provider.model = "fake-v2"
    a3 = asyncio.run(analyze(sessions, manifest_id, provider, store=store))
    assert a3 != a1
    assert calls["count"] == 2


def test_vision_malformed_json_one_repair_then_invalid(db_engine, tmp_path: Path, track_products):
    store = LocalObjectStore(tmp_path)
    sessions, _ = _session_tracker(db_engine)
    with sessions() as s:
        product_id, _, _ = _seed_product(s, store, with_image=False)
        track_products.append(product_id)
        manifest_id = build_manifest(s, product_id, policy_version="manifest.v1", store=store)
        s.commit()

    class BadJsonProvider:
        provider = "bad-json"
        model = "m1"
        calls = 0

        async def analyze(self, request: VisionRequest) -> StructuredResult:
            self.calls += 1
            return StructuredResult(
                parsed_json={},
                raw_text="{not valid json",
                usage=ProviderUsage(input_tokens=5, output_tokens=5),
                provider="bad-json",
                model="m1",
                latency_ms=10,
                finish_reason="STOP",
            )

    provider = BadJsonProvider()
    aid = asyncio.run(analyze(sessions, manifest_id, provider, store=store))
    assert provider.calls == 2  # initial + 1 repair attempt
    with sessions() as s:
        row = s.get(ProductAnalysis, aid)
        assert row is not None
        assert row.status == AnalysisStatus.INVALID
        assert row.error is not None and row.error["code"] == "invalid_output"


def test_vision_failed_analysis_is_retried_not_cached(db_engine, tmp_path: Path, track_products):
    from app.ai.base import AIProviderError

    store = LocalObjectStore(tmp_path)
    sessions, _ = _session_tracker(db_engine)
    with sessions() as s:
        product_id, _, _ = _seed_product(s, store, with_image=False)
        track_products.append(product_id)
        manifest_id = build_manifest(s, product_id, policy_version="manifest.v1", store=store)
        s.commit()

    class OverloadedProvider:
        provider = "overloaded"
        model = "m1"
        calls = 0

        async def analyze(self, request: VisionRequest) -> StructuredResult:
            self.calls += 1
            raise AIProviderError("unavailable", retryable=True)

    provider = OverloadedProvider()
    first = asyncio.run(analyze(sessions, manifest_id, provider, store=store))
    second = asyncio.run(analyze(sessions, manifest_id, provider, store=store))
    assert first == second
    assert provider.calls >= 2  # the failed row was re-run, not served from cache
    with sessions() as s:
        row = s.get(ProductAnalysis, second)
        assert row is not None and row.status == AnalysisStatus.FAILED
        assert row.error is not None and row.error["code"] == "unavailable"


@pytest.mark.parametrize(
    "bad_kind",
    ["invalid_enum", "foreign_evidence"],
)
def test_vision_invalid_enum_and_foreign_evidence_rejected(
    db_engine, tmp_path: Path, bad_kind: str, track_products
):
    store = LocalObjectStore(tmp_path)
    sessions, _ = _session_tracker(db_engine)
    with sessions() as s:
        product_id, ev_spec_id, _ = _seed_product(s, store, with_image=False)
        track_products.append(product_id)
        manifest_id = build_manifest(s, product_id, policy_version="manifest.v1", store=store)
        s.commit()

    class BadSemanticsProvider:
        provider = f"bad-{bad_kind}"
        model = "m1"

        async def analyze(self, request: VisionRequest) -> StructuredResult:
            payload = {
                "schema_version": "1.0",
                "product_id": str(product_id),
                "input_manifest_id": str(manifest_id),
                "physical_hypotheses": [
                    {
                        "field": "shape",
                        "value": "circle",
                        "confidence": "bogus_confidence" if bad_kind == "invalid_enum" else "high",
                        "evidence_refs": [str(uuid4())]
                        if bad_kind == "foreign_evidence"
                        else [str(ev_spec_id)],
                        "basis": "inferred",
                    }
                ],
                "creative_features": {
                    "niche": None,
                    "recipients": [],
                    "occasions": [],
                    "emotional_value": None,
                    "art_style": None,
                    "pattern": None,
                    "layout": None,
                    "palette": [],
                    "personalization_mechanisms": [],
                    "selling_angle_hypothesis": None,
                },
                "uncertainties": [],
                "evidence_refs": [str(ev_spec_id)],
                "prompt_version": vision_v1.PROMPT_VERSION,
            }
            return StructuredResult(
                parsed_json=payload,
                raw_text=json.dumps(payload),
                usage=ProviderUsage(input_tokens=5, output_tokens=5),
                provider=self.provider,
                model="m1",
                latency_ms=10,
                finish_reason="STOP",
            )

    aid = asyncio.run(analyze(sessions, manifest_id, BadSemanticsProvider(), store=store))
    with sessions() as s:
        row = s.get(ProductAnalysis, aid)
        assert row is not None
        if bad_kind == "invalid_enum":
            assert row.status == AnalysisStatus.INVALID
        else:
            # Unknown evidence ids are dropped, the analysis itself is kept.
            assert row.status == AnalysisStatus.SUCCEEDED
            refs = [r for h in row.result["physical_hypotheses"] for r in h["evidence_refs"]]
            assert refs == []


def test_vision_missing_image_and_mock_runner(
    db_engine, tmp_path: Path, monkeypatch, track_products
):
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    from app.core.settings import get_settings

    get_settings.cache_clear()
    store = LocalObjectStore(tmp_path)
    sessions, _ = _session_tracker(db_engine)
    with sessions() as s:
        product_id, _, _ = _seed_product(s, store, with_image=False)
        track_products.append(product_id)
        svc = IntelligenceServiceImpl(store=store)
        manifest_id = svc.build_manifest(s, product_id, policy_version="manifest.v1")
        queued_id = enqueue_analysis(s, manifest_id, "mock", None)
        s.commit()

    mock = MockStructuredProvider()
    providers = Providers(vision=mock, reasoning=mock, image=None)  # type: ignore[arg-type]
    ran = asyncio.run(run_pending_analyses(sessions, providers, limit=50))
    assert queued_id in ran
    with sessions() as s:
        row = s.get(ProductAnalysis, queued_id)
        assert row is not None
        assert row.status == AnalysisStatus.SUCCEEDED
        parsed = ProductAnalysisV1.model_validate(row.result)
        assert any("missing_image" in u for u in parsed.uncertainties)
        assert parsed.creative_features.layout is not None
        assert parsed.creative_features.layout.startswith("[MOCK]")
