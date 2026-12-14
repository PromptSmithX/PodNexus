import csv
import io
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.api.auth import Principal
from app.models import (
    AnalysisInputManifest,
    BlankRevision,
    MarketProduct,
    PrintTemplate,
    ProductAnalysis,
    Source,
    SourcingRequest,
    SupplierBlank,
    SupplierMatch,
)
from app.schemas.ai import SupplierCreate
from app.schemas.enums import DataOrigin, MatchReviewStatus
from app.suppliers.demo import seed_demo_catalog
from app.suppliers.importer import commit_import, preview_import
from app.suppliers.matching import SupplierMatchingServiceImpl, review_match
from app.suppliers.queries import blank_detail
from app.suppliers.registry import CatalogError, create_supplier

ADMIN = Principal("admin", "SYNTHETIC-test-admin")
READER = Principal("researcher", "SYNTHETIC-reader")
CATALOG = Path(__file__).parents[2] / "fixtures/suppliers/demo_catalog.csv"


def fixture_row():
    raw = next(csv.DictReader(io.StringIO(CATALOG.read_text())))
    return {
        k: json.loads(v)
        if k in {"dimensions_mm", "print", "templates", "source_evidence_refs", "tolerances"}
        else v or None
        for k, v in raw.items()
    }


def owner(session):
    return create_supplier(
        session,
        SupplierCreate(code="TEST", name="SYNTHETIC test supplier", data_origin=DataOrigin.FIXTURE),
        ADMIN,
    )


