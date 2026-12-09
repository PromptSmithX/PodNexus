import importlib
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.main import create_app
from app.api.run_control import ServiceRunControl, get_run_control
from app.models import Source
from app.schemas.enums import JobState, RunState


class FakeRunControl:
    def __init__(self, factory, error=None):
        self.factory, self.error, self.calls = factory, error, []

    def check(self, operation, actor, reason=None):
        self.calls.append((operation, actor, reason))
        if self.error:
            raise self.error

    def create_run(self, session, body, *, actor):
        self.check("create", actor)
        source = self.factory.source()
        return self.factory.run(source)

    def cancel_run(self, session, run_id, *, actor, reason):
        self.check("cancel", actor, reason)
        source = self.factory.source()
        return self.factory.run(source, status=RunState.CANCELED)

    def retry_job(self, session, job_id, *, actor, reason):
        self.check("retry", actor, reason)
        run = self.factory.run(self.factory.source())
        return self.factory.job(run, state=JobState.QUEUED)


class TypedError(Exception):
    def __init__(self, status_code):
        self.status_code = status_code
        self.code = {
            403: "run_not_permitted",
            404: "run_not_found",
            409: "run_conflict",
            422: "run_invalid",
        }[status_code]
        self.message = "Service validation failed"
        self.details = {"field": "fixture_set"}


def mutation(client, operation, **kwargs):
    if operation == "create":
        return client.post(
            "/api/v1/crawl-runs",
            json={"source_id": str(uuid4()), "fixture_set": "pawfecthouse"},
            **kwargs,
        )
    if operation == "cancel":
        return client.post(
            f"/api/v1/crawl-runs/{uuid4()}/cancel", json={"reason": "admin requested"}, **kwargs
        )
    if operation == "retry":
        return client.post(
            f"/api/v1/crawl-jobs/{uuid4()}/retry", json={"reason": "admin requested"}, **kwargs
        )
    return client.patch(f"/api/v1/sources/{uuid4()}", json={"config": {}}, **kwargs)


@pytest.mark.parametrize("operation", ["create", "cancel", "retry"])
def test_run_control_calls_authenticated_actor(client, api_app, factory, monkeypatch, operation):
    monkeypatch.setenv("API_KEYS", "admin-key:admin:alice")
    fake = FakeRunControl(factory)
    api_app.dependency_overrides[get_run_control] = lambda: fake
    response = mutation(client, operation, headers={"X-API-Key": "admin-key"})
    assert response.status_code == (200 if operation == "cancel" else 202), response.text
    assert fake.calls == [
        (operation, "alice", None if operation == "create" else "admin requested")
    ]
    if operation == "create":
        assert set(response.json()) == {"id", "status"} and response.json()["status"] == "queued"
    if operation == "retry":
        assert response.json()["data_origin"] == "fixture" and response.json()["state"] == "queued"


@pytest.mark.parametrize("status", [403, 404, 409, 422])
@pytest.mark.parametrize("operation", ["create", "cancel", "retry"])
def test_run_control_typed_errors(client, api_app, factory, monkeypatch, operation, status):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    fake = FakeRunControl(factory, TypedError(status))
    api_app.dependency_overrides[get_run_control] = lambda: fake
    response = mutation(client, operation)
    assert response.status_code == status
    assert response.json() == {
        "code": fake.error.code,
        "message": fake.error.message,
        "details": fake.error.details,
        "request_id": response.headers["X-Request-ID"],
    }
    assert response.headers["X-Demo-Mode"] == "true"


@pytest.mark.parametrize("operation", ["patch", "create", "cancel", "retry"])
@pytest.mark.parametrize("identity,status", [(None, 401), ("bad", 401), ("research", 403)])
def test_mutation_rbac_matrix(client, factory, api_app, monkeypatch, operation, identity, status):
    monkeypatch.setenv("API_KEYS", "admin:admin:alice,research:researcher:bob")
    fake = FakeRunControl(factory)
    api_app.dependency_overrides[get_run_control] = lambda: fake
    response = mutation(
        client, operation, headers={} if identity is None else {"X-API-Key": identity}
    )
    assert response.status_code == status
    assert fake.calls == []


@pytest.mark.parametrize("operation", ["patch", "create", "cancel", "retry"])
def test_production_without_keys_refuses_mutations(client, monkeypatch, operation):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    response = mutation(client, operation)
    assert response.status_code == 401
    assert response.json()["code"] == "auth_not_configured"
    assert "X-Demo-Mode" not in response.headers


