import base64
import json
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.schemas.enums import Coverage, DataOrigin, ExtractionStatus, ImageRole
from app.schemas.extraction import ResearchExport

from .factories import NOW


def get_ok(client, path, **params):
    response = client.get("/api/v1" + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def walk(client, path, **params):
    items, cursors = [], set()
    while True:
        page = get_ok(client, path, **params)
        assert page["limit"] == params.get("limit", 25)
        items.extend(page["items"])
        if not page["has_more"]:
            assert page["next_cursor"] is None
            break
        assert page["next_cursor"] and page["next_cursor"] not in cursors
        cursors.add(page["next_cursor"])
        params["cursor"] = page["next_cursor"]
    return items


@pytest.mark.parametrize(
    "sort,expected",
    [
        ("last_seen_desc", [7, 5, 6, 3, 4, 1, 2]),
        ("first_seen_desc", [7, 5, 6, 3, 4, 1, 2]),
        ("review_count_desc", [7, 5, 6, 3, 4, 1, 2]),
        ("price_asc", [1, 2, 3, 4, 5, 6, 7]),
        ("title_asc", [1, 2, 3, 4, 5, 6, 7]),
    ],
)
def test_keyset_pagination_ties_nulls_no_duplicates(client, factory, sort, expected):
    source = factory.source()
    run = factory.run(source)
    for n in range(1, 8):
        product = factory.product(
            source,
            id=UUID(int=n),
            title={1: "A", 2: "A", 3: "B", 4: "B"}.get(n),
            first_seen_at=NOW + timedelta(days=(n + 1) // 2),
            last_seen_at=NOW + timedelta(days=(n + 1) // 2),
        )
        if n <= 6:
            factory.snapshot(
                product,
                run,
                price=Decimal((n - 1) // 2),
                review_count=None if n < 3 else (n - 1) // 2,
            )
        else:
            # Seven has a snapshot with null price and a known review count.
            factory.snapshot(product, run, review_count=3)
    result = walk(client, "/products", sort=sort, limit=2)
    ids = [UUID(item["id"]).int for item in result]
    assert ids == expected
    assert len(ids) == len(set(ids)) == 7


@pytest.mark.parametrize(
    "params,index",
    [
        ({"q": "NEEDLE"}, 0),
        ({"q": "description-match"}, 1),
        ({"product_type": "mug"}, 0),
        ({"material": "acrylic"}, 0),
        ({"shape": "heart"}, 0),
        ({"has_personalization": "true"}, 0),
        ({"has_personalization": "false"}, 1),
        ({"has_personalization": "unknown"}, 2),
        ({"extraction_status": "complete"}, 0),
        ({"data_origin": "authorized_import"}, 2),
        ({"currency": "eur"}, 1),
        ({"q": "%_"}, 2),
        ({"q": "[not-a-match]"}, None),
    ],
)
def test_every_product_filter(client, factory, params, index):
    source = factory.source()
    run = factory.run(source)
    products = [
        factory.product(
            source,
            title="Needle",
            has_personalization=True,
            extraction_status=ExtractionStatus.COMPLETE,
        ),
        factory.product(
            source, title="Other", description_text="description-match", has_personalization=False
        ),
        factory.product(source, title="literal %_", data_origin=DataOrigin.AUTHORIZED_IMPORT),
    ]
    factory.spec(products[0], product_type="mug", material="acrylic", shape="heart")
    factory.spec(products[1])
    factory.snapshot(products[0], run, price=Decimal("20"))
    factory.snapshot(products[1], run, market_context={"currency": "EUR"}, price=Decimal("10"))
    items = get_ok(client, "/products", **params)["items"]
    assert [item["id"] for item in items] == ([] if index is None else [str(products[index].id)])


def test_source_collection_filters_and_product_counts(client, factory):
    source, other = factory.source(), factory.source()
    a, b = factory.product(source), factory.product(other)
    collection = factory.collection(source)
    factory.membership(a, collection)
    # Even invalid cross-source/cross-origin membership cannot contaminate API counts.
    factory.membership(b, collection)
    imported = factory.product(source, data_origin=DataOrigin.AUTHORIZED_IMPORT)
    factory.membership(imported, collection)
    assert [item["id"] for item in get_ok(client, "/products", source_id=other.id)["items"]] == [
        str(b.id)
    ]
    assert [
        item["id"] for item in get_ok(client, "/products", collection_id=collection.id)["items"]
    ] == [str(a.id)]
    assert (
        get_ok(client, "/collections", source_id=source.id, data_origin="fixture")["items"][0][
            "product_count"
        ]
        == 1
    )
    assert get_ok(client, "/collections", data_origin="authorized_live")["items"] == []


def test_currency_sort_rule_and_latest_snapshot(client, factory):
    source = factory.source()
    old, current = factory.run(source), factory.run(source)
    a, b = factory.product(source), factory.product(source)
    factory.snapshot(
        a, old, captured_at=NOW - timedelta(days=1), price=Decimal("999"), review_count=9999
    )
    factory.snapshot(a, current, price=Decimal("12.50"), review_count=0)
    factory.snapshot(b, current, price=Decimal("1"), market_context={"currency": "EUR"})
    response = client.get("/api/v1/products", params={"sort": "price_asc"})
    assert response.status_code == 422
    assert "currency" in response.json()["message"]
    cards = get_ok(client, "/products", sort="price_asc", currency="USD")["items"]
    assert cards[0]["id"] == str(a.id)
    snapshot = cards[0]["latest_market_snapshot"]
    assert Decimal(snapshot["price"]) == Decimal("12.50") and isinstance(snapshot["price"], str)
    assert snapshot["review_count"] == 0 and snapshot["rating_value"] is None
    assert snapshot["captured_at"].endswith("Z")
    assert snapshot["crawl_run_id"] == str(current.id)
    assert cards[0]["personalization_coverage"] == "not_attempted"


def test_product_with_no_snapshot_has_null_values(client, factory):
    p = factory.product(factory.source(), title=None)
    card = get_ok(client, f"/products/{p.id}")
    assert card["title"] is None and card["latest_market_snapshot"] is None
    assert card["has_personalization"] is None and card["physical_spec"] is None
    assert card["collections"] == [] and card["variants"] == []
    response = get_ok(client, f"/products/{p.id}/personalization")
    assert response["version"] is None and response["personalization"] is None


def test_detail_images_personalization_evidence_and_export(client, factory):
    source = factory.source()
    product = factory.product(
        source,
        description_text="Fixture description",
        description_raw_ref="C:/private/raw.html",
        missing_fields=["diameter_mm"],
        field_diagnostics=[{"field": "diameter_mm", "code": "missing", "message": "Not observed"}],
    )
    run = factory.run(source)
    factory.spec(product, diameter_mm=None, print_sides=0)
    factory.variant(product, sku="fixture", price=Decimal("0"), available=False)
    collection = factory.collection(source)
    factory.membership(product, collection)
    evidence = factory.evidence(
        product, run, field_path="physical_spec.material", raw_excerpt="Ceramic"
    )
    factory.evidence(product, run, field_path="physical_spec.material_raw")
    factory.evidence(product, run, field_path=None)
    image = factory.image(product, position=0, storage_key="/private/image.png")
    hero = factory.image(product, position=3, image_role=ImageRole.HERO)
    factory.image(product, position=None)
    factory.personalization(product, version=1)
    factory.personalization(
        product,
        version=2,
        coverage=Coverage.COMPLETE_FOR_OBSERVED_SCOPE,
        schema={"fields": [{"key": "name", "type": "text", "options": None}]},
    )
    detail = get_ok(client, f"/products/{product.id}")
    assert detail["hero_image"]["id"] == str(hero.id)
    assert detail["description_raw_ref"] is None
    assert detail["variants"][0]["available"] is False
    assert Decimal(detail["variants"][0]["price"]) == 0
    assert detail["physical_spec"]["diameter_mm"] is None
    assert detail["physical_spec"]["print_sides"] == 0
    assert detail["diagnostics"][0]["code"] == "missing"
    assert detail["collections"][0]["id"] == str(collection.id)
    images = walk(client, f"/products/{product.id}/images", limit=1)
    assert [item["position"] for item in images] == [0, 3, None]
    assert images[0]["id"] == str(image.id) and images[0]["storage_key"] is None
    assert all(item["data_origin"] == "fixture" for item in images)
    latest = get_ok(client, f"/products/{product.id}/personalization")
    assert (
        latest["version"] == 2
        and latest["personalization"]["coverage"] == "complete_for_observed_scope"
    )
    assert latest["personalization"]["fields"][0]["options"] is None
    path = f"/products/{product.id}/evidence"
    assert get_ok(client, path, field_path="physical_spec")["items"] == []
    assert get_ok(client, path, field_path="physical_spec.material")["items"][0]["id"] == str(
        evidence.id
    )
    assert len(walk(client, path, limit=1)) == 3
    exported = get_ok(client, f"/products/{product.id}/export")
    validated = ResearchExport.model_validate(exported)
    assert validated.schema_version == "1.0" and validated.ai_analysis is None
    assert validated.supplier_matches == [] and validated.quality.missing_fields == ["diameter_mm"]
    assert evidence.id in validated.evidence_refs
    assert len(validated.images) == 3 and len(validated.evidence_refs) == 3


@pytest.mark.parametrize(
    "filters,expected",
    [
        ({"country": "us"}, 2),
        ({"locale": "EN_us"}, 2),
        ({"currency": "usd"}, 2),
        ({"variant": "Large"}, 1),
        ({"variant": "large"}, 0),
        ({"context_key": '["US","en-us","USD","Large"]'}, 1),
    ],
)
def test_snapshot_filters(client, factory, filters, expected):
    source = factory.source()
    product = factory.product(source)
    a, b = factory.run(source), factory.run(source)
    factory.snapshot(product, a)
    factory.snapshot(
        product,
        b,
        market_context={"country": "US", "locale": "en-us", "currency": "USD", "variant": "Large"},
    )
    factory.snapshot(product, b, market_context={"country": "VN", "currency": "VND"})
    assert len(walk(client, f"/products/{product.id}/snapshots", limit=1, **filters)) == expected


def test_origin_boundaries_and_latest_ties(client, factory):
    source = factory.source()
    product = factory.product(source)
    live = factory.run(
        source, data_origin=DataOrigin.AUTHORIZED_LIVE, mode="live", fixture_set=None
    )
    fixture = factory.run(source)
    factory.snapshot(product, live, price=Decimal("1000"), captured_at=NOW + timedelta(days=1))
    factory.evidence(product, live, data_origin=DataOrigin.AUTHORIZED_LIVE)
    first = factory.snapshot(product, fixture, id=UUID(int=1), price=Decimal("1"))
    factory.snapshot(
        product, fixture, id=UUID(int=2), market_context={"currency": "EUR"}, price=Decimal("2")
    )
    assert get_ok(client, f"/products/{product.id}")["latest_market_snapshot"]["price"] == str(
        first.price
    )
    snapshots = walk(client, f"/products/{product.id}/snapshots", limit=1)
    assert [item["id"] for item in snapshots] == [str(UUID(int=1)), str(UUID(int=2))]
    assert get_ok(client, f"/products/{product.id}/evidence")["items"] == []


@pytest.mark.parametrize(
    "suffix", ["", "/snapshots", "/images", "/personalization", "/evidence", "/export"]
)
def test_missing_products_return_envelope(client, suffix):
    response = client.get(f"/api/v1/products/{uuid4()}{suffix}")
    assert response.status_code == 404
    assert set(response.json()) == {"code", "message", "details", "request_id"}


def test_invalid_cursor_and_cursor_cannot_change_query(client, factory):
    source = factory.source()
    for _ in range(3):
        factory.product(source)
    cursor = get_ok(client, "/products", limit=1)["next_cursor"]
    for params in (
        {"cursor": "garbage"},
        {"cursor": cursor, "sort": "title_asc"},
        {"cursor": cursor, "has_personalization": "unknown"},
    ):
        assert client.get("/api/v1/products", params=params).status_code == 422
    payload = json.loads(base64.urlsafe_b64decode(cursor))
    for invalid_id in (1, {}, None, [1]):
        payload[2] = invalid_id
        malformed = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        assert client.get("/api/v1/products", params={"cursor": malformed}).status_code == 422


def test_price_sort_includes_missing_prices_in_currency_compatibility(client, factory):
    source = factory.source()
    run = factory.run(source)
    factory.snapshot(factory.product(source), run, price=Decimal("1"))
    factory.snapshot(factory.product(source), run, market_context={"currency": "EUR"}, price=None)
    assert client.get("/api/v1/products", params={"sort": "price_asc"}).status_code == 422


def test_unknown_currency_requires_explicit_currency_or_known_snapshots(client, factory):
    source = factory.source()
    factory.snapshot(
        factory.product(source), factory.run(source), market_context={}, price=Decimal("1")
    )
    assert client.get("/api/v1/products", params={"sort": "price_asc"}).status_code == 422


def test_hero_fallback_and_safe_storage_references(client, factory):
    product = factory.product(factory.source())
    key = "sha256/aa/" + "a" * 64
    factory.image(product, position=None)
    image = factory.image(product, position=0, storage_key=key, thumbnail_ref="../../private")
    card = get_ok(client, f"/products/{product.id}")
    assert card["hero_image"]["id"] == str(image.id)
    assert card["hero_image"]["storage_key"] == key
    assert card["hero_image"]["thumbnail_ref"] is None


def test_invalid_decimal_sort_cursor_returns_422(client, factory):
    source = factory.source()
    run = factory.run(source)
    for _ in range(3):
        factory.snapshot(factory.product(source), run, price=Decimal("10"))
    cursor = get_ok(client, "/products", sort="price_asc", limit=1)["next_cursor"]
    payload = json.loads(base64.urlsafe_b64decode(cursor))
    payload[1] = "not-a-decimal"
    malformed = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
    assert (
        client.get(
            "/api/v1/products", params={"sort": "price_asc", "cursor": malformed}
        ).status_code
        == 422
    )
