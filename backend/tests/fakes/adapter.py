import json
from decimal import Decimal

from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import Fetcher
from app.schemas.enums import (
    Coverage,
    CrawlLevel,
    EvidenceMethod,
    ExtractionStatus,
    ImageRole,
    Material,
)
from app.schemas.extraction import (
    DeepCrawlBudget,
    DiscoveredProduct,
    DiscoveryPage,
    ExtractedProduct,
    ExtractedVariant,
    FieldEvidence,
    ImageMeta,
    MarketSignals,
    PersonalizationField,
    PersonalizationSchema,
    PhysicalSpec,
    SalesSignal,
)


class FakeAdapter:
    """Hand-built contract outputs selected by a tiny local fixture document."""

    def __init__(self, fetcher: Fetcher, context: ExtractionContext) -> None:
        self.fetcher = fetcher
        self.context = context

    async def discover(self, collection_url: str, cursor: str | None) -> DiscoveryPage:
        result = await self.fetcher.fetch(cursor or collection_url, level=CrawlLevel.DISCOVERY)
        payload = json.loads(result.content)
        products = []
        for index, entry in enumerate(payload.get("products", [])):
            evidence = self.context.new_evidence(
                url=result.final_url,
                captured_at=result.fetched_at,
                method=EvidenceMethod.FIXTURE,
                field_path="title",
                raw_excerpt="synthetic product",
            )
            products.append(
                DiscoveredProduct(
                    source_url=entry["url"],
                    external_product_id=entry.get("id"),
                    title=entry.get("title", "Synthetic product"),
                    position=index + 1,
                    captured_at=result.fetched_at,
                    evidence=[evidence],
                    data_origin=self.context.data_origin,
                )
            )
        return DiscoveryPage(
            collection_url=collection_url,
            products=products,
            next_cursor=payload.get("next"),
            parser_version="fake-1",
            selector_version="unverified",
            data_origin=self.context.data_origin,
        )

    async def extract_product(self, product_url: str) -> ExtractedProduct:
        result = await self.fetcher.fetch(product_url)
        payload = json.loads(result.content)
        evidence = self.context.new_evidence(
            url=product_url,
            captured_at=result.fetched_at,
            method=EvidenceMethod.FIXTURE,
            field_path="market_signals.price",
            raw_excerpt="synthetic detail",
        )
        partial = payload.get("partial", False)
        return ExtractedProduct(
            source_url=product_url,
            canonical_url=payload.get("canonical", product_url),
            external_product_id=payload.get("id"),
            title=None if partial else "Synthetic detail",
            description_text=None if partial else "Observed synthetic description",
            market_signals=MarketSignals(
                price=None if partial else Decimal("12.50"),
                currency="USD",
                available=True,
                captured_at=result.fetched_at,
                evidence_ids=[evidence.id],
                sales_signals=[
                    SalesSignal(
                        type="displayed_claim",
                        raw_text="5+ claimed",
                        lower_bound=5,
                        evidence_id=evidence.id,
                    )
                ],
            ),
            variants=[
                ExtractedVariant(
                    external_variant_id="v1",
                    variant_key="v1",
                    options={"size": "small"},
                    price=Decimal("12.50"),
                    evidence_ids=[evidence.id],
                )
            ],
            images=[
                ImageMeta(
                    source_url="https://fake.example/image.png",
                    image_role=ImageRole.HERO,
                    captured_at=result.fetched_at,
                    evidence_id=evidence.id,
                )
            ],
            physical_spec=PhysicalSpec(
                material=Material.CERAMIC,
                diameter_mm=Decimal("72"),
                field_evidence={
                    "material": FieldEvidence(
                        evidence_ids=[evidence.id], observation="observed", raw_value="ceramic"
                    ),
                    "diameter_mm": FieldEvidence(
                        evidence_ids=[evidence.id], observation="observed", raw_value="72 mm"
                    ),
                },
            ),
            evidence=[evidence],
            extraction_status=ExtractionStatus.PARTIAL if partial else ExtractionStatus.COMPLETE,
            data_origin=self.context.data_origin,
            parser_version="fake-1",
            selector_version="unverified",
        )

    async def extract_personalization(
        self, product_url: str, budget: DeepCrawlBudget
    ) -> PersonalizationSchema:
        await self.fetcher.fetch(product_url, level=CrawlLevel.PERSONALIZATION)
        return PersonalizationSchema(
            has_personalization=True,
            coverage=Coverage.COMPLETE_FOR_OBSERVED_SCOPE,
            fields=[PersonalizationField(key="name", type="text", max_length=12)],
        )
