"""Direct database factories; API tests never seed through the crawler pipeline."""

from datetime import UTC, datetime
from uuid import uuid4

from app.models import (
    Collection,
    CrawlJob,
    CrawlRun,
    MarketProduct,
    PersonalizationConfig,
    ProductCollection,
    ProductImage,
    ProductSnapshot,
    ProductSpec,
    ProductVariant,
    Source,
    SourceEvidence,
)
from app.schemas.enums import Coverage, DataOrigin, EvidenceMethod, JobType
from app.schemas.extraction import MarketContext, context_key

NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)


class Factory:
    def __init__(self, session):
        self.session = session

    def add(self, model, defaults, changes):
        item = model(**(defaults | changes))
        self.session.add(item)
        self.session.flush()
        return item

    def source(self, **changes):
        return self.add(
            Source,
            {"domain": f"{uuid4().hex}.invalid", "config": {"selector_version": "fixture-v1"}},
            changes,
        )

    def product(self, source, **changes):
        url = f"https://{source.domain}/products/{uuid4().hex}"
        return self.add(
            MarketProduct,
            {
                "source_id": source.id,
                "source_url": url,
                "canonical_url": url,
                "title": "Fixture product",
                "data_origin": DataOrigin.FIXTURE,
                "first_seen_at": NOW,
                "last_seen_at": NOW,
            },
            changes,
        )

    def collection(self, source, **changes):
        return self.add(
            Collection,
            {
                "source_id": source.id,
                "canonical_url": f"https://{source.domain}/collections/{uuid4().hex}",
                "title": "Fixture collection",
                "data_origin": DataOrigin.FIXTURE,
                "first_seen_at": NOW,
                "last_seen_at": NOW,
            },
            changes,
        )

    def membership(self, product, collection):
        return self.add(
            ProductCollection, {"product_id": product.id, "collection_id": collection.id}, {}
        )

    def run(self, source, **changes):
        return self.add(
            CrawlRun,
            {
                "source_id": source.id,
                "mode": "fixture",
                "fixture_set": "pawfecthouse",
                "data_origin": DataOrigin.FIXTURE,
                "levels": ["discovery", "detail"],
                "created_at": NOW,
            },
            changes,
        )

    def job(self, run, **changes):
        return self.add(
            CrawlJob,
            {
                "run_id": run.id,
                "job_type": JobType.EXTRACT_PRODUCT,
                "target_url": "https://fixture.invalid/products/item",
                "dedup_key": uuid4().hex,
                "created_at": NOW,
                "available_at": NOW,
                "updated_at": NOW,
            },
            changes,
        )

    def snapshot(self, product, run, **changes):
        context = changes.pop(
            "market_context", {"country": "US", "locale": "en-us", "currency": "USD"}
        )
        return self.add(
            ProductSnapshot,
            {
                "product_id": product.id,
                "crawl_run_id": run.id,
                "market_context": context,
                "context_key": context_key(MarketContext(**context)),
                "currency": context.get("currency"),
                "captured_at": NOW,
            },
            changes,
        )

    def spec(self, product, **changes):
        return self.add(
            ProductSpec,
            {
                "product_id": product.id,
                "product_type": "ornament",
                "material": "ceramic",
                "shape": "circle",
            },
            changes,
        )

    def variant(self, product, **changes):
        return self.add(
            ProductVariant, {"product_id": product.id, "variant_key": uuid4().hex}, changes
        )

    def image(self, product, **changes):
        return self.add(
            ProductImage,
            {
                "product_id": product.id,
                "source_url": f"https://fixture.invalid/{uuid4().hex}.png",
                "captured_at": NOW,
            },
            changes,
        )

    def personalization(self, product, **changes):
        return self.add(
            PersonalizationConfig,
            {
                "product_id": product.id,
                "version": 1,
                "schema": {"has_personalization": True},
                "coverage": Coverage.PARTIAL,
                "content_hash": uuid4().hex * 2,
                "captured_at": NOW,
            },
            changes,
        )

    def evidence(self, product, run, **changes):
        return self.add(
            SourceEvidence,
            {
                "source_id": product.source_id,
                "product_id": product.id,
                "crawl_run_id": run.id,
                "url": product.source_url,
                "method": EvidenceMethod.FIXTURE,
                "parser_version": "fixture-v1",
                "data_origin": product.data_origin,
                "captured_at": NOW,
            },
            changes,
        )
