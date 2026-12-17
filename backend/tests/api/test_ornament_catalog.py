from datetime import UTC, datetime

from sqlalchemy import func, select

from app.models import PersonalizationField as FieldRow
from app.models import PersonalizationOption as OptionRow
from app.repositories.catalog import CatalogRepository
from app.schemas.enums import Coverage
from app.schemas.extraction import (
    PersonalizationField,
    PersonalizationOption,
    PersonalizationSchema,
)

NOW = datetime(2026, 12, 15, tzinfo=UTC)


def test_normalized_tree_replace_flags_and_api(client, factory, db_session):
    source = factory.source()
    product = factory.product(
        source, thumbnail_url="https://cdn.shopify.com/hero.png", product_tags=["Family", "Acrylic"]
    )
    repository = CatalogRepository(db_session)
    schema = PersonalizationSchema(
        has_personalization=True,
        coverage=Coverage.COMPLETE_FOR_OBSERVED_SCOPE,
        fields=[
            PersonalizationField(
                key="count", label_raw="Choose Number Of People", type="select", options=[2, 10]
            ),
            PersonalizationField(
                key="member_1",
                label_raw="Member #1",
                type="choice",
                options=[PersonalizationOption(value_raw="human", label_raw="HUMAN")],
            ),
            PersonalizationField(
                key="member_2", label_raw="Member #2", type="choice", options=["human"]
            ),
            PersonalizationField(
                key="hair_1",
                label_raw="Hair #1",
                type="image_choice",
                parent_field_key="member_1",
                parent_option_key="human",
                options=[
                    PersonalizationOption(
                        value_raw="short",
                        label_raw="Short",
                        image_url="https://cdn.teeinblue.com/synthetic/short.png",
                    )
                ],
            ),
            PersonalizationField(key="name_1", label_raw="Name #1", type="text", max_length=12),
        ],
    )
    config = repository.personalization(product, schema, captured_at=NOW)
    assert len(config.schema["fields"]) == 4
    assert product.personalization_kind == "choices_and_text"
    response = client.get(f"/api/v1/products/{product.id}/personalization")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["is_prompt_eligible"] and not data["has_photo_upload"]
    hair = next(f for f in data["fields"] if f["field_key"] == "hair")
    assert hair["parent_option_label"] == "HUMAN" and hair["parent_option_id"]
    assert (hair["repeat_min"], hair["repeat_max"]) == (2, 10)
    assert hair["options"][0]["image_url"].startswith("https://cdn.teeinblue.com/")
    detail = client.get(f"/api/v1/products/{product.id}").json()
    assert detail["thumbnail_url"] == product.thumbnail_url
    assert detail["product_tags"] == ["Family", "Acrylic"] and len(detail["fields"]) == 4
    assert client.get(
        "/api/v1/products", params={"is_prompt_eligible": "true", "tag": "Family"}
    ).json()["items"][0]["id"] == str(product.id)
    assert not client.get("/api/v1/products", params={"has_photo_upload": "true"}).json()["items"]
    photo = PersonalizationSchema(
        has_personalization=True,
        coverage=Coverage.COMPLETE_FOR_OBSERVED_SCOPE,
        fields=[PersonalizationField(key="upload", label_raw="Upload Photo", type="file")],
    )
    repository.personalization(product, photo, captured_at=NOW)
    assert (
        db_session.scalar(
            select(func.count()).select_from(FieldRow).where(FieldRow.product_id == product.id)
        )
        == 1
    )
    assert db_session.scalar(select(func.count()).select_from(OptionRow)) == 0
    response = client.get(
        "/api/v1/products",
        params={
            "has_photo_upload": "true",
            "is_prompt_eligible": "false",
            "personalization_kind": "photo_upload",
        },
    )
    assert response.json()["items"][0]["id"] == str(product.id)
    assert not client.get("/api/v1/products", params={"is_prompt_eligible": "true"}).json()["items"]


def test_failed_observation_keeps_photo_excluded(factory, db_session):
    product = factory.product(factory.source())
    repository = CatalogRepository(db_session)
    photo = PersonalizationSchema(
        coverage=Coverage.COMPLETE_FOR_OBSERVED_SCOPE,
        fields=[PersonalizationField(key="photo", label_raw="Upload Photo", type="file")],
    )
    repository.personalization(product, photo, captured_at=NOW)
    repository.personalization(
        product, PersonalizationSchema(coverage=Coverage.FAILED), captured_at=NOW
    )
    assert product.has_photo_upload and not product.is_prompt_eligible


def test_intelligence_excludes_both_photo_and_ineligible_products(factory, db_session, monkeypatch):
    from app.intelligence import manifests
    from app.intelligence.service import IntelligenceServiceImpl
    from app.schemas.enums import DataOrigin
    from app.workflows.contracts import CandidateQuery

    source = factory.source()
    factory.product(source, has_photo_upload=True, is_prompt_eligible=True)
    factory.product(source, has_photo_upload=False, is_prompt_eligible=False)
    eligible = factory.product(source, has_photo_upload=False, is_prompt_eligible=True)
    visited = []

    def snapshot(session, product, cutoff, market):
        visited.append(product.id)
        return None

    monkeypatch.setattr(manifests, "latest_snapshot", snapshot)
    result = IntelligenceServiceImpl().select_candidates(
        db_session,
        CandidateQuery(
            data_origin=DataOrigin.FIXTURE,
            market_source_ids=[source.id],
            market="US",
            max_candidates=10,
            snapshot_cutoff=None,
        ),
    )
    assert result == [] and visited == [eligible.id]


def test_reset_catalog_preserves_sources_and_migration_version(factory, db_session):
    from sqlalchemy import text

    from app.cli import reset_catalog
    from app.models import MarketProduct, Source

    source = factory.source(
        config={"seed_collection_urls": ["https://synthetic.test/pages/ornament"]}
    )
    factory.product(source)
    factory.run(source)
    revision = db_session.scalar(text("SELECT version_num FROM alembic_version"))
    reset_catalog(db_session)
    assert db_session.scalar(select(func.count()).select_from(MarketProduct)) == 0
    assert db_session.scalar(select(func.count()).select_from(Source)) == 1
    assert db_session.scalar(text("SELECT version_num FROM alembic_version")) == revision
