from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import FetchResult
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.parsing.document import Document, load_registry
from app.crawlers.sources.pawfecthouse.adapter import Adapter
from app.schemas.enums import DataOrigin

ROOT = Path(__file__).resolve().parents[3]
BASE = "https://pawfecthouse.com"
CERAMIC = f"{BASE}/products/best-friends-ceramic-ornament"
ACRYLIC = f"{BASE}/products/family-with-pets-2026"
EURO = f"{BASE}/products/euro-ornament"
MINIMAL = f"{BASE}/products/minimal-ornament"
COLLECTION = f"{BASE}/collections/friendship-gifts"
TRENDING = f"{BASE}/collections/trending-products"
CAPTURED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture(autouse=True)
def no_http_transport_construction(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Extraction must not create HTTP clients or transports")

    for cls in (httpx.Client, httpx.AsyncClient, httpx.HTTPTransport, httpx.AsyncHTTPTransport):
        monkeypatch.setattr(cls, "__init__", blocked)


@pytest.fixture
def context():
    return ExtractionContext(
        source_id=UUID(int=1),
        crawl_run_id=UUID(int=2),
        data_origin=DataOrigin.FIXTURE,
        parser_version="0.1.0",
        selector_version="0.1.0",
    )


@pytest.fixture
def fetcher():
    return FixtureFetcher("pawfecthouse", clock=lambda: CAPTURED)


@pytest.fixture
def adapter(context, fetcher):
    return Adapter(fetcher, context)


@pytest.fixture
def document(context):
    registry = load_registry(ROOT / "app/crawlers/sources/pawfecthouse/selectors.yaml")

    def create(html: str, url: str = CERAMIC):
        return Document(
            FetchResult(200, {}, html.encode(), "text/html", url, CAPTURED), context, registry
        )

    return create
