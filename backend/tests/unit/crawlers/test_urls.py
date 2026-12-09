import pytest

from app.crawlers.parsing.urls import normalize_url, product_handle, same_product


def test_resolve_tracking_and_meaningful_context():
    raw = "/products/friends?utm_source=a&UTM_medium=b&_pos=2&_sid=x&_ss=r&fbclid=z&gclid=y&variant=V1&locale=de-DE&currency=EUR&market=EU#photo"
    assert (
        normalize_url(raw, "https://PAWFECTHOUSE.COM/collections/all")
        == "https://pawfecthouse.com/products/friends?currency=EUR&locale=de-DE&market=EU&variant=V1"
    )


def test_preserves_unknown_queries_and_cdn_rendition():
    assert (
        normalize_url("https://CDN.EXAMPLE/a.jpg?width=800&v=2&utm_campaign=x")
        == "https://cdn.example/a.jpg?v=2&width=800"
    )
    assert (
        normalize_url("https://example.com/p?option=two&option=one&empty=")
        == "https://example.com/p?empty=&option=one&option=two"
    )


@pytest.mark.parametrize(
    ("url", "handle"),
    [
        ("https://x/products/hello?variant=1", "hello"),
        ("/collections/a/products/hello", "hello"),
        ("/collections/a", None),
        ("/products/", None),
    ],
)
def test_handle(url, handle):
    assert product_handle(url) == handle


def test_identity_ignores_context_only_for_jsonld_matching():
    assert same_product(
        "https://example.com/products/a?variant=1", "https://example.com/products/a"
    )
    assert not same_product("https://example.com/products/a", "https://example.com/products/b")
    assert not same_product("https://other.com/products/a", "https://example.com/products/a")
