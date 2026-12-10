from uuid import uuid4

from app.core.settings import Settings, get_settings
from app.db import session_factory


def test_setup_reads_and_mutations_require_roles(
    client, monkeypatch, api_app, db_session, tmp_path
):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("API_KEYS", "SYNTHETIC-admin:admin:test,SYNTHETIC-reader:researcher:test")
    cfg = Settings(
        podnexus_secrets_file=tmp_path / "secrets.env", object_storage_path=tmp_path / "objects"
    )
    api_app.dependency_overrides[get_settings] = lambda: cfg
    admin = {"X-API-Key": "SYNTHETIC-admin"}
    reader = {"X-API-Key": "SYNTHETIC-reader"}
    assert client.get("/api/v1/setup/status").status_code == 401
    status = client.get("/api/v1/setup/status", headers=reader)
    assert status.status_code == 200 and not status.json()["can_run_pilot"]
    connection = "/api/v1/settings/connections/printify"
    assert (
        client.put(connection, json={"secret": "SYNTHETIC-key"}, headers=reader).status_code == 403
    )
    result = client.put(connection, json={"secret": "SYNTHETIC-key"}, headers=admin)
    assert result.status_code == 200 and result.json()["configured"]
    assert "SYNTHETIC-key" not in result.text
    assert client.put(connection, json={"secret": " "}, headers=admin).status_code == 422
    budget = dict(
        gemini_run_usd="0",
        gemini_daily_usd="0",
        gemini_max_call_usd="0",
        muse_max_per_run=0,
        muse_max_per_day=0,
        live_approved=False,
    )
    assert client.put("/api/v1/settings/budgets", json=budget, headers=reader).status_code == 403
    assert client.put("/api/v1/settings/budgets", json=budget, headers=admin).status_code == 200
    schedule = client.get("/api/v1/automation/schedule", headers=reader)
    assert schedule.status_code == 200 and not schedule.json()["enabled"]
    enabled = {**schedule.json(), "enabled": True}
    assert (
        client.put("/api/v1/automation/schedule", json=enabled, headers=reader).status_code == 403
    )
    rejected = client.put("/api/v1/automation/schedule", json=enabled, headers=admin)
    assert rejected.status_code == 409 and rejected.json()["action"]
    assert set(rejected.json()) == {"code", "message", "action", "run_id", "task_id", "retryable"}
    resume = client.post(f"/api/v1/development-runs/{uuid4()}/resume", headers=admin)
    assert resume.status_code == 404 and resume.json()["code"] == "not_found"


def test_local_check_returns_configured_without_network(client, api_app, db_session, tmp_path):
    from contextlib import contextmanager

    @contextmanager
    def factory():
        yield db_session

    api_app.dependency_overrides[get_settings] = lambda: Settings(
        podnexus_secrets_file=tmp_path / "missing", printify_api_token="SYNTHETIC-key"
    )
    api_app.dependency_overrides[session_factory] = lambda: factory
    from app.api.auth import Principal, require_admin

    api_app.dependency_overrides[require_admin] = lambda: Principal("admin", "test")
    result = client.post("/api/v1/settings/connections/printify/check?live=false")
    assert result.status_code == 200
    assert result.json()["configured"] and result.json()["state"] == "unverified"
    assert "SYNTHETIC-key" not in result.text
