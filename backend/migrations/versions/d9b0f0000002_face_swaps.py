"""add face_swaps table

Revision ID: d9b0f0000002
Revises: c8a0f0000001
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d9b0f0000002"
down_revision: str | Sequence[str] | None = "c8a0f0000001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "face_swaps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("market_products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_image_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_images.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reference_key", sa.Text(), nullable=False),
        sa.Column("face_key", sa.Text(), nullable=False),
        sa.Column("face_mime", sa.Text(), nullable=False),
        sa.Column("gemini_prompt", sa.Text(), nullable=True),
        sa.Column("target_note", sa.Text(), nullable=True),
        sa.Column(
            "image_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("image_generations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="prompting"),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('prompting','generating','succeeded','failed')",
            name="ck_face_swap_status",
        ),
    )
    op.create_index("ix_face_swaps_product_id", "face_swaps", ["product_id"])
    op.create_index("ix_face_swaps_product_image_id", "face_swaps", ["product_image_id"])
    op.create_index("ix_face_swaps_image_generation_id", "face_swaps", ["image_generation_id"])
    op.create_index("ix_face_swap_queue", "face_swaps", ["status", "available_at"])


def downgrade() -> None:
    op.drop_index("ix_face_swap_queue", table_name="face_swaps")
    op.drop_index("ix_face_swaps_image_generation_id", table_name="face_swaps")
    op.drop_index("ix_face_swaps_product_image_id", table_name="face_swaps")
    op.drop_index("ix_face_swaps_product_id", table_name="face_swaps")
    op.drop_table("face_swaps")
