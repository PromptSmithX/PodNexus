import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.crawlers.sources.pawfecthouse.collection import discover
from app.schemas.enums import (
    Coverage,
    DataOrigin,
    ExtractionStatus,
    Material,
    ProductType,
    Shape,
)

FIXTURES_ROOT = Path(__file__).resolve().parents[2] / "fixtures"


@pytest.fixture
def live_adapter() -> Adapter:
    fetcher = FixtureFetcher("pawfecthouse_live", fixtures_root=FIXTURES_ROOT)
    context = ExtractionContext(
        source_id=uuid4(),
        crawl_run_id=uuid4(),
        data_origin=DataOrigin.FIXTURE,
        parser_version="1.1",
        selector_version="0.2.0",
    )
    return Adapter(fetcher, context)


async def test_live_collections_index(live_adapter: Adapter) -> None:
    page = await live_adapter.discover("https://pawfecthouse.com/collections", None)
    assert page.products == []
    assert page.next_cursor is None
    assert len(page.collection_urls) == 18
    assert all(
        url.startswith("https://pawfecthouse.com/collections/") for url in page.collection_urls
    )


@pytest.mark.parametrize(
    ("url", "expected_next"),
    [
        (
            "https://pawfecthouse.com/collections/trending-products",
            "https://pawfecthouse.com/collections/trending-products?page=2",
        ),
        (
            "https://pawfecthouse.com/collections/trending-products?page=2",
            "https://pawfecthouse.com/collections/trending-products?page=3",
        ),
        (
            "https://pawfecthouse.com/collections/friendship-gifts",
            "https://pawfecthouse.com/collections/friendship-gifts?page=2",
        ),
    ],
)
async def test_live_collection_pages(live_adapter: Adapter, url: str, expected_next: str) -> None:
    base_collection = url.split("?", 1)[0]
    cursor = url if "?" in url else None
    page = await live_adapter.discover(base_collection, cursor)
    assert len(page.products) == 24
    assert page.next_cursor == expected_next
    urls = [p.source_url for p in page.products]
    assert len(set(urls)) == 24
    # Loading skeleton cards (li.seekly-skel) must be ignored, not reported as missing URLs.
    assert page.diagnostics == []
    assert all(u.startswith("https://pawfecthouse.com/products/") and "?" not in u for u in urls)
    assert all(p.title and p.price is not None and p.currency == "USD" for p in page.products)


def test_discovery_never_sets_price_without_currency(document) -> None:
    html = """
    <ul class="seekly-grid"><li class="seekly-card">
      <a class="seekly-card__link" href="/products/item-1">
        <p class="seekly-card__title">Item 1</p>
        <p class="seekly-card__price"><span class="seekly-card__sale">$19.99</span></p>
      </a>
    </li></ul>
    """
    page = discover(
        document(html, "https://pawfecthouse.com/collections/test"),
        "https://pawfecthouse.com/collections/test",
    )
    assert len(page.products) == 1
    assert page.products[0].currency is None
    assert page.products[0].price is None


