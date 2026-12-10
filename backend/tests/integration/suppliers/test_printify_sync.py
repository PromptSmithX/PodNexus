"""Durable catalog sync against real PostgreSQL and deterministic HTTP fixtures."""

import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.api.main import app
from app.core.settings import Settings
from app.db import get_session
from app.models import (
    BlankRevision,
    PrintTemplate,
    Supplier,
    SupplierBlank,
    SupplierImport,
    SupplierSyncRun,
    utcnow,
)
from app.schemas.enums import DataOrigin, SupplierApproval
from app.storage import LocalObjectStore
from app.suppliers.connectors.printify import PrintifyConnector
from app.suppliers.matching import DEFAULT_WEIGHTS, evaluate
from app.suppliers.queries import blank_detail
from app.suppliers.sync import (
    ensure_printify_supplier,
    process_next_sync,
    request_sync,
    schedule_refresh,
    sync_freshness,
)

FIXTURES = Path(__file__).parents[2] / "fixtures/printify"


def payload(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def harness(db_engine, tmp_path, monkeypatch):
    async def sleep(seconds):
        pass

    monkeypatch.setattr("app.suppliers.connectors.printify.asyncio.sleep", sleep)
    sessions = sessionmaker(db_engine, expire_on_commit=False)
    settings = Settings(
        printify_api_token="SYNTHETIC-secret-never-log",
        printify_min_delay_seconds=0,
        printify_max_delay_seconds=0,
    )
    store = LocalObjectStore(tmp_path / "objects")
    with sessions() as session, session.begin():
        supplier = ensure_printify_supplier(session)
        supplier_id = supplier.id
    return sessions, settings, store, supplier_id


class Catalog:
    def __init__(self):
        self.calls = []
        self.changed = False
        self.fail = None
        self.empty_guide = False

    def __call__(self, request):
        self.calls.append(request.url.path)
        path = request.url.path
        if self.fail and self.fail in path:
            return httpx.Response(404)
        if path.endswith("blueprints.json"):
            return httpx.Response(200, json=payload("blueprints"))
        if path.endswith("size_guide.json"):
            return (
                httpx.Response(404)
                if self.empty_guide
                else httpx.Response(200, json=payload("size_guide"))
            )
        if path.endswith("print_providers.json"):
            return httpx.Response(200, json=payload("providers"))
        if path.endswith("variants.json"):
            data = payload("variants")
            if self.changed:
                data["variants"][0]["is_available"] = False
            return httpx.Response(200, json=data)
        data = payload("detail")
        if "990002" in path:
            data.update(id=990002, title="SYNTHETIC Ceramic Mug")
        return httpx.Response(200, json=data)


def enqueue(harness):
    sessions, _, _, supplier_id = harness
    with sessions() as session, session.begin():
        return request_sync(session, supplier_id, trigger="manual").id


async def drain(harness, catalog):
    sessions, settings, store, _ = harness
    for _ in range(8):
        if not await process_next_sync(
            sessions, settings, store, "test", transport=httpx.MockTransport(catalog)
        ):
            return
    raise AssertionError("sync did not drain")


async def test_idempotent_repeat_changed_payload_and_response_metadata(harness):
    sessions, settings, store, supplier_id = harness
    catalog = Catalog()
    run_id = enqueue(harness)
    with sessions() as session, session.begin():
        assert request_sync(session, supplier_id, trigger="run").id == run_id
    await drain(harness, catalog)
    with sessions() as session:
        run = session.get(SupplierSyncRun, run_id)
        assert run.status == "succeeded"
        assert run.counters["blueprints_indexed"] == 3 and run.counters["blueprints_enriched"] == 2
        assert run.counters["revisions_created"] == 4 and run.counters["requests"] == 9
        assert run.checkpoint["done_blueprints"] == [990001, 990002]
        assert store.exists(run.checkpoint["index_key"])
        assert session.get(Supplier, supplier_id).data_origin == DataOrigin.FIXTURE
        assert session.scalar(select(func.count()).select_from(BlankRevision)) == 4
        blank = session.scalar(select(SupplierBlank).where(SupplierBlank.variant_key == "v990201"))
        detail = blank_detail(session, blank)
        assert (
            detail.geometry_status == "verified" and detail.external_ids["connector"] == "printify"
        )
        assert (
            detail.url_kind == "catalog_fallback"
            and detail.revisions[0].geometry_status == "verified"
        )
        first_id = detail.current_revision_id
    second = enqueue(harness)
    await drain(harness, catalog)
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(BlankRevision)) == 4
        assert session.get(SupplierSyncRun, second).counters["revisions_unchanged"] == 4
        assert session.scalar(select(func.count()).select_from(SupplierImport)) == 2
    with sessions() as session, session.begin():
        session.get(BlankRevision, first_id).approval_status = SupplierApproval.APPROVED
    catalog.changed = True
    third = enqueue(harness)
    await drain(harness, catalog)
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(BlankRevision)) == 6
        assert session.get(SupplierSyncRun, third).counters["revisions_created"] == 2
        blank = session.get(SupplierBlank, blank.id)
        current = session.get(BlankRevision, blank.current_revision_id)
        assert current.approval_status == SupplierApproval.APPROVED
        assert current.availability == "unavailable"
        assert session.get(BlankRevision, first_id).availability == "available"


