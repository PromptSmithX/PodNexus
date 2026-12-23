"""Download the few images Gemini needs to SEE a source product (analysis input only).

Product photos and personalization option thumbnails are stored for vision analysis. They
are never sent to the image generator and never packaged; `image_allowed` and artwork QA
rights checks keep that boundary.
"""

import asyncio
import functools
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, Literal
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.crawlers.base.errors import FetchError
from app.crawlers.base.fetcher import HttpFetcher
from app.crawlers.base.pacing import CooldownDeferred, PacingController, host_from_url
from app.jobs.service import source_policy
from app.models import MarketProduct, PersonalizationConfig, ProductImage, Source
from app.schemas.enums import DataOrigin, DownloadStatus, ImageRole
from app.storage import ObjectStore
from app.storage.images import fetch_and_store_image

log = structlog.get_logger()

PRODUCT_IMAGES = 4
THUMBNAILS_PER_FIELD = 3
THUMBNAILS_PER_PRODUCT = 8
# Owner crawl rule: random 3-8 s between requests (429 cooldown lives in HttpFetcher).
DELAY_RANGE = (3.0, 8.0)

DownloadOutcome = Literal["downloaded", "failed", "deferred"]


async def download_product_image(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    image_id: UUID,
    *,
    pacing: PacingController | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    fetch: Callable[..., Awaitable[Any]] = fetch_and_store_image,
) -> DownloadOutcome:
    """Download a single ProductImage into the object store and update its DB row."""
    with sessions() as session, session.begin():
        img = session.get(ProductImage, image_id)
        if img is None:
            return "failed"
        product = session.get(MarketProduct, img.product_id)
        if product is None or product.data_origin != DataOrigin.AUTHORIZED_LIVE:
            return "failed"
        source = session.get(Source, product.source_id)
        if source is None:
            return "failed"
        source_id = source.id
        url = img.source_url
        policy = source_policy(source)

    if pacing is None:
        pacing = PacingController(store, settings)

    fetcher = HttpFetcher(settings, functools.partial(lambda p: p, policy))
    rps = policy.rate_limit.requests_per_second if policy.rate_limit else 0.5
    host = host_from_url(url)
    try:
        wait = pacing.reserve_slot(source_id, mode="live", requests_per_second=rps, host=host)
    except CooldownDeferred:
        return "deferred"
    if wait > 0:
        await sleep(wait)

    try:
        result = await fetch(
            url,
            fetcher=fetcher,
            store=store,
            policy=policy,
            settings=settings,
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
    except FetchError as exc:
        if exc.code == "rate_limited":
            pacing.record_rate_limit(source_id, exc.retry_after, host=host)
            return "deferred"
        log.warning("image_fetch_error", error=type(exc).__name__, code=exc.code)
        result = None
    except Exception as exc:  # a missing photo must never stop a run
        log.warning("image_fetch_error", error=type(exc).__name__)
        result = None

    with sessions() as session, session.begin():
        stored = session.get(ProductImage, image_id)
        if stored is None:
            return "failed"
        if result is None:
            stored.download_status = DownloadStatus.FAILED
            return "failed"
        stored.download_status = result.download_status
        if result.download_status == DownloadStatus.DOWNLOADED:
            if host:
                pacing.record_success(source_id, hosts=[host])
            stored.storage_key = result.storage_key
            stored.thumbnail_ref = result.thumbnail_ref
            stored.mime_type = result.mime_type
            stored.byte_size = result.byte_size
            stored.sha256 = result.sha256
            stored.width = result.width
            stored.height = result.height
            return "downloaded"
        if result.error_code == "rate_limited":
            pacing.record_rate_limit(source_id, getattr(result, "retry_after", None), host=host)
        stored.metadata_json = {
            **(stored.metadata_json or {}),
            "download_error": result.error_code,
        }
        return "failed"


def option_thumbnails(schema: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(url, field key, option label) for the first options of each image-choice field."""
    found: list[tuple[str, str, str]] = []
    for field in schema.get("fields") or []:
        if not isinstance(field, dict):
            continue
        options = [o for o in field.get("options") or [] if isinstance(o, dict)]
        taken = 0
        for option in options:
            url = option.get("thumbnail_ref")
            if isinstance(url, str) and url.startswith("https://") and taken < THUMBNAILS_PER_FIELD:
                label = str(option.get("label_raw") or option.get("value_raw") or "")[:120]
                found.append((url, str(field.get("key") or "option"), label))
                taken += 1
    return found[:THUMBNAILS_PER_PRODUCT]


async def ensure_product_images(
    sessions: Callable[[], Session],
    settings: Settings,
    store: ObjectStore,
    product_ids: Iterable[UUID],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    fetch: Callable[..., Awaitable[Any]] = fetch_and_store_image,
) -> dict[str, int]:
    counts = {"downloaded": 0, "failed": 0, "skipped": 0}
    base_now = time.time()
    elapsed = 0.0
    pacing = PacingController(store, settings, clock=lambda: base_now + elapsed)

    async def tracked_sleep(seconds: float) -> None:
        nonlocal elapsed
        await sleep(seconds)
        elapsed += seconds

    for product_id in product_ids:
        with sessions() as session, session.begin():
            product = session.get(MarketProduct, product_id)
            if product is None or product.data_origin != DataOrigin.AUTHORIZED_LIVE:
                continue
            source = session.get(Source, product.source_id)
            assert source is not None
            config = session.scalars(
                select(PersonalizationConfig)
                .where(PersonalizationConfig.product_id == product_id)
                .order_by(PersonalizationConfig.version.desc())
                .limit(1)
            ).first()
            existing = {
                img.source_url: img
                for img in session.scalars(
                    select(ProductImage).where(ProductImage.product_id == product_id)
                )
            }
            if (
                product.thumbnail_url
                and product.thumbnail_url.startswith("https://")
                and product.thumbnail_url not in existing
            ):
                hero = ProductImage(
                    product_id=product_id,
                    source_url=product.thumbnail_url,
                    position=0,
                    alt_text=product.title,
                    image_role=ImageRole.HERO,
                )
                session.add(hero)
                existing[product.thumbnail_url] = hero
            for url, key, label in option_thumbnails(config.schema if config else {}):
                if url not in existing:
                    row = ProductImage(
                        product_id=product_id,
                        source_url=url,
                        position=1000 + len(existing),
                        alt_text=f"{key}: {label}",
                        image_role=ImageRole.CUSTOMIZATION_EXAMPLE,
                        metadata_json={"option_field": key, "option_label": label},
                    )
                    session.add(row)
                    existing[url] = row
            session.flush()
            ranked = sorted(
                (i for i in existing.values() if i.image_role != ImageRole.CUSTOMIZATION_EXAMPLE),
                key=lambda i: (i.image_role != ImageRole.HERO, i.position or 0),
            )
            # One photo served at several sizes (?width=400/800) counts once.
            photos = []
            seen_urls: set[str] = set()
            for item in ranked:
                url_key = item.source_url.split("?")[0]
                if url_key not in seen_urls:
                    seen_urls.add(url_key)
                    photos.append(item)
            photos = photos[:PRODUCT_IMAGES]
            thumbs = [
                i for i in existing.values() if i.image_role == ImageRole.CUSTOMIZATION_EXAMPLE
            ][:THUMBNAILS_PER_PRODUCT]
            todo = [
                (i.id, i.source_url)
                for i in photos + thumbs
                if i.download_status != DownloadStatus.DOWNLOADED
            ]
        for image_id, _url in todo:
            outcome = await download_product_image(
                sessions,
                settings,
                store,
                image_id,
                pacing=pacing,
                sleep=tracked_sleep,
                fetch=fetch,
            )
            if outcome == "downloaded":
                counts["downloaded"] += 1
            elif outcome == "deferred":
                counts["skipped"] += 1
            else:
                counts["failed"] += 1
    log.info("product_images_ensured", **counts)
    return counts
