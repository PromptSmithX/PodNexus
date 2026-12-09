from pathlib import Path

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import Fetcher
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.parsing.document import Document, load_registry
from app.crawlers.parsing.urls import normalize_url
from app.crawlers.sources.pawfecthouse.collection import discover
from app.crawlers.sources.pawfecthouse.product import extract, personalization
from app.schemas.enums import CrawlLevel, DataOrigin
from app.schemas.extraction import (
    DeepCrawlBudget,
    DiscoveryPage,
    ExtractedProduct,
    PersonalizationResult,
    PersonalizationSchema,
)


class Adapter:
    def __init__(self, fetcher: Fetcher, context: ExtractionContext) -> None:
        if isinstance(fetcher, FixtureFetcher) and context.data_origin != DataOrigin.FIXTURE:
            raise ValueError("FixtureFetcher requires a fixture ExtractionContext")
        self.fetcher = fetcher
        self.context = context
        self.registry = load_registry(Path(__file__).with_name("selectors.yaml"))

    async def _document(self, url: str, level: CrawlLevel) -> Document:
        result = await self.fetcher.fetch(normalize_url(url), level=level, resource="page")
        return Document(result, self.context, self.registry)

    async def discover(self, collection_url: str, cursor: str | None) -> DiscoveryPage:
        document = await self._document(cursor or collection_url, CrawlLevel.DISCOVERY)
        return discover(document, collection_url)

    async def extract_product(self, product_url: str) -> ExtractedProduct:
        document = await self._document(product_url, CrawlLevel.DETAIL)
        return extract(document, product_url)

    async def extract_personalization(
        self, product_url: str, budget: DeepCrawlBudget
    ) -> PersonalizationSchema:
        # Static presence fallback when no browser runner is configured.
        document = await self._document(product_url, CrawlLevel.PERSONALIZATION)
        schema = personalization(document, attach_evidence=True)
        return PersonalizationResult(
            **schema.model_dump(),
            evidence=document.evidence,
            captured_at=document.result.fetched_at,
        )
