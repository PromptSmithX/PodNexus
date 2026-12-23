import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.core.settings import Settings
from app.crawlers.base.access import AccessGate, ResourceKind, SourcePolicy
from app.crawlers.base.errors import FetchError, PolicyBlocked
from app.crawlers.base.url_guard import UrlGuard
from app.schemas.enums import CrawlLevel


@dataclass(frozen=True)
class FetchResult:
    status: int
    headers: dict[str, str]
    content: bytes
    content_type: str | None
    final_url: str
    fetched_at: datetime


class Fetcher(Protocol):
    async def fetch(
        self, url: str, *, level: CrawlLevel = CrawlLevel.DETAIL, resource: ResourceKind = "page"
    ) -> FetchResult: ...


def _safe_error_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


class HttpFetcher:
    def __init__(
        self,
        settings: Settings,
        policy_provider: Callable[[], SourcePolicy],
        *,
        guard: UrlGuard | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.policy_provider = policy_provider
        self.gate = AccessGate(settings)
        self.guard = guard or UrlGuard()
        self.transport = transport

    def _request_headers(self, url: str, host: str, resource: ResourceKind) -> dict[str, str]:
        path = httpx.URL(url).path.lower()
        if resource == "image":
            # No AVIF: CDNs serve it when asked, and the image pipeline (sniffing, Gemini,
            # Muse references) works with webp/png/jpeg only.
            accept = "image/webp,image/png,image/jpeg;q=0.9,image/*;q=0.5"
        elif path.endswith(".json") or host.startswith("api."):
            accept = "application/json, text/plain, */*"
        else:
            accept = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
        return {
            "Host": host,
            "Accept": accept,
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": self.settings.crawl_user_agent,
        }

    async def fetch(
        self, url: str, *, level: CrawlLevel = CrawlLevel.DETAIL, resource: ResourceKind = "page"
    ) -> FetchResult:
        try:
            async with asyncio.timeout(self.settings.crawl_timeout_seconds):
                return await self._fetch(url, level=level, resource=resource)
        except TimeoutError as exc:
            raise FetchError("timeout", retryable=True) from exc

    async def _fetch(self, url: str, *, level: CrawlLevel, resource: ResourceKind) -> FetchResult:
        current = url
        limit = (
            self.settings.crawl_max_image_bytes
            if resource == "image"
            else self.settings.crawl_max_response_bytes
        )
        # A new client for each hop prevents Set-Cookie replay; no environment proxies or credentials.
        for hop in range(self.settings.crawl_max_redirects + 1):
            policy = (
                self.policy_provider()
            )  # Caller reloads source from DB for immediate revocation.
            self.gate.check(policy, level, resource)
            hosts = (
                policy.image_cdn_hosts + policy.allowed_hosts
                if resource == "image"
                else policy.allowed_hosts
            )
            address = await self.guard.validate(current, hosts)
            host = httpx.URL(current).raw_host.decode("ascii")
            pinned = httpx.URL(current).copy_with(host=address)
            try:
                async with httpx.AsyncClient(
                    transport=self.transport,
                    trust_env=False,
                    timeout=self.settings.crawl_timeout_seconds,
                    follow_redirects=False,
                ) as client:
                    async with client.stream(
                        "GET",
                        pinned,
                        headers=self._request_headers(current, host, resource),
                        extensions={"sni_hostname": host},
                    ) as response:
                        status = response.status_code
                        if status in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if location is None or hop == self.settings.crawl_max_redirects:
                                raise FetchError(
                                    "redirect_limit_or_missing_location",
                                    status=status,
                                    url=_safe_error_url(current),
                                )
                            current = urljoin(current, location)
                            continue
                        if status == 429:
                            raise FetchError(
                                "rate_limited",
                                status=status,
                                retryable=True,
                                retry_after=response.headers.get("retry-after"),
                                url=_safe_error_url(current),
                            )
                        if status in {401, 403}:
                            raise FetchError(
                                "access_restricted",
                                status=status,
                                url=_safe_error_url(current),
                            )
                        if status == 404:
                            raise FetchError(
                                "not_found",
                                status=status,
                                url=_safe_error_url(current),
                            )
                        if status >= 500:
                            raise FetchError(
                                "upstream_error",
                                status=status,
                                retryable=True,
                                url=_safe_error_url(current),
                            )
                        if status >= 400:
                            raise FetchError(
                                "http_error",
                                status=status,
                                url=_safe_error_url(current),
                            )
                        length = response.headers.get("content-length")
                        if length is not None and length.isdigit() and int(length) > limit:
                            raise FetchError("response_too_large", status=status)
                        chunks: list[bytes] = []
                        size = 0
                        async for chunk in response.aiter_bytes(chunk_size=min(65536, limit + 1)):
                            size += len(chunk)
                            if size > limit:
                                raise FetchError("response_too_large", status=status)
                            chunks.append(chunk)
                        content = b"".join(chunks)
                        if any(
                            marker in content[:100000].lower()
                            for marker in (b"verify you are human", b"cf-chl-")
                        ):
                            raise FetchError("captcha_suspected", status=status)
                        headers = {
                            key: value
                            for key, value in response.headers.items()
                            if key
                            in {
                                "content-type",
                                "content-length",
                                "retry-after",
                                "etag",
                                "last-modified",
                            }
                        }
                        return FetchResult(
                            status,
                            headers,
                            content,
                            response.headers.get("content-type"),
                            current,
                            datetime.now(UTC),
                        )
            except httpx.TimeoutException as exc:
                raise FetchError("timeout", retryable=True) from exc
            except httpx.RequestError as exc:
                raise FetchError("network_error", retryable=True) from exc
        raise PolicyBlocked("redirect limit exceeded")
