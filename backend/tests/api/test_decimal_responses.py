from decimal import Decimal, localcontext

import pytest
from sqlalchemy import select

from app.api.decimal_responses import canonical_decimal_values
from app.models import ProductSnapshot, ProductSpec, ProductVariant
from app.schemas.extraction import MarketSignals, ResearchExport


@pytest.mark.parametrize("endpoint", ["list", "detail", "snapshots", "export"])
@pytest.mark.parametrize(
    "price,rating,expected_price,expected_rating",
    [
        ("22.990000", "4.9700", "22.99", "4.97"),
        ("0E-6", "0.0000", "0", "0"),
        ("12345678901234.123456", "4.9700", "12345678901234.123456", "4.97"),
    ],
)
def test_api_and_export_use_canonical_exact_decimal_strings(
    client, factory, endpoint, price, rating, expected_price, expected_rating
):
    source = factory.source()
    product = factory.product(source)
    snapshot = factory.snapshot(
        product,
        factory.run(source),
        price=Decimal(price),
        compare_at_price=Decimal("32.000000"),
        rating_value=Decimal(rating),
        available=False,
        review_count=0,
        rating_count=None,
    )
    spec = factory.spec(
        product,
        diameter_mm=Decimal("72.000000"),
        thickness_mm=Decimal("0E-6"),
        height_mm=None,
        size_variants=[
            {"label_raw": "tiny fixture", "width_mm": "1E-20", "height_mm": "72.000000"}
        ],
        specification_raw="Observed: 72.000000 mm",
    )
    variant = factory.variant(
        product,
        price=Decimal("12345678901234.123456"),
        compare_at_price=Decimal("0E-6"),
        options={"observed_label": "22.990000"},
        available=False,
    )
    factory.session.expire_all()
    path = {
        "list": "/products",
        "detail": f"/products/{product.id}",
        "snapshots": f"/products/{product.id}/snapshots",
        "export": f"/products/{product.id}/export",
    }[endpoint]
    response = client.get("/api/v1" + path)
    assert response.status_code == 200, response.text
    item = response.json()
    if endpoint in ("list", "snapshots"):
        item = item["items"][0]
    signals = (
        item
        if endpoint == "snapshots"
        else item["market_snapshot" if endpoint == "export" else "latest_market_snapshot"]
    )
    assert signals["price"] == expected_price
    assert signals["rating_value"] == expected_rating
    assert signals["compare_at_price"] == "32"
    assert signals["available"] is False and signals["review_count"] == 0
    assert signals["rating_count"] is None
    if endpoint in ("detail", "export"):
        physical = item["physical_spec"]
        assert physical["diameter_mm"] == "72" and physical["thickness_mm"] == "0"
        assert physical["height_mm"] is None
        assert physical["size_variants"][0]["width_mm"] == "0.00000000000000000001"
        assert physical["size_variants"][0]["height_mm"] == "72"
        assert physical["specification_raw"] == "Observed: 72.000000 mm"
    if endpoint == "detail":
        assert item["variants"][0]["price"] == "12345678901234.123456"
        assert item["variants"][0]["compare_at_price"] == "0"
        assert item["variants"][0]["options"]["observed_label"] == "22.990000"
    if endpoint == "export":
        assert ResearchExport.model_validate(item).market_snapshot.price == Decimal(price)
    # Read conversion cannot alter DB scale, the original ORM values, or raw JSON strings.
    assert (
        factory.session.scalar(
            select(ProductSnapshot.price).where(ProductSnapshot.id == snapshot.id)
        )
        .as_tuple()
        .exponent
        == -6
    )
    assert (
        factory.session.scalar(
            select(ProductSnapshot.rating_value).where(ProductSnapshot.id == snapshot.id)
        )
        .as_tuple()
        .exponent
        == -4
    )
    assert str(factory.session.get(ProductSpec, spec.id).diameter_mm) == "72.000000"
    assert str(factory.session.get(ProductVariant, variant.id).price) == "12345678901234.123456"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("22.990000", "22.99"),
        ("72.000000", "72"),
        ("1000.000000", "1000"),
        ("0E-6", "0"),
        ("-0E-6", "0"),
        ("1E-20", "0.00000000000000000001"),
        ("1E+20", "100000000000000000000"),
        ("-12.340000", "-12.34"),
        ("12345678901234.123456", "12345678901234.123456"),
    ],
)
def test_decimal_conversion_preserves_precision_and_input_models(value, expected):
    original = MarketSignals(price=Decimal(value))
    with localcontext() as context:
        context.prec = 3
        converted = canonical_decimal_values(original)
    assert converted.model_dump(mode="json")["price"] == expected
    assert converted is not original
    assert isinstance(converted.price, Decimal)
    assert converted.price == original.price == Decimal(value)
    assert str(original.price) == str(Decimal(value))
