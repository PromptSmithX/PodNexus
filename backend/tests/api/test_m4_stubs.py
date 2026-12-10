from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.schemas.errors import ArtworkErrorV1

ID = "00000000-0000-4000-8000-000000000001"
BUDGET = dict(
    gemini_run_usd="0",
    gemini_daily_usd="0",
    gemini_max_call_usd="0",
    muse_max_per_run=0,
    muse_max_per_day=0,
    live_approved=False,
)
SCHEDULE = dict(
    enabled=False,
    profile="offline",
    cron="0 9 * * *",
    timezone="Asia/Ho_Chi_Minh",
    daily_idea_target=100,
    production_quota=0,
)
CASES = [
    ("GET", "/setup/status", None, False),
    ("PUT", "/settings/connections/gemini", {"secret": "SYNTHETIC-key", "settings": {}}, True),
    ("POST", "/settings/connections/printify/check?live=false", None, True),
    ("PUT", "/settings/budgets", BUDGET, True),
    ("POST", f"/suppliers/{ID}/sync-runs", None, True),
    ("GET", f"/suppliers/{ID}/sync-runs", None, False),
    ("GET", f"/suppliers/{ID}/sync-runs/{ID}", None, False),
    ("POST", f"/development-runs/{ID}/resume", None, True),
    ("GET", f"/ideas/{ID}/artwork-plan", None, False),
    ("GET", f"/ideas/{ID}/artwork-assets", None, False),
    ("GET", f"/artwork-assets/{ID}/content", None, False),
    ("POST", f"/ideas/{ID}/artwork-tasks/bg-master/retry", {"confirm_ambiguous": False}, True),
    ("GET", f"/ideas/{ID}/artwork-qa", None, False),
    ("POST", f"/ideas/{ID}/artwork-preview", {"photo": "portrait"}, False),
    ("GET", f"/ideas/{ID}/packages", None, False),
    ("GET", f"/ideas/{ID}/packages/{ID}/download", None, False),
    ("GET", "/automation/schedule", None, False),
    ("PUT", "/automation/schedule", SCHEDULE, True),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "API_KEYS", "SYNTHETIC-admin:admin:fixture,SYNTHETIC-reader:researcher:fixture"
    )
    with TestClient(create_app()) as client:
        yield client


@pytest.mark.parametrize("method,path,body,admin", CASES)
def test_stub_contract_and_auth(client, method, path, body, admin):
    assert client.request(method, "/api/v1" + path, json=body).status_code == 401
    reader = client.request(
        method, "/api/v1" + path, json=body, headers={"X-API-Key": "SYNTHETIC-reader"}
    )
    assert reader.status_code == (403 if admin else 501)
    response = client.request(
        method, "/api/v1" + path, json=body, headers={"X-API-Key": "SYNTHETIC-admin"}
    )
    assert response.status_code == 501
    error = ArtworkErrorV1.model_validate(response.json())
    assert error.code == "not_implemented" and error.action and error.message
    assert not error.retryable
    assert "SYNTHETIC-key" not in response.text
    if "/resume" in path:
        assert error.run_id == UUID(ID)


def test_response_schemas_never_contain_secret(client):
    schema = client.get("/openapi.json").json()
    definitions = schema["components"]["schemas"]

    def check(node, seen):
        if isinstance(node, dict):
            assert "secret" not in node.get("properties", {})
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[1]
                if name not in seen:
                    check(definitions[name], seen | {name})
            for value in node.values():
                check(value, seen)
        elif isinstance(node, list):
            for value in node:
                check(value, seen)

    for name in [
        "SetupStatusV1",
        "ConnectionStatusV1",
        "ArtworkPlanViewV1",
        "ArtworkAssetViewV1",
        "ArtworkPackageViewV1",
        "ArtworkErrorV1",
        "BudgetSettingsV1",
        "SupplierSyncRunV1",
        "AutomationScheduleV1",
        "QAReportViewV1",
    ]:
        definition = definitions.get(name, definitions.get(name + "-Output"))
        assert definition is not None
        check(definition, {name})


def test_put_cors_preflight(client):
    response = client.options(
        "/api/v1/settings/budgets",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "PUT"},
    )
    assert response.status_code == 200
    assert "PUT" in response.headers["access-control-allow-methods"]
