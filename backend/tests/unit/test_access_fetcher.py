import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.core.settings import Settings
from app.crawlers.base import (
    AccessDenied,
    AccessGate,
    FetchError,
    HttpFetcher,
    PolicyBlocked,
    SourcePolicy,
    UrlGuard,
)
from app.schemas.api import PermissionScope, RateLimit
from app.schemas.enums import AccessStatus, CrawlLevel


def approved(**updates):
    values = dict(
        access_status=AccessStatus.APPROVED,
        permission_ref="authorized-test-fixture",
        approved_by="test-admin",
        allowed_hosts=["source.example"],
        image_cdn_hosts=["cdn.example"],
        permission_scope=PermissionScope(levels=[CrawlLevel.DETAIL]),
        rate_limit=RateLimit(requests_per_second=1, max_requests_per_run=10),
    )
    values.update(updates)
    return SourcePolicy(**values)


async def public_dns(host, port):
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "condition",
    ["disabled"],
)
async def test_denial_never_invokes_http_transport_or_dns(condition):
    settings = Settings(crawl_live_enabled=condition != "disabled")
    policy = approved()
    resource = "page"
    if condition in {"pending", "revoked"}:
        policy.access_status = AccessStatus(condition)
    if condition == "expired":
        policy.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    if condition == "scope":
        policy.permission_scope.levels = []
    if condition in {"images", "raw", "screenshots"}:
        resource = {"images": "image", "raw": "raw", "screenshots": "screenshot"}[condition]
    if condition == "no_basis":
        policy.permission_ref = None
    if condition == "no_rate_limit":
        policy.rate_limit = None
    http_handler = Mock(side_effect=AssertionError("transport must never run"))
    resolver = AsyncMock(side_effect=AssertionError("DNS must never run"))
    fetcher = HttpFetcher(
        settings,
        lambda: policy,
        guard=UrlGuard(resolver),
        transport=httpx.MockTransport(http_handler),
    )
    with pytest.raises((AccessDenied, PolicyBlocked)):
        await fetcher.fetch("https://source.example/product", resource=resource)
    http_handler.assert_not_called()
    resolver.assert_not_called()


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.0.1",
        "169.254.169.254",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "2001:db8::1",
        "100.64.0.1",
    ],
)
async def test_ssrf_non_public_dns_never_reaches_transport(address):
    handler = Mock()
    resolver = AsyncMock(return_value=[address])
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(resolver),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(PolicyBlocked):
        await fetcher.fetch("https://source.example/product")
    handler.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/x",
        "file:///etc/passwd",
        "http://127.0.0.1/",
        "http://169.254.169.254/",
        "http://[::1]/",
        "ftp://source.example/x",
        "https://user:password@source.example/x",
        "https://source.example:8080/x",
        "https://source.example/x?access_token=private",
    ],
)
async def test_invalid_or_non_allowlisted_url(url):
    resolver = AsyncMock()
    with pytest.raises(PolicyBlocked):
        await UrlGuard(resolver).validate(url, ["source.example"])
    resolver.assert_not_called()


async def test_allowlisted_literal_private_ip_is_blocked():
    with pytest.raises(PolicyBlocked):
        await UrlGuard(AsyncMock(return_value=["127.0.0.1"])).validate(
            "http://127.0.0.1/", ["127.0.0.1"]
        )


async def test_mixed_public_and_private_dns_is_blocked():
    with pytest.raises(PolicyBlocked):
        await UrlGuard(AsyncMock(return_value=["93.184.216.34", "::1"])).validate(
            "https://source.example/x", ["source.example"]
        )


async def test_redirect_disallowed_host_blocked_before_second_request():
    handler = Mock(return_value=httpx.Response(302, headers={"location": "https://evil.example/x"}))
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(PolicyBlocked):
        await fetcher.fetch("https://source.example/product")
    assert handler.call_count == 1


async def test_dns_rechecked_every_hop():
    resolver = AsyncMock(side_effect=[["93.184.216.34"], ["127.0.0.1"]])
    handler = Mock(return_value=httpx.Response(302, headers={"location": "/next"}))
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(resolver),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(PolicyBlocked):
        await fetcher.fetch("https://source.example/product")
    assert handler.call_count == 1
    assert resolver.call_count == 2


async def test_pinned_ip_no_credentials_or_cookies_and_header_subset():
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "source.example"
        assert request.extensions["sni_hostname"] == "source.example"  # anyio TLS needs str
        assert "cookie" not in request.headers and "authorization" not in request.headers
        if len(calls) == 1:
            return httpx.Response(302, headers={"location": "/next", "set-cookie": "secret=yes"})
        return httpx.Response(
            200,
            content=b"fixture html",
            headers={"content-type": "text/html", "set-cookie": "secret=yes"},
        )

    result = await HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(handler),
    ).fetch("https://source.example/product")
    assert len(calls) == 2
    assert result.final_url == "https://source.example/next"
    assert result.content == b"fixture html"
    assert "set-cookie" not in result.headers
    assert result.fetched_at.tzinfo is not None