@pytest.mark.parametrize(
    "path", ["products", "collections", "sources", "crawl-runs", "dashboard/summary"]
)
@pytest.mark.parametrize("key", ["research", "admin"])
def test_authenticated_read_roles(client, monkeypatch, path, key):
    monkeypatch.setenv("API_KEYS", "admin:admin:alice,research:researcher:bob")
    response = client.get(f"/api/v1/{path}", headers={"X-API-Key": key})
    assert response.status_code == 200, response.text
    assert "X-Demo-Mode" not in response.headers
    assert client.get(f"/api/v1/{path}").status_code == 401


def test_researcher_can_read_details_and_export(client, factory, monkeypatch):
    monkeypatch.setenv("API_KEYS", "r:researcher:bob")
    product = factory.product(factory.source())
    for suffix in ("", "/export", "/images", "/personalization", "/evidence", "/snapshots"):
        response = client.get(f"/api/v1/products/{product.id}{suffix}", headers={"X-API-Key": "r"})
        assert response.status_code == 200, response.text


def test_demo_default_is_researcher_and_no_client_bypass(client, factory):
    assert client.get("/api/v1/products").headers["X-Demo-Mode"] == "true"
    assert mutation(client, "create").status_code == 403
    assert mutation(client, "create", headers={"X-API-Key": "admin"}).status_code == 401


def test_run_create_validation_forbids_policy_bypass_and_mode_confusion(client, monkeypatch):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    base = {"source_id": str(uuid4()), "fixture_set": "pawfecthouse"}
    for extra in (
        {"bypass_policy": True},
        {"approved_by": "admin"},
        {"fixture_set": "../escape"},
        {"mode": "live"},
        {"levels": ["detail", "detail"]},
        {"fixture_set": None},
    ):
        response = client.post("/api/v1/crawl-runs", json=base | extra)
        assert response.status_code == 422, response.text


def test_default_adapter_lazy_module_and_exact_service_signatures(monkeypatch):
    calls = []
    run, job = object(), object()
    module = SimpleNamespace(
        create_run=lambda session, body, *, actor: (
            calls.append(("create", session, body, actor)),
            run,
        )[1],
        cancel_run=lambda session, run_id, *, reason, actor: (
            calls.append(("cancel", session, run_id, reason, actor)),
            run,
        )[1],
        retry_job=lambda session, job_id, *, reason, actor: (
            calls.append(("retry", session, job_id, reason, actor)),
            job,
        )[1],
    )
    monkeypatch.setitem(sys.modules, "app.jobs.service", module)
    adapter = ServiceRunControl()
    session, body, identity = object(), object(), uuid4()
    assert adapter.create_run(session, body, actor="alice") is run
    assert adapter.cancel_run(session, identity, reason="cancel", actor="alice") is run
    assert adapter.retry_job(session, identity, reason=None, actor="alice") is job
    assert calls == [
        ("create", session, body, "alice"),
        ("cancel", session, identity, "cancel", "alice"),
        ("retry", session, identity, None, "alice"),
    ]
    # Importing the API router itself never imports a jobs service.
    monkeypatch.delitem(sys.modules, "app.jobs.service")
    import app.api.routes

    importlib.reload(app.api.routes)
    assert "app.jobs.service" not in sys.modules


def test_cors_only_configured_origin(monkeypatch):
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3100")
    with TestClient(create_app()) as client:
        accepted = client.options(
            "/api/v1/products",
            headers={
                "Origin": "http://localhost:3100",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-API-Key",
            },
        )
        assert accepted.status_code == 200
        assert accepted.headers["access-control-allow-origin"] == "http://localhost:3100"
        refused = client.options(
            "/api/v1/products",
            headers={"Origin": "https://other.invalid", "Access-Control-Request-Method": "GET"},
        )
        assert refused.status_code == 400 and "access-control-allow-origin" not in refused.headers


def test_run_control_error_rolls_back_service_writes(client, api_app, factory, monkeypatch):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")

    class PartialFailure(FakeRunControl):
        def create_run(self, session, body, *, actor):
            self.factory.source()
            raise TypedError(409)

    fake = PartialFailure(factory)
    api_app.dependency_overrides[get_run_control] = lambda: fake
    assert mutation(client, "create").status_code == 409
    assert factory.session.scalar(select(func.count()).select_from(Source)) == 0


