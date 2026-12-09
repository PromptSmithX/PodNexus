from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models import SourcePermissionAudit
from app.schemas.enums import Coverage, DataOrigin, ExtractionStatus, JobState, RunState

from .factories import NOW
from .test_products import get_ok, walk


def test_sources_latest_run_success_error_and_pages(client, factory):
    source = factory.source(domain="a.invalid")
    factory.source(domain="b.invalid")
    success = factory.run(
        source,
        status=RunState.SUCCEEDED,
        finished_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(days=1),
    )
    latest = factory.run(source, status=RunState.FAILED)
    factory.job(success, state=JobState.SUCCEEDED)
    factory.job(
        latest,
        state=JobState.FAILED,
        last_error={"code": "parse_error", "message": "Missing identity", "retryable": False},
    )
    sources = walk(client, "/sources", limit=1)
    assert len(sources) == 2
    assert sources[0]["latest_run"]["id"] == str(latest.id)
    assert sources[0]["latest_success_at"] == "2026-12-09T11:00:00Z"
    assert sources[0]["last_error"]["code"] == "parse_error"
    assert sources[1]["latest_run"] is None and sources[1]["last_error"] is None
    detail = get_ok(client, f"/sources/{source.id}")
    assert detail["config"]["selector_version"] == "fixture-v1"
    assert detail["permission_ref"] is None and detail["rate_limit"] is None


def test_source_patch_audit_identity_and_omitted_vs_null(client, factory, monkeypatch):
    monkeypatch.setenv("API_KEYS", "admin-key:admin:alice")
    client.headers["X-API-Key"] = "admin-key"
    source = factory.source(permission_ref="old", approved_by="prior")
    url = f"/api/v1/sources/{source.id}"
    response = client.patch(url, json={"config": {"selector_version": "v2"}})
    assert response.status_code == 200, response.text
    assert response.json()["permission_ref"] == "old"
    assert list(factory.session.scalars(select(SourcePermissionAudit))) == []
    response = client.patch(url, json={"permission_ref": None, "reason": "  permission revoked  "})
    assert response.status_code == 200, response.text
    assert response.json()["permission_ref"] is None
    assert response.json()["approved_by"] == "alice"
    audit = factory.session.scalars(select(SourcePermissionAudit)).one()
    assert audit.changed_by == "alice" and audit.reason == "permission revoked"
    assert audit.previous_policy["permission_ref"] == "old"
    assert audit.new_policy["permission_ref"] is None
    assert audit.new_policy["approved_by"] == "alice"
    assert client.patch(url, json={"access_status": "approved"}).status_code == 422
    assert (
        client.patch(
            url,
            json={
                "rate_limit": {"requests_per_second": 1, "max_requests_per_run": 10},
                "reason": " ",
            },
        ).status_code
        == 422
    )
    assert client.patch(url, json={"approved_by": "mallory", "reason": "spoof"}).status_code == 422
    assert client.patch(url, json={"access_status": None, "reason": "bad"}).status_code == 422
    assert client.patch(url, json={"permission_scope": None, "reason": "bad"}).status_code == 422
    assert client.patch(url, json={"config": None}).status_code == 422
    assert factory.session.get(type(source), source.id).access_status.value == "pending"


@pytest.mark.parametrize(
    "field,value",
    [
        ("access_status", "revoked"),
        ("permission_ref", "approval-123"),
        ("permission_scope", {"levels": ["detail"]}),
        ("approved_by", "alice"),
        ("expires_at", "2027-01-01T07:00:00+07:00"),
        ("rate_limit", {"requests_per_second": 1, "max_requests_per_run": 10}),
        ("retention_policy", {"raw_days": 3}),
    ],
)
def test_each_permission_field_requires_reason_and_audit(
    client, factory, monkeypatch, field, value
):
    monkeypatch.setenv("API_KEYS", "a:admin:alice")
    source = factory.source()
    url = f"/api/v1/sources/{source.id}"
    assert client.patch(url, json={field: value}, headers={"X-API-Key": "a"}).status_code == 422
    response = client.patch(
        url, json={field: value, "reason": "approved evidence"}, headers={"X-API-Key": "a"}
    )
    assert response.status_code == 200, response.text
    audit = factory.session.scalars(select(SourcePermissionAudit)).one()
    assert audit.source_id == source.id and audit.changed_by == "alice"


@pytest.mark.parametrize(
    "filters,target",
    [
        ({"status": "failed"}, 1),
        ({"data_origin": "authorized_live"}, 2),
        ({"mode": "live"}, 2),
        ({"status": "queued", "data_origin": "fixture"}, 0),
    ],
)
def test_run_filters_and_stable_pages(client, factory, filters, target):
    source = factory.source()
    runs = [
        factory.run(source),
        factory.run(source, status=RunState.FAILED),
        factory.run(source, mode="live", fixture_set=None, data_origin=DataOrigin.AUTHORIZED_LIVE),
    ]
    items = walk(client, "/crawl-runs", source_id=source.id, limit=1, **filters)
    assert [item["id"] for item in items] == [str(runs[target].id)]
    all_runs = walk(client, "/crawl-runs", limit=1)
    assert [UUID(item["id"]) for item in all_runs] == sorted(run.id for run in runs)


