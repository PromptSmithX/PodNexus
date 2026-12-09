"""API integration tests for /development-runs and /ai/* routes."""

from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.ai.usage import record_usage_event
from app.api.main import create_app
from app.core.settings import Settings, get_settings
from app.db import get_session
from app.models import Supplier
from app.schemas.ai import ProviderUsage
from app.schemas.enums import CostStatus, DataOrigin, SupplierApproval

from .conftest import seed_fixture_world


def _make_client(session, settings: Settings, monkeypatch, *, api_keys: str = "read-k:researcher:r1,admin-k:admin:a1"):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("API_KEYS", api_keys)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app, raise_server_exceptions=False)


def _run_payload(source_id, supplier_id, *, mode="fixture", profile="mock", max_cost="0.00"):
    return {
        "mode": mode,
        "provider_profile": profile,
        "market_source_ids": [str(source_id)],
        "supplier_ids": [str(supplier_id)],
        "market": "US",
        "target_ideas": 5,
        "max_candidates": 10,
        "max_images": 10,
        "max_cost_usd": max_cost,
        "snapshot_cutoff": None,
        "reuse_existing_crawl": True,
    }


def test_development_runs_validation_and_lifecycle(db_session, tmp_path: Path, monkeypatch):
    world = seed_fixture_world(db_session, num_manifests=1)
    db_session.commit()
    settings = Settings(
        object_storage_path=tmp_path / "objects",
        ai_workflow_enabled=False,
        ai_live_enabled=False,
        gemini_api_key="AIza-SECRET-DO-NOT-LEAK",
    )
    admin_hdr = {"X-API-Key": "admin-k"}
    read_hdr = {"X-API-Key": "read-k"}

    with _make_client(db_session, settings, monkeypatch) as client:
        # Auth & admin RBAC
        assert client.get("/api/v1/development-runs").status_code == 401
        assert (
            client.post(
                "/api/v1/development-runs",
                json=_run_payload(world["source_id"], world["supplier_id"]),
                headers=read_hdr,
            ).status_code
            == 403
        )

        # Fixture + configured rejected (422)
        bad_fix = client.post(
            "/api/v1/development-runs",
            json=_run_payload(world["source_id"], world["supplier_id"], profile="configured"),
            headers=admin_hdr,
        )
        assert bad_fix.status_code == 422
        assert bad_fix.json()["code"] == "fixture_configured_forbidden"

        # Live without AI_WORKFLOW_ENABLED rejected (403)
        bad_live = client.post(
            "/api/v1/development-runs",
            json=_run_payload(world["source_id"], world["supplier_id"], mode="live"),
            headers=admin_hdr,
        )
        assert bad_live.status_code == 403
        assert bad_live.json()["code"] == "workflow_disabled"

        # Create 202 + Idempotency-Key
        r1 = client.post(
            "/api/v1/development-runs",
            json=_run_payload(world["source_id"], world["supplier_id"]),
            headers={**admin_hdr, "Idempotency-Key": "idem-run-1"},
        )
        assert r1.status_code == 202, r1.text
        run_id = r1.json()["id"]

        r2 = client.post(
            "/api/v1/development-runs",
            json=_run_payload(world["source_id"], world["supplier_id"]),
            headers={**admin_hdr, "Idempotency-Key": "idem-run-1"},
        )
        assert r2.status_code == 202
        assert r2.json()["id"] == run_id

        # List, detail, events
        listed = client.get("/api/v1/development-runs", headers=read_hdr)
        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 1
        assert "AIza-SECRET" not in listed.text

        detail = client.get(f"/api/v1/development-runs/{run_id}", headers=read_hdr)
        assert detail.status_code == 200
        assert detail.json()["id"] == run_id
        assert "AIza-SECRET" not in detail.text

        events = client.get(f"/api/v1/development-runs/{run_id}/events", headers=read_hdr)
        assert events.status_code == 200
        assert len(events.json()["items"]) >= 1
        assert "AIza-SECRET" not in events.text

        # Cancel
        canceled = client.post(
            f"/api/v1/development-runs/{run_id}/cancel",
            json={"reason": "test cancel"},
            headers=admin_hdr,
        )
        assert canceled.status_code == 200
        assert canceled.json()["status"] == "canceled"

        # No approved catalog -> 409
        sup = db_session.get(Supplier, world["supplier_id"])
        assert sup is not None
        sup.approval_status = SupplierApproval.SUSPENDED
        db_session.flush()
        no_cat = client.post(
            "/api/v1/development-runs",
            json=_run_payload(world["source_id"], world["supplier_id"]),
            headers=admin_hdr,
        )
        assert no_cat.status_code == 409
        assert no_cat.json()["code"] == "no_approved_catalog"


def test_ai_status_no_secrets_and_usage_pagination(db_session, tmp_path: Path, monkeypatch):
    settings = Settings(
        object_storage_path=tmp_path / "objects",
        ai_vision_provider="gemini",
        ai_vision_model="gemini-2.5-flash",
        ai_reasoning_provider="mock",
        ai_image_provider="mock",
        muse_provider="mock",
        gemini_api_key="AIza-TOP-SECRET-KEY",
        ai_live_enabled=False,
    )
    for idx in range(3):
        record_usage_event(
            db_session,
            operation=f"op_{idx}",
            provider="mock",
            model=None,
            data_origin=DataOrigin.FIXTURE,
            cost_status=CostStatus.ACTUAL,
            cost_usd=Decimal("0.00"),
            usage=ProviderUsage(input_tokens=10, output_tokens=20),
        )
    db_session.flush()

    read_hdr = {"X-API-Key": "read-k"}
    with _make_client(db_session, settings, monkeypatch) as client:
        status_resp = client.get("/api/v1/ai/providers/status", headers=read_hdr)
        assert status_resp.status_code == 200
        assert "AIza-TOP-SECRET-KEY" not in status_resp.text
        items = status_resp.json()
        assert len(items) == 3
        by_op = {i["operation"]: i for i in items}
        assert by_op["vision"]["ready"] is False
        assert "ai_live_disabled" in by_op["vision"]["reason_codes"]
        assert by_op["image"]["ready"] is True

        p1 = client.get("/api/v1/ai/usage?limit=2", headers=read_hdr)
        assert p1.status_code == 200
        assert "AIza-TOP-SECRET-KEY" not in p1.text
        b1 = p1.json()
        assert len(b1["items"]) == 2
        assert b1["has_more"] is True
        p2 = client.get(f"/api/v1/ai/usage?limit=2&cursor={b1['next_cursor']}", headers=read_hdr)
        assert p2.status_code == 200
        assert len(p2.json()["items"]) == 1
        assert p2.json()["has_more"] is False
