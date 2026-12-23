"""Face swaps nullable reference_key migration roundtrip."""

import pytest
from alembic import command
from sqlalchemy import inspect

from tests.conftest import migration_config

pytestmark = pytest.mark.database


def test_face_swaps_nullable_ref_roundtrip(database_url, db_engine):
    config = migration_config(database_url)
    db_engine.dispose()
    try:
        command.downgrade(config, "d9b0f0000002")
        cols = {c["name"]: c for c in inspect(db_engine).get_columns("face_swaps")}
        assert cols["reference_key"]["nullable"] is False
        command.upgrade(config, "head")
        cols = {c["name"]: c for c in inspect(db_engine).get_columns("face_swaps")}
        assert cols["reference_key"]["nullable"] is True
    finally:
        command.upgrade(config, "head")
