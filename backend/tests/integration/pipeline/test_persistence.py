from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.settings import Settings
from app.crawlers.base.access import SourcePolicy
from app.crawlers.base.context import ExtractionContext
from app.crawlers.base.fetcher import FetchResult
from app.models import (
    CollectionObservation,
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
from app.repositories.catalog import CatalogRepository, IdentityConflict
from app.schemas.api import CrawlLimits
from app.schemas.enums import Coverage, CrawlLevel, DataOrigin, EvidenceMethod, ExtractionStatus
from app.schemas.extraction import (
    DiscoveredProduct,
    ExtractedProduct,
    ExtractedVariant,
    ImageMeta,
    MarketContext,
    MarketSignals,
    PersonalizationField,
    PersonalizationSchema,
    PhysicalSpec,
)
from app.storage import LocalObjectStore

NOW = datetime(2026, 1, 2, tzinfo=UTC)


@pytest.fixture
def catalog(db_session):
    source = Source(domain=f"{uuid4()}.example", config={})
    db_session.add(source)
    db_session.flush()
    run = CrawlRun(
        source_id=source.id,
        mode="fixture",
        fixture_set="tiny",
        levels=["discovery", "detail"],
        data_origin=DataOrigin.FIXTURE,
        limits=CrawlLimits().model_dump(mode="json"),
    )
    db_session.add(run)
    db_session.flush()
    return CatalogRepository(db_session), source, run


def discovery(url="https://fake.example/product/1", external_id="1", **kwargs):
    return DiscoveredProduct(
        source_url=url,
        external_product_id=external_id,
        title="Same title",
        captured_at=NOW,
        data_origin=DataOrigin.FIXTURE,
        **kwargs,
    )


def detail(run, **kwargs):
    values = dict(
        source_url="https://fake.example/product/1",
        canonical_url="https://fake.example/product/1",
        external_product_id="1",
        title="Observed",
        description_text="Description",
        data_origin=run.data_origin,
        parser_version="test",
        selector_version="unverified",
        extraction_status=ExtractionStatus.COMPLETE,
        market_signals=MarketSignals(price=Decimal("9.99"), currency="USD", captured_at=NOW),
    )
    values.update(kwargs)
    return ExtractedProduct(**values)


def test_identity_memberships_observations_and_context(catalog, db_session):
    repo, source, run = catalog
    first = repo.collection(run, "https://fake.example/a")
    second = repo.collection(run, "https://fake.example/b")
    p1, created, inserted = repo.discovery(
        run, first, discovery("https://fake.example/product/1?utm_source=ignored")
    )
    assert created and inserted
    p2, created, inserted = repo.discovery(run, second, discovery())
    assert p1.id == p2.id and not created and inserted
    repo.discovery(run, second, discovery())
    repo.discovery(run, second, discovery("https://fake.example/product/2", "2"))
    assert db_session.scalar(select(func.count()).select_from(MarketProduct)) == 2
    assert db_session.scalar(select(func.count()).select_from(ProductCollection)) == 3
    observations = list(db_session.scalars(select(CollectionObservation)))
    assert len(observations) == 3
    assert all(
        item.page == 1 and item.context_key == MarketContext().context_key()
        for item in observations
    )


def test_conflicting_id_url_flags_both_and_keeps_identity(catalog, db_session):
    repo, _, run = catalog
    c = repo.collection(run, "https://fake.example/a")
    a, *_ = repo.discovery(run, c, discovery())
    b, *_ = repo.discovery(run, c, discovery("https://fake.example/product/2", "2"))
    with pytest.raises(IdentityConflict):
        repo.discovery(run, c, discovery("https://fake.example/product/2", "1"))
    assert a.merge_conflict and b.merge_conflict
    assert a.external_product_id == "1" and b.external_product_id == "2"
    assert any(item["code"] == "identity_conflict" for item in a.field_diagnostics)


def test_changed_external_id_on_same_url_is_conflict(catalog):
    repo, _, run = catalog
    c = repo.collection(run, "https://fake.example/a")
    p, *_ = repo.discovery(run, c, discovery())
    with pytest.raises(IdentityConflict):
        repo.discovery(run, c, discovery(external_id="other"))
    assert p.merge_conflict and p.external_product_id == "1"


def test_partial_null_does_not_erase_and_snapshot_retries(catalog, db_session):
    repo, _, run = catalog
    product = repo.detail(run, detail(run), captured_at=NOW)
    first_seen = product.first_seen_at
    repo.detail(
        run,
        detail(
            run,
            title=None,
            description_text=None,
            extraction_status=ExtractionStatus.PARTIAL,
            market_signals=MarketSignals(captured_at=NOW + timedelta(seconds=1)),
        ),
        captured_at=NOW + timedelta(seconds=1),
    )
    assert product.title == "Observed" and product.description_text == "Description"
    assert product.first_seen_at == first_seen and product.last_seen_at > first_seen
    assert product.extraction_status == ExtractionStatus.COMPLETE
    assert any(item["code"] == "null_preserved" for item in product.field_diagnostics)
    assert db_session.scalar(select(func.count()).select_from(ProductSnapshot)) == 1
    assert db_session.scalars(select(ProductSnapshot)).one().price == Decimal("9.99")
    next_run = CrawlRun(
        source_id=run.source_id, mode="fixture", data_origin=run.data_origin, levels=["detail"]
    )
    db_session.add(next_run)
    db_session.flush()
    repo.detail(next_run, detail(next_run), captured_at=NOW + timedelta(days=1))
    assert db_session.scalar(select(func.count()).select_from(ProductSnapshot)) == 2


def test_evidence_ids_preserved_before_images(catalog, db_session):
    repo, source, run = catalog
    context = ExtractionContext(source.id, run.id, run.data_origin, "test", "unverified")
    evidence = context.new_evidence(
        url="https://fake.example/product/1",
        captured_at=NOW,
        method=EvidenceMethod.FIXTURE,
        field_path="images[0]",
        raw_excerpt="x" * 100,
    )
    output = detail(
        run,
        evidence=[evidence],
        images=[ImageMeta(source_url="https://fake.example/image.png", evidence_id=evidence.id)],
    )
    product = repo.detail(run, output, captured_at=NOW, excerpt_limit=20)
    repo.detail(run, output, captured_at=NOW)
    saved = db_session.get(SourceEvidence, evidence.id)
    assert saved.product_id == product.id and saved.raw_excerpt == "x" * 20
    assert db_session.scalars(select(ProductImage)).one().evidence_id == evidence.id


def test_personalization_versions_only_content_changes(catalog, db_session):
    repo, _, run = catalog
    product = repo.detail(run, detail(run), captured_at=NOW)
    schema = PersonalizationSchema(
        has_personalization=True,
        coverage=Coverage.PARTIAL,
        fields=[PersonalizationField(key="name", type="text", max_length=12)],
    )
    first = repo.personalization(product, schema, captured_at=NOW)
    assert repo.personalization(product, schema, captured_at=NOW).id == first.id
    changed = schema.model_copy(
        update={"fields": [PersonalizationField(key="name", type="text", max_length=20)]}
    )
    assert repo.personalization(product, changed, captured_at=NOW).version == 2
    assert db_session.scalar(select(func.count()).select_from(PersonalizationConfig)) == 2


def test_raw_storage_retention_hash_and_no_headers(catalog, tmp_path):
    repo, source, run = catalog
    source.retention_policy = {"raw_days": 7}
    result = FetchResult(
        200,
        {"cookie": "never persist", "authorization": "never persist"},
        b"synthetic",
        "text/html",
        "https://fake.example/product/1",
        NOW,
    )
    store = LocalObjectStore(tmp_path)
    raw = repo.raw_document(
        run,
        source,
        result,
        store,
        settings=Settings(),
        policy=SourcePolicy(),
        level=CrawlLevel.DETAIL,
    )
    assert raw.data_origin == DataOrigin.FIXTURE
    assert raw.retention_until == NOW + timedelta(days=7)
    assert store.get(raw.storage_key) == b"synthetic"
    assert (
        raw.id
        == repo.raw_document(
            run,
            source,
            result,
            store,
            settings=Settings(),
            policy=SourcePolicy(),
            level=CrawlLevel.DETAIL,
        ).id
    )
    assert "cookie" not in str(raw.retention_metadata)
    run.mode = "live"
    assert (
        repo.raw_document(
            run,
            source,
            result,
            store,
            settings=Settings(),
            policy=SourcePolicy(),
            level=CrawlLevel.DETAIL,
        )
        is None
    )


def test_variants_keep_distinct_identity_and_merge_nulls(catalog, db_session):
    repo, _, run = catalog
    variants = [
        ExtractedVariant(variant_key="adapter-one", price=Decimal("1.00")),
        ExtractedVariant(variant_key="adapter-two", price=Decimal("2.00")),
    ]
    product = repo.detail(run, detail(run, variants=variants), captured_at=NOW)
    repo.detail(
        run, detail(run, variants=[variants[0].model_copy(update={"price": None})]), captured_at=NOW
    )
    rows = list(db_session.scalars(select(ProductVariant).order_by(ProductVariant.variant_key)))
    assert len(rows) == 2 and rows[0].price == Decimal("1.00")
    assert any(
        item["field"] == "price" and item["code"] == "null_preserved"
        for item in product.field_diagnostics
    )


def test_no_physical_value_without_field_evidence(catalog, db_session):
    repo, _, run = catalog
    product = repo.detail(
        run, detail(run, physical_spec=PhysicalSpec(diameter_mm=Decimal("72"))), captured_at=NOW
    )
    assert db_session.scalars(select(ProductSpec)).one().diameter_mm is None
    assert any(item["code"] == "missing_evidence" for item in product.field_diagnostics)


def test_dangling_evidence_rejected(catalog):
    repo, _, run = catalog
    with pytest.raises(ValueError, match="evidence references"):
        repo.detail(
            run,
            detail(run, market_signals=MarketSignals(captured_at=NOW, evidence_ids=[uuid4()])),
            captured_at=NOW,
        )


def test_origin_conflict_is_flagged_without_mixing(catalog, db_session):
    repo, _, run = catalog
    product = repo.detail(run, detail(run), captured_at=NOW)
    other = CrawlRun(
        source_id=run.source_id,
        mode="live",
        levels=["detail"],
        data_origin=DataOrigin.AUTHORIZED_LIVE,
    )
    db_session.add(other)
    db_session.flush()
    with pytest.raises(IdentityConflict):
        repo.detail(other, detail(other), captured_at=NOW)
    assert product.data_origin == DataOrigin.FIXTURE and product.merge_conflict


def test_partial_personalization_preserves_observed_options(catalog):
    repo, _, run = catalog
    product = repo.detail(run, detail(run), captured_at=NOW)
    original = PersonalizationSchema(
        has_personalization=True,
        coverage=Coverage.PARTIAL,
        fields=[PersonalizationField(key="name", type="text", options=["one"], max_length=12)],
    )
    first = repo.personalization(product, original, captured_at=NOW)
    partial = PersonalizationSchema(
        coverage=Coverage.PARTIAL, fields=[PersonalizationField(key="name", type="text")]
    )
    preserved = repo.personalization(product, partial, captured_at=NOW)
    assert preserved.id == first.id
    failed = repo.personalization(
        product, PersonalizationSchema(coverage=Coverage.FAILED), captured_at=NOW
    )
    assert failed.id == first.id
