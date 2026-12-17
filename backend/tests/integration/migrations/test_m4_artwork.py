"""Serial migration roundtrip, preserving real Phase 2-shaped SYNTHETIC rows."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import (
    ArtworkPlan,
    ArtworkTask,
    ArtworkTaskAttempt,
    Base,
    SupplierSyncRun,
)
from tests.conftest import migration_config

pytestmark = pytest.mark.database


def seed_phase2(connection):
    ids = {
        key: uuid4()
        for key in ["supplier", "blank", "blank_revision", "family", "idea", "revision"]
    }
    connection.execute(
        text(
            "INSERT INTO suppliers (id,code,name,approval_status,data_origin,created_at,updated_at) VALUES (:supplier,'SYNTHETIC-M4','SYNTHETIC supplier','candidate','fixture',now(),now())"
        ),
        ids,
    )
    connection.execute(
        text(
            "INSERT INTO supplier_blanks (id,supplier_id,sku,variant_key,created_at) VALUES (:blank,:supplier,'SYNTHETIC-BLANK','fixture',now())"
        ),
        ids,
    )
    connection.execute(
        text(
            "INSERT INTO blank_revisions (id,blank_id,revision,spec,market,approval_status,availability,content_hash,data_origin,effective_at,created_at) VALUES (:blank_revision,:blank,1,'{}','US','candidate','unknown',:hash,'fixture',now(),now())"
        ),
        ids | {"hash": "a" * 64},
    )
    connection.execute(
        text(
            "INSERT INTO concept_families (id,product_type,fingerprint,label,data_origin,created_at) VALUES (:family,'ornament',:hash,'SYNTHETIC family','fixture',now())"
        ),
        ids | {"hash": "b" * 64},
    )
    connection.execute(
        text(
            "INSERT INTO product_ideas (id,concept_family_id,fingerprint,pipeline_status,review_status,data_origin,created_at,updated_at) VALUES (:idea,:family,:hash,'draft','pending','fixture',now(),now())"
        ),
        ids | {"hash": "c" * 64},
    )
    connection.execute(
        text(
            "INSERT INTO idea_revisions (id,idea_id,revision,spec,spec_hash,blank_revision_id,validation_status,validation,provider,prompt_version,created_by,created_at) VALUES (:revision,:idea,1,'{}',:hash,:blank_revision,'needs_review','{}','mock','fixture','fixture',now())"
        ),
        ids | {"hash": "d" * 64},
    )
    return ids


def test_phase2_populated_roundtrip(database_url, db_engine):
    assert database_url.rsplit("/", 1)[-1].startswith("pod_test_")
    config = migration_config(database_url)
    db_engine.dispose()
    command.downgrade(config, "a2f0b17d0001")
    try:
        with db_engine.begin() as connection:
            ids = seed_phase2(connection)
        tables = [
            "suppliers",
            "supplier_blanks",
            "blank_revisions",
            "concept_families",
            "product_ideas",
            "idea_revisions",
        ]
        with db_engine.connect() as connection:
            before = {
                name: connection.scalar(text(f"SELECT count(*) FROM {name}")) for name in tables
            }
        for cycle in range(2):
            command.upgrade(config, "head")
            assert set(Base.metadata.tables) <= set(inspect(db_engine).get_table_names())
            with db_engine.connect() as connection:
                assert {
                    name: connection.scalar(text(f"SELECT count(*) FROM {name}")) for name in tables
                } == before
                row = connection.execute(
                    text(
                        "SELECT geometry_status,external_ids,url_kind,spec FROM blank_revisions WHERE id=:id"
                    ),
                    {"id": ids["blank_revision"]},
                ).one()
                assert tuple(row) == ("unknown", {}, "unknown", {})
                assert (
                    connection.scalar(
                        text("SELECT connector_config FROM suppliers WHERE id=:id"),
                        {"id": ids["supplier"]},
                    )
                    == {}
                )
            if cycle == 0:
                command.downgrade(config, "a2f0b17d0001")
                assert "artwork_tasks" not in inspect(db_engine).get_table_names()
    finally:
        command.upgrade(config, "head")


def test_constraints_and_attempt_history(db_session):
    ids = seed_phase2(db_session)
    plan = ArtworkPlan(
        idea_revision_id=ids["revision"],
        blank_revision_id=ids["blank_revision"],
        revision=1,
        plan={},
        plan_hash="e" * 64,
    )
    db_session.add(plan)
    db_session.flush()
    task = ArtworkTask(
        plan_id=plan.id,
        task_key="bg-master",
        operation="generate",
        provider="muse",
        spec={},
        request_hash="f" * 64,
    )
    db_session.add(task)
    db_session.flush()
    attempt = ArtworkTaskAttempt(
        task_id=task.id, attempt=1, state="succeeded", request_hash="f" * 64
    )
    db_session.add(attempt)
    db_session.flush()
    for query in [
        "UPDATE artwork_task_attempts SET state='failed' WHERE id=:id",
        "DELETE FROM artwork_task_attempts WHERE id=:id",
    ]:
        with pytest.raises(IntegrityError, match="append_only"), db_session.begin_nested():
            db_session.execute(text(query), {"id": attempt.id})
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ArtworkTask(
                plan_id=plan.id,
                task_key="bg-master",
                operation="generate",
                provider="muse",
                spec={},
                request_hash="f" * 64,
            )
        )
        db_session.flush()
    db_session.add(SupplierSyncRun(supplier_id=ids["supplier"], connector="printify"))
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            SupplierSyncRun(supplier_id=ids["supplier"], connector="printify", status="running")
        )
        db_session.flush()
