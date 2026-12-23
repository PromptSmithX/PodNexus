"""SYNTHETIC URL evidence survives additive constraint upgrade and downgrade."""

import pytest
from alembic import command
from sqlalchemy import text

from tests.conftest import migration_config
from tests.integration.migrations.test_m4_artwork import seed_phase2

pytestmark = pytest.mark.database


def test_candidate_kind_roundtrip_keeps_old_rows_and_evidence(database_url, db_engine):
    config = migration_config(database_url)
    with db_engine.begin() as connection:
        ids = seed_phase2(connection)
        connection.execute(
            text(
                "UPDATE blank_revisions SET url_kind='candidate_unverified', product_url='https://printify.com/app/products/12345', url_evidence=CAST(:evidence AS jsonb) WHERE id=:id"
            ),
            {"id": ids["blank_revision"], "evidence": '{"warning":"SYNTHETIC"}'},
        )
    db_engine.dispose()
    try:
        command.downgrade(config, "b4a0f0000001")
        with db_engine.connect() as connection:
            row = connection.execute(
                text("SELECT url_kind,product_url,url_evidence FROM blank_revisions WHERE id=:id"),
                {"id": ids["blank_revision"]},
            ).one()
            assert tuple(row) == (
                "unknown",
                "https://printify.com/app/products/12345",
                {"warning": "SYNTHETIC"},
            )
        command.upgrade(config, "head")
        with db_engine.begin() as connection:
            for kind in ("catalog_fallback", "product_detail", "unknown", "candidate_unverified"):
                connection.execute(
                    text("UPDATE blank_revisions SET url_kind=:kind WHERE id=:id"),
                    {"kind": kind, "id": ids["blank_revision"]},
                )
    finally:
        command.upgrade(config, "head")
