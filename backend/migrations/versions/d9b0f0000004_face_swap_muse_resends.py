"""add muse_resends to face_swaps

Revision ID: d9b0f0000004
Revises: d9b0f0000003
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9b0f0000004"
down_revision: str | Sequence[str] | None = "d9b0f0000003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "face_swaps",
        sa.Column("muse_resends", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("face_swaps", "muse_resends")
