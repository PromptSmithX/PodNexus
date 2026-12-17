"""Bounded Playwright Chromium runner enforcing Fetcher-equivalent policy on every request."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, TypeVar
from urllib.parse import urlsplit

import httpx
from playwright.async_api import BrowserContext, Page, Route, async_playwright

from app.core.settings import Settings
from app.crawlers.base.access import AccessGate, ResourceKind, SourcePolicy
from app.crawlers.base.errors import AccessDenied, CrawlError, FetchError, PolicyBlocked
from app.crawlers.base.fetcher import HttpFetcher
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.base.url_guard import UrlGuard
from app.schemas.enums import CrawlLevel

T = TypeVar("T")

_BLOCKED_PATH_PREFIXES = ("/cart", "/checkout", "/account")
_ALLOWED_METHODS = {"GET", "HEAD"}
# Not needed to read form structure; skipping them keeps live pages fast.
_SKIPPED_RESOURCE_TYPES = {"font", "media"}


def _host(value: str) -> str:
    return value.strip().lower().rstrip(".")


@dataclass(frozen=True)
class BrowserContextConfig:
    locale: str = "en-US"
    timezone_id: str = "UTC"
    viewport_width: int = 1280
    viewport_height: int = 900
    user_agent: str | None = None


@dataclass(frozen=True)
class BlockedRequest:
    method: str
    url: str
    reason: str


def is_blocked_path(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in _BLOCKED_PATH_PREFIXES)


@dataclass
class BrowserPageSession:
    """Active single-product browser session with fresh non-persistent context."""

    url: str
    context: BrowserContext
    page: Page
    captured_at: datetime
    allow_screenshots: bool = False
    blocked_requests: list[BlockedRequest] = field(default_factory=list)
    _screenshot_gate: Callable[[], None] | None = None

    async def fresh_page(self, *, timeout_ms: float = 15_000) -> Page:
        """Open a fresh page in the same clean context and navigate to the product URL."""
        new_page = await self.context.new_page()
        await new_page.goto(self.url, wait_until="domcontentloaded", timeout=timeout_ms)
        self.page = new_page
        return new_page

    async def capture_screenshot(self, *, requested: bool = False) -> bytes | None:
        if not requested or not self.allow_screenshots:
            return None
        if self._screenshot_gate is not None:
            self._screenshot_gate()
        return await self.page.screenshot(full_page=False, type="png")


class BrowserRunner(Protocol):
    async def run(
        self,
        url: str,
        handler: Callable[[BrowserPageSession], Awaitable[T]],
        *,
        allow_screenshots: bool = False,
        timeout_ms: float = 15_000,
    ) -> T: ...


class PlaywrightBrowserRunner:
    """Playwright Chromium runner with per-request route interception and no cookie persistence."""

    def __init__(
        self,
        *,
        fixture_fetcher: FixtureFetcher | None = None,
        settings: Settings | None = None,
        policy_provider: Callable[[], SourcePolicy] | None = None,
        guard: UrlGuard | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        context_config: BrowserContextConfig | None = None,
        before_request: Callable[[], None] | None = None,
        pace: Callable[[str], Awaitable[None]] | None = None,
        on_rate_limit: Callable[[str, str | None], None] | None = None,
    ) -> None:
        self.fixture_fetcher = fixture_fetcher
        self.settings = settings
        self.policy_provider = policy_provider
        self.guard = guard or UrlGuard()
        self.transport = transport
        self.context_config = context_config or BrowserContextConfig()
        self.before_request = before_request
        self.pace = pace
        self.on_rate_limit = on_rate_limit

    async def run(
        self,
        url: str,
        handler: Callable[[BrowserPageSession], Awaitable[T]],
        *,
        allow_screenshots: bool = False,
        timeout_ms: float = 15_000,
    ) -> T:
        if is_blocked_path(url):
            raise PolicyBlocked("blocked path is not permitted in browser runner")
        if self.before_request is not None:
            self.before_request()
        if self.fixture_fetcher is None and self.pace is not None:
            await self.pace(url)

        live_fetcher: HttpFetcher | None = None
        asset_fetcher: HttpFetcher | None = None
        main_hosts: set[str] = set()
        asset_hosts: set[str] = set()
        if self.fixture_fetcher is None:
            if self.settings is None or self.policy_provider is None:
                raise AccessDenied("live browser mode requires settings and policy_provider")
            policy = self.policy_provider()
            AccessGate(self.settings).check(policy, CrawlLevel.PERSONALIZATION, resource="page")
            await self.guard.validate(url, policy.allowed_hosts)
            live_fetcher = HttpFetcher(
                self.settings,
                self.policy_provider,
                guard=self.guard,
                transport=self.transport,
            )
            main_hosts = {_host(h) for h in policy.allowed_hosts}
            asset_hosts = {_host(h) for h in policy.browser_asset_hosts} - main_hosts
            # Subresources use a policy snapshot taken once per page: the worker's
            # policy_provider also paces/accounts requests (sleeping ~1s each), which must
            # only apply to the product page navigation, not to the page's own assets.
            extra_hosts = list(policy.browser_asset_hosts)
            asset_snapshot = policy.model_copy(
                update={
                    "allowed_hosts": [*policy.allowed_hosts, *extra_hosts],
                    "image_cdn_hosts": [*policy.image_cdn_hosts, *extra_hosts],
                }
            )

            def asset_policy() -> SourcePolicy:
                return asset_snapshot

            asset_fetcher = HttpFetcher(
                self.settings,
                asset_policy,
                guard=UrlGuard(self.guard.resolver, allow_query_tokens=True),
                transport=self.transport,
            )

        blocked_requests: list[BlockedRequest] = []
        captured_at: datetime | None = None
        policy_failure: CrawlError | None = None

        async def handle_route(route: Route) -> None:
            nonlocal captured_at, policy_failure
            request = route.request
            req_url = request.url
            method = request.method.upper()

            if req_url == "about:blank":
                await route.continue_()
                return

            if method not in _ALLOWED_METHODS:
                blocked_requests.append(BlockedRequest(method, req_url, "method_blocked"))
                await route.abort("blockedbyclient")
                return

            if is_blocked_path(req_url):
                blocked_requests.append(BlockedRequest(method, req_url, "path_blocked"))
                await route.abort("blockedbyclient")
                return

            req_host = _host(urlsplit(req_url).hostname or "")
            if live_fetcher is not None:
                if req_host not in main_hosts and req_host not in asset_hosts:
                    # Third-party subresource (trackers, social widgets...): drop it, keep the job.
                    blocked_requests.append(BlockedRequest(method, req_url, "host_not_allowed"))
                    await route.abort("blockedbyclient")
                    return
            # Live mode paces only the product page navigation (done once before launch);
            # the page's own subresources load like a normal visitor's browser.
            paced = live_fetcher is None
            if live_fetcher is not None and request.resource_type in _SKIPPED_RESOURCE_TYPES:
                await route.abort("blockedbyclient")
                return
            if paced and self.before_request is not None:
                try:
                    self.before_request()
                except CrawlError as exc:
                    policy_failure = exc
                    blocked_requests.append(BlockedRequest(method, req_url, exc.code))
                    await route.abort("blockedbyclient")
                    return

            resource_kind: ResourceKind = "image" if request.resource_type == "image" else "page"

            if self.fixture_fetcher is not None:
                try:
                    result = await self.fixture_fetcher.fetch(
                        req_url, level=CrawlLevel.PERSONALIZATION, resource=resource_kind
                    )
                except (FetchError, PolicyBlocked):
                    blocked_requests.append(BlockedRequest(method, req_url, "unmapped_fixture"))
                    await route.abort("blockedbyclient")
                    return
                if req_url == url or captured_at is None:
                    captured_at = result.fetched_at
                await route.fulfill(
                    status=result.status,
                    headers=result.headers,
                    body=result.content,
                )
                return

            assert live_fetcher is not None
            fetcher = live_fetcher if req_url == url or asset_fetcher is None else asset_fetcher
            try:
                result = await fetcher.fetch(
                    req_url, level=CrawlLevel.PERSONALIZATION, resource=resource_kind
                )
            except (AccessDenied, PolicyBlocked) as exc:
                # Only the product page itself (or a global live switch-off) fails the job;
                # a refused subresource is just dropped.
                if req_url == url or isinstance(exc, AccessDenied):
                    policy_failure = exc
                blocked_requests.append(BlockedRequest(method, req_url, exc.code))
                await route.abort("blockedbyclient")
                return
            except FetchError as exc:
                if req_url == url:
                    policy_failure = exc
                elif exc.code == "rate_limited" and self.on_rate_limit is not None:
                    self.on_rate_limit(req_url, exc.retry_after)
                blocked_requests.append(BlockedRequest(method, req_url, exc.code))
                await route.abort("failed")
                return

            if req_url == url or captured_at is None:
                captured_at = result.fetched_at
            await route.fulfill(
                status=result.status,
                headers=result.headers,
                body=result.content,
            )

        def screenshot_gate() -> None:
            if self.fixture_fetcher is not None:
                return
            assert self.settings is not None and self.policy_provider is not None
            policy = self.policy_provider()
            AccessGate(self.settings).check(
                policy, CrawlLevel.PERSONALIZATION, resource="screenshot"
            )

        effective_screenshots = allow_screenshots
        if (
            self.fixture_fetcher is None
            and self.settings is not None
            and self.policy_provider is not None
        ):
            policy = self.policy_provider()
            effective_screenshots = allow_screenshots and policy.permission_scope.screenshots

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                context = await browser.new_context(
                    locale=self.context_config.locale,
                    timezone_id=self.context_config.timezone_id,
                    viewport={
                        "width": self.context_config.viewport_width,
                        "height": self.context_config.viewport_height,
                    },
                    user_agent=self.context_config.user_agent,
                    accept_downloads=False,
                    java_script_enabled=True,
                    service_workers="block",
                )
                try:
                    await context.route("**/*", handle_route)
                    page = await context.new_page()
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    except Exception:
                        if policy_failure is not None:
                            raise policy_failure from None
                        raise
                    if policy_failure is not None:
                        raise policy_failure
                    session = BrowserPageSession(
                        url=url,
                        context=context,
                        page=page,
                        captured_at=captured_at or datetime.now(UTC),
                        allow_screenshots=effective_screenshots,
                        blocked_requests=blocked_requests,
                        _screenshot_gate=screenshot_gate,
                    )
                    output = await handler(session)
                    if policy_failure is not None:
                        raise policy_failure
                    return output
                finally:
                    await context.close()
            finally:
                await browser.close()
