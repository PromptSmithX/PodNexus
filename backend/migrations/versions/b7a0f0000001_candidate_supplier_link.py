"""Allow unverified product-specific supplier link candidates."""

from alembic import op

revision = "b7a0f0000001"
down_revision = "b4a0f0000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_blank_url_kind", "blank_revisions", type_="check")
    op.create_check_constraint(
        "ck_blank_url_kind",
        "blank_revisions",
        "url_kind IN ('product_detail','catalog_fallback','candidate_unverified','unknown')",
    )


def downgrade() -> None:
    # Preserve evidence and links while restoring the legacy classification.
    op.execute(
        "UPDATE blank_revisions SET url_kind='unknown' WHERE url_kind='candidate_unverified'"
    )
    op.drop_constraint("ck_blank_url_kind", "blank_revisions", type_="check")
    op.create_check_constraint(
        "ck_blank_url_kind",
        "blank_revisions",
        "url_kind IN ('product_detail','catalog_fallback','unknown')",
    )
