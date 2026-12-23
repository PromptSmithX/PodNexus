from alembic import command
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import MarketProduct, PersonalizationField
from app.repositories.catalog import CatalogRepository
from app.schemas.enums import Coverage
from app.schemas.extraction import PersonalizationField as Field
from app.schemas.extraction import PersonalizationSchema
from tests.api.factories import NOW, Factory
from tests.conftest import migration_config


def test_normalized_schema_downgrade_upgrade_backfills_photo(database_url, db_engine):
    with Session(db_engine) as session, session.begin():
        factory = Factory(session)
        product = factory.product(factory.source())
        identity = product.id
        CatalogRepository(session).personalization(
            product,
            PersonalizationSchema(
                coverage=Coverage.COMPLETE_FOR_OBSERVED_SCOPE,
                fields=[Field(key="upload", label_raw="Upload Photo", type="file")],
            ),
            captured_at=NOW,
        )
    config = migration_config(database_url)
    try:
        command.downgrade(config, "b7a0f0000001")
        assert "personalization_fields" not in inspect(db_engine).get_table_names()
        command.upgrade(config, "head")
        with Session(db_engine) as session:
            product = session.get(MarketProduct, identity)
            assert product.has_photo_upload and not product.is_prompt_eligible
            assert (
                session.query(PersonalizationField).filter_by(product_id=identity).one().field_type
                == "file"
            )
    finally:
        command.upgrade(config, "head")
