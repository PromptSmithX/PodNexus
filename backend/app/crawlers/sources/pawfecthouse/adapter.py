import asyncio
from pathlib import Path

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import Fetcher
from app.crawlers.base.fixture import FixtureFetcher
from app.crawlers.browser.runner import BrowserPageSession, BrowserRunner
from app.crawlers.parsing.document import Document, load_registry
from app.crawlers.parsing.urls import normalize_url
from app.crawlers.sources.pawfecthouse.collection import discover
from app.crawlers.sources.pawfecthouse.hybrid import resolve_labels
from app.crawlers.sources.pawfecthouse.personalization import extract_dynamic_personalization
from app.crawlers.sources.pawfecthouse.product import (
    _detect_static_provider,
    extract,
    personalization,
)
from app.crawlers.sources.pawfecthouse.teeinblue import (
    extract_teeinblue_campaign_url,
    parse_teeinblue_campaign,
)
from app.personalization import clean_schema
from app.schemas.enums import Coverage, CrawlLevel, DataOrigin
from app.schemas.extraction import (
    DeepCrawlBudget,
    DiscoveryPage,
    ExtractedProduct,
    PersonalizationResult,
    PersonalizationSchema,
)
from app.storage import ObjectStore


class Adapter:
    def __init__(
        self,
        fetcher: Fetcher,
        context: ExtractionContext,
        *,
        browser_runner: BrowserRunner | None = None,
        store: ObjectStore | None = None,
        allow_screenshots: bool = False,
        capture_screenshot: bool = False,
    ) -> None:
        if isinstance(fetcher, FixtureFetcher) and context.data_origin != DataOrigin.FIXTURE:
            raise ValueError("FixtureFetcher requires a fixture ExtractionContext")
        self.fetcher = fetcher
        self.context = context
        self.registry = load_registry(Path(__file__).with_name("selectors.yaml"))
        self.browser_runner = browser_runner
        self.store = store
        self.allow_screenshots = allow_screenshots
        self.capture_screenshot = capture_screenshot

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
        document = await self._document(product_url, CrawlLevel.PERSONALIZATION)
        detected = _detect_static_provider(document)
        if detected is not None and detected[0] == "teeinblue":
            campaign_url = extract_teeinblue_campaign_url(document)
            if campaign_url is not None:
                campaign_result = await self.fetcher.fetch(
                    campaign_url, level=CrawlLevel.PERSONALIZATION, resource="page"
                )
                schema_json = parse_teeinblue_campaign(
                    campaign_result.content,
                    campaign_url,
                    self.context,
                    campaign_result.fetched_at,
                )
                if self.browser_runner is not None and not schema_json.has_photo_upload:

                    async def _hybrid(session: BrowserPageSession) -> PersonalizationResult:
                        try:
                            async with asyncio.timeout(budget.timeout_seconds):
                                return await resolve_labels(
                                    session, schema_json, budget, self.context
                                )
                        except TimeoutError:
                            schema_json.coverage = Coverage.PARTIAL
                            schema_json.unexplored_paths.append(
                                "Hybrid label resolution time budget exhausted"
                            )
                            return schema_json

                    return await self.browser_runner.run(
                        normalize_url(product_url),
                        _hybrid,
                        timeout_ms=min(45_000.0, budget.timeout_seconds * 1000),
                    )
                return schema_json

        if self.browser_runner is not None:
            target = normalize_url(product_url)

            async def _run(session: BrowserPageSession) -> PersonalizationResult:
                observed = await extract_dynamic_personalization(
                    session,
                    self.context,
                    budget,
                    store=self.store,
                    capture_screenshot=self.capture_screenshot,
                )
                return PersonalizationResult.model_validate(
                    clean_schema(observed).model_dump()
                    | {"evidence": observed.evidence, "captured_at": observed.captured_at}
                )

            return await self.browser_runner.run(
                target,
                _run,
                allow_screenshots=self.allow_screenshots,
                timeout_ms=min(45_000.0, budget.timeout_seconds * 1000.0),
            )

        # Static presence fallback when no browser runner is configured.
        schema = personalization(document, attach_evidence=True)
        return PersonalizationResult(
            **schema.model_dump(),
            evidence=document.evidence,
            captured_at=document.result.fetched_at,
        )