@pytest.mark.parametrize(
    (
        "url",
        "expected_title",
        "expected_price",
        "expected_compare",
        "expected_rating",
        "expected_reviews",
        "expected_gallery_len",
        "expected_variants_len",
        "expected_material",
        "expected_product_type",
        "expected_shape",
        "expected_diameter_mm",
        "expected_thickness_mm",
        "expected_size_count",
    ),
    [
        (
            "https://pawfecthouse.com/products/custom-long-distance-acrylic-ornament-personalized-christmas-birthday-gifts-for-mom-dad-brother-sister-connected-by-heart-never-apart",
            "Custom Long Distance Acrylic Ornament - Personalized Christmas Birthday Gifts For Family - Connected By Heart Never Apart",
            Decimal("22.99"),
            Decimal("32.99"),
            Decimal("4.93"),
            288,
            6,
            3,
            Material.ACRYLIC,
            ProductType.ORNAMENT,
            None,
            None,
            Decimal("3.0"),
            3,
        ),
        (
            "https://pawfecthouse.com/products/custom-photo-acrylic-ornament-personalized-christmas-birthday-gifts-for-kids-christmas-wonder-in-tiny-hands",
            "Custom Photo Elf Family Christmas Gifts for Kids, Baby - Personalized Ornament",
            Decimal("22.99"),
            Decimal("32.99"),
            Decimal("4.97"),
            3538,
            9,
            3,
            Material.ACRYLIC,
            ProductType.ORNAMENT,
            None,
            None,
            Decimal("3.0"),
            3,
        ),
        (
            "https://pawfecthouse.com/products/custom-blanket-personalized-birthday-gifts-for-mom-dad-brother-sister-wrapped-in-lots-of-love",
            "Custom Kids Blanket With Names - Personalized Birthday Gifts For Family - Wrapped In Lots Of Love",
            Decimal("39.99"),
            Decimal("64.99"),
            Decimal("4.88"),
            41,
            8,
            6,
            Material.FABRIC,
            ProductType.BLANKET,
            None,
            None,
            None,
            3,
        ),
        (
            "https://pawfecthouse.com/products/custom-ceramic-ornament-personalized-best-friend-christmas-birthday-gifts-for-women-besties-sisters-bff-good-vibes-great-memories",
            "Custom Ceramic Ornament - Personalized Best Friend Christmas Birthday Gifts For Best Friends, Sisters, BFF - Good Vibes Great Memories",
            Decimal("22.99"),
            Decimal("27.99"),
            Decimal("4.96"),
            108,
            10,
            1,
            Material.CERAMIC,
            ProductType.ORNAMENT,
            Shape.CIRCLE,
            Decimal("72"),
            Decimal("3.0"),
            2,
        ),
    ],
)
async def test_live_product_pages(
    live_adapter: Adapter,
    url: str,
    expected_title: str,
    expected_price: Decimal,
    expected_compare: Decimal,
    expected_rating: Decimal,
    expected_reviews: int,
    expected_gallery_len: int,
    expected_variants_len: int,
    expected_material: Material,
    expected_product_type: ProductType,
    expected_shape: Shape | None,
    expected_diameter_mm: Decimal | None,
    expected_thickness_mm: Decimal | None,
    expected_size_count: int,
) -> None:
    product = await live_adapter.extract_product(url)
    assert product.extraction_status == ExtractionStatus.COMPLETE
    assert product.missing_fields == []
    assert product.title == expected_title
    assert product.canonical_url == url
    assert product.market_signals.price == expected_price
    assert product.market_signals.currency == "USD"
    assert product.market_signals.compare_at_price == expected_compare
    assert product.market_signals.rating_value == expected_rating
    assert product.market_signals.review_count == expected_reviews

    assert len(product.images) == expected_gallery_len
    assert all("pawfecthouse.com/cdn/shop/files/" in img.source_url for img in product.images)
    assert len({img.source_url for img in product.images}) == expected_gallery_len

    assert len(product.variants) == expected_variants_len
    assert product.physical_spec.material == expected_material
    assert product.physical_spec.product_type == expected_product_type
    assert product.physical_spec.shape == expected_shape
    assert product.physical_spec.diameter_mm == expected_diameter_mm
    assert product.physical_spec.thickness_mm == expected_thickness_mm
    assert len(product.physical_spec.size_variants) == expected_size_count

    if expected_product_type == ProductType.BLANKET:
        assert [(sv.width_mm, sv.height_mm) for sv in product.physical_spec.size_variants] == [
            (Decimal("762.0"), Decimal("1016.0")),
            (Decimal("1270.0"), Decimal("1524.0")),
            (Decimal("1524.0"), Decimal("2032.0")),
        ]
    elif expected_material == Material.ACRYLIC:
        assert [sv.value_raw for sv in product.physical_spec.size_variants] == ["3.7", "4.5", "5.5"]
        assert all(sv.unit_raw.lower() == "in" for sv in product.physical_spec.size_variants)
        assert all(
            sv.width_mm is None and sv.height_mm is None and sv.diameter_mm is None
            for sv in product.physical_spec.size_variants
        )
    elif expected_material == Material.CERAMIC:
        assert any(
            w.startswith("conflicting_diameter_measurements")
            for w in product.physical_spec.warnings
        )

    assert product.market_signals.sales_signals == []
    assert product.has_personalization is True
    assert product.personalization.coverage == Coverage.NOT_ATTEMPTED
    assert product.personalization.unexplored_paths == ["dynamic_provider:teeinblue"]
    diag_codes = {d.code for d in product.diagnostics}
    assert "dynamic_provider:teeinblue" in diag_codes
    assert "social_proof_randomized(min=5,max=10)" in diag_codes
    assert "ambiguous_json_ld" not in diag_codes
    assert "unmatched_json_ld" not in diag_codes


def test_live_manifest_urls_all_covered() -> None:
    manifest = json.loads((FIXTURES_ROOT / "pawfecthouse_live" / "manifest.json").read_text())
    assert len(manifest["urls"]) == 12
