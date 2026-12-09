import json
import logging
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.logging import JsonFormatter, redact, redact_processor
from app.crawlers.base import FetchError, FixtureFetcher, PolicyBlocked
from app.schemas.api import CrawlRunCreate
from app.schemas.extraction import (
    MarketContext,
    MarketSignals,
    PersonalizationField,
    ResearchExport,
    context_key,
)
from app.storage import LocalObjectStore, content_key


async def test_fixture_fetcher_is_offline():
    result = await FixtureFetcher("foundation").fetch("https://source.example/product")
    assert result.status == 200
    assert b"Offline foundation fixture" in result.content
    assert result.fetched_at.isoformat() == "2026-01-01T00:00:00+00:00"
    with pytest.raises(FetchError):
        await FixtureFetcher("foundation").fetch("https://unmapped.example/")


@pytest.mark.parametrize("name", ["../escape", "foo/bar", "C:\\secret", ""])
def test_fixture_set_traversal_rejected(name):
    with pytest.raises(PolicyBlocked):
        FixtureFetcher(name)


async def test_fixture_manifest_file_traversal_rejected(tmp_path):
    root = tmp_path / "bad"
    root.mkdir()
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "data_origin": "fixture",
                "urls": {
                    "https://fixture.example": {"file": "../secret", "content_type": "text/html"}
                },
            }
        )
    )
    with pytest.raises(PolicyBlocked):
        await FixtureFetcher("bad", fixtures_root=tmp_path).fetch("https://fixture.example")


def test_context_key_is_canonical_and_preserves_variant_case():
    first = MarketContext(country="vn", locale="vi_VN", currency="vnd", variant="Size_A")
    second = MarketContext(currency="VND", variant="Size_A", country="VN", locale="vi-vn")
    assert context_key(first) == context_key(second)
    assert context_key(MarketContext()) == '["unknown","unknown","unknown","unknown"]'
    assert context_key(first) != context_key(first.model_copy(update={"variant": "size_a"}))
    assert context_key(MarketContext(country="x|y", locale="z")) != context_key(
        MarketContext(country="x", locale="y|z")
    )


def test_research_export_example_validates():
    example = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "research_export.json").read_text()
    )
    exported = ResearchExport.model_validate(example)
    assert exported.schema_version == "1.0"
    assert exported.ai_analysis is None and exported.supplier_matches == []
    assert exported.physical_spec.diameter_mm is None
    assert exported.model_dump(mode="json")["market_snapshot"] is None
    with pytest.raises(ValidationError):
        ResearchExport.model_validate({**example, "supplier_matches": ["fabricated"]})


def test_money_serializes_as_decimal_string_and_null_is_explicit():
    data = MarketSignals(price=Decimal("22.99"), review_count=0).model_dump(mode="json")
    assert data["price"] == "22.99"
    assert data["review_count"] == 0
    assert data["compare_at_price"] is None
    assert (
        MarketSignals.model_json_schema(mode="serialization")["properties"]["price"]["anyOf"][0][
            "type"
        ]
        == "string"
    )


def test_option_unknown_vs_observed_empty():
    assert PersonalizationField(key="quote", type="select").options is None
    assert (
        PersonalizationField(
            key="quote", type="select", options=[], options_status="complete"
        ).options
        == []
    )


def test_fixture_run_requires_fixture_set_and_live_rejects_it():
    with pytest.raises(ValidationError):
        CrawlRunCreate(source_id=uuid4())
    with pytest.raises(ValidationError):
        CrawlRunCreate(source_id=uuid4(), mode="live", fixture_set="foundation")


def test_object_store_roundtrip_and_hash(tmp_path):
    store = LocalObjectStore(tmp_path)
    data = b"synthetic document"
    key = content_key(data)
    assert key == content_key(data)
    assert not store.exists(key)
    store.put(key, data)
    assert store.exists(key)
    assert store.get(key) == data
    store.delete(key)
    assert not store.exists(key)
    with pytest.raises(FileNotFoundError, match="^object unavailable$"):
        store.get(key)


@pytest.mark.parametrize("key", ["../outside", "/absolute", "C:/secret", "..\\outside", ""])
def test_object_store_path_traversal_rejected(tmp_path, key):
    with pytest.raises(ValueError, match="invalid object key"):
        LocalObjectStore(tmp_path).put(key, b"x")


def test_logs_redact_nested_credentials_query_and_headers():
    event = {
        "authorization": "Bearer secret-auth",
        "headers": {"Cookie": "session=secret-cookie"},
        "url": "https://name:secret-pass@source.example/x?token=secret-query&locale=vi#secret-fragment",
        "event": "Bearer secret-event",
        "password": "secret-password",
    }
    encoded = json.dumps(redact_processor(None, "info", event))
    assert "secret-" not in encoded
    assert "locale=vi" in encoded
    assert "secret" not in str(redact("token=private-token"))


def test_stdlib_logs_are_json_and_redact_database_credentials():
    record = logging.LogRecord(
        "test",
        logging.ERROR,
        "",
        0,
        "database postgresql+psycopg://user:private-password@localhost/pod?token=private-token",
        (),
        None,
    )
    output = JsonFormatter().format(record)
    assert "private-" not in output
    assert json.loads(output)["level"] == "error"
