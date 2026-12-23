"""Face templates and finishing columns migration roundtrip."""

import pytest
from alembic import command
from sqlalchemy import inspect

from tests.conftest import migration_config

pytestmark = pytest.mark.database


def test_face_templates_migration_roundtrip(database_url, db_engine):
    config = migration_config(database_url)
    db_engine.dispose()
    try:
        command.downgrade(config, "d9b0f0000004")
        insp = inspect(db_engine)
        assert "face_templates" not in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("face_swaps")}
        assert "print_key" not in cols
        command.upgrade(config, "head")
        insp = inspect(db_engine)
        assert "face_templates" in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("face_swaps")}
        assert {
            "template_id",
            "options",
            "name_text",
            "print_key",
            "white_key",
            "mockup_key",
        }.issubset(cols)
    finally:
        command.upgrade(config, "head")
