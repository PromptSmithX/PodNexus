import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.intelligence import get_registry
from app.api.main import create_app
from app.db import get_session
from app.intelligence.manifests import build_manifest
from app.intelligence.scoring import score_manifest
from app.intelligence.service import IntelligenceServiceImpl
from app.models import (
    CrawlRun,
    MarketProduct,
    ProductAnalysis,
    ProductSnapshot,
    ProductSpec,
    Source,
    SourceEvidence,
)
from app.schemas.enums import (
    AnalysisStatus,
    CostStatus,
    DataOrigin,
    EvidenceMethod,
    OpportunityStatus,
    RatingScope,
    RunState,
)
from app.storage import LocalObjectStore
from app.workflows.contracts import CandidateQuery, MatchOutcome


def _seed_market_item(
    db_session,
    store: LocalObjectStore,
    *,
    origin: DataOrigin = DataOrigin.FIXTURE,
    product_type: str = "ornament",
    material: str = "ceramic",
    country: str = "US",
    currency: str = "USD",
    review_count: int = 200,
    prev_review_count: int | None = 150,
    with_claim: bool = True,
) -> tuple[UUID, UUID, UUID]:
    now = datetime.now(UTC)
    source = Source(
        id=uuid4(),
        domain=f"pawfecthouse-{uuid4().hex[:8]}.example",
        permission_scope={"images": True, "levels": ["detail"]},
        config={"allowed_hosts": ["pawfecthouse.com"]},
    )
    run_mode = "fixture" if origin == DataOrigin.FIXTURE else "live"
    run_old = CrawlRun(
        id=uuid4(),
        source_id=source.id,
        levels=["detail"],
        mode=run_mode,
        status=RunState.SUCCEEDED,
        data_origin=origin,
        started_at=now - timedelta(days=5, minutes=5),
        finished_at=now - timedelta(days=5),
    )
    run_new = CrawlRun(
        id=uuid4(),
        source_id=source.id,
        levels=["detail"],
        mode=run_mode,
        status=RunState.SUCCEEDED,
        data_origin=origin,
        started_at=now - timedelta(minutes=5),
        finished_at=now,
    )
    product = MarketProduct(
        id=uuid4(),
        source_id=source.id,
        external_product_id=f"ext-{uuid4().hex[:8]}",
        source_url=f"https://pawfecthouse.com/products/{uuid4().hex[:8]}",
        canonical_url=f"https://pawfecthouse.com/products/{uuid4().hex[:8]}",
        title=f"SYNTHETIC {product_type.title()} {material.title()}",
        data_origin=origin,
        first_seen_at=now - timedelta(days=5),
        last_seen_at=now,
    )
    ev = SourceEvidence(
        id=uuid4(),
        source_id=source.id,
        crawl_run_id=run_new.id,
        product_id=product.id,
        field_path="physical_spec.product_type",
        method=EvidenceMethod.HTML,
        selector_or_json_path="[data-description]",
        url=product.source_url,
        raw_excerpt=f"Type: {product_type}",
        parser_version="p1",
        data_origin=origin,
        captured_at=now,
    )
    db_session.add(source)
    db_session.flush()
    db_session.add_all([run_old, run_new])
    db_session.flush()
    db_session.add(product)
    db_session.flush()
    db_session.add(ev)
    db_session.flush()
    if prev_review_count is not None:
        db_session.add(
            ProductSnapshot(
                id=uuid4(),
                product_id=product.id,
                crawl_run_id=run_old.id,
                context_key=f'["{country}","en-us","{currency}","unknown"]',
                market_context={
                    "country": country,
                    "locale": "en-US",
                    "currency": currency,
                    "variant": None,
                },
                price=Decimal("18.99"),
                currency=currency,
                review_count=prev_review_count,
                rating_scope=RatingScope.PRODUCT,
                sales_signals=[],
                evidence_ids=[str(ev.id)],
                captured_at=now - timedelta(days=5),
            )
        )
    db_session.add(
        ProductSnapshot(
            id=uuid4(),
            product_id=product.id,
            crawl_run_id=run_new.id,
            context_key=f'["{country}","en-us","{currency}","unknown"]',
            market_context={
                "country": country,
                "locale": "en-US",
                "currency": currency,
                "variant": None,
            },
            price=Decimal("18.99"),
            currency=currency,
            review_count=review_count,
            rating_scope=RatingScope.PRODUCT,
            sales_signals=[
                {
                    "type": "displayed_purchase_claim",
                    "lower_bound": 400,
                    "period_days": 30,
                    "scope": "product",
                    "verification": "source_displayed_claim",
                    "raw_text": "400+ bought in past month",
                    "evidence_id": str(ev.id),
                }
            ]
            if with_claim
            else [],
            evidence_ids=[str(ev.id)],
            captured_at=now,
        )
    )
    db_session.add(
        ProductSpec(
            id=uuid4(),
            product_id=product.id,
            product_type=product_type,
            material=material,
            shape="circle",
            shape_mode="fixed",
            field_evidence={
                "product_type": {"observation": "observed", "evidence_ids": [str(ev.id)]}
            },
            parser_version="p1",
        )
    )
    db_session.flush()
    manifest_id = build_manifest(db_session, product.id, policy_version="manifest.v1", store=store)
    score_manifest(db_session, manifest_id, store=store)
    db_session.flush()
    return source.id, product.id, manifest_id