async def test_partial_error_keeps_previous_catalog_and_missing_guide(harness):
    sessions, _, _, _ = harness
    catalog = Catalog()
    enqueue(harness)
    await drain(harness, catalog)
    catalog.fail = "/990002.json"
    catalog.empty_guide = True
    run_id = enqueue(harness)
    await drain(harness, catalog)
    with sessions() as session:
        run = session.get(SupplierSyncRun, run_id)
        assert (
            run.status == "partial" and run.counters["errors"] == 1 and run.counters["skipped"] == 1
        )
        assert session.scalar(select(func.count()).select_from(SupplierBlank)) == 4
        assert session.scalar(select(func.count()).select_from(BlankRevision)) == 6
        revisions = list(session.scalars(select(BlankRevision)))
        assert all(r.geometry_status == "verified" for r in revisions)
        assert any(r.spec["dimensions_mm"]["width"] is None for r in revisions)


async def test_no_credentials_block_without_http(harness, caplog):
    sessions, settings, store, _ = harness
    run_id = enqueue(harness)

    def fail(request):
        raise AssertionError("credentials absent")

    await process_next_sync(
        sessions,
        settings.model_copy(update={"printify_api_token": None}),
        store,
        "test",
        transport=httpx.MockTransport(fail),
    )
    with sessions() as session:
        run = session.get(SupplierSyncRun, run_id)
        assert run.status == "blocked" and run.error["code"] == "BLOCKED_NO_CREDENTIALS"
        assert "catalog.read" in run.error["action"]
        assert "SYNTHETIC-secret-never-log" not in json.dumps(run.error) + caplog.text


async def test_request_budget_stops_at_exact_count(harness):
    sessions, settings, store, _ = harness
    catalog = Catalog()
    run_id = enqueue(harness)
    limited = settings.model_copy(update={"printify_max_requests_per_sync": 2})
    while await process_next_sync(
        sessions, limited, store, "test", transport=httpx.MockTransport(catalog)
    ):
        pass
    with sessions() as session:
        run = session.get(SupplierSyncRun, run_id)
        assert run.status == "failed" and run.error["code"] == "printify_request_budget"
        assert run.counters["requests"] == 2 and len(catalog.calls) == 2


async def test_crash_resume_from_checkpoint_and_exclusive_lease(harness, monkeypatch):
    sessions, settings, store, _ = harness
    catalog = Catalog()
    run_id = enqueue(harness)
    transport = httpx.MockTransport(catalog)
    await process_next_sync(sessions, settings, store, "first", transport=transport)
    await process_next_sync(sessions, settings, store, "first", transport=transport)
    original = PrintifyConnector.blueprint

    async def crash(self, blueprint_id):
        raise RuntimeError("simulated process crash")

    monkeypatch.setattr(PrintifyConnector, "blueprint", crash)
    with pytest.raises(RuntimeError, match="simulated process crash"):
        await process_next_sync(sessions, settings, store, "first", transport=transport)
    assert not await process_next_sync(sessions, settings, store, "second", transport=transport)
    with sessions() as session, session.begin():
        run = session.get(SupplierSyncRun, run_id)
        assert run.checkpoint["done_blueprints"] == [990001]
        run.lease_until = utcnow() - timedelta(seconds=1)
    monkeypatch.setattr(PrintifyConnector, "blueprint", original)
    await drain(harness, catalog)
    with sessions() as session:
        assert session.get(SupplierSyncRun, run_id).status == "succeeded"
        assert session.scalar(select(func.count()).select_from(BlankRevision)) == 4
    assert catalog.calls.count("/v1/catalog/blueprints/990001.json") == 1
    assert catalog.calls.count("/v1/catalog/blueprints.json") == 1


async def test_stale_owner_cannot_write_catalog(harness):
    sessions, settings, store, _ = harness
    catalog = Catalog()
    run_id = enqueue(harness)
    await process_next_sync(
        sessions, settings, store, "first", transport=httpx.MockTransport(catalog)
    )

    def steal(request):
        response = catalog(request)
        if request.url.path.endswith("variants.json"):
            with sessions() as session, session.begin():
                session.get(SupplierSyncRun, run_id).lease_owner = "new-owner"
        return response

    await process_next_sync(
        sessions, settings, store, "first", transport=httpx.MockTransport(steal)
    )
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(BlankRevision)) == 0
        assert session.get(SupplierSyncRun, run_id).lease_owner == "new-owner"