@pytest.mark.parametrize("declared", [True, False])
async def test_oversize_response_aborted(declared):
    headers = {"content-length": "100"} if declared else {}
    handler = Mock(return_value=httpx.Response(200, content=b"x" * 100, headers=headers))
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True, crawl_max_response_bytes=8),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(FetchError, match="response_too_large"):
        await fetcher.fetch("https://source.example/x")


@pytest.mark.parametrize(
    "status,content,code,retry",
    [
        (429, b"", "rate_limited", True),
        (503, b"", "upstream_error", True),
        (401, b"", "access_restricted", False),
        (403, b"", "access_restricted", False),
        (404, b"", "not_found", False),
        (200, b"verify you are human", "captcha_suspected", False),
        (200, b'<div id="cf-chl-widget">Challenge</div>', "captcha_suspected", False),
    ],
)
async def test_error_classification(status, content, code, retry):
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status, content=content, headers={"retry-after": "60"})
        ),
    )
    with pytest.raises(FetchError) as caught:
        await fetcher.fetch("https://source.example/product")
    assert caught.value.code == code
    assert caught.value.retryable is retry
    if status == 429:
        assert caught.value.retry_after == "60"


async def test_storefront_with_recaptcha_script_is_not_a_challenge():
    content = b'<html><h1>Personalized mug</h1><script src="https://www.google.com/recaptcha/api.js"></script></html>'
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=content)),
    )
    result = await fetcher.fetch("https://source.example/product")
    assert result.status == 200 and result.content == content


async def test_timeout_classification():
    def timeout(request):
        raise httpx.ReadTimeout("synthetic timeout")

    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(timeout),
    )
    with pytest.raises(FetchError) as caught:
        await fetcher.fetch("https://source.example/product")
    assert caught.value.code == "timeout" and caught.value.retryable


async def test_total_timeout_bounds_dns_and_redirect_chain():
    async def slow_resolver(host, port):
        await asyncio.sleep(1)
        return ["93.184.216.34"]

    handler = Mock()
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True, crawl_timeout_seconds=0.01),
        approved,
        guard=UrlGuard(slow_resolver),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(FetchError) as caught:
        await fetcher.fetch("https://source.example/product")
    assert caught.value.code == "timeout"
    handler.assert_not_called()


def test_scope_resources_allow_when_explicitly_approved():
    policy = approved(
        permission_scope=PermissionScope(
            levels=[CrawlLevel.DETAIL], images=True, raw_storage=True, screenshots=True
        )
    )
    for resource in ["page", "image", "raw", "screenshot"]:
        AccessGate(Settings(crawl_live_enabled=True)).check(policy, CrawlLevel.DETAIL, resource)


def test_gate_only_requires_live_switch():
    """Approval workflow removed: any policy passes once live mode is enabled."""
    from app.crawlers.base.access import AccessGate, SourcePolicy
    from app.schemas.enums import CrawlLevel

    gate = AccessGate(Settings(crawl_live_enabled=True))
    for status in AccessStatus:
        for resource in ("page", "image", "raw", "screenshot"):
            gate.check(SourcePolicy(access_status=status), CrawlLevel.DETAIL, resource=resource)
    with pytest.raises(AccessDenied):
        AccessGate(Settings()).check(SourcePolicy(), CrawlLevel.DETAIL)


async def test_query_tokens_only_allowed_when_opted_in():
    url = "https://sdk.example/app.js?token=public-shop-token"
    with pytest.raises(PolicyBlocked, match="credential-bearing"):
        await UrlGuard(public_dns).validate(url, ["sdk.example"])
    assert await UrlGuard(public_dns, allow_query_tokens=True).validate(url, ["sdk.example"])


async def test_requests_identify_the_crawler_user_agent():
    handler = Mock(return_value=httpx.Response(200, text="ok"))
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True, crawl_user_agent="TestCrawler/1"),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(handler),
    )
    await fetcher.fetch("https://source.example/product")
    req_headers = handler.call_args.args[0].headers
    assert req_headers["user-agent"] == "TestCrawler/1"
    assert "text/html" in req_headers["accept"]
    assert "en-US" in req_headers["accept-language"]


async def test_fetch_error_records_sanitized_url_on_rate_limit():
    fetcher = HttpFetcher(
        Settings(crawl_live_enabled=True),
        approved,
        guard=UrlGuard(public_dns),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(429, headers={"retry-after": "30"})
        ),
    )
    with pytest.raises(FetchError) as caught:
        await fetcher.fetch("https://source.example/api.json?shop=test.myshopify.com")
    assert caught.value.code == "rate_limited"
    assert caught.value.url == "https://source.example/api.json"


def test_image_requests_never_ask_for_avif():
    from app.core.settings import Settings
    from app.crawlers.base.fetcher import HttpFetcher

    fetcher = HttpFetcher(Settings(), lambda: None)  # type: ignore[arg-type,return-value]
    headers = fetcher._request_headers("https://cdn.example.com/a.webp", "cdn.example.com", "image")
    assert "avif" not in headers["Accept"] and "image/webp" in headers["Accept"]
