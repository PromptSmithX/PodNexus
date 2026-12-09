import pytest
from alembic import command
from conftest import migration_config
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.cli import seed
from app.models import Base, CrawlRun, MarketProduct, ProductSnapshot, Source
from app.schemas.enums import AccessStatus, DataOrigin
from app.schemas.extraction import MarketContext, context_key

pytestmark = pytest.mark.database


def test_migration_upgrade_downgrade_upgrade(database_url, db_engine):
    db_engine.dispose()
    config = migration_config(database_url)
    command.downgrade(config, "base")
    assert "sources" not in inspect(db_engine).get_table_names()
    command.upgrade(config, "head")
    assert set(Base.metadata.tables).issubset(inspect(db_engine).get_table_names())
    assert len(Base.metadata.tables) == 15


def test_seed_is_idempotent_pending_and_has_no_rate_limit(db_session):
    seed(db_session)
    seed(db_session)
    db_session.flush()
    assert db_session.scalar(select(func.count()).select_from(Source)) == 1
    source = db_session.scalar(select(Source))
    assert source.access_status == AccessStatus.PENDING
    assert source.rate_limit is None
    assert len(source.config["seed_collection_urls"]) == 5
    db_session.commit()  # outer rollback still isolates the next test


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
