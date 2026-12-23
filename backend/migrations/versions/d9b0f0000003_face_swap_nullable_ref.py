"""make face_swaps.reference_key nullable for on-demand download

Revision ID: d9b0f0000003
Revises: d9b0f0000002
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9b0f0000003"
down_revision: str | Sequence[str] | None = "d9b0f0000002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("face_swaps", "reference_key", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE face_swaps SET reference_key = '' WHERE reference_key IS NULL")
    op.alter_column("face_swaps", "reference_key", existing_type=sa.Text(), nullable=False)
