from pathlib import Path
from uuid import uuid4

from app.api.auth import Principal
from app.models import AnalysisInputManifest, MarketProduct, Source, SupplierMatch
from app.schemas.enums import DataOrigin
from app.suppliers.matching import SupplierMatchingServiceImpl

CATALOG_CSV = Path(__file__).parents[2] / "fixtures/suppliers/demo_catalog.csv"
ADMIN = Principal("admin", "SYNTHETIC-api-admin")


def _seed_manifest(db_session, *, material: str = "acrylic", market: str = "US", **overrides):
    source = Source(domain=f"{uuid4().hex}.invalid")
    db_session.add(source)
    db_session.flush()
    product = MarketProduct(
        source_id=source.id,
        canonical_url=f"https://fixture.invalid/{uuid4().hex}",
        source_url="https://fixture.invalid/p",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(product)
    db_session.flush()
    spec = {
        "product_type": "ornament",
        "material": material,
        "shape": "circle",
        "width_mm": "72",
        "height_mm": "72",
        "diameter_mm": "72",
        "print_technology": "uv_print",
        "print_sides": 1,
    }
    spec.update(overrides)
    spec["field_evidence"] = {
        k: {"observation": "observed", "evidence_ids": [str(uuid4())]} for k in spec
    }
    manifest = AnalysisInputManifest(
        product_id=product.id,
        data_origin=DataOrigin.FIXTURE,
        policy_version="manifest.v1",
        input_hash=uuid4().hex * 2,
        manifest={"physical_spec": spec, "market_context": {"country": market}},
    )
    db_session.add(manifest)
    db_session.flush()
    return manifest


def test_supplier_api_auth_and_admin_guards(client, monkeypatch):
    monkeypatch.setenv("API_KEYS", "secret:admin:SYNTHETIC-admin")
    assert client.get("/api/v1/suppliers").status_code == 401
    assert client.get("/api/v1/sourcing-requests").status_code == 401
    monkeypatch.setenv("API_KEYS", "")

    monkeypatch.setenv("DEV_DEMO_ROLE", "researcher")
    assert client.get("/api/v1/suppliers").status_code == 200
    assert (
        client.post(
            "/api/v1/suppliers",
            json={"code": "SUP-1", "name": "SYNTHETIC supplier", "data_origin": "fixture"},
        ).status_code
        == 403
    )
    fake_id = str(uuid4())
    assert (
        client.post(
            f"/api/v1/suppliers/{fake_id}/imports/preview",
            files={"file": ("demo.csv", b"sku\nDEMO\n", "text/csv")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/suppliers/{fake_id}/imports/{fake_id}/commit",
            json={"confirm": True},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/matches/{fake_id}/review",
            json={"review_status": "accepted", "reason": "SYNTHETIC reason"},
        ).status_code
        == 403
    )


def test_supplier_import_filter_pagination_and_detail_api(client, monkeypatch):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    s1 = client.post(
        "/api/v1/suppliers",
        json={
            "code": "DEMO-API-1",
            "name": "SYNTHETIC api supplier 1",
            "approval_status": "approved",
            "data_origin": "fixture",
            "notes": "SYNTHETIC approved for API test",
        },
    )
    assert s1.status_code == 200, s1.text
    supplier_id = s1.json()["id"]

    s2 = client.post(
        "/api/v1/suppliers",
        json={
            "code": "DEMO-API-2",
            "name": "SYNTHETIC api supplier 2",
            "data_origin": "fixture",
        },
    )
    assert s2.status_code == 200

    # Conflict on different name with same code
    conflict = client.post(
        "/api/v1/suppliers",
        json={
            "code": "DEMO-API-1",
            "name": "Different name",
            "data_origin": "fixture",
        },
    )
    assert conflict.status_code == 409

    # Pagination on /suppliers
    page1 = client.get("/api/v1/suppliers?limit=1")
    assert page1.status_code == 200
    body1 = page1.json()
    assert len(body1["items"]) == 1 and body1["has_more"] is True and body1["next_cursor"]
    page2 = client.get(f"/api/v1/suppliers?limit=1&cursor={body1['next_cursor']}")
    assert page2.status_code == 200
    assert page2.json()["items"][0]["id"] != body1["items"][0]["id"]

    # Invalid file extension
    bad_ext = client.post(
        f"/api/v1/suppliers/{supplier_id}/imports/preview",
        files={"file": ("demo.txt", b"hello", "text/plain")},
    )
    assert bad_ext.status_code == 422

    # Preview & commit CSV
    csv_bytes = CATALOG_CSV.read_bytes()
    preview = client.post(
        f"/api/v1/suppliers/{supplier_id}/imports/preview",
        files={"file": ("demo_catalog.csv", csv_bytes, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    import_id = preview.json()["id"]
    assert preview.json()["row_count"] == 5
    assert preview.json()["report"]["blocking_errors"] == 0

    unconfirmed = client.post(
        f"/api/v1/suppliers/{supplier_id}/imports/{import_id}/commit",
        json={"confirm": False},
    )
    assert unconfirmed.status_code == 422

    committed = client.post(
        f"/api/v1/suppliers/{supplier_id}/imports/{import_id}/commit",
        json={"confirm": True},
    )
    assert committed.status_code == 200, committed.text
    assert committed.json()["status"] == "committed"

    # Filter blanks & paginate
    filtered = client.get(
        f"/api/v1/suppliers/{supplier_id}/blanks?product_type=ornament&material=ceramic&template_status=verified"
    )
    assert filtered.status_code == 200
    items = filtered.json()["items"]
    assert [i["sku"] for i in items] == ["DEMO-CERAMIC-CIRCLE"]
    assert items[0]["supplier_code"] == "DEMO-API-1"
    assert items[0]["revision"] == 1

    # Search by sku substring
    searched = client.get(f"/api/v1/suppliers/{supplier_id}/blanks?q=MUG&limit=1")
    assert searched.status_code == 200
    assert [i["sku"] for i in searched.json()["items"]] == ["DEMO-MUG-11OZ"]

    # Blank detail
    blank_id = items[0]["id"]
    detail = client.get(f"/api/v1/blanks/{blank_id}")
    assert detail.status_code == 200, detail.text
    detail_json = detail.json()
    assert detail_json["sku"] == "DEMO-CERAMIC-CIRCLE"
    assert len(detail_json["revisions"]) == 1
    assert detail_json["revisions"][0]["templates"][0]["status"] == "verified"

    assert client.get(f"/api/v1/blanks/{uuid4()}").status_code == 404


def test_match_review_and_sourcing_requests_api(client, db_session, monkeypatch):
    monkeypatch.setenv("DEV_DEMO_ROLE", "admin")
    s1 = client.post(
        "/api/v1/suppliers",
        json={
            "code": "DEMO-MATCH-API",
            "name": "SYNTHETIC match supplier",
            "approval_status": "approved",
            "data_origin": "fixture",
            "notes": "SYNTHETIC approved",
        },
    )
    supplier_id = s1.json()["id"]
    preview = client.post(
        f"/api/v1/suppliers/{supplier_id}/imports/preview",
        files={"file": ("demo_catalog.csv", CATALOG_CSV.read_bytes(), "text/csv")},
    )
    client.post(
        f"/api/v1/suppliers/{supplier_id}/imports/{preview.json()['id']}/commit",
        json={"confirm": True},
    )

    # Create a manifest that yields a compatible_with_changes match (ceramic vs acrylic)
    # and another manifest with no match (VN market -> sourcing request)
    service = SupplierMatchingServiceImpl()
    near_manifest = _seed_manifest(db_session, material="ceramic", market="US")
    outcome = service.match(db_session, near_manifest.id, None)
    near_match = next(
        m
        for mid in outcome.match_ids
        if (m := db_session.get(SupplierMatch, mid)) is not None
        and m.status == "compatible_with_changes"
    )

    no_match_manifest = _seed_manifest(db_session, material="ceramic", market="VN")
    no_match_outcome = service.match(db_session, no_match_manifest.id, None)
    assert no_match_outcome.sourcing_request_id is not None

    # Review near match via API
    reviewed = client.post(
        f"/api/v1/matches/{near_match.id}/review",
        json={"review_status": "accepted", "reason": "SYNTHETIC approved material swap"},
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["review_status"] == "accepted"

    # Second review fails with 409
    again = client.post(
        f"/api/v1/matches/{near_match.id}/review",
        json={"review_status": "rejected", "reason": "SYNTHETIC late reject"},
    )
    assert again.status_code == 409

    # Sourcing requests list
    monkeypatch.setenv("DEV_DEMO_ROLE", "researcher")
    sourcing = client.get("/api/v1/sourcing-requests?limit=10")
    assert sourcing.status_code == 200, sourcing.text
    sourcing_ids = [item["id"] for item in sourcing.json()["items"]]
    assert str(no_match_outcome.sourcing_request_id) in sourcing_ids
