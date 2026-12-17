import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.settings import Settings
from app.crawlers.base.access import SourcePolicy
from app.crawlers.base.errors import AccessDenied, PolicyBlocked
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.browser import BrowserContextConfig, PlaywrightBrowserRunner
from app.schemas.api import PermissionScope, RateLimit
from app.schemas.enums import AccessStatus, CrawlLevel

CAPTURED = datetime(2026, 2, 1, 12, 0, 0, tzinfo=UTC)


def _write_fixture_set(tmp_path: Path, urls: dict[str, tuple[str, str]]) -> FixtureFetcher:
    root = tmp_path / "mini_set"
    root.mkdir(exist_ok=True)
    manifest_urls = {}
    for url, (filename, body) in urls.items():
        (root / filename).write_text(body, encoding="utf-8")
        manifest_urls[url] = {
            "file": filename,
            "content_type": "text/html",
            "fetched_at": CAPTURED.isoformat(),
        }
    (root / "manifest.json").write_text(
        json.dumps({"data_origin": "fixture", "urls": manifest_urls}),
        encoding="utf-8",
    )
    return FixtureFetcher("mini_set", fixtures_root=tmp_path)


async def test_live_mode_disabled_never_launches_browser(monkeypatch):
    def fail_launch(*args, **kwargs):
        raise AssertionError("Browser must not be launched when live crawling is disabled")

    monkeypatch.setattr("app.crawlers.browser.runner.async_playwright", fail_launch)
    settings = Settings(crawl_live_enabled=False)
    runner = PlaywrightBrowserRunner(
        settings=settings,
        policy_provider=lambda: SourcePolicy(
            access_status=AccessStatus.APPROVED,
            permission_ref="ref-1",
            approved_by="admin",
            permission_scope=PermissionScope(levels=[CrawlLevel.PERSONALIZATION]),
            rate_limit=RateLimit(requests_per_second=1.0, max_requests_per_run=10),
            allowed_hosts=["pawfecthouse.com"],
        ),
    )

    async def noop(session):
        return None

    with pytest.raises(AccessDenied, match="disabled"):
        await runner.run("https://pawfecthouse.com/products/test", noop)


async def test_blocked_entry_path_rejected_before_browser_launch(monkeypatch, tmp_path):
    def fail_launch(*args, **kwargs):
        raise AssertionError("Browser must not be launched for /cart")

    monkeypatch.setattr("app.crawlers.browser.runner.async_playwright", fail_launch)
    fetcher = _write_fixture_set(tmp_path, {})
    runner = PlaywrightBrowserRunner(fixture_fetcher=fetcher)

    async def noop(session):
        return None

    for path in ("/cart", "/checkout/step-1", "/account/login"):
        with pytest.raises(PolicyBlocked, match="blocked path"):
            await runner.run(f"https://pawfecthouse.com{path}", noop)


@pytest.mark.playwright
async def test_fixture_mode_blocks_external_requests_post_and_sensitive_paths(tmp_path):
    html = """<!doctype html>
    <html>
      <head>
        <script src="https://evil.example/tracker.js"></script>
      </head>
      <body>
        <div id="root">ready</div>
        <script>
          document.cookie = "session_leak=1; path=/";
          fetch("https://pawfecthouse.com/cart/add.js", {method: "POST", body: "{}"}).catch(() => {});
          fetch("https://pawfecthouse.com/checkout", {method: "GET"}).catch(() => {});
          fetch("https://pawfecthouse.com/account", {method: "GET"}).catch(() => {});
          fetch("https://pawfecthouse.com/submit", {method: "PUT", body: "{}"}).catch(() => {});
          fetch("https://external.example/data.json").catch(() => {});
        </script>
      </body>
    </html>"""
    url = "https://pawfecthouse.com/products/test"
    fetcher = _write_fixture_set(tmp_path, {url: ("product.html", html)})
    runner = PlaywrightBrowserRunner(
        fixture_fetcher=fetcher,
        context_config=BrowserContextConfig(locale="en-US", timezone_id="UTC"),
    )

    async def inspect(session):
        await session.page.wait_for_timeout(150)
        locale = await session.page.evaluate("() => navigator.language")
        tz = await session.page.evaluate("() => Intl.DateTimeFormat().resolvedOptions().timeZone")
        vp = session.page.viewport_size
        cookies = await session.context.cookies()
        return {
            "text": await session.page.locator("#root").inner_text(),
            "locale": locale,
            "tz": tz,
            "vp": vp,
            "cookies": cookies,
            "blocked": list(session.blocked_requests),
            "captured_at": session.captured_at,
            "shot_off": await session.capture_screenshot(requested=True),
        }

    result = await runner.run(url, inspect, allow_screenshots=False)
    assert result["text"] == "ready"
    assert result["locale"] == "en-US"
    assert result["tz"] == "UTC"
    assert result["vp"] == {"width": 1280, "height": 900}
    assert result["captured_at"] == CAPTURED
    assert result["shot_off"] is None

    reasons = {(b.url, b.method, b.reason) for b in result["blocked"]}
    assert ("https://evil.example/tracker.js", "GET", "unmapped_fixture") in reasons
    assert ("https://external.example/data.json", "GET", "unmapped_fixture") in reasons
    assert ("https://pawfecthouse.com/cart/add.js", "POST", "method_blocked") in reasons
    assert ("https://pawfecthouse.com/submit", "PUT", "method_blocked") in reasons
    assert ("https://pawfecthouse.com/checkout", "GET", "path_blocked") in reasons
    assert ("https://pawfecthouse.com/account", "GET", "path_blocked") in reasons

    # Second run has a fresh context with no cookies persisted from the first run.
    async def check_no_cookies(session):
        return await session.page.evaluate("() => document.cookie")

    fetcher2 = _write_fixture_set(tmp_path, {url: ("product.html", "<html><body>ok</body></html>")})
    runner2 = PlaywrightBrowserRunner(fixture_fetcher=fetcher2)
    assert await runner2.run(url, check_no_cookies) == ""


