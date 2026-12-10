import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api.main import create_app
from app.crawlers.base import AccessDenied
from app.db import get_session


def test_health_readiness(client):
    response = client.get("/api/v1/health", headers={"X-Request-ID": "test-request"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "liveness": "ok", "database": "ready"}
    assert response.headers["X-Request-ID"] == "test-request"


def test_health_unavailable_has_no_credentials():
    class UnavailableSession:
        def execute(self, statement):
            raise OperationalError("secret-database-url", {}, Exception("secret-password"))

    app = create_app()
    app.dependency_overrides[get_session] = UnavailableSession
    response = TestClient(app).get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"
    assert "secret" not in response.text


@pytest.mark.parametrize(
    "path,status,code",
    [
        ("/absent", 404, "http_404"),
        ("/api/v1/sources/not-a-uuid", 422, "validation_error"),
        ("/api/v1/products?limit=101", 422, "validation_error"),
    ],
)
def test_error_envelope(client, path, status, code):
    response = client.get(path)
    data = response.json()
    assert response.status_code == status
    assert set(data) == {"code", "message", "details", "request_id"}
    assert data["code"] == code
    assert data["request_id"] == response.headers["X-Request-ID"]


def test_server_error_and_permission_envelopes():
    app = create_app()

    @app.get("/fail")
    def fail():
        raise RuntimeError("secret internal path")

    @app.get("/deny")
    def deny():
        raise AccessDenied("source pending")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/fail")
        assert response.status_code == 500
        assert response.json()["code"] == "internal_error"
        assert "secret" not in response.text
        assert response.json()["request_id"] == response.headers["X-Request-ID"]
        response = client.get("/deny")
        assert response.status_code == 403
        assert response.json()["code"] == "access_denied"


def test_openapi_has_all_endpoint_contracts():
    schema = create_app().openapi()
    original_operations = {
        "/api/v1/health": ["get"],
        "/api/v1/sources": ["get"],
        "/api/v1/sources/{id}": ["get", "patch"],
        "/api/v1/collections": ["get"],
        "/api/v1/crawl-runs": ["post", "get"],
        "/api/v1/crawl-runs/{id}": ["get"],
        "/api/v1/crawl-runs/{id}/cancel": ["post"],
        "/api/v1/crawl-jobs/{id}/retry": ["post"],
        "/api/v1/products": ["get"],
        "/api/v1/products/{id}": ["get"],
        "/api/v1/products/{id}/snapshots": ["get"],
        "/api/v1/products/{id}/images": ["get"],
        "/api/v1/products/{id}/personalization": ["get"],
        "/api/v1/products/{id}/evidence": ["get"],
        "/api/v1/products/{id}/export": ["get"],
        "/api/v1/dashboard/summary": ["get"],
        "/api/v1/muse/status": ["get"],
        "/api/v1/muse/login": ["post"],
        "/api/v1/muse/signout": ["post"],
        "/api/v1/muse/use-bundled": ["post"],
        "/api/v1/image-generations": ["post", "get"],
        "/api/v1/image-generations/{generation_id}": ["get"],
        "/api/v1/image-generations/{generation_id}/outputs/{n}": ["get"],
        "/api/v1/image-generations/{generation_id}/retry": ["post"],
        "/api/v1/opportunities": ["get"],
        "/api/v1/opportunities/{id}": ["get"],
        "/api/v1/products/{id}/analyses": ["post", "get"],
        "/api/v1/opportunities/{id}/matches": ["post", "get"],
        "/api/v1/suppliers": ["get", "post"],
        "/api/v1/suppliers/{id}/blanks": ["get"],
        "/api/v1/suppliers/{id}/imports/preview": ["post"],
        "/api/v1/suppliers/{id}/imports/{import_id}/commit": ["post"],
        "/api/v1/blanks/{id}": ["get"],
        "/api/v1/matches/{id}/review": ["post"],
        "/api/v1/sourcing-requests": ["get"],
        "/api/v1/ideas": ["get"],
        "/api/v1/ideas/{id}": ["get"],
        "/api/v1/ideas/{id}/revisions": ["post"],
        "/api/v1/ideas/{id}/reviews": ["post"],
        "/api/v1/ideas/{id}/visuals": ["post"],
        "/api/v1/ideas/{id}/brief": ["get"],
        "/api/v1/ideas/{id}/brief.md": ["get"],
        "/api/v1/development-runs": ["post", "get"],
        "/api/v1/development-runs/{id}": ["get"],
        "/api/v1/development-runs/{id}/events": ["get"],
        "/api/v1/development-runs/{id}/cancel": ["post"],
        "/api/v1/development-jobs/{id}/retry": ["post"],
        "/api/v1/ai/providers/status": ["get"],
        "/api/v1/ai/usage": ["get"],
    }
    new_operations = {
        "/api/v1/suppliers/{id}/sync-runs": ["post", "get"],
        "/api/v1/suppliers/{id}/sync-runs/{run_id}": ["get"],
        "/api/v1/development-runs/{id}/resume": ["post"],
        "/api/v1/setup/status": ["get"],
        "/api/v1/settings/connections/{provider}": ["put"],
        "/api/v1/settings/connections/{provider}/check": ["post"],
        "/api/v1/settings/budgets": ["put"],
        "/api/v1/ideas/{id}/artwork-plan": ["get"],
        "/api/v1/ideas/{id}/artwork-assets": ["get"],
        "/api/v1/artwork-assets/{asset_id}/content": ["get"],
        "/api/v1/ideas/{id}/artwork-tasks/{task_key}/retry": ["post"],
        "/api/v1/ideas/{id}/artwork-qa": ["get"],
        "/api/v1/ideas/{id}/artwork-preview": ["post"],
        "/api/v1/ideas/{id}/packages": ["get"],
        "/api/v1/ideas/{id}/packages/{package_id}/download": ["get"],
        "/api/v1/automation/schedule": ["get", "put"],
    }
    for path, methods in (original_operations | new_operations).items():
        assert set(methods) == set(schema["paths"][path])
    assert len(schema["paths"]) == 65
    assert sum(len(operations) for operations in schema["paths"].values()) == 74
    assert schema["paths"]["/api/v1/crawl-runs"]["post"]["responses"]["202"]
    assert "ResearchExport" in schema["components"]["schemas"]


def test_evidence_contract_exposes_field_path_filter_and_nullable_path():
    schema = create_app().openapi()
    operation = schema["paths"]["/api/v1/products/{id}/evidence"]["get"]
    parameter = next(p for p in operation["parameters"] if p["name"] == "field_path")
    assert parameter["in"] == "query" and parameter["required"] is False
    assert {"type": "string"} in parameter["schema"]["anyOf"]
    item = schema["components"]["schemas"]["EvidenceItem"]
    assert {"type": "null"} in item["properties"]["field_path"]["anyOf"]


def test_openapi_byte_identical():
    actual = (json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8"
    )
    assert actual == (Path(__file__).parents[2] / "openapi.json").read_bytes()
