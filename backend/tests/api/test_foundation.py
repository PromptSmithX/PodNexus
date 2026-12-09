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
    assert len(schema["paths"]) == 24
    assert sum(len(operations) for operations in schema["paths"].values()) == 27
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