@pytest.mark.playwright
async def test_fixture_mode_screenshot_only_when_allowed_and_requested(tmp_path):
    url = "https://pawfecthouse.com/products/shot"
    fetcher = _write_fixture_set(
        tmp_path, {url: ("shot.html", "<html><body><h1>Hi</h1></body></html>")}
    )
    runner = PlaywrightBrowserRunner(fixture_fetcher=fetcher)

    async def take(session):
        none_unrequested = await session.capture_screenshot(requested=False)
        png = await session.capture_screenshot(requested=True)
        return none_unrequested, png

    unrequested, png = await runner.run(url, take, allow_screenshots=True)
    assert unrequested is None
    assert png is not None and png.startswith(b"\x89PNG")


def _live_runner(handler, *, before=None):
    import httpx

    from app.crawlers.base.url_guard import UrlGuard

    async def fake_resolve(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    def policy_provider() -> SourcePolicy:
        return SourcePolicy(
            allowed_hosts=["pawfecthouse.com"],
            browser_asset_hosts=["sdk.teeinblue.com"],
            rate_limit=RateLimit(requests_per_second=100.0, max_requests_per_run=100),
        )

    return PlaywrightBrowserRunner(
        settings=Settings(crawl_live_enabled=True),
        policy_provider=policy_provider,
        guard=UrlGuard(resolver=fake_resolve),
        transport=httpx.MockTransport(handler),
        before_request=before,
    )


PAGE = (
    b"<html><body><div id='out'>start</div>"
    b"<script src='https://sdk.teeinblue.com/app.js'></script>"
    b"<script src='https://connect.facebook.net/tracker.js'></script>"
    b"<img src='https://pawfecthouse.com/cdn/shop/files/a.webp'>"
    b"</body></html>"
)


@pytest.mark.playwright
async def test_live_mode_drops_third_party_subresources_but_keeps_job():
    import httpx

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["host"] + request.url.path)
        if request.url.path == "/app.js":
            return httpx.Response(
                200,
                headers={"content-type": "application/javascript"},
                content=b"document.getElementById('out').textContent='teeinblue-loaded';",
            )
        if request.url.path.endswith(".webp"):
            return httpx.Response(200, headers={"content-type": "image/webp"}, content=b"RIFF")
        return httpx.Response(200, headers={"content-type": "text/html"}, content=PAGE)

    paced: list[int] = []
    runner = _live_runner(handler, before=lambda: paced.append(1))

    async def read(session):
        await session.page.wait_for_function(
            "document.getElementById('out').textContent === 'teeinblue-loaded'", timeout=5000
        )
        return session.blocked_requests

    blocked = await runner.run("https://pawfecthouse.com/products/live", read)
    assert any(b.reason == "host_not_allowed" and "facebook" in b.url for b in blocked), blocked
    assert "sdk.teeinblue.com/app.js" in seen
    assert not any("facebook" in item for item in seen)
    # Only the entry navigation is paced (by the runner); static assets are not.
    assert len(paced) == 1


@pytest.mark.playwright
async def test_live_mode_main_page_outside_allowlist_still_fails():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, content=PAGE)

    runner = _live_runner(handler)

    async def noop(session):
        return True

    with pytest.raises(PolicyBlocked):
        await runner.run("https://evil.example/products/live", noop)


@pytest.mark.playwright
async def test_live_mode_propagates_429_from_main_page_and_reports_subresource_429():
    import httpx

    from app.crawlers.base.errors import FetchError
    from app.crawlers.base.url_guard import UrlGuard

    async def fake_resolve(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    def policy_provider() -> SourcePolicy:
        return SourcePolicy(
            allowed_hosts=["pawfecthouse.com"],
            browser_asset_hosts=["sdk.teeinblue.com"],
            rate_limit=RateLimit(requests_per_second=100.0, max_requests_per_run=100),
        )

    rate_limited_events: list[tuple[str, str | None]] = []

    def main_429(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "45"})

    runner = PlaywrightBrowserRunner(
        settings=Settings(crawl_live_enabled=True),
        policy_provider=policy_provider,
        guard=UrlGuard(resolver=fake_resolve),
        transport=httpx.MockTransport(main_429),
        on_rate_limit=lambda u, ra: rate_limited_events.append((u, ra)),
    )

    async def noop(session):
        return True

    with pytest.raises(FetchError) as caught:
        await runner.run("https://pawfecthouse.com/products/live", noop)
    assert caught.value.code == "rate_limited"
    assert caught.value.retry_after == "45"

    def subresource_429(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "sdk.teeinblue.com":
            return httpx.Response(429, headers={"retry-after": "90"})
        return httpx.Response(200, headers={"content-type": "text/html"}, content=PAGE)

    runner2 = PlaywrightBrowserRunner(
        settings=Settings(crawl_live_enabled=True),
        policy_provider=policy_provider,
        guard=UrlGuard(resolver=fake_resolve),
        transport=httpx.MockTransport(subresource_429),
        on_rate_limit=lambda u, ra: rate_limited_events.append((u, ra)),
    )
    await runner2.run("https://pawfecthouse.com/products/live", noop)
    assert rate_limited_events == [("https://sdk.teeinblue.com/app.js", "90")]
