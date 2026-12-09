import hashlib
import io
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from app.core.settings import Settings
from app.crawlers.base.access import PermissionScope, RateLimit, ResourceKind, SourcePolicy
from app.crawlers.base.fetcher import FetchResult
from app.schemas.enums import AccessStatus, CrawlLevel, DataOrigin, DownloadStatus
from app.storage import LocalObjectStore, content_key
from app.storage.images import fetch_and_store_image, sniff_mime


class RecordingFetcher:
    def __init__(self, result: FetchResult | None = None) -> None:
        self.calls: list[tuple[str, CrawlLevel, str]] = []
        self._result = result

    async def fetch(
        self, url: str, *, level: CrawlLevel = CrawlLevel.DETAIL, resource: ResourceKind = "page"
    ) -> FetchResult:
        self.calls.append((url, level, resource))
        assert self._result is not None
        return self._result


def _make_png(width: int = 800, height: int = 600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(12, 34, 56)).save(buf, format="PNG")
    return buf.getvalue()


def _policy(*, images: bool = True, cdn_hosts: list[str] | None = None) -> SourcePolicy:
    return SourcePolicy(
        access_status=AccessStatus.APPROVED,
        permission_ref="written-approval-ref",
        permission_scope=PermissionScope(
            levels=[CrawlLevel.DISCOVERY, CrawlLevel.DETAIL],
            images=images,
        ),
        approved_by="admin@example.com",
        rate_limit=RateLimit(requests_per_second=1.0, max_requests_per_run=50),
        allowed_hosts=["example.com"],
        image_cdn_hosts=["cdn.example.com"] if cdn_hosts is None else cdn_hosts,
    )


def _settings(tmp_path: Path, *, max_image_bytes: int = 10_000_000) -> Settings:
    return Settings(
        object_storage_path=tmp_path / "objects",
        crawl_max_image_bytes=max_image_bytes,
        crawl_live_enabled=True,
    )


async def test_fixture_origin_stays_metadata_only(tmp_path: Path) -> None:
    fetcher = RecordingFetcher()
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://cdn.example.com/hero.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(),
        settings=_settings(tmp_path),
        data_origin=DataOrigin.FIXTURE,
    )
    assert result.download_status == DownloadStatus.METADATA_ONLY
    assert fetcher.calls == []


async def test_images_scope_disabled_stays_metadata_only(tmp_path: Path) -> None:
    fetcher = RecordingFetcher()
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://cdn.example.com/hero.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(images=False),
        settings=_settings(tmp_path),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    assert result.download_status == DownloadStatus.METADATA_ONLY
    assert fetcher.calls == []


async def test_unapproved_host_is_blocked_without_fetch(tmp_path: Path) -> None:
    fetcher = RecordingFetcher()
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://evil.invalid/hero.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(cdn_hosts=["cdn.example.com"]),
        settings=_settings(tmp_path),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    assert result.download_status == DownloadStatus.BLOCKED
    assert result.error_code == "unapproved_image_host"
    assert fetcher.calls == []


async def test_invalid_mime_rejected_regardless_of_header(tmp_path: Path) -> None:
    body = b"<html><body>not an image</body></html>"
    fetcher = RecordingFetcher(
        FetchResult(
            final_url="https://cdn.example.com/fake.png",
            status=200,
            headers={"content-type": "image/png"},
            content=body,
            content_type="image/png",
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://cdn.example.com/fake.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(),
        settings=_settings(tmp_path),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    assert result.download_status == DownloadStatus.FAILED
    assert result.error_code == "invalid_image_mime"
    assert sniff_mime(body) is None


async def test_oversized_image_rejected(tmp_path: Path) -> None:
    png_bytes = _make_png(100, 100)
    fetcher = RecordingFetcher(
        FetchResult(
            final_url="https://cdn.example.com/big.png",
            status=200,
            headers={"content-type": "image/png"},
            content=png_bytes,
            content_type="image/png",
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://cdn.example.com/big.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(),
        settings=_settings(tmp_path, max_image_bytes=len(png_bytes) - 1),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    assert result.download_status == DownloadStatus.FAILED
    assert result.error_code == "image_too_large"


async def test_decompression_bomb_rejected(tmp_path: Path) -> None:
    png_bytes = _make_png(200, 200)  # 40,000 pixels
    fetcher = RecordingFetcher(
        FetchResult(
            final_url="https://cdn.example.com/bomb.png",
            status=200,
            headers={"content-type": "image/png"},
            content=png_bytes,
            content_type="image/png",
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://cdn.example.com/bomb.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(),
        settings=_settings(tmp_path),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
        max_pixels=10_000,
    )
    assert result.download_status == DownloadStatus.FAILED
    assert result.error_code == "decompression_bomb"


async def test_valid_image_stores_untouched_original_and_separate_thumbnail(tmp_path: Path) -> None:
    png_bytes = _make_png(800, 600)
    fetcher = RecordingFetcher(
        FetchResult(
            final_url="https://cdn.example.com/hero.png",
            status=200,
            headers={"content-type": "application/octet-stream"},
            content=png_bytes,
            content_type="application/octet-stream",
            fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    store = LocalObjectStore(tmp_path / "objects")
    result = await fetch_and_store_image(
        "https://cdn.example.com/hero.png",
        fetcher=fetcher,
        store=store,
        policy=_policy(),
        settings=_settings(tmp_path),
        data_origin=DataOrigin.AUTHORIZED_LIVE,
        thumbnail_size=(200, 200),
    )
    assert fetcher.calls == [("https://cdn.example.com/hero.png", CrawlLevel.DETAIL, "image")]
    assert result.download_status == DownloadStatus.DOWNLOADED
    assert result.mime_type == "image/png"
    assert result.byte_size == len(png_bytes)
    assert result.sha256 == hashlib.sha256(png_bytes).hexdigest()
    assert result.width == 800
    assert result.height == 600
    assert result.storage_key == content_key(png_bytes)
    assert result.thumbnail_ref is not None
    assert result.thumbnail_ref != result.storage_key
    assert store.get(result.storage_key) == png_bytes
    with Image.open(io.BytesIO(store.get(result.thumbnail_ref))) as thumb:
        assert thumb.size == (200, 150)
