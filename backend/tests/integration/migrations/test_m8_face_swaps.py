"""Face swaps table migration roundtrip."""

import pytest
from alembic import command
from sqlalchemy import inspect

from tests.conftest import migration_config

pytestmark = pytest.mark.database


def test_face_swaps_migration_roundtrip(database_url, db_engine):
    config = migration_config(database_url)
    db_engine.dispose()
    try:
        command.downgrade(config, "c8a0f0000001")
        assert "face_swaps" not in inspect(db_engine).get_table_names()
        command.upgrade(config, "head")
        assert "face_swaps" in inspect(db_engine).get_table_names()
    finally:
        command.upgrade(config, "head")
