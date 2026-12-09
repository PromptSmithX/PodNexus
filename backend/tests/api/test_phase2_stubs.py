import json
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.api import ai_status, development_runs, ideas, intelligence, suppliers
from app.api.main import create_app

ROUTERS = [
    intelligence.router,
    suppliers.router,
    ideas.router,
    development_runs.router,
    ai_status.router,
]
OPERATIONS = [
    (method, route)
    for router in ROUTERS
    for route in router.routes
    if isinstance(route, APIRoute)
    for method in route.methods
]
ID = str(UUID(int=1))


def body_for(route):
    name = route.path
    if name.endswith("/analyses"):
        return {}
    if name.endswith("/matches"):
        return {"analysis_id": None}
    if name == "/suppliers":
        return {"code": "synthetic", "name": "SYNTHETIC fixture supplier", "data_origin": "fixture"}
    if name.endswith("/commit"):
        return {"confirm": True}
    if name.endswith("/review"):
        return {"review_status": "accepted", "reason": "SYNTHETIC review"}
    if name.endswith("/revisions"):
        examples = json.loads(
            (Path(__file__).parents[1] / "unit/schemas/spec_examples.json").read_text(
                encoding="utf-8"
            )
        )["examples"]
        return {"parent_revision_id": ID, "spec": next(e for e in examples if "title_en" in e)}
    if name.endswith("/reviews"):
        return {"idea_revision_id": ID, "decision": "saved"}
    if name.endswith("/visuals"):
        return {"idea_revision_id": ID, "roles": ["concept_artwork"]}
    if name == "/development-runs":
        return {
            "mode": "fixture",
            "market_source_ids": [ID],
            "supplier_ids": [ID],
            "market": "US",
            "target_ideas": 5,
            "max_candidates": 10,
            "max_images": 10,
            "max_cost_usd": "0.00",
            "snapshot_cutoff": None,
        }
    return {}


@pytest.mark.parametrize(
    "method,route", OPERATIONS, ids=[method + " " + route.path for method, route in OPERATIONS]
)
def test_stub_contract_and_standard_501(method, route, monkeypatch):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    app = create_app()
    schema = app.openapi()
    operation = schema["paths"]["/api/v1" + route.path][method.lower()]
    assert operation["responses"]["501"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ErrorEnvelope"
    )
    assert operation["responses"]["200"]["content"]
    path = "/api/v1" + route.path.replace("{id}", ID).replace("{import_id}", ID)
    kwargs = {}
    if method == "POST":
        assert any(p["name"] == "Idempotency-Key" for p in operation["parameters"])
        kwargs["headers"] = {"Idempotency-Key": "fixture-test"}
        if route.path.endswith("/preview"):
            kwargs["files"] = {"file": ("synthetic.csv", b"sku\nfixture\n", "text/csv")}
        else:
            kwargs["json"] = body_for(route)
    with TestClient(app) as client:
        response = client.request(method, path, **kwargs)
    assert response.status_code == 501, response.text
    assert set(response.json()) == {"code", "message", "details", "request_id"}
    assert response.json()["code"] == "http_501"


@pytest.mark.parametrize(
    "method,route", OPERATIONS, ids=[method + " " + route.path for method, route in OPERATIONS]
)
def test_auth_and_admin_enforced(method, route, monkeypatch):
    monkeypatch.setenv("API_KEYS", "read-key:researcher:reader,admin-key:admin:admin")
    path = "/api/v1" + route.path.replace("{id}", ID).replace("{import_id}", ID)
    with TestClient(create_app()) as client:
        assert client.request(method, path).status_code == 401
        if method == "POST":
            assert (
                client.request(method, path, headers={"X-API-Key": "read-key"}).status_code == 403
            )


def test_markdown_brief_media_type():
    schema = create_app().openapi()
    assert (
        "text/markdown"
        in schema["paths"]["/api/v1/ideas/{id}/brief.md"]["get"]["responses"]["200"]["content"]
    )
