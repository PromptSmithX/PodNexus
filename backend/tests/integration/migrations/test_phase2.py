"""Serial roundtrip on pod_test_p2a only; no other database is modified."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AnalysisInputManifest,
    Base,
    ConceptFamily,
    CrawlRun,
    IdeaReview,
    IdeaRevision,
    MarketOpportunityScore,
    MarketProduct,
    ProductIdea,
    ProductSnapshot,
    Source,
)
from app.schemas.enums import DataOrigin
from tests.conftest import migration_config

pytestmark = pytest.mark.database


def test_phase1_rows_survive_upgrade_downgrade_upgrade(database_url, db_engine):
    assert database_url.rsplit("/", 1)[-1].startswith("pod_test_"), (
        "migration roundtrip must use a dedicated pod_test_ database"
    )
    config = migration_config(database_url)
    db_engine.dispose()
    command.downgrade(config, "6f0a6e13b401")
    source_id, product_id, run_id, snapshot_id, image_id = [uuid4() for _ in range(5)]
    try:
        with Session(db_engine) as session:
            session.add(Source(id=source_id, domain="p2a-migration.fixture"))
            session.flush()
            # Freeze the pre-ornament columns instead of using the current ORM at an old revision.
            session.execute(
                text(
                    "INSERT INTO market_products (id,source_id,canonical_url,source_url,data_origin,first_seen_at,last_seen_at,extraction_status,merge_conflict,market_context,missing_fields,field_diagnostics) VALUES (:id,:source,'https://p2a.fixture/product','https://p2a.fixture/product','fixture',now(),now(),'discovered',false,'{}','[]','[]')"
                ),
                {"id": product_id, "source": source_id},
            )
            session.add_all(
                [
                    CrawlRun(
                        id=run_id,
                        source_id=source_id,
                        mode="fixture",
                        levels=["detail"],
                        data_origin=DataOrigin.FIXTURE,
                    ),
                ]
            )
            session.flush()
            session.add(
                ProductSnapshot(
                    id=snapshot_id,
                    product_id=product_id,
                    crawl_run_id=run_id,
                    context_key="fixture",
                )
            )
            # Use Phase 1 column names, proving a row predating new ORM columns survives.
            session.execute(
                text(
                    "INSERT INTO image_generations (id,prompt,mode,repeat,status,idempotency_key,muse_job_ids,muse_results,outputs,created_at,job_type,available_at,attempt) VALUES (:id,'SYNTHETIC preexisting image','text',1,'queued',:key,'[]','{}','[]',now(),'generate_image',now(),0)"
                ),
                {"id": image_id, "key": str(image_id)},
            )
            session.commit()
        for cycle in range(2):
            command.upgrade(config, "head")
            assert set(Base.metadata.tables).issubset(inspect(db_engine).get_table_names())
            with db_engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT provider,model,request_hash,data_origin,prompt FROM image_generations WHERE id=:id"
                    ),
                    {"id": image_id},
                ).one()
                assert tuple(row) == ("muse", None, None, None, "SYNTHETIC preexisting image")
                assert (
                    connection.scalar(
                        select(ProductSnapshot.id).where(ProductSnapshot.id == snapshot_id)
                    )
                    == snapshot_id
                )
                assert (
                    connection.scalar(
                        select(MarketProduct.id).where(MarketProduct.id == product_id)
                    )
                    == product_id
                )
            if cycle == 0:
                command.downgrade(config, "6f0a6e13b401")
                assert "workflow_runs" not in inspect(db_engine).get_table_names()
                with db_engine.connect() as connection:
                    assert (
                        connection.scalar(
                            text("SELECT prompt FROM image_generations WHERE id=:id"),
                            {"id": image_id},
                        )
                        == "SYNTHETIC preexisting image"
                    )
    finally:
        command.upgrade(config, "head")
        with db_engine.begin() as connection:
            for table, identifier in [
                ("image_generations", image_id),
                ("product_snapshots", snapshot_id),
                ("market_products", product_id),
                ("crawl_runs", run_id),
                ("sources", source_id),
            ]:
                connection.execute(text(f"DELETE FROM {table} WHERE id=:id"), {"id": identifier})


def test_mixed_origin_rejected_and_score_uniqueness(db_session):
    source = Source(domain="origin.fixture")
    db_session.add(source)
    db_session.flush()
    product = MarketProduct(
        source_id=source.id,
        canonical_url="https://origin.fixture/p",
        source_url="https://origin.fixture/p",
        data_origin=DataOrigin.FIXTURE,
    )
    db_session.add(product)
    db_session.flush()
    with pytest.raises(IntegrityError, match="mixed_data_origin"), db_session.begin_nested():
        db_session.add(
            AnalysisInputManifest(
                product_id=product.id,
                data_origin=DataOrigin.AUTHORIZED_LIVE,
                policy_version="v1",
                input_hash="a" * 64,
                manifest={},
            )
        )
        db_session.flush()

    manifest = AnalysisInputManifest(
        product_id=product.id,
        data_origin=DataOrigin.FIXTURE,
        policy_version="v1",
        input_hash="b" * 64,
        manifest={},
    )
    db_session.add(manifest)
    db_session.flush()
    with pytest.raises(IntegrityError, match="mixed_data_origin"), db_session.begin_nested():
        db_session.add(
            MarketOpportunityScore(
                manifest_id=manifest.id,
                scoring_version="v1",
                status="insufficient_evidence",
                coverage=0,
                components=[],
                data_origin=DataOrigin.AUTHORIZED_LIVE,
            )
        )
        db_session.flush()
    db_session.add(
        MarketOpportunityScore(
            manifest_id=manifest.id,
            scoring_version="v1",
            status="insufficient_evidence",
            score=None,
            coverage=0,
            components=[],
            data_origin=DataOrigin.FIXTURE,
        )
    )
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            MarketOpportunityScore(
                manifest_id=manifest.id,
                scoring_version="v1",
                status="insufficient_evidence",
                coverage=0,
                components=[],
                data_origin=DataOrigin.FIXTURE,
            )
        )
        db_session.flush()


def test_inherited_review_origin_and_append_only(db_session):
    families = [
        ConceptFamily(
            product_type="ornament",
            fingerprint=char * 64,
            label="SYNTHETIC origin fixture",
            data_origin=origin,
        )
        for char, origin in [("c", DataOrigin.FIXTURE), ("d", DataOrigin.AUTHORIZED_LIVE)]
    ]
    db_session.add_all(families)
    db_session.flush()
    ideas = [
        ProductIdea(
            concept_family_id=family.id,
            fingerprint=str(i) * 64,
            pipeline_status="draft",
            data_origin=family.data_origin,
        )
        for i, family in enumerate(families)
    ]
    db_session.add_all(ideas)
    db_session.flush()
    revision = IdeaRevision(
        idea_id=ideas[0].id,
        revision=1,
        spec={},
        spec_hash="e" * 64,
        validation_status="needs_review",
        validation={},
        provider="mock",
        prompt_version="test",
        created_by="fixture",
    )
    db_session.add(revision)
    db_session.flush()
    with pytest.raises(IntegrityError, match="mixed_data_origin"), db_session.begin_nested():
        db_session.add(
            IdeaReview(
                idea_id=ideas[1].id, idea_revision_id=revision.id, actor="fixture", decision="saved"
            )
        )
        db_session.flush()
    review = IdeaReview(
        idea_id=ideas[0].id, idea_revision_id=revision.id, actor="fixture", decision="saved"
    )
    db_session.add(review)
    db_session.flush()
    for operation in [
        "UPDATE idea_reviews SET actor='changed' WHERE id=:id",
        "DELETE FROM idea_reviews WHERE id=:id",
    ]:
        with (
            pytest.raises(IntegrityError, match="idea_reviews_append_only"),
            db_session.begin_nested(),
        ):
            db_session.execute(text(operation), {"id": review.id})