def test_run_detail_actual_counts_all_errors_and_jobs_pages(client, factory):
    source = factory.source()
    run = factory.run(source, counters={"queued": 999, "discovered": 7})
    jobs = [
        factory.job(run),
        factory.job(
            run,
            state=JobState.FAILED,
            last_error={"code": "missing", "message": "Not observed", "retryable": False},
        ),
        factory.job(run, state=JobState.BLOCKED),
    ]
    detail = get_ok(client, f"/crawl-runs/{run.id}", limit=1)
    assert detail["total_jobs"] == 3
    assert detail["counters"]["queued"] == 1 and detail["counters"]["discovered"] == 7
    assert detail["counters"]["failed"] == 1 and detail["counters"]["blocked"] == 1
    assert detail["errors"][0]["code"] == "missing"
    seen, cursor = [detail["jobs"]["items"][0]["id"]], detail["jobs"]["next_cursor"]
    while cursor:
        page = get_ok(client, f"/crawl-runs/{run.id}", limit=1, cursor=cursor)["jobs"]
        seen.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
    assert seen == [str(job.id) for job in sorted(jobs, key=lambda job: job.id)]
    empty = factory.run(source)
    assert get_ok(client, f"/crawl-runs/{empty.id}")["total_jobs"] == 0


def test_dashboard_origin_separation_window_missing_fields_and_source_filter(client, factory):
    source, other = factory.source(), factory.source()
    fixture = factory.product(
        source,
        extraction_status=ExtractionStatus.COMPLETE,
        missing_fields=["price", "price", "material"],
    )
    factory.product(
        source,
        data_origin=DataOrigin.AUTHORIZED_LIVE,
        first_seen_at=NOW - timedelta(days=2),
        extraction_status=ExtractionStatus.PARTIAL,
        missing_fields=["currency"],
    )
    factory.product(other, data_origin=DataOrigin.AUTHORIZED_IMPORT)
    # Latest coverage replaces an older observed version.
    factory.personalization(fixture, version=1)
    factory.personalization(fixture, version=2, coverage=Coverage.NOT_ATTEMPTED)
    run = factory.run(source, counters={"discovered": 2})
    factory.job(
        run,
        state=JobState.FAILED,
        last_error={"code": "failed", "message": "Fixture", "retryable": False},
    )
    live = factory.run(
        source, data_origin=DataOrigin.AUTHORIZED_LIVE, mode="live", fixture_set=None
    )
    factory.job(live, state=JobState.BLOCKED)
    result = get_ok(
        client,
        "/dashboard/summary",
        from_at=NOW.isoformat(),
        to_at=NOW.isoformat(),
        source_id=source.id,
    )
    groups = {item["data_origin"]: item for item in result["by_origin"]}
    assert set(groups) == {"fixture", "authorized_live"}
    assert groups["fixture"]["unique_products"] == 1 and groups["fixture"]["newly_discovered"] == 1
    assert groups["fixture"]["missing_fields"] == {"price": 1, "material": 1}
    assert groups["fixture"]["personalization_observed"] == 0
    assert groups["fixture"]["jobs_failed"] == 1 and groups["fixture"]["jobs_blocked"] == 0
    assert groups["authorized_live"]["jobs_blocked"] == 1
    assert groups["authorized_live"]["newly_discovered"] == 0
    assert groups["authorized_live"]["missing_fields"] == {"currency": 1}
    assert result["errors"][0]["code"] == "failed" and len(result["recent_runs"]) == 2
    assert result["errors"][0]["details"]["data_origin"] == "fixture"
    assert result["errors"][0]["details"]["run_id"] == str(run.id)
    assert [item["id"] for item in result["sources"]] == [str(source.id)]


def test_dashboard_empty_and_invalid_windows(client):
    assert get_ok(client, "/dashboard/summary")["by_origin"] == []
    assert (
        client.get(
            "/api/v1/dashboard/summary", params={"from_at": "2026-12-09T00:00:00"}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/dashboard/summary",
            params={"from_at": "2026-12-09T00:00:00Z", "to_at": "2026-12-08T00:00:00Z"},
        ).status_code
        == 422
    )


@pytest.mark.parametrize("path", ["sources", "crawl-runs"])
def test_missing_operational_records_return_404(client, path):
    response = client.get(f"/api/v1/{path}/{uuid4()}")
    assert response.status_code == 404 and response.json()["code"] == "http_404"


def test_collections_order_ties_and_null_title(client, factory):
    source = factory.source()
    collections = [factory.collection(source, title=None) for _ in range(4)]
    items = walk(client, "/collections", limit=1)
    assert [UUID(item["id"]) for item in items] == sorted(item.id for item in collections)


def test_cleared_json_null_errors_do_not_mask_prior_error_or_break_run_detail(client, factory):
    source = factory.source()
    run = factory.run(source)
    error = {"code": "prior", "message": "Observed error", "retryable": False}
    factory.job(run, last_error=error, updated_at=NOW - timedelta(hours=1))
    # Explicit None persists as JSON null with SQLAlchemy's default JSONB settings.
    factory.job(run, last_error=None, updated_at=NOW)
    assert get_ok(client, f"/sources/{source.id}")["last_error"]["code"] == "prior"
    assert [item["code"] for item in get_ok(client, f"/crawl-runs/{run.id}")["errors"]] == ["prior"]