def preview(session, supplier, rows):
    return preview_import(session, supplier.id, json.dumps(rows).encode(), "json", ADMIN)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def manifest(session, title=None, **overrides):
    source = Source(domain=uuid4().hex + ".invalid")
    session.add(source)
    session.flush()
    product = MarketProduct(
        source_id=source.id,
        canonical_url="https://fixture.invalid/" + uuid4().hex,
        source_url="https://fixture.invalid/p",
        data_origin=DataOrigin.FIXTURE,
        title=title,
    )
    session.add(product)
    session.flush()
    spec = {
        "product_type": "ornament",
        "material": "ceramic",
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
    row = AnalysisInputManifest(
        product_id=product.id,
        data_origin=DataOrigin.FIXTURE,
        policy_version="manifest.v1",
        input_hash=uuid4().hex * 2,
        manifest={"physical_spec": spec, "market_context": {"country": "US"}},
    )
    session.add(row)
    session.flush()
    return row


def test_preview_commit_idempotency_and_fixture_origin(db_session):
    supplier = owner(db_session)
    item = preview(db_session, supplier, [fixture_row()])
    assert count(db_session, SupplierBlank) == 0
    assert preview(db_session, supplier, [fixture_row()]).id == item.id
    assert item.report["blocking_errors"] == 0
    first = commit_import(db_session, supplier.id, item.id, ADMIN)
    assert commit_import(db_session, supplier.id, item.id, ADMIN).id == first.id
    assert count(db_session, BlankRevision) == 1
    assert first.actor == ADMIN.identity and first.committed_at
    blank = db_session.scalar(select(SupplierBlank))
    detail = blank_detail(db_session, blank)
    assert detail.revision == 1 and detail.data_origin == DataOrigin.FIXTURE
    assert detail.revisions[0].templates[0].source_ref.startswith("SYNTHETIC")
    assert detail.template_readiness[0].status == "verified"


@pytest.mark.parametrize(
    "mutation,code",
    [
        (lambda r: r.update(sku="bad sku"), "invalid_sku_or_variant"),
        (lambda r: r.update(variant_key=""), "invalid_sku_or_variant"),
        (lambda r: r["dimensions_mm"].update(unit="parsec"), "unknown_units"),
        (lambda r: r["dimensions_mm"].update(width="-3"), "invalid_row"),
        (lambda r: r.update(product_type="potato"), "invalid_row"),
        (lambda r: r.update(market=""), "product_type_and_market_required"),
        (lambda r: r.update(unit_cost="1", currency=None), "invalid_row"),
        (lambda r: r.update(currency="USD"), "invalid_row"),
        (
            lambda r: r["templates"][0]["geometry"]["safe"][0].update(rect=[-1, 0, 12, 12]),
            "geometry_outside_canvas",
        ),
        (
            lambda r: r["templates"][0]["geometry"]["exclusion"][0].update(rect=[0, 0, 99, 99]),
            "geometry_outside_canvas",
        ),
        (
            lambda r: r["templates"][0].update(source_ref=None),
            "verified_template_source_and_safe_area_required",
        ),
        (lambda r: r["templates"][0].update(geometry=None), "verified_template_geometry_required"),
        (lambda r: r["templates"][0].update(region_key="wrong"), "invalid_template_region"),
    ],
)
def test_invalid_rows_block_atomic_commit(db_session, mutation, code):
    supplier = owner(db_session)
    row = fixture_row()
    mutation(row)
    result = preview(db_session, supplier, [row])
    assert result.report["blocking_errors"] == 1 and result.report["issues"][0]["code"] == code
    with pytest.raises(CatalogError):
        commit_import(db_session, supplier.id, result.id, ADMIN)
    assert count(db_session, SupplierBlank) == 0


def test_duplicate_rows_and_existing_revision_information(db_session):
    supplier = owner(db_session)
    row = fixture_row()
    result = preview(db_session, supplier, [row, row])
    assert result.report["blocking_errors"] == 1
    result = preview(db_session, supplier, [row])
    commit_import(db_session, supplier.id, result.id, ADMIN)
    row["unit_cost"] = "2"
    row["currency"] = "USD"
    result = preview(db_session, supplier, [row])
    assert result.report["issues"][0]["code"] == "existing_sku_variant"
    commit_import(db_session, supplier.id, result.id, ADMIN)
    blank = db_session.scalar(select(SupplierBlank))
    detail = blank_detail(db_session, blank)
    assert [r.revision for r in detail.revisions] == [2, 1]
    assert detail.revisions[1].spec.unit_cost is None


def test_units_raw_and_missing_cost_preserved(db_session):
    supplier = owner(db_session)
    row = fixture_row()
    row["dimensions_mm"] = {"width": "2.5", "unit": "in"}
    result = preview(db_session, supplier, [row])
    assert result.report["blocking_errors"] == 0
    assert result.normalized_rows[0]["dimensions_mm"]["width"] == "63.50"
    assert result.report["raw_rows"][0]["dimensions_mm"]["unit"] == "in"
    assert result.normalized_rows[0]["unit_cost"] is None


def test_origin_and_admin(db_session):
    supplier = owner(db_session)
    row = fixture_row()
    row["supplier_id"] = str(uuid4())
    assert preview(db_session, supplier, [row]).report["blocking_errors"] == 1
    with pytest.raises(CatalogError):
        seed_demo_catalog(db_session, ADMIN, data_origin=DataOrigin.AUTHORIZED_LIVE)
    with pytest.raises(CatalogError):
        preview_import(db_session, supplier.id, b"[]", "json", READER)


def test_size_and_row_limits(db_session):
    supplier = owner(db_session)
    with pytest.raises(CatalogError, match="file_too_large"):
        preview_import(db_session, supplier.id, b"x" * (5 * 1024 * 1024 + 1), "csv", ADMIN)
    with pytest.raises(CatalogError, match="row_limit_exceeded"):
        preview(db_session, supplier, [{}] * 5001)


def test_seed_and_exact_near_unknown_incompatible(db_session):
    supplier = seed_demo_catalog(db_session, ADMIN)
    assert seed_demo_catalog(db_session, ADMIN).id == supplier.id
    assert count(db_session, SupplierBlank) == 5
    pinned = manifest(db_session)
    service = SupplierMatchingServiceImpl()
    result = service.match(db_session, pinned.id, None)
    matches = [db_session.get(SupplierMatch, i) for i in result.match_ids]
    by_sku = {
        db_session.get(
            SupplierBlank, db_session.get(BlankRevision, m.blank_revision_id).blank_id
        ).sku: m
        for m in matches
    }
    assert by_sku["DEMO-CERAMIC-CIRCLE"].status == "exact_verified"
    assert by_sku["DEMO-ACRYLIC-CIRCLE"].status == "compatible_with_changes"
    assert by_sku["DEMO-CERAMIC-HEART"].status == "incompatible"
    assert by_sku["DEMO-MISSING-GEOMETRY"].status == "candidate_unverified"
    assert result.best_match_id == by_sku["DEMO-CERAMIC-CIRCLE"].id
    assert service.match(db_session, pinned.id, None) == result
    assert count(db_session, SupplierMatch) == 4
    assert count(db_session, SourcingRequest) == 0


def test_no_match_sourcing_and_candidate_supplier(db_session):
    supplier = seed_demo_catalog(db_session, ADMIN)
    supplier.approval_status = "candidate"
    db_session.flush()
    pinned = manifest(db_session)
    service = SupplierMatchingServiceImpl()
    result = service.match(db_session, pinned.id, None)
    assert result.best_match_id is None and result.sourcing_request_id
    assert (
        service.match(db_session, pinned.id, None).sourcing_request_id == result.sourcing_request_id
    )
    assert count(db_session, SourcingRequest) == 1
    assert all(
        db_session.get(SupplierMatch, i).status != "exact_verified" for i in result.match_ids
    )


@pytest.mark.parametrize(
    "field,value", [("material", "wood"), ("product_type", "blanket"), ("shape", "rectangle")]
)
def test_incompatible_material_type_shape_no_eligible(db_session, field, value):
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session, **{field: value})
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    assert result.best_match_id is None and result.sourcing_request_id


