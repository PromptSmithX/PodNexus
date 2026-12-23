import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.intelligence.images import ensure_product_images, option_thumbnails
from app.models import MarketProduct, PersonalizationConfig, ProductImage, Source
from app.schemas.enums import DataOrigin, DownloadStatus, ImageRole
from app.storage import LocalObjectStore
from app.storage.images import ImagePolicyResult


def test_option_thumbnails_take_first_options_per_field():
    schema = {
        "fields": [
            {
                "key": "hair",
                "options": [
                    {"label_raw": f"h{i}", "thumbnail_ref": f"https://cdn.teeinblue.com/{i}.webp"}
                    for i in range(5)
                ],
            },
            {"key": "name", "type": "text", "options": []},
        ]
    }
    found = option_thumbnails(schema)
    assert [f[1] for f in found] == ["hair"] * 3
    assert found[0] == ("https://cdn.teeinblue.com/0.webp", "hair", "h0")


def test_ensure_product_images_downloads_photos_and_option_thumbnails(db_engine, tmp_path: Path):
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)

    @contextmanager
    def sessions():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(UTC)
    with sessions() as s, s.begin():
        source = Source(
            id=uuid4(),
            domain=f"pawfecthouse-{uuid4().hex[:8]}.example",
            permission_scope={"images": True, "levels": ["detail"]},
            config={
                "allowed_hosts": ["pawfecthouse.com"],
                "image_cdn_hosts": ["pawfecthouse.com", "cdn.teeinblue.com"],
            },
        )
        product = MarketProduct(
            id=uuid4(),
            source_id=source.id,
            source_url="https://pawfecthouse.com/products/x",
            canonical_url=f"https://pawfecthouse.com/products/{uuid4().hex}",
            title="Personalized Canvas Tote Bag",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            first_seen_at=now,
            last_seen_at=now,
        )
        s.add(source)
        s.flush()
        s.add(product)
        s.flush()
        s.add_all(
            [
                ProductImage(
                    product_id=product.id,
                    source_url="https://pawfecthouse.com/cdn/a.webp",
                    position=1,
                    image_role=ImageRole.HERO,
                ),
                ProductImage(
                    product_id=product.id,
                    source_url="https://pawfecthouse.com/cdn/broken.webp",
                    position=2,
                ),
                PersonalizationConfig(
                    product_id=product.id,
                    version=1,
                    schema={
                        "fields": [
                            {
                                "key": "hair",
                                "options": [
                                    {
                                        "label_raw": "Blonde",
                                        "thumbnail_ref": "https://cdn.teeinblue.com/h.webp",
                                    }
                                ],
                            }
                        ]
                    },
                    captured_at=now,
                    evidence_ids=[],
                    coverage="complete_for_observed_scope",
                    content_hash=uuid4().hex,
                ),
            ]
        )
        product_id = product.id

    calls: list[str] = []
    sleeps: list[float] = []

    async def fake_fetch(url, **_):
        calls.append(url)
        if "broken" in url:
            raise RuntimeError("network down")  # must never stop the run
        return ImagePolicyResult(
            download_status=DownloadStatus.DOWNLOADED,
            storage_key=f"sha256/aa/{len(calls)}",
            sha256="a" * 64,
            mime_type="image/webp",
            byte_size=10,
            width=800,
            height=800,
        )

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    counts = asyncio.run(
        ensure_product_images(
            sessions,
            Settings(),
            LocalObjectStore(tmp_path),
            [product_id],
            sleep=fake_sleep,
            fetch=fake_fetch,
        )
    )
    assert counts == {"downloaded": 2, "failed": 1, "skipped": 0}
    assert len(calls) == 3 and all(3.0 <= d <= 8.0 for d in sleeps) and len(sleeps) == 2
    with sessions() as s:
        rows = {
            r.source_url: r
            for r in s.scalars(select(ProductImage).where(ProductImage.product_id == product_id))
        }
    thumb = rows["https://cdn.teeinblue.com/h.webp"]
    assert thumb.image_role == ImageRole.CUSTOMIZATION_EXAMPLE
    assert thumb.alt_text == "hair: Blonde" and thumb.download_status == DownloadStatus.DOWNLOADED
    assert rows["https://pawfecthouse.com/cdn/a.webp"].storage_key
    assert rows["https://pawfecthouse.com/cdn/broken.webp"].download_status == DownloadStatus.FAILED


