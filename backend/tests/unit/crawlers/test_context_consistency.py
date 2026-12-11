from app.crawlers.sources.pawfecthouse.adapter import Adapter


async def test_discovery_and_detail_share_context_key_for_pawfecthouse_fixtures(
    adapter: Adapter,
) -> None:
    friendship = await adapter.discover(
        "https://pawfecthouse.com/collections/friendship-gifts", None
    )
    trending = await adapter.discover(
        "https://pawfecthouse.com/collections/trending-products", None
    )

    ceramic_disc = next(
        p
        for p in friendship.products
        if p.canonical_url == "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
    )
    acrylic_disc = next(
        p
        for p in trending.products
        if p.canonical_url == "https://pawfecthouse.com/products/family-with-pets-2026"
    )

    ceramic_detail = await adapter.extract_product(ceramic_disc.canonical_url)
    acrylic_detail = await adapter.extract_product(acrylic_disc.canonical_url)

    assert ceramic_disc.market_context.context_key() == ceramic_detail.market_context.context_key()
    assert ceramic_disc.market_context.context_key() == '["unknown","en-us","USD","unknown"]'
    assert acrylic_disc.market_context.context_key() == acrylic_detail.market_context.context_key()
    assert acrylic_disc.market_context.context_key() == '["unknown","en-us","USD","unknown"]'
