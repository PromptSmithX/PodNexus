from decimal import Decimal

import pytest

from app.crawlers.parsing.prices import currency_code, parse_decimal


@pytest.mark.parametrize(
    ("raw", "locale", "expected"),
    [
        ("$22.99", None, "22.99"),
        ("22,99 €", "de-DE", "22.99"),
        ("1.234,56", None, "1234.56"),
        ("1,234.56 USD", None, "1234.56"),
        ("1.234", "de-DE", "1234"),
        ("1 234,56 EUR", "fr-FR", "1234.56"),
        ("0", None, "0"),
    ],
)
def test_locale_money(raw, locale, expected):
    assert parse_decimal(raw, locale) == Decimal(expected)


@pytest.mark.parametrize("raw", [None, "", "unavailable", "NaN", "Infinity"])
def test_absent_price_is_null(raw):
    assert parse_decimal(raw) is None


def test_currency_is_observed_not_guessed():
    assert currency_code("22,99 EUR") == "EUR"
    assert currency_code("22,99 €") == "EUR"
    assert currency_code("CAD") == "CAD"
    assert currency_code("$22.99") is None
    assert currency_code("ZZZ") is None
    assert currency_code("eur") == "EUR"
    assert currency_code("all sizes $22.99") is None


async def test_display_and_variant_prices_remain_separate(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/family-with-pets-2026"
    )
    assert product.market_signals.price == Decimal("22.99")
    assert product.market_signals.compare_at_price == Decimal("32.99")
    assert [v.price for v in product.variants] == list(map(Decimal, ["22.99", "25.99", "28.99"]))


async def test_non_usd_product(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/euro-ornament?currency=EUR&locale=de-DE"
    )
    assert product.market_signals.price == Decimal("22.99")
    assert product.market_signals.compare_at_price == Decimal("32.99")
    assert product.market_signals.currency == product.market_context.currency == "EUR"
    assert product.market_context.locale == "de-DE"
