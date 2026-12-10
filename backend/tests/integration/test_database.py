import json
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from conftest import migration_config
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.cli import seed
from app.crawlers.base import ExtractionContext, FixtureFetcher
from app.models import (
    Base,
    Collection,
    CollectionObservation,
    CrawlRun,
    MarketProduct,
    ProductImage,
    ProductSnapshot,
    ProductSpec,
    Source,
    SourceEvidence,
)
from app.schemas.enums import AccessStatus, DataOrigin, EvidenceMethod
from app.schemas.extraction import EvidenceItem, MarketContext, SalesSignal, context_key

pytestmark = pytest.mark.database


def test_migration_upgrade_downgrade_upgrade(database_url, db_engine):
    db_engine.dispose()
    config = migration_config(database_url)
    command.downgrade(config, "base")
    assert "sources" not in inspect(db_engine).get_table_names()
    command.upgrade(config, "head")
    assert set(Base.metadata.tables).issubset(inspect(db_engine).get_table_names())
    original_tables = {
        "crawl_jobs",
        "image_generations",
        "market_products",
        "product_collections",
        "product_snapshots",
        "product_images",
        "product_variants",
        "source_evidence",
        "sources",
        "crawl_runs",
        "product_specs",
        "source_permission_audit",
        "collection_observations",
        "personalization_configs",
        "collections",
        "raw_documents",
    }
    assert original_tables.issubset(Base.metadata.tables)
    new_tables = {
        "app_settings",
        "supplier_sync_runs",
        "artwork_plans",
        "artwork_tasks",
        "artwork_task_attempts",
        "artwork_assets",
        "artwork_qa_runs",
        "artwork_packages",
        "layra_receipts",
        "provider_quota_reservations",
    }
    assert new_tables.issubset(Base.metadata.tables)
    assert len(Base.metadata.tables) == 47


def test_seed_is_idempotent_and_ready_for_live(db_session):
    seed(db_session)
    seed(db_session)
    db_session.flush()
    assert db_session.scalar(select(func.count()).select_from(Source)) == 1
    source = db_session.scalar(select(Source))
    assert source.access_status == AccessStatus.APPROVED
    assert source.rate_limit == {"requests_per_second": 0.5, "max_requests_per_run": 1000}
    assert len(source.config["seed_collection_urls"]) == 5
    db_session.commit()  # outer rollback still isolates the next test


def test_seed_merges_missing_hosts_into_existing_source(db_session):
    db_session.add(
        Source(
            domain="pawfecthouse.com",
            config={
                "seed_collection_urls": ["https://pawfecthouse.com/collections/custom"],
                "allowed_hosts": ["pawfecthouse.com"],
                "image_cdn_hosts": [],
            },
        )
    )
    db_session.flush()
    seed(db_session)
    seed(db_session)
    db_session.flush()
    source = db_session.scalar(select(Source))
    db_session.refresh(source)
    assert source.config["seed_collection_urls"] == ["https://pawfecthouse.com/collections/custom"]
    assert source.config["allowed_hosts"] == [
        "pawfecthouse.com",
        "www.pawfecthouse.com",
        "api.teeinblue.com",
    ]
    assert source.config["image_cdn_hosts"] == [
        "cdn.shopify.com",
        "pawfecthouse.com",
        "cdn.teeinblue.com",
    ]


def test_partial_external_id_unique_and_null_allowed(db_session):
    source = Source(domain="fixture.example")
    db_session.add(source)
    db_session.flush()
    for path, external in [("a", None), ("b", None), ("c", "external")]:
        db_session.add(
            MarketProduct(
                source_id=source.id,
                canonical_url=f"https://fixture.example/{path}",
                source_url=f"https://fixture.example/{path}",
                external_product_id=external,
                data_origin=DataOrigin.FIXTURE,
            )
        )
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            MarketProduct(
                source_id=source.id,
                canonical_url="https://fixture.example/d",
                source_url="https://fixture.example/d",
                external_product_id="external",
                data_origin=DataOrigin.FIXTURE,
            )
        )
        db_session.flush()
    assert db_session.scalar(select(func.count()).select_from(MarketProduct)) == 3


