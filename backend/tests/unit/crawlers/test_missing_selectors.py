from decimal import Decimal

from app.crawlers.sources.pawfecthouse.product import extract


async def test_minimal_partial_with_per_field_diagnostics(adapter):
    product = await adapter.extract_product("https://pawfecthouse.com/products/minimal-ornament")
    assert product.extraction_status == "partial"
    assert product.title == "Minimal Ornament"
    assert set(product.missing_fields) == {"market_signals.price", "images", "description_text"}
    missing_diagnostics = {d.field for d in product.diagnostics if d.code == "missing_field"}
    assert missing_diagnostics == set(product.missing_fields)
    assert product.market_signals.price is None
    assert product.physical_spec.material is None
    assert product.personalization.has_personalization is None


def test_html_only_fallback_complete(document):
    url = "https://pawfecthouse.com/products/html-only"
    product = extract(
        document(
            '<main data-product-root><h1>HTML Only</h1><span data-price data-currency="EUR">22,99 €</span><div data-description>Material: Wood; Shape: Heart; Product type: Ornament;</div><section data-product-media><img src="/a.jpg"></section></main>',
            url,
        ),
        url,
    )
    assert product.extraction_status == "complete"
    assert product.title == "HTML Only"
    assert product.market_signals.price == Decimal("22.99")
    assert product.physical_spec.material == "wood"


def test_failed_only_when_identity_absent(document):
    url = "https://pawfecthouse.com/unidentified"
    product = extract(document("<p>Nothing identified</p>", url), url)
    assert product.extraction_status == "failed"
    assert "identity" in product.missing_fields


def test_jsonld_priority_and_conflicting_values_keep_raw(document):
    url = "https://pawfecthouse.com/products/conflict"
    html = (
        '<script type="application/ld+json">{"@type":"Product","url":"'
        + url
        + '","name":"Structured title","offers":{"price":"22.99","priceCurrency":"USD"}}</script><meta property="og:title" content="Meta title"><main data-product-root><h1>HTML title</h1><span data-price>24.99 USD</span></main>'
    )
    product = extract(document(html, url), url)
    assert product.title == "Structured title"
    assert product.market_signals.price == Decimal("22.99")
    assert {d.field for d in product.diagnostics if d.code == "conflicting_values"} == {
        "title",
        "market_signals.price",
    }
    title_evidence = [e for e in product.evidence if e.field_path == "title"]
    assert [e.raw_excerpt for e in title_evidence] == [
        "Structured title",
        "Meta title",
        "HTML title",
    ]
