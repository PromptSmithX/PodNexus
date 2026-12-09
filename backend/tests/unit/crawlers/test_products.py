import pytest

from app.schemas.extraction import DeepCrawlBudget


@pytest.mark.parametrize(
    ("handle", "expected"),
    [
        (
            "best-friends-ceramic-ornament",
            {
                "title": "Best Friends Round Ceramic Ornament",
                "external_id": "synthetic-ceramic",
                "price": "18.99",
                "currency": "USD",
                "rating": "4.9",
                "reviews": 1204,
                "material": "ceramic",
                "shape": "circle",
                "images": 2,
                "variants": 0,
                "personalization": True,
            },
        ),
        (
            "family-with-pets-2026",
            {
                "title": "Family With Pets 2026 Acrylic Ornament",
                "external_id": "synthetic-acrylic",
                "price": "22.99",
                "currency": "USD",
                "rating": "4.97",
                "reviews": 3538,
                "material": "acrylic",
                "shape": "custom",
                "images": 3,
                "variants": 3,
                "personalization": True,
            },
        ),
        (
            "euro-ornament",
            {
                "title": "Euro Ornament",
                "external_id": "synthetic-euro",
                "price": "22.99",
                "currency": "EUR",
                "rating": None,
                "reviews": None,
                "material": None,
                "shape": None,
                "images": 1,
                "variants": 0,
                "personalization": None,
            },
        ),
    ],
)
async def test_full_products_snapshot(adapter, handle, expected):
    url = f"https://pawfecthouse.com/products/{handle}"
    p = await adapter.extract_product(url)
    assert p.source_url == p.canonical_url == url
    assert p.extraction_status == "complete" and p.missing_fields == []
    assert p.data_origin == "fixture" and p.handle == handle
    assert p.description_text and p.description_raw
    snapshot = {
        "title": p.title,
        "external_id": p.external_product_id,
        "price": str(p.market_signals.price),
        "currency": p.market_signals.currency,
        "rating": str(p.market_signals.rating_value)
        if p.market_signals.rating_value is not None
        else None,
        "reviews": p.market_signals.review_count,
        "material": p.physical_spec.material,
        "shape": p.physical_spec.shape,
        "images": len(p.images),
        "variants": len(p.variants),
        "personalization": p.has_personalization,
    }
    assert snapshot == expected
    assert p.personalization.coverage == "not_attempted"
    assert p.personalization.fields == []
    assert p.market_signals.crawl_run_id == adapter.context.crawl_run_id
    assert p.market_signals.captured_at == p.evidence[0].captured_at


async def test_presence_only_and_absence_unknown(adapter):
    from app.schemas.extraction import PersonalizationResult

    for handle, expected in [("best-friends-ceramic-ornament", True), ("minimal-ornament", None)]:
        schema = await adapter.extract_personalization(
            f"https://pawfecthouse.com/products/{handle}", DeepCrawlBudget(max_interactions=0)
        )
        assert isinstance(schema, PersonalizationResult)
        assert schema.has_personalization is expected
        assert schema.coverage == "not_attempted" and schema.fields == []
        if expected:
            assert len(schema.evidence_ids) == 1
            assert len(schema.evidence) == 1
            assert schema.evidence[0].id == schema.evidence_ids[0]
            assert schema.evidence[0].field_path == "personalization.has_personalization"
        else:
            assert schema.evidence_ids == []
            assert schema.evidence == []


def test_fixture_origin_cannot_be_mislabeled(context, fetcher):
    from dataclasses import replace

    from app.crawlers.sources.pawfecthouse.adapter import Adapter
    from app.schemas.enums import DataOrigin

    with pytest.raises(ValueError, match="fixture ExtractionContext"):
        Adapter(fetcher, replace(context, data_origin=DataOrigin.AUTHORIZED_LIVE))