def test_ensure_product_images_respects_rate_limit_cooldown_and_skips(db_engine, tmp_path: Path):
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)

    @contextmanager
    def sessions():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(UTC)
    with sessions() as s, s.begin():
        source = Source(
            id=uuid4(),
            domain=f"pace-img-{uuid4().hex[:8]}.example",
            permission_scope={"images": True, "levels": ["detail"]},
            config={
                "allowed_hosts": ["pawfecthouse.com"],
                "image_cdn_hosts": ["cdn.shopify.com"],
            },
        )
        product = MarketProduct(
            id=uuid4(),
            source_id=source.id,
            source_url="https://pawfecthouse.com/products/img-429",
            canonical_url=f"https://pawfecthouse.com/products/{uuid4().hex}",
            title="Img 429 test",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
            first_seen_at=now,
            last_seen_at=now,
        )
        s.add(source)
        s.flush()
        s.add(product)
        s.flush()
        s.add_all(
            [
                ProductImage(
                    product_id=product.id,
                    source_url="https://cdn.shopify.com/1.webp",
                    position=1,
                    image_role=ImageRole.HERO,
                ),
                ProductImage(
                    product_id=product.id,
                    source_url="https://cdn.shopify.com/2.webp",
                    position=2,
                ),
            ]
        )
        product_id = product.id

    calls: list[str] = []

    async def fake_fetch(url, **_):
        calls.append(url)
        return ImagePolicyResult(
            download_status=DownloadStatus.FAILED,
            error_code="rate_limited",
            retry_after="60",
        )

    async def noop_sleep(_seconds: float) -> None:
        return None

    counts = asyncio.run(
        ensure_product_images(
            sessions,
            Settings(crawl_min_delay_seconds=0.0, crawl_max_delay_seconds=0.0),
            LocalObjectStore(tmp_path),
            [product_id],
            sleep=noop_sleep,
            fetch=fake_fetch,
        )
    )
    # 1st image triggers 429 cooldown (60s > 15s threshold), 2nd image is skipped instead of hammering!
    assert calls == ["https://cdn.shopify.com/1.webp"]
    assert counts == {"downloaded": 0, "failed": 1, "skipped": 1}


def test_ensure_product_images_advances_pacing_clock(db_engine, tmp_path):
    from uuid import uuid4

    from sqlalchemy.orm import sessionmaker

    from app.models import MarketProduct, ProductImage, Source
    from app.schemas.enums import DataOrigin, DownloadStatus
    from app.storage import LocalObjectStore
    from app.storage.images import ImagePolicyResult

    sessions = sessionmaker(bind=db_engine, expire_on_commit=False)
    with sessions() as s, s.begin():
        src = Source(id=uuid4(), domain="pacing.example.com")
        s.add(src)
        s.flush()
        prod = MarketProduct(
            id=uuid4(),
            source_id=src.id,
            canonical_url="https://pacing.example.com/p",
            source_url="https://pacing.example.com/p",
            title="Pacing Shirt",
            data_origin=DataOrigin.AUTHORIZED_LIVE,
        )
        s.add(prod)
        s.flush()
        product_id = prod.id
        for idx in range(3):
            s.add(
                ProductImage(
                    id=uuid4(),
                    product_id=product_id,
                    source_url=f"https://pacing.example.com/{idx}.png",
                    position=idx,
                )
            )

    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    async def fake_fetch(url: str, **_kwargs) -> ImagePolicyResult:
        return ImagePolicyResult(
            download_status=DownloadStatus.DOWNLOADED,
            storage_key=f"k-{url[-5]}",
            mime_type="image/png",
            byte_size=10,
            sha256="0" * 64,
            width=10,
            height=10,
        )

    counts = asyncio.run(
        ensure_product_images(
            sessions,
            Settings(crawl_min_delay_seconds=0.0, crawl_max_delay_seconds=0.0),
            LocalObjectStore(tmp_path),
            [product_id],
            sleep=fake_sleep,
            fetch=fake_fetch,
        )
    )
    assert counts == {"downloaded": 3, "failed": 0, "skipped": 0}
    assert len(waits) == 2
    assert abs(waits[0] - waits[1]) < 0.2