@pytest.fixture
def intel_client(db_session, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "read-key:researcher:reader,admin-key:admin:admin")
    monkeypatch.setenv("OBJECT_STORAGE_PATH", str(tmp_path))
    from app.core.settings import get_settings

    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app, LocalObjectStore(tmp_path)
    get_settings.cache_clear()


def test_opportunities_pagination_filters_and_origin_isolation(db_session, intel_client):
    client, _app, store = intel_client
    src_fix, _p1, m_fix_1 = _seed_market_item(
        db_session, store, origin=DataOrigin.FIXTURE, product_type="ornament", material="ceramic"
    )
    _src_fix2, _p2, m_fix_2 = _seed_market_item(
        db_session,
        store,
        origin=DataOrigin.FIXTURE,
        product_type="mug",
        material="ceramic",
        prev_review_count=None,
        with_claim=False,
    )
    _src_live, _p3, m_live = _seed_market_item(
        db_session,
        store,
        origin=DataOrigin.AUTHORIZED_LIVE,
        product_type="ornament",
        material="acrylic",
    )

    # Unauthenticated rejected
    assert client.get("/api/v1/opportunities").status_code == 401

    headers = {"X-API-Key": "read-key"}
    # Default origin is fixture -> never returns live
    page1 = client.get("/api/v1/opportunities?limit=1", headers=headers)
    assert page1.status_code == 200, page1.text
    body1 = page1.json()
    assert len(body1["items"]) == 1
    assert body1["has_more"] is True
    assert body1["next_cursor"] is not None

    page2 = client.get(
        f"/api/v1/opportunities?limit=1&cursor={body1['next_cursor']}", headers=headers
    )
    assert page2.status_code == 200
    seen_ids = {body1["items"][0]["id"], page2.json()["items"][0]["id"]}
    assert seen_ids == {str(m_fix_1), str(m_fix_2)}
    assert str(m_live) not in seen_ids

    # Filter by source_id, product_type, status
    filtered = client.get(
        f"/api/v1/opportunities?source_id={src_fix}&product_type=ornament&status={OpportunityStatus.SCORED.value}",
        headers=headers,
    )
    assert filtered.status_code == 200
    assert [i["id"] for i in filtered.json()["items"]] == [str(m_fix_1)]

    # Live origin filter returns only live
    live = client.get("/api/v1/opportunities?data_origin=authorized_live", headers=headers)
    assert live.status_code == 200
    assert [i["id"] for i in live.json()["items"]] == [str(m_live)]

    # Detail endpoint
    detail = client.get(f"/api/v1/opportunities/{m_fix_1}", headers=headers)
    assert detail.status_code == 200
    d_body = detail.json()
    assert d_body["id"] == str(m_fix_1)
    assert d_body["manifest"]["product_id"] == d_body["product_id"]
    assert d_body["matches"] == []
    assert d_body["related_idea_ids"] == []


def test_analyses_and_matches_endpoints_auth_and_registry(db_session, intel_client):
    client, app, store = intel_client
    _src, product_id, manifest_id = _seed_market_item(db_session, store, origin=DataOrigin.FIXTURE)

    # Auth & admin checks on POST /products/{id}/analyses
    assert client.post(f"/api/v1/products/{product_id}/analyses", json={}).status_code == 401
    assert (
        client.post(
            f"/api/v1/products/{product_id}/analyses",
            json={},
            headers={"X-API-Key": "read-key"},
        ).status_code
        == 403
    )

    # Admin enqueue -> 202 queued
    res = client.post(
        f"/api/v1/products/{product_id}/analyses",
        json={"provider_profile": "mock"},
        headers={"X-API-Key": "admin-key", "Idempotency-Key": "req-1"},
    )
    assert res.status_code == 202, res.text
    assert res.json()["status"] == AnalysisStatus.QUEUED.value

    # Configured profile with fixture origin -> 409
    bad = client.post(
        f"/api/v1/products/{product_id}/analyses",
        json={"provider_profile": "configured"},
        headers={"X-API-Key": "admin-key"},
    )
    assert bad.status_code == 409

    # History endpoint
    hist = client.get(f"/api/v1/products/{product_id}/analyses", headers={"X-API-Key": "read-key"})
    assert hist.status_code == 200
    assert len(hist.json()["items"]) == 1

    # Fake registry for POST /opportunities/{id}/matches
    called: list[tuple[UUID, UUID | None]] = []

    class FakeSuppliers:
        def match(self, session, m_id: UUID, analysis_id: UUID | None) -> MatchOutcome:
            called.append((m_id, analysis_id))
            return MatchOutcome(match_ids=[], best_match_id=None, sourcing_request_id=None)

    class FakeRegistry:
        suppliers = FakeSuppliers()

    app.dependency_overrides[get_registry] = lambda: FakeRegistry()
    m_res = client.post(
        f"/api/v1/opportunities/{manifest_id}/matches",
        json={"analysis_id": None},
        headers={"X-API-Key": "admin-key"},
    )
    assert m_res.status_code == 202, m_res.text
    assert called == [(manifest_id, None)]

    # Mark analysis succeeded and pass explicit analysis_id
    analysis_row = db_session.get(ProductAnalysis, UUID(res.json()["id"]))
    assert analysis_row is not None
    analysis_row.status = AnalysisStatus.SUCCEEDED
    analysis_row.cost_status = CostStatus.UNKNOWN
    db_session.flush()
    m_res2 = client.post(
        f"/api/v1/opportunities/{manifest_id}/matches",
        json={"analysis_id": str(analysis_row.id)},
        headers={"X-API-Key": "admin-key"},
    )
    assert m_res2.status_code == 202
    assert called[-1] == (manifest_id, analysis_row.id)

    m_get = client.get(
        f"/api/v1/opportunities/{manifest_id}/matches", headers={"X-API-Key": "read-key"}
    )
    assert m_get.status_code == 200
    assert m_get.json()["items"] == []


