"""Verify a candidate public catalog page; never promote a guessed URL without evidence."""

import asyncio
import html
import random
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.crawlers.base.errors import PolicyBlocked
from app.crawlers.base.url_guard import UrlGuard
from app.suppliers.connectors.base import PrintifyBlueprint

FALLBACK = "https://printify.com/app/catalog"


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


async def resolve_link(
    blueprint: PrintifyBlueprint,
    *,
    previous: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    guard: UrlGuard | None = None,
    sleep: Callable[[float], Awaitable[None]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    sleep = sleep or asyncio.sleep
    now = now or datetime.now(UTC)
    if previous and previous.get("url_evidence", {}).get("fetched_at"):
        try:
            fetched = datetime.fromisoformat(previous["url_evidence"]["fetched_at"])
            cached = str(previous.get("product_url") or "")
            product_prefix = f"https://printify.com/app/products/{blueprint.id}"
            if (
                (cached == product_prefix or cached.startswith(product_prefix + "/"))
                and fetched > now - timedelta(days=7)
                and previous.get("url_kind")
                in {
                    "product_detail",
                    "candidate_unverified",
                }
            ):
                return previous
        except (ValueError, TypeError):
            pass
    brand = str((blueprint.model_extra or {}).get("brand") or "")
    candidate = f"https://printify.com/app/products/{blueprint.id}"
    if brand and blueprint.title.strip():
        candidate += f"/{slug(brand)}/{slug(blueprint.title)}"
    result: dict[str, Any] = {
        "product_url": candidate,
        "url_kind": "candidate_unverified",
        "url_verified_at": None,
        "url_evidence": {
            "status": None,
            "title_match": False,
            "fetched_at": now.isoformat(),
            "warning": "supplier_product_link_unverified",
        },
    }
    if not brand or not blueprint.title.strip():
        return result
    try:
        address = await (guard or UrlGuard()).validate(candidate, ["printify.com"])
        await sleep(random.uniform(1, 3))
        async with httpx.AsyncClient(
            transport=transport, timeout=30, trust_env=False, follow_redirects=False
        ) as client:
            async with client.stream(
                "GET",
                httpx.URL(candidate).copy_with(host=address),
                headers={"Host": "printify.com", "User-Agent": "PodNexus/0.1"},
                extensions={"sni_hostname": "printify.com"},
            ) as response:
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > 2 * 1024 * 1024:
                        return result
                    content.extend(chunk)
                text = html.unescape(
                    re.sub(r"<[^>]*>", " ", content.decode("utf-8", errors="replace"))
                )
                title_match = " ".join(blueprint.title.casefold().split()) in " ".join(
                    text.casefold().split()
                )
                result["url_evidence"].update(status=response.status_code, title_match=title_match)
                if response.status_code == 200 and title_match:
                    result.update(
                        product_url=candidate,
                        url_kind="product_detail",
                        url_verified_at=now.isoformat(),
                    )
                    result["url_evidence"].pop("warning", None)
    except (httpx.HTTPError, PolicyBlocked):
        pass
    return result
