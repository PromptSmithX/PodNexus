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
# Every M4A stub route is now implemented; their behaviour is covered by each
# module's own API tests. This file keeps the cross-cutting secret check.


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