def test_select_candidates_origin_isolation(db_session, tmp_path: Path):
    store = LocalObjectStore(tmp_path)
    src_fix, _, m_fix = _seed_market_item(db_session, store, origin=DataOrigin.FIXTURE)
    _src_live, _, m_live = _seed_market_item(db_session, store, origin=DataOrigin.AUTHORIZED_LIVE)
    svc = IntelligenceServiceImpl(store=store)
    selected = svc.select_candidates(
        db_session,
        CandidateQuery(
            data_origin=DataOrigin.FIXTURE,
            market_source_ids=[src_fix],
            market="US",
            max_candidates=10,
            snapshot_cutoff=None,
            skip_photo_upload=False,
        ),
    )
    assert m_fix in selected
    assert m_live not in selected


def _add_config(db_session, product_id: UUID, field_types: list[str], version: int = 1) -> None:
    from app.models import PersonalizationConfig

    db_session.add(
        PersonalizationConfig(
            id=uuid4(),
            product_id=product_id,
            version=version,
            schema={"fields": [{"key": f"f{i}", "type": t} for i, t in enumerate(field_types)]},
            content_hash=uuid4().hex,
        )
    )
    db_session.flush()


def _select_for(db_session, store, src: UUID, product_id: UUID, *, skip: bool = True):
    return IntelligenceServiceImpl(store=store).select_candidates(
        db_session,
        CandidateQuery(
            data_origin=DataOrigin.FIXTURE,
            market_source_ids=[src],
            market_product_ids=[product_id],
            market="US",
            max_candidates=10,
            snapshot_cutoff=None,
            skip_photo_upload=skip,
        ),
    )


def test_select_candidates_keeps_choice_only_product(db_session, tmp_path: Path):
    store = LocalObjectStore(tmp_path)
    src, pid, _mid = _seed_market_item(db_session, store)
    _add_config(db_session, pid, ["image_choice", "text"])
    assert len(_select_for(db_session, store, src, pid)) == 1


def test_select_candidates_skips_photo_upload_product(db_session, tmp_path: Path):
    store = LocalObjectStore(tmp_path)
    src, pid, _mid = _seed_market_item(db_session, store)
    _add_config(db_session, pid, ["image_choice", "file"])
    assert _select_for(db_session, store, src, pid) == []
    assert len(_select_for(db_session, store, src, pid, skip=False)) == 1


def test_select_candidates_skips_product_without_config(db_session, tmp_path: Path):
    store = LocalObjectStore(tmp_path)
    src, pid, _mid = _seed_market_item(db_session, store)
    assert _select_for(db_session, store, src, pid) == []
    assert len(_select_for(db_session, store, src, pid, skip=False)) == 1


def test_openapi_unchanged_vs_frozen_spec():
    saved = json.loads(
        (Path(__file__).resolve().parents[2] / "openapi.json").read_text(encoding="utf-8")
    )
    current = create_app().openapi()
    assert current == saved


def test_pawfecthouse_p2_fixtures_cover_spec_4_2():
    fixture_dir = Path(__file__).resolve().parents[1] / "fixtures/pawfecthouse_p2"
    manifest = json.loads((fixture_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["data_origin"] == "fixture"
    assert "SYNTHETIC" in manifest["description"]
    expected_files = {
        "collection-dup-a.html",
        "collection-dup-b.html",
        "ceramic-v2.html",
        "conditional-human-pet.html",
        "invalid-purchase-claim.html",
        "store-scoped-rating.html",
        "blocked-page.html",
        "image-rejection.html",
    }
    actual_files = {entry["file"] for entry in manifest["urls"].values()}
    assert expected_files.issubset(actual_files)
    for fname in expected_files:
        text = (fixture_dir / fname).read_text(encoding="utf-8")
        assert "SYNTHETIC" in text
