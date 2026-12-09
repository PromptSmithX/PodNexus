from decimal import Decimal

import pytest

from app.crawlers.sources.pawfecthouse.collection import discover

COLLECTION = "https://pawfecthouse.com/collections/friendship-gifts"
TRENDING = "https://pawfecthouse.com/collections/trending-products"


async def test_two_pages_tracking_dedup_scope_and_loop(adapter):
    seen = set()
    pages = []
    cursor = None
    while True:
        current = cursor or COLLECTION
        if current in seen:
            break
        seen.add(current)
        result = await adapter.discover(COLLECTION, cursor)
        pages.append(result)
        cursor = result.next_cursor
        if not cursor:
            break
        assert len(pages) <= 2
    assert len(pages) == 2
    first, second = pages
    assert first.next_cursor == COLLECTION + "?page=2"
    assert second.next_cursor == COLLECTION
    assert len(first.products) == 2
    assert [p.position for p in first.products] == [1, 2]
    assert [p.page for p in second.products] == [2, 2]
    assert all(
        "banner" not in p.source_url and "recommended" not in p.source_url
        for page in pages
        for p in page.products
    )
    assert first.products[0].price == Decimal("18.99")
    assert first.products[0].currency == "USD" and first.products[0].badges == ["Bestseller"]
    assert TRENDING in first.collection_urls


async def test_cross_collection_memberships_are_retained(adapter):
    friendship = await adapter.discover(COLLECTION, None)
    trending = await adapter.discover(TRENDING, None)
    shared = next(p for p in friendship.products if p.source_url == trending.products[0].source_url)
    assert shared.collection_url == COLLECTION
    assert trending.products[0].collection_url == TRENDING
    assert trending.next_cursor is None
    assert len({p.canonical_url for p in friendship.products + trending.products}) == 2


def test_self_loop_is_explicitly_stopped(document):
    page = discover(
        document(f'<a rel="next" href="{COLLECTION}?utm_source=x">Next</a>', COLLECTION), COLLECTION
    )
    assert page.next_cursor is None
    assert page.diagnostics[0].code == "repeated_cursor"


async def test_unmapped_url_cannot_fall_back_to_http(adapter):
    from app.crawlers.base.errors import FetchError

    with pytest.raises(FetchError, match="fixture_url_not_found"):
        await adapter.extract_product("https://pawfecthouse.com/products/not-in-manifest")
