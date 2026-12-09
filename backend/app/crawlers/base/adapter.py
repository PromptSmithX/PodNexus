from typing import Protocol

from app.schemas.extraction import (
    DeepCrawlBudget,
    DiscoveryPage,
    ExtractedProduct,
    PersonalizationSchema,
)


class SourceAdapter(Protocol):
    async def discover(self, collection_url: str, cursor: str | None) -> DiscoveryPage: ...
    async def extract_product(self, product_url: str) -> ExtractedProduct: ...
    async def extract_personalization(
        self, product_url: str, budget: DeepCrawlBudget
    ) -> PersonalizationSchema: ...
