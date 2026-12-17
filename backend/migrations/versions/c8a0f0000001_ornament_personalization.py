"""Normalized ornament personalization and prompt eligibility.

Revision ID: c8a0f0000001
Revises: b7a0f0000001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c8a0f0000001"
down_revision = "b7a0f0000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("market_products", sa.Column("thumbnail_url", sa.Text()))
    op.add_column(
        "market_products", sa.Column("product_tags", JSONB(), nullable=False, server_default="[]")
    )
    op.add_column(
        "market_products",
        sa.Column("personalization_kind", sa.Text(), nullable=False, server_default="none"),
    )
    op.add_column(
        "market_products",
        sa.Column("has_photo_upload", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "market_products",
        sa.Column("is_prompt_eligible", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.add_column(
        "product_variants",
        sa.Column("is_best_seller", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_table(
        "personalization_fields",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Uuid(),
            sa.ForeignKey("market_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_key", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("field_type", sa.Text(), nullable=False),
        sa.Column("parent_option_id", sa.Uuid()),
        sa.Column("is_repeatable", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("repeat_min", sa.Integer()),
        sa.Column("repeat_max", sa.Integer()),
        sa.Column(
            "repeat_by_field_id",
            sa.Uuid(),
            sa.ForeignKey("personalization_fields.id", ondelete="SET NULL"),
        ),
        sa.Column("required", sa.Boolean()),
        sa.Column("max_length", sa.Integer()),
        sa.Column("default_value", sa.Text()),
        sa.Column("placeholder", sa.Text()),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("product_id", "field_key"),
    )
    op.create_index(
        "ix_personalization_fields_product_id", "personalization_fields", ["product_id"]
    )
    op.create_table(
        "personalization_options",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "field_id",
            sa.Uuid(),
            sa.ForeignKey("personalization_fields.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("option_key", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("image_url", sa.Text()),
        sa.Column("color_hex", sa.Text()),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("field_id", "option_key"),
    )
    op.create_index("ix_personalization_options_field_id", "personalization_options", ["field_id"])
    op.create_foreign_key(
        "fk_personalization_field_parent_option",
        "personalization_fields",
        "personalization_options",
        ["parent_option_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        "UPDATE market_products SET product_tags = CASE WHEN jsonb_typeof(tags) = 'array' THEN tags ELSE '[]'::jsonb END"
    )
    # Backfill existing configs through the same canonicalizer as newly crawled products.
    # No network or object storage is involved.
    from sqlalchemy.orm import Session

    from app.models import MarketProduct, PersonalizationConfig
    from app.repositories.catalog import CatalogRepository
    from app.schemas.extraction import PersonalizationSchema

    session = Session(bind=op.get_bind())
    repository = CatalogRepository(session)
    for product in session.scalars(sa.select(MarketProduct)):
        latest = session.scalars(
            sa.select(PersonalizationConfig)
            .where(PersonalizationConfig.product_id == product.id)
            .order_by(PersonalizationConfig.version.desc())
            .limit(1)
        ).first()
        if latest:
            repository.personalization(
                product,
                PersonalizationSchema.model_validate(latest.schema),
                captured_at=latest.captured_at,
            )
    session.flush()


def downgrade() -> None:
    op.drop_constraint(
        "fk_personalization_field_parent_option", "personalization_fields", type_="foreignkey"
    )
    op.drop_table("personalization_options")
    op.drop_table("personalization_fields")
    op.drop_column("product_variants", "is_best_seller")
    for name in (
        "is_prompt_eligible",
        "has_photo_upload",
        "personalization_kind",
        "product_tags",
        "thumbnail_url",
    ):
        op.drop_column("market_products", name)