def test_snapshot_unique_per_run_and_context_and_history_retained(db_session):
    source = Source(domain="snapshots.example")
    db_session.add(source)
    db_session.flush()
    product = MarketProduct(
        source_id=source.id,
        canonical_url="https://snapshots.example/p",
        source_url="https://snapshots.example/p",
        data_origin=DataOrigin.FIXTURE,
    )
    runs = [
        CrawlRun(
            source_id=source.id,
            levels=["detail"],
            mode="fixture",
            fixture_set="foundation",
            data_origin=DataOrigin.FIXTURE,
        )
        for _ in range(2)
    ]
    db_session.add_all([product, *runs])
    db_session.flush()
    key = context_key(MarketContext())
    for run in runs:
        db_session.add(ProductSnapshot(product_id=product.id, crawl_run_id=run.id, context_key=key))
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ProductSnapshot(product_id=product.id, crawl_run_id=runs[0].id, context_key=key)
        )
        db_session.flush()
    assert db_session.scalar(select(func.count()).select_from(ProductSnapshot)) == 2


def test_invalid_enum_is_rejected_by_database(db_session):
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(
            text(
                "INSERT INTO sources (id, domain, config, access_status, permission_scope, created_at, updated_at) VALUES (gen_random_uuid(), 'bad.example', '{}', 'invalid', '{}', now(), now())"
            )
        )


@pytest.fixture
def discovery_records(db_session):
    source = Source(domain="discovery.example")
    db_session.add(source)
    db_session.flush()
    product = MarketProduct(
        source_id=source.id,
        canonical_url="https://discovery.example/p",
        source_url="https://discovery.example/p",
        data_origin=DataOrigin.FIXTURE,
    )
    collection = Collection(
        source_id=source.id,
        canonical_url="https://discovery.example/c",
        data_origin=DataOrigin.FIXTURE,
    )
    runs = [
        CrawlRun(
            source_id=source.id,
            levels=["discovery", "detail"],
            mode="fixture",
            fixture_set="foundation",
            data_origin=DataOrigin.FIXTURE,
        )
        for _ in range(2)
    ]
    db_session.add_all([product, collection, *runs])
    db_session.flush()
    return source, product, collection, runs


def test_observation_retry_key_default_page_and_context(db_session, discovery_records):
    _, product, collection, runs = discovery_records
    key = context_key(MarketContext(country="vn", currency="vnd"))
    values = dict(
        product_id=product.id, collection_id=collection.id, crawl_run_id=runs[0].id, context_key=key
    )
    first = CollectionObservation(**values)
    db_session.add(first)
    db_session.flush()
    assert first.page == 1 and first.context_key == key
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(CollectionObservation(**values))
        db_session.flush()
    db_session.add(CollectionObservation(**values, page=2))
    db_session.flush()

    # Use raw SQL to exercise the DB-side default, bypassing SQLAlchemy's Python default.
    result = db_session.execute(
        text(
            "INSERT INTO collection_observations "
            "(id, product_id, collection_id, crawl_run_id, context_key, market_context, badges, captured_at) "
            "VALUES (gen_random_uuid(), :product, :collection, :run, :context, '{}', '[]', now()) "
            "RETURNING page"
        ),
        dict(product=product.id, collection=collection.id, run=runs[1].id, context=key),
    )
    assert result.scalar_one() == 1
    assert db_session.scalar(select(func.count()).select_from(CollectionObservation)) == 3
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(CollectionObservation(**{**values, "crawl_run_id": runs[1].id}))
        db_session.flush()


@pytest.mark.parametrize("column", ["page", "context_key"])
def test_observation_page_and_context_are_not_nullable(db_session, discovery_records, column):
    _, product, collection, runs = discovery_records
    values = dict(
        product_id=product.id,
        collection_id=collection.id,
        crawl_run_id=runs[0].id,
        context_key=context_key(MarketContext()),
        page=1,
    )
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(
            CollectionObservation.__table__.insert().values(**{**values, column: None})
        )