def test_market_mismatch_and_unknown_observed_are_not_exact(db_session):
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session)
    pinned.manifest = dict(pinned.manifest) | {"market_context": {"country": "VN"}}
    db_session.flush()
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    assert not result.match_ids and result.sourcing_request_id
    pinned = manifest(db_session, diameter_mm=None, width_mm=None, height_mm=None)
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    assert result.best_match_id is None


def test_review_near_match_requires_reason_and_pending(db_session):
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session, material="acrylic")
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    near = next(
        db_session.get(SupplierMatch, i)
        for i in result.match_ids
        if db_session.get(SupplierMatch, i).status == "compatible_with_changes"
    )
    with pytest.raises(CatalogError):
        review_match(db_session, near.id, MatchReviewStatus.ACCEPTED, ADMIN, " ")
    assert (
        review_match(
            db_session, near.id, MatchReviewStatus.ACCEPTED, ADMIN, "SYNTHETIC opacity adaptation"
        ).reviewed_by
        == ADMIN.identity
    )
    with pytest.raises(CatalogError, match="already_reviewed"):
        review_match(db_session, near.id, MatchReviewStatus.REJECTED, ADMIN, "late")


def test_template_change_creates_revision_and_atomic_rollback(db_session, monkeypatch):
    supplier = owner(db_session)
    row = fixture_row()
    item = preview(db_session, supplier, [row])
    commit_import(db_session, supplier.id, item.id, ADMIN)
    row["templates"][0]["geometry"]["safe"][0]["rect"] = [9, 9, 54, 54]
    item = preview(db_session, supplier, [row])
    commit_import(db_session, supplier.id, item.id, ADMIN)
    assert count(db_session, BlankRevision) == 2
    assert count(db_session, PrintTemplate) == 2
    row["sku"] = "NEW"
    item = preview(db_session, supplier, [row])
    import app.suppliers.importer as importer

    monkeypatch.setattr(
        importer, "digest", lambda value: (_ for _ in ()).throw(RuntimeError("synthetic failure"))
    )
    with pytest.raises(RuntimeError):
        commit_import(db_session, supplier.id, item.id, ADMIN)
    assert count(db_session, SupplierBlank) == 1 and item.status == "previewed"


