"""Policy-enforced image download, sniffing, decompression-bomb guard, and thumbnailing."""

import hashlib
import io
import warnings
from dataclasses import dataclass
from urllib.parse import urlsplit

from PIL import Image, UnidentifiedImageError

from app.core.settings import Settings
from app.crawlers.base.access import SourcePolicy
from app.crawlers.base.errors import AccessDenied, FetchError, PolicyBlocked
from app.crawlers.base.fetcher import Fetcher
from app.crawlers.base.fixture import FixtureFetcher
from app.schemas.enums import CrawlLevel, DataOrigin, DownloadStatus
from app.storage import ObjectStore, content_key

DEFAULT_MAX_IMAGE_PIXELS = 25_000_000
DEFAULT_THUMBNAIL_SIZE = (400, 400)


@dataclass(frozen=True, slots=True)
class ImagePolicyResult:
    download_status: DownloadStatus
    storage_key: str | None = None
    thumbnail_ref: str | None = None
    mime_type: str | None = None
    byte_size: int | None = None
    sha256: str | None = None
    width: int | None = None
    height: int | None = None
    error_code: str | None = None
    retry_after: str | None = None


def sniff_mime(data: bytes) -> str | None:
    """Sniff image MIME type from magic bytes; never trust HTTP Content-Type headers."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _inspect_and_thumbnail(
    raw_bytes: bytes,
    *,
    max_pixels: int,
    thumbnail_size: tuple[int, int],
) -> tuple[int, int, bytes]:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        previous_max = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = max_pixels
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                width, height = img.size
                if width <= 0 or height <= 0 or width * height > max_pixels:
                    raise Image.DecompressionBombError("image dimensions exceed pixel limit")
                img.load()
                thumb = img.copy()
                thumb.thumbnail(thumbnail_size)
                if thumb.mode not in {"RGB", "RGBA"}:
                    thumb = thumb.convert("RGBA" if "A" in thumb.mode else "RGB")
                buf = io.BytesIO()
                thumb.save(buf, format="PNG")
                return width, height, buf.getvalue()
        finally:
            Image.MAX_IMAGE_PIXELS = previous_max


async def fetch_and_store_image(
    url: str,
    *,
    fetcher: Fetcher,
    store: ObjectStore,
    policy: SourcePolicy,
    settings: Settings,
    data_origin: DataOrigin,
    max_pixels: int = DEFAULT_MAX_IMAGE_PIXELS,
    thumbnail_size: tuple[int, int] = DEFAULT_THUMBNAIL_SIZE,
) -> ImagePolicyResult:
    """Fetch and store an image only when policy, host, size, MIME, and pixel limits pass."""
    if data_origin == DataOrigin.FIXTURE or isinstance(fetcher, FixtureFetcher):
        return ImagePolicyResult(download_status=DownloadStatus.METADATA_ONLY)

    if not policy.permission_scope.images:
        return ImagePolicyResult(download_status=DownloadStatus.METADATA_ONLY)

    host = (urlsplit(url).hostname or "").lower()
    approved = {item.lower() for item in policy.image_cdn_hosts}
    if not host or host not in approved:
        return ImagePolicyResult(
            download_status=DownloadStatus.BLOCKED,
            error_code="unapproved_image_host",
        )

    try:
        fetched = await fetcher.fetch(url, level=CrawlLevel.DETAIL, resource="image")
    except (AccessDenied, PolicyBlocked) as exc:
        return ImagePolicyResult(
            download_status=DownloadStatus.BLOCKED,
            error_code=exc.code,
        )
    except FetchError as exc:
        return ImagePolicyResult(
            download_status=DownloadStatus.FAILED,
            error_code=exc.code,
            retry_after=exc.retry_after,
        )

    raw_bytes = fetched.content
    if len(raw_bytes) > settings.crawl_max_image_bytes:
        return ImagePolicyResult(
            download_status=DownloadStatus.FAILED,
            error_code="image_too_large",
        )

    mime = sniff_mime(raw_bytes)
    if mime is None:
        return ImagePolicyResult(
            download_status=DownloadStatus.FAILED,
            error_code="invalid_image_mime",
        )

    try:
        width, height, thumb_bytes = _inspect_and_thumbnail(
            raw_bytes,
            max_pixels=max_pixels,
            thumbnail_size=thumbnail_size,
        )
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return ImagePolicyResult(
            download_status=DownloadStatus.FAILED,
            error_code="decompression_bomb",
        )
    except (UnidentifiedImageError, OSError, ValueError):
        return ImagePolicyResult(
            download_status=DownloadStatus.FAILED,
            error_code="corrupt_image",
        )

    orig_key = content_key(raw_bytes)
    thumb_key = content_key(thumb_bytes)
    store.put(orig_key, raw_bytes)
    store.put(thumb_key, thumb_bytes)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    return ImagePolicyResult(
        download_status=DownloadStatus.DOWNLOADED,
        storage_key=orig_key,
        thumbnail_ref=thumb_key,
        mime_type=mime,
        byte_size=len(raw_bytes),
        sha256=sha256,
        width=width,
        height=height,
    )