def test_schedule_one_slot_and_staleness(harness):
    sessions, settings, _, supplier_id = harness
    now = utcnow()
    with sessions() as session, session.begin():
        assert sync_freshness(session, supplier_id, settings, now=now)["stale"]
        schedule_refresh(session, settings, now=now)
        schedule_refresh(session, settings, now=now)
        assert session.scalar(select(func.count()).select_from(SupplierSyncRun)) == 1
        run = session.scalar(select(SupplierSyncRun))
        run.status = "failed"
        schedule_refresh(session, settings, now=now)
        assert session.scalar(select(func.count()).select_from(SupplierSyncRun)) == 1
        schedule_refresh(session, settings, now=now + timedelta(days=1))
        assert session.scalar(select(func.count()).select_from(SupplierSyncRun)) == 2
        second = session.scalar(select(SupplierSyncRun).where(SupplierSyncRun.status == "queued"))
        second.status = "succeeded"
        second.finished_at = now
        assert not sync_freshness(session, supplier_id, settings, now=now)["stale"]
        assert sync_freshness(session, supplier_id, settings, now=now + timedelta(days=2))["stale"]


async def test_candidate_match_records_geometry_blocker_and_ids(harness):
    sessions, _, _, supplier_id = harness
    enqueue(harness)
    await drain(harness, Catalog())
    with sessions() as session:
        revision = next(
            r
            for r in session.scalars(select(BlankRevision))
            if r.spec["dimensions_mm"]["width"] is None
        )
        revision.geometry_status = "partial"  # in-memory only; never flushed
        session.expunge(revision)
        result = evaluate(
            {"product_type": "ornament"},
            "US",
            revision,
            session.get(Supplier, supplier_id),
            [],
            DEFAULT_WEIGHTS,
        )
        assert result.status == "candidate_unverified" and "BLOCKED_GEOMETRY" in result.reason_codes
        meta = next(c.supplier_value for c in result.comparisons if c.field == "supplier_catalog")
        assert (
            meta["external_ids"]["variant_id"] == 990202 and meta["url_kind"] == "catalog_fallback"
        )


def test_sync_api_active_id_auth_paging_and_scoped_lookup(harness, monkeypatch):
    sessions, _, _, supplier_id = harness

    def session_dep():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = session_dep
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    try:
        with TestClient(app) as client:
            url = f"/api/v1/suppliers/{supplier_id}/sync-runs"
            first = client.post(url)
            assert first.status_code == 202, first.text
            assert client.post(url).json()["id"] == first.json()["id"]
            assert len(client.get(url + "?limit=1").json()) == 1
            assert client.get(url + "?offset=1").json() == []
            assert client.get(url + "/" + first.json()["id"]).status_code == 200
            assert (
                client.get(
                    f"/api/v1/suppliers/{uuid4()}/sync-runs/" + first.json()["id"]
                ).status_code
                == 404
            )
            response = client.get("/api/v1/suppliers").json()["items"][0]
            assert response["stale"] is True and response["last_sync_at"] is None
            monkeypatch.setenv("DEV_DEMO_ROLE", "researcher")
            assert client.post(url).status_code == 403
            monkeypatch.setenv("API_KEYS", "SYNTHETIC-key:admin:fixture")
            assert client.get(url).status_code == 401
    finally:
        app.dependency_overrides.clear()


async def test_reverify_geometry_is_idempotent(harness):
    from app.cli import reverify_geometry

    sessions, _, _, _ = harness
    enqueue(harness)
    await drain(harness, Catalog())
    with sessions() as session, session.begin():
        for revision in session.scalars(select(BlankRevision)):
            revision.geometry_status = "partial"
            revision.approval_status = "candidate"
        for template in session.scalars(select(PrintTemplate)):
            template.status = "unverified"
            template.geometry = {**template.geometry, "safe": []}
        first = reverify_geometry(session)
        second = reverify_geometry(session)
        templates = list(session.scalars(select(PrintTemplate)))
        assert all(t.status == "verified" and t.geometry["safe"] for t in templates)
    assert first["updated"] == first["checked"] > 0
    assert first["templates_updated"] == len(templates)
    assert second["updated"] == 0 and second["already_verified"] == first["checked"]
    assert second["templates_updated"] == 0 and second["approved"] == 0
    assert first["approved"] == first["checked"]
    with sessions() as session:
        assert all(r.approval_status == "approved" for r in session.scalars(select(BlankRevision)))
