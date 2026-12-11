"""Re-parse stored Teeinblue campaign documents with the current parser (no network).

Each latest raw campaign JSON is matched to its product by Shopify product id and
saved as a new personalization config version (unchanged content is a no-op).
"""

import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawlers.base.context import ExtractionContext
from app.crawlers.sources.pawfecthouse.teeinblue import (
    _PRODUCT_ID_PATTERNS,
    parse_teeinblue_campaign,
)
from app.models import CrawlRun, MarketProduct, RawDocument
from app.repositories.catalog import CatalogRepository
from app.storage import ObjectStore

CAMPAIGN = re.compile(r"api\.teeinblue\.com/api/merchant/campaigns/(\d+)\.json")


def _products_for(session: Session, store: ObjectStore, shopify_id: str) -> list[MarketProduct]:
    """Products whose stored product page names this Shopify product id."""
    found: list[MarketProduct] = []
    for product in session.scalars(select(MarketProduct)):
        if product.external_product_id == shopify_id:
            found.append(product)
            continue
        page = session.scalars(
            select(RawDocument)
            .where(RawDocument.url == product.canonical_url)
            .order_by(RawDocument.captured_at.desc())
            .limit(1)
        ).one_or_none()
        if page is None:
            continue
        html = store.get(page.storage_key).decode("utf-8", errors="replace")
        ids = {m.group(1) for p in _PRODUCT_ID_PATTERNS for m in p.finditer(html)}
        if shopify_id in ids:
            found.append(product)
    return found


def reparse(session: Session, store: ObjectStore) -> list[tuple[str, int, int]]:
    docs = session.scalars(
        select(RawDocument)
        .where(RawDocument.url.contains("api.teeinblue.com/api/merchant/campaigns/"))
        .order_by(RawDocument.captured_at.desc())
    )
    done: set[str] = set()
    out: list[tuple[str, int, int]] = []
    repo = CatalogRepository(session)
    for doc in docs:
        match = CAMPAIGN.search(doc.url)
        if not match or match.group(1) in done:
            continue
        done.add(match.group(1))
        run = session.get(CrawlRun, doc.crawl_run_id)
        for product in _products_for(session, store, match.group(1)):
            if run is None or product.source_id != run.source_id:
                continue
            context = ExtractionContext(
                source_id=run.source_id,
                crawl_run_id=run.id,
                data_origin=run.data_origin,
                parser_version="teeinblue-reparse",
                selector_version="stored",
            )
            result = parse_teeinblue_campaign(
                store.get(doc.storage_key), doc.url, context, doc.captured_at or datetime.now(UTC)
            )
            repo.evidence(run, result.evidence, product.id, doc.id)
            config = repo.personalization(product, result, captured_at=doc.captured_at)
            out.append(((product.title or "")[:50], config.version, len(result.fields)))
    return out
