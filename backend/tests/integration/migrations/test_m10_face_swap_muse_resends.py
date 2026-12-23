"""Face swaps muse_resends migration roundtrip."""

import pytest
from alembic import command
from sqlalchemy import inspect

from tests.conftest import migration_config

pytestmark = pytest.mark.database


def test_face_swaps_muse_resends_roundtrip(database_url, db_engine):
    config = migration_config(database_url)
    db_engine.dispose()
    try:
        command.downgrade(config, "d9b0f0000003")
        cols = {c["name"] for c in inspect(db_engine).get_columns("face_swaps")}
        assert "muse_resends" not in cols
        command.upgrade(config, "head")
        cols = {c["name"] for c in inspect(db_engine).get_columns("face_swaps")}
        assert "muse_resends" in cols
    finally:
        command.upgrade(config, "head")
