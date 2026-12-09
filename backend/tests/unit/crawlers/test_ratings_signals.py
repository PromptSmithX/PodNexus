from decimal import Decimal

import pytest

from app.crawlers.parsing.prices import parse_count
from app.crawlers.sources.pawfecthouse.product import extract


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("3,538", 3538),
        ("1,204", 1204),
        ("0", 0),
        ("3.538", 3538),
        ("5K+", None),
        ("5K+ bought in past month", None),
        (None, None),
    ],
)
def test_review_counts(raw, expected):
    assert parse_count(raw) == expected


async def test_claim_is_not_sales_or_reviews(adapter):
    p = await adapter.extract_product("https://pawfecthouse.com/products/family-with-pets-2026")
    signals = p.market_signals
    assert signals.rating_value == Decimal("4.97")
    assert signals.review_count == 3538
    assert signals.rating_count is None
    assert signals.rating_scope == "product"
    assert signals.badges == ["Trending"]
    claim = signals.sales_signals[0]
    assert claim.model_dump(exclude={"evidence_id"}) == {
        "type": "displayed_purchase_claim",
        "raw_text": "5K+ bought in past month",
        "lower_bound": 5000,
        "exact_count": None,
        "period_days": 30,
        "scope": "unknown",
        "verification": "source_displayed_claim",
    }
    assert claim.evidence_id in {e.id for e in p.evidence}


def test_storewide_rating_is_not_assigned_product_scope(document):
    product = extract(
        document("<span data-rating>4.99</span><span data-review-count>50,000</span>"),
        "https://pawfecthouse.com/products/a",
    )
    assert product.market_signals.rating_value is None
    assert product.market_signals.review_count is None
    assert product.market_signals.rating_scope == "unknown"


async def test_review_and_rating_counts_distinct(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
    )
    assert product.market_signals.review_count == 1204
    assert product.market_signals.rating_count == 1250
    assert product.market_signals.sales_signals == []
