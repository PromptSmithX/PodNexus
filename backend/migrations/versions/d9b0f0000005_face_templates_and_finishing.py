"""add face_templates and extend face_swaps for print artwork & mockup

Revision ID: d9b0f0000005
Revises: d9b0f0000004
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d9b0f0000005"
down_revision: str | Sequence[str] | None = "d9b0f0000004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "face_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("market_products.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="planning"),
        sa.Column(
            "source_image_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("redraw_prompt", sa.Text(), nullable=True),
        sa.Column("template_key", sa.Text(), nullable=True),
        sa.Column("canvas", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "options", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"
        ),
        sa.Column(
            "text_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("text_box", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("font", sa.Text(), nullable=True),
        sa.Column("text_color_hex", sa.Text(), nullable=True),
        sa.Column(
            "mockup_photo_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_images.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("mockup_spec", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("mockup_files", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("mockup_status", sa.Text(), nullable=False, server_default="none"),
        sa.Column(
            "template_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("image_generations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "blank_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("image_generations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('planning','drawing','mockup','ready','failed')",
            name="ck_face_template_status",
        ),
        sa.CheckConstraint(
            "mockup_status IN ('none','ready','failed')",
            name="ck_face_template_mockup_status",
        ),
    )
    op.create_index("ix_face_templates_product_id", "face_templates", ["product_id"])
    op.create_index("ix_face_template_queue", "face_templates", ["status", "available_at"])

    op.add_column(
        "face_swaps",
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("face_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "face_swaps", sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("face_swaps", sa.Column("name_text", sa.Text(), nullable=True))
    op.add_column(
        "face_swaps",
        sa.Column(
            "separation_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("image_generations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("face_swaps", sa.Column("print_key", sa.Text(), nullable=True))
    op.add_column("face_swaps", sa.Column("white_key", sa.Text(), nullable=True))
    op.add_column("face_swaps", sa.Column("mockup_key", sa.Text(), nullable=True))
    op.add_column(
        "face_swaps",
        sa.Column("print_meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_index("ix_face_swaps_template_id", "face_swaps", ["template_id"])

    op.drop_constraint("ck_face_swap_status", "face_swaps", type_="check")
    op.create_check_constraint(
        "ck_face_swap_status",
        "face_swaps",
        "status IN ('prompting','generating','finishing','succeeded','failed')",
    )


def downgrade() -> None:
    op.execute("UPDATE face_swaps SET status = 'failed' WHERE status = 'finishing'")
    op.drop_constraint("ck_face_swap_status", "face_swaps", type_="check")
    op.create_check_constraint(
        "ck_face_swap_status",
        "face_swaps",
        "status IN ('prompting','generating','succeeded','failed')",
    )
    op.drop_index("ix_face_swaps_template_id", table_name="face_swaps")
    op.drop_column("face_swaps", "print_meta")
    op.drop_column("face_swaps", "mockup_key")
    op.drop_column("face_swaps", "white_key")
    op.drop_column("face_swaps", "print_key")
    op.drop_column("face_swaps", "separation_generation_id")
    op.drop_column("face_swaps", "name_text")
    op.drop_column("face_swaps", "options")
    op.drop_column("face_swaps", "template_id")

    op.drop_index("ix_face_template_queue", table_name="face_templates")
    op.drop_index("ix_face_templates_product_id", table_name="face_templates")
    op.drop_table("face_templates")
