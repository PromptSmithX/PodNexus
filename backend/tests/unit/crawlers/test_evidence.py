from datetime import UTC, datetime
from uuid import UUID

import pytest


def referenced_ids(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "evidence_ids":
                yield from item
            elif key == "evidence_id" and item is not None:
                yield item
            elif key != "evidence":
                yield from referenced_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from referenced_ids(item)


@pytest.mark.parametrize(
    "handle",
    ["best-friends-ceramic-ornament", "family-with-pets-2026", "euro-ornament", "minimal-ornament"],
)
async def test_all_references_resolve_and_paths_are_set(adapter, context, handle):
    product = await adapter.extract_product(f"https://pawfecthouse.com/products/{handle}")
    ids = {e.id for e in product.evidence}
    assert ids and len(ids) == len(product.evidence)
    assert set(referenced_ids(product.model_dump())) <= ids
    for e in product.evidence:
        assert isinstance(e.id, UUID)
        assert e.field_path
        assert e.source_id == context.source_id and e.crawl_run_id == context.crawl_run_id
        assert e.data_origin == "fixture" and e.parser_version == "0.1.0"
        assert e.captured_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
        assert e.selector_or_json_path and len(e.raw_excerpt or "") <= 2000
    fields = {e.field_path for e in product.evidence}
    assert {"canonical_url", "source_url", "handle", "title"} <= fields
    if product.images:
        assert "images[0]" in fields
    if product.has_personalization:
        assert {"has_personalization", "personalization.has_personalization"} <= fields


def test_excerpt_bounded(document):
    doc = document("")
    evidence_id = doc.add_evidence("description_text", "x" * 4000, "test")
    assert doc.evidence[0].id == evidence_id
    assert len(doc.evidence[0].raw_excerpt) == 2000


async def test_discovery_evidence_capture_and_paths(adapter):
    page = await adapter.discover("https://pawfecthouse.com/collections/friendship-gifts", None)
    for product in page.products:
        assert product.evidence
        assert all(e.field_path and e.captured_at == product.captured_at for e in product.evidence)
        assert {"source_url", "canonical_url", "position", "title"} <= {
            e.field_path for e in product.evidence
        }
        assert not any(e.field_path.startswith("products[") for e in product.evidence)


async def test_spec_evidence_preserves_source_method(adapter):
    product = await adapter.extract_product(
        "https://pawfecthouse.com/products/best-friends-ceramic-ornament"
    )
    evidence_by_id = {e.id: e for e in product.evidence}
    material_id = product.physical_spec.field_evidence["material"].evidence_ids[0]
    diameter_id = product.physical_spec.field_evidence["diameter_mm"].evidence_ids[0]
    assert evidence_by_id[material_id].method == "json_ld"
    assert evidence_by_id[diameter_id].method == "derived_rule"
    assert evidence_by_id[material_id].selector_or_json_path.endswith(".description")


async def test_captured_time_advances_with_injected_fetch_clock(context):
    from datetime import timedelta

    from app.crawlers.base.fixture import FixtureFetcher
    from app.crawlers.sources.pawfecthouse.adapter import Adapter

    first = datetime(2026, 1, 1, tzinfo=UTC)
    second = first + timedelta(days=1)
    times = iter([first, second])
    adapter = Adapter(FixtureFetcher("pawfecthouse", clock=lambda: next(times)), context)
    a = await adapter.extract_product("https://pawfecthouse.com/products/family-with-pets-2026")
    b = await adapter.extract_product("https://pawfecthouse.com/products/family-with-pets-2026")
    assert a.market_signals.captured_at == first
    assert b.market_signals.captured_at == second
    assert all(e.captured_at == second for e in b.evidence)
    assert all(i.captured_at == second for i in b.images)
