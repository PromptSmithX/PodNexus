"""Source-independent image generation queue.

Revision ID: 6f0a6e13b401
Revises: 9c6b3b80cfb0
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "6f0a6e13b401"
down_revision = "9c6b3b80cfb0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "image_generations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("reference_key", sa.Text()),
        sa.Column("reference_mime", sa.Text()),
        sa.Column("repeat", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False, unique=True),
        sa.Column("muse_job_ids", JSONB(), nullable=False),
        sa.Column("muse_results", JSONB(), nullable=False),
        sa.Column("poll_deadline_at", sa.DateTime(timezone=True)),
        sa.Column("outputs", JSONB(), nullable=False),
        sa.Column("error", JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("lease_owner", sa.Text()),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.CheckConstraint("repeat BETWEEN 1 AND 4", name="ck_image_repeat"),
        sa.CheckConstraint("mode IN ('text','reference')", name="ck_image_mode"),
        sa.CheckConstraint(
            "status IN ('queued','submitting','running','succeeded','failed','ambiguous','canceled')",
            name="ck_image_status",
        ),
    )
    op.create_index("ix_image_queue", "image_generations", ["status", "available_at"])


def downgrade() -> None:
    op.drop_table("image_generations")
