import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.crawlers.base.access import ResourceKind
from app.crawlers.base.errors import FetchError, PolicyBlocked
from app.crawlers.base.fetcher import FetchResult
from app.schemas.enums import CrawlLevel


class FixtureFetcher:
    """Offline URL map; construction and fetch never create an HTTP client."""

    def __init__(
        self,
        fixture_set: str,
        *,
        fixtures_root: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", fixture_set):
            raise PolicyBlocked("invalid fixture set")
        root = (
            fixtures_root or Path(__file__).resolve().parents[3] / "tests" / "fixtures"
        ).resolve()
        self._root = (root / fixture_set).resolve()
        if not self._root.is_relative_to(root):
            raise PolicyBlocked("fixture set escapes root")
        self._manifest = json.loads((self._root / "manifest.json").read_text(encoding="utf-8"))
        if self._manifest.get("data_origin") != "fixture":
            raise PolicyBlocked("manifest must declare fixture origin")

    async def fetch(
        self, url: str, *, level: CrawlLevel = CrawlLevel.DETAIL, resource: ResourceKind = "page"
    ) -> FetchResult:
        entry = self._manifest["urls"].get(url)
        if entry is None:
            raise FetchError("fixture_url_not_found", status=404)
        path = (self._root / entry["file"]).resolve()
        if not path.is_relative_to(self._root):
            raise PolicyBlocked("fixture path escapes root")
        fetched_at = (
            datetime.fromisoformat(entry["fetched_at"]) if "fetched_at" in entry else self._clock()
        )
        if fetched_at.tzinfo is None:
            raise ValueError("fixture fetched_at must include timezone")
        return FetchResult(
            entry.get("status", 200),
            {"content-type": entry["content_type"]},
            path.read_bytes(),
            entry["content_type"],
            url,
            fetched_at.astimezone(UTC),
        )