def test_adapter_evidence_ids_survive_persistence_and_field_filter(db_session, discovery_records):
    source, product, _, runs = discovery_records
    context = ExtractionContext(
        source.id, runs[0].id, DataOrigin.FIXTURE, "parser-1", "selectors-1"
    )
    items = [
        context.new_evidence(
            url=product.source_url,
            captured_at=datetime.now(UTC),
            method=EvidenceMethod.FIXTURE,
            field_path=path,
        )
        for path in [
            "physical_spec.diameter_mm",
            "market_signals.sales_signals[0]",
            "images[0]",
            None,
        ]
    ]
    for item in items:
        db_session.add(SourceEvidence(**{**item.model_dump(), "product_id": product.id}))
    db_session.flush()
    signal = SalesSignal(type="sold", raw_text="10 sold", evidence_id=items[1].id)
    db_session.add_all(
        [
            ProductSpec(
                product_id=product.id,
                field_evidence={
                    "diameter_mm": {"observation": "observed", "evidence_ids": [str(items[0].id)]},
                },
            ),
            ProductSnapshot(
                product_id=product.id,
                crawl_run_id=runs[0].id,
                context_key=context_key(MarketContext()),
                evidence_ids=[str(items[1].id)],
                sales_signals=[signal.model_dump(mode="json")],
            ),
            ProductImage(
                product_id=product.id,
                source_url="https://discovery.example/image",
                evidence_id=items[2].id,
            ),
        ]
    )
    db_session.flush()
    db_session.expire_all()
    found = db_session.scalars(
        select(SourceEvidence).where(
            SourceEvidence.product_id == product.id,
            SourceEvidence.field_path == "physical_spec.diameter_mm",
        )
    ).all()
    assert [EvidenceItem.model_validate(row).id for row in found] == [items[0].id]
    assert db_session.scalar(select(ProductSpec)).field_evidence["diameter_mm"]["evidence_ids"] == [
        str(items[0].id)
    ]
    assert db_session.scalar(select(ProductSnapshot)).sales_signals[0]["evidence_id"] == str(
        items[1].id
    )
    assert db_session.scalar(select(ProductImage)).evidence_id == items[2].id
    assert db_session.scalar(select(func.count()).select_from(SourceEvidence)) == 4


async def test_fixture_runs_keep_distinct_capture_times_and_latest_snapshot(
    db_session,
    discovery_records,
    tmp_path,
):
    _, product, _, runs = discovery_records
    fixture = tmp_path / "timed"
    fixture.mkdir()
    (fixture / "product.html").write_text("synthetic fixture")
    (fixture / "manifest.json").write_text(
        json.dumps(
            {
                "data_origin": "fixture",
                "urls": {
                    product.source_url: {
                        "file": "product.html",
                        "content_type": "text/html",
                    }
                },
            }
        )
    )
    first = datetime(2026, 12, 9, tzinfo=UTC)
    times = iter([first, first + timedelta(seconds=1)])
    fetcher = FixtureFetcher("timed", fixtures_root=tmp_path, clock=lambda: next(times))
    for run in runs:
        result = await fetcher.fetch(product.source_url)
        db_session.add(
            ProductSnapshot(
                product_id=product.id,
                crawl_run_id=run.id,
                context_key=context_key(MarketContext()),
                captured_at=result.fetched_at,
            )
        )
    db_session.flush()
    snapshots = db_session.scalars(
        select(ProductSnapshot)
        .where(
            ProductSnapshot.product_id == product.id,
        )
        .order_by(ProductSnapshot.captured_at.desc(), ProductSnapshot.id.desc())
    ).all()
    assert [snapshot.crawl_run_id for snapshot in snapshots] == [runs[1].id, runs[0].id]
    assert snapshots[0].captured_at > snapshots[1].captured_at
