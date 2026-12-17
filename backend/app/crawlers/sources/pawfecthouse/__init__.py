from __future__ import annotations

from collections.abc import Awaitable, Callable

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import Fetcher, HttpFetcher
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.browser import PlaywrightBrowserRunner
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.storage import ObjectStore


def build_adapter(
    fetcher: Fetcher,
    context: ExtractionContext,
    *,
    store: ObjectStore | None = None,
    allow_screenshots: bool = False,
    capture_screenshot: bool = False,
) -> Adapter:
    """Registry-compatible factory attaching PlaywrightBrowserRunner for dynamic personalization."""
    inner: object = getattr(fetcher, "inner", fetcher)
    before: Callable[[], None] | None = getattr(fetcher, "before", None)
    pace: Callable[[str], Awaitable[None]] | None = getattr(fetcher, "pace", None)
    on_rate_limit: Callable[[str, str | None], None] | None = getattr(
        fetcher, "on_rate_limit", None
    )
    runner: PlaywrightBrowserRunner | None = None

    if isinstance(inner, FixtureFetcher):
        runner = PlaywrightBrowserRunner(
            fixture_fetcher=inner,
            before_request=before,
        )
    elif isinstance(inner, HttpFetcher):
        # Live browser mode inherits the exact policy_provider/AccessGate/UrlGuard from HttpFetcher.
        # policy_provider is NOT invoked eagerly here so rate-limit budget is only spent on actual fetches.
        # Screenshots stay disabled by default; even when enabled, PlaywrightBrowserRunner checks
        # policy.permission_scope.screenshots via AccessGate(resource="screenshot").
        runner = PlaywrightBrowserRunner(
            settings=inner.settings,
            policy_provider=inner.policy_provider,
            guard=inner.guard,
            transport=inner.transport,
            before_request=before,
            pace=pace,
            on_rate_limit=on_rate_limit,
        )

    return Adapter(
        fetcher,
        context,
        browser_runner=runner,
        store=store,
        allow_screenshots=allow_screenshots,
        capture_screenshot=capture_screenshot,
    )


__all__ = ["Adapter", "build_adapter"]