def test_internal_errors_remain_readable_from_frontend_in_demo_mode(client, monkeypatch):
    def fail(*args):
        raise RuntimeError("secret filesystem path")

    monkeypatch.setattr("app.services.queries.products.detail", fail)
    response = client.get(
        f"/api/v1/products/{uuid4()}", headers={"Origin": "http://localhost:3000"}
    )
    assert response.status_code == 500 and response.json()["code"] == "internal_error"
    assert "secret" not in response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["X-Demo-Mode"] == "true"


@pytest.mark.parametrize("environment", ["production", "staging"])
@pytest.mark.parametrize("keys", ["", " \t "])
@pytest.mark.parametrize("demo_role", ["researcher", "admin"])
def test_missing_auth_configuration_protects_every_route_except_health(
    client, api_app, monkeypatch, environment, keys, demo_role
):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("API_KEYS", keys)
    monkeypatch.setenv("DEV_DEMO_ROLE", demo_role)
    for supplied in (None, "unrecognized"):
        headers = {"Origin": "http://localhost:3000", "X-Request-ID": "missing-auth"}
        if supplied is not None:
            headers["X-API-Key"] = supplied
        for path, methods in api_app.openapi()["paths"].items():
            for method in methods:
                if method == "get" and path == "/api/v1/health":
                    continue
                response = client.request(
                    method, path.replace("{id}", str(uuid4())), headers=headers
                )
                assert response.status_code == 401, (method, path, response.text)
                assert response.json() == {
                    "code": "auth_not_configured",
                    "message": "API authentication is not configured",
                    "details": None,
                    "request_id": "missing-auth",
                }
                assert response.headers["X-Request-ID"] == "missing-auth"
                assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
                assert "X-Demo-Mode" not in response.headers
        health = client.get("/api/v1/health", headers=headers)
        assert health.status_code == 200 and health.json()["database"] == "ready"
        assert "X-Demo-Mode" not in health.headers
    for path in ("/docs", "/redoc", "/openapi.json", "/absent", "/api/v1/health/"):
        assert client.get(path).status_code == 401
    assert client.head("/api/v1/health").status_code == 401


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_configured_auth_allows_researcher_and_admin_outside_development(
    client, api_app, factory, monkeypatch, environment
):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("API_KEYS", "a:admin:alice,r:researcher:bob")
    fake = FakeRunControl(factory)
    api_app.dependency_overrides[get_run_control] = lambda: fake
    assert client.get("/api/v1/products").status_code == 401
    assert client.get("/api/v1/products", headers={"X-API-Key": "r"}).status_code == 200
    assert mutation(client, "create", headers={"X-API-Key": "r"}).status_code == 403
    response = mutation(client, "create", headers={"X-API-Key": "a"})
    assert response.status_code == 202 and "X-Demo-Mode" not in response.headers
    assert fake.calls == [("create", "alice", None)]


@pytest.mark.parametrize(
    "environment,keys,expected_warning",
    [
        ("production", "", True),
        ("staging", " \t ", True),
        ("development", "", False),
        ("production", "a:admin:alice", False),
    ],
)
def test_missing_auth_logs_warning_at_startup(
    api_app, monkeypatch, caplog, environment, keys, expected_warning
):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("API_KEYS", keys)
    with caplog.at_level("WARNING"), TestClient(api_app):
        warnings = [
            record for record in caplog.records if "auth_not_configured" in record.getMessage()
        ]
    assert bool(warnings) is expected_warning
    if expected_warning:
        assert warnings[0].levelname == "WARNING"
        assert "only GET /api/v1/health is available" in warnings[0].getMessage()


@pytest.mark.parametrize("keys", ["", " \t "])
@pytest.mark.parametrize("demo_role", ["researcher", "admin"])
def test_development_demo_role_matrix_is_preserved(
    client, api_app, factory, monkeypatch, keys, demo_role
):
    monkeypatch.setenv("API_KEYS", keys)
    monkeypatch.setenv("DEV_DEMO_ROLE", demo_role)
    fake = FakeRunControl(factory)
    api_app.dependency_overrides[get_run_control] = lambda: fake
    read = client.get("/api/v1/products")
    assert read.status_code == 200 and read.headers["X-Demo-Mode"] == "true"
    response = mutation(client, "create")
    assert response.status_code == (202 if demo_role == "admin" else 403)
    assert response.headers["X-Demo-Mode"] == "true"
    assert fake.calls == ([("create", "demo-admin", None)] if demo_role == "admin" else [])
    rejected = client.get("/api/v1/products", headers={"X-API-Key": "unrecognized"})
    assert rejected.status_code == 401 and "X-Demo-Mode" not in rejected.headers