def test_source_title_type_wins_and_no_cross_type_fallback(db_session):
    """Owner rule: same product type as the source; swim trunks never fall back to a tee/ornament."""
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session, title="Custom Funny Patriotic Men Swim Trunks - Personalized")
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    assert result.match_ids == []  # no swim-trunks blank in the demo catalog: nothing else tried
    assert result.best_match_id is None and result.sourcing_request_id


@pytest.mark.parametrize("physical_spec", [None, "invalid", [], ["material", "ceramic"]])
def test_only_pinned_physical_spec_is_used(db_session, physical_spec):
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session)
    pinned.manifest = {
        "physical_spec": physical_spec,
        "observed_spec": deepcopy(pinned.manifest["physical_spec"]),
        "market": "VN",
        "market_context": None,
    }
    db_session.flush()
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    assert result.match_ids and result.best_match_id is None and result.sourcing_request_id
    for match_id in result.match_ids:
        row = db_session.get(SupplierMatch, match_id)
        assert row.status != "exact_verified"
        assert "material_unknown" in row.reason_codes
        assert "market_unknown" not in row.reason_codes  # Preserve the owner's US default.


@pytest.mark.parametrize("field_evidence", [None, "invalid", [], {"material": None}])
@pytest.mark.parametrize("market_context", [None, "invalid", [], {"country": []}])
def test_malformed_evidence_and_market_are_handled_conservatively(
    db_session, field_evidence, market_context
):
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session)
    payload = deepcopy(pinned.manifest)
    payload["physical_spec"]["field_evidence"] = field_evidence
    payload["market_context"] = market_context
    pinned.manifest = payload
    db_session.flush()
    before = deepcopy(pinned.manifest)
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, None)
    assert result.match_ids and result.best_match_id is None
    assert all(
        db_session.get(SupplierMatch, match_id).status != "exact_verified"
        for match_id in result.match_ids
    )
    assert pinned.manifest == before


def test_analysis_hypotheses_stay_inferred_and_do_not_mutate_manifest(db_session):
    seed_demo_catalog(db_session, ADMIN)
    pinned = manifest(db_session, material=None)
    analysis = ProductAnalysis(
        manifest_id=pinned.id,
        cache_key=f"test-{uuid4().hex}",
        provider="mock",
        model="mock-vision",
        prompt_version="vision.v1",
        schema_version="1.0",
        status="succeeded",
        cost_status="unknown",
        data_origin=DataOrigin.FIXTURE,
        result={
            "schema_version": "1.0",
            "product_id": str(pinned.product_id),
            "input_manifest_id": str(pinned.id),
            "physical_hypotheses": [
                {
                    "field": field,
                    "value": value,
                    "confidence": "high",
                    "evidence_refs": [str(uuid4())],
                    "basis": "inferred",
                }
                for field, value in [("material", "ceramic"), ("shape", "star")]
            ],
            "creative_features": {
                "niche": "christmas",
                "recipients": [],
                "occasions": [],
                "emotional_value": None,
                "art_style": None,
                "pattern": None,
                "layout": None,
                "palette": [],
                "personalization_mechanisms": [],
                "selling_angle_hypothesis": None,
            },
            "uncertainties": [],
            "evidence_refs": [],
            "prompt_version": "vision.v1",
        },
    )
    db_session.add(analysis)
    db_session.flush()
    before = deepcopy(pinned.manifest)
    result = SupplierMatchingServiceImpl().match(db_session, pinned.id, analysis.id)
    assert result.best_match_id is None and result.sourcing_request_id
    ceramic_match = next(
        row
        for match_id in result.match_ids
        if (row := db_session.get(SupplierMatch, match_id)) is not None
        and db_session.get(
            SupplierBlank, db_session.get(BlankRevision, row.blank_revision_id).blank_id
        ).sku
        == "DEMO-CERAMIC-CIRCLE"
    )
    assert ceramic_match.status == "candidate_unverified"
    assert "material_unverified" in ceramic_match.reason_codes
    shape = next(item for item in ceramic_match.comparisons if item["field"] == "shape")
    assert shape["market_value"] == "circle" and shape["compatible"] is True
    assert pinned.manifest == before
    db_session.refresh(pinned)
    assert pinned.manifest == before
