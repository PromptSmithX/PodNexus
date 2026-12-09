from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api.main import create_app
from app.cli import seed
from app.core.settings import Settings
from app.db import get_session
from app.jobs.worker import Worker
from app.schemas.extraction import ResearchExport


async def test_full_fixture_e2e_api_worker_export(
    db_session: Session, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")

    seed(db_session)
    db_session.flush()

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session

    with TestClient(app) as client:
        sources = client.get("/api/v1/sources")
        assert sources.status_code == 200
        pawfect = next(
            item for item in sources.json()["items"] if item["domain"] == "pawfecthouse.com"
        )

        created = client.post(
            "/api/v1/crawl-runs",
            json={
                "source_id": pawfect["id"],
                "mode": "fixture",
                "fixture_set": "pawfecthouse",
                "levels": ["discovery", "detail"],
                "limits": {"max_products": 20, "max_pages": 2},
            },
        )
        assert created.status_code == 202
        run = created.json()
        assert run["status"] == "queued"
        run_id = run["id"]

        sessions = sessionmaker(
            bind=db_session.bind,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        worker = Worker(sessions, settings=Settings(object_storage_path=tmp_path))
        processed = await worker.drain(run_id=run_id)
        assert processed > 0

        run_detail = client.get(f"/api/v1/crawl-runs/{run_id}")
        assert run_detail.status_code == 200
        run_body = run_detail.json()
        assert run_body["status"] == "succeeded"
        assert run_body["data_origin"] == "fixture"
        assert run_body["counters"]["failed"] == 0
        assert run_body["counters"]["blocked"] == 0

        products_resp = client.get("/api/v1/products?limit=25")
        assert products_resp.status_code == 200
        products = products_resp.json()["items"]
        assert len(products) == 5

        ceramic = next(
            p
            for p in products
            if p["canonical_url"]
            == "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
        )
        snapshots_resp = client.get(f"/api/v1/products/{ceramic['id']}/snapshots")
        assert snapshots_resp.status_code == 200
        snapshots = snapshots_resp.json()["items"]
        assert len(snapshots) == 1
        assert snapshots[0]["context_key"] == '["unknown","en-us","USD","unknown"]'
        assert Decimal(snapshots[0]["rating_value"]) == Decimal("4.9")
        assert snapshots[0]["review_count"] == 1204

        export_resp = client.get(f"/api/v1/products/{ceramic['id']}/export")
        assert export_resp.status_code == 200
        export = ResearchExport.model_validate(export_resp.json())
        assert export.schema_version == "1.0"
        assert export.ai_analysis is None
        assert export.supplier_matches == []
        assert len(export.collections) >= 2
        assert len(export.evidence_refs) > 0

        evidence_ids: set[str] = set()
        cursor: str | None = None
        while True:
            url = f"/api/v1/products/{ceramic['id']}/evidence?limit=100"
            if cursor:
                url += f"&cursor={cursor}"
            evidence_resp = client.get(url)
            assert evidence_resp.status_code == 200
            page = evidence_resp.json()
            evidence_ids.update(item["id"] for item in page["items"])
            if not page["has_more"]:
                break
            cursor = page["next_cursor"]
        assert {str(ref) for ref in export.evidence_refs}.issubset(evidence_ids)

        summary_resp = client.get("/api/v1/dashboard/summary")
        assert summary_resp.status_code == 200
        by_origin = {item["data_origin"]: item for item in summary_resp.json()["by_origin"]}
        assert by_origin["fixture"]["unique_products"] == 5
        assert "authorized_live" not in by_origin

        # Personalization-only run against already-known products using pawfecthouse_dynamic.
        dyn_created = client.post(
            "/api/v1/crawl-runs",
            json={
                "source_id": pawfect["id"],
                "mode": "fixture",
                "fixture_set": "pawfecthouse_dynamic",
                "levels": ["personalization"],
                "limits": {"max_products": 20, "max_pages": 2},
            },
        )
        assert dyn_created.status_code == 202
        dyn_run_id = dyn_created.json()["id"]
        dyn_processed = await worker.drain(run_id=dyn_run_id)
        assert dyn_processed == 2

        pers_resp = client.get(f"/api/v1/products/{ceramic['id']}/personalization")
        assert pers_resp.status_code == 200
        pers = pers_resp.json()
        assert pers["personalization"]["has_personalization"] is True
        keys = {f["key"]: f for f in pers["personalization"]["fields"]}
        assert "people_count" in keys
        assert keys["person.name"]["repeat_by"] == "people_count"

        # Chained discovery + detail + personalization enqueues personalization after detail.
        chained = client.post(
            "/api/v1/crawl-runs",
            json={
                "source_id": pawfect["id"],
                "mode": "fixture",
                "fixture_set": "pawfecthouse",
                "levels": ["discovery", "detail", "personalization"],
                "limits": {"max_products": 1, "max_pages": 1},
            },
        )
        assert chained.status_code == 202
        chained_id = chained.json()["id"]
        await worker.drain(run_id=chained_id)
        chained_detail = client.get(f"/api/v1/crawl-runs/{chained_id}").json()
        job_types = {j["job_type"] for j in chained_detail["jobs"]["items"]}
        assert "extract_personalization" in job_types


def test_personalization_only_run_requires_known_products(
    db_session: Session, monkeypatch
) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")

    seed(db_session)
    db_session.flush()

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session

    with TestClient(app) as client:
        sources = client.get("/api/v1/sources").json()["items"]
        pawfect = next(item for item in sources if item["domain"] == "pawfecthouse.com")
        resp = client.post(
            "/api/v1/crawl-runs",
            json={
                "source_id": pawfect["id"],
                "mode": "fixture",
                "fixture_set": "pawfecthouse_dynamic",
                "levels": ["personalization"],
            },
        )
        assert resp.status_code == 422


async def test_pawfecthouse_live_fixture_e2e_discovery_and_detail(
    db_session: Session, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")

    seed(db_session)
    db_session.flush()

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session

    with TestClient(app) as client:
        sources = client.get("/api/v1/sources").json()["items"]
        pawfect = next(item for item in sources if item["domain"] == "pawfecthouse.com")

        created = client.post(
            "/api/v1/crawl-runs",
            json={
                "source_id": pawfect["id"],
                "mode": "fixture",
                "fixture_set": "pawfecthouse_live",
                "levels": ["discovery", "detail"],
                "limits": {"max_products": 30, "max_pages": 1},
            },
        )
        assert created.status_code == 202
        run_id = created.json()["id"]

        sessions = sessionmaker(
            bind=db_session.bind,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        worker = Worker(sessions, settings=Settings(object_storage_path=tmp_path))
        processed = await worker.drain(run_id=run_id)
        assert processed > 0

        run_body = client.get(f"/api/v1/crawl-runs/{run_id}").json()
        # friendship-1 has p-ceramic (captured) plus other products not in pawfecthouse_live manifest.
        assert run_body["status"] in {"succeeded", "partial"}
        assert run_body["counters"]["succeeded"] >= 2

        products = client.get("/api/v1/products?limit=50").json()["items"]
        ceramic = next(
            p
            for p in products
            if p["canonical_url"].endswith(
                "custom-ceramic-ornament-personalized-best-friend-christmas-birthday-gifts-for-women-besties-sisters-bff-good-vibes-great-memories"
            )
        )
        assert ceramic["has_personalization"] is True
        snapshots = client.get(f"/api/v1/products/{ceramic['id']}/snapshots").json()["items"]
        assert len(snapshots) >= 1
        assert Decimal(str(snapshots[0]["price"])) == Decimal("22.99")
        assert Decimal(str(snapshots[0]["rating_value"])) == Decimal("4.96")
        assert snapshots[0]["review_count"] == 108

        failed_jobs = [j for j in run_body["jobs"]["items"] if j["state"] == "failed"]
        for job in failed_jobs:
            assert job["last_error"]["details"]["error_type"] == "FetchError"
            assert "FetchError:" in job["last_error"]["message"]


