"""Shared PostgreSQL fixture: migrate once, isolate every test with rollback.

Set TEST_DATABASE_URL to a worker-specific pod_test_* database, never the app DB.
Only that test database is created; no database is dropped.
"""

import os
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def forbid_live_http(monkeypatch):
    async def blocked(*args, **kwargs):
        raise AssertionError("Live HTTP is forbidden in tests; use MockTransport or FixtureFetcher")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.fixture(scope="session")
def database_url():
    value = os.getenv(
        "TEST_DATABASE_URL", "postgresql+psycopg://pod:pod@localhost:5432/pod_test_w0"
    )
    url = make_url(value)
    if not url.database or not url.database.startswith("pod_test_"):
        raise RuntimeError("TEST_DATABASE_URL must name a dedicated pod_test_* database")
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.execute(
            text("SELECT 1 FROM pg_database WHERE datname=:name"), {"name": url.database}
        ).scalar()
        if not exists:
            connection.connection.driver_connection.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database))
            )
    admin.dispose()
    return value


def migration_config(database_url):
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


@pytest.fixture(scope="session")
def db_engine(database_url):
    command.upgrade(migration_config(database_url), "head")
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine):
    with db_engine.connect() as connection:
        transaction = connection.begin()
        with Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as session:
            yield session
        transaction.rollback()
