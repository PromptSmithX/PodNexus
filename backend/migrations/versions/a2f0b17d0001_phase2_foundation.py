"""Frozen Phase 2 foundation, preserving all Phase 1 rows.

Revision ID: a2f0b17d0001
Revises: 6f0a6e13b401
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "a2f0b17d0001"
down_revision = "6f0a6e13b401"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("mode", sa.String(7), nullable=False),
        sa.Column("provider_profile", sa.String(10), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("params", JSONB(), nullable=False),
        sa.Column("counters", JSONB(), nullable=False),
        sa.Column("schedule_key", sa.Text(), unique=True, nullable=True),
        sa.Column("budget_usd", sa.Numeric(12, 4), nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("error", JSONB(), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.Text(), unique=True, nullable=True),
        sa.CheckConstraint("mode IN ('fixture', 'live')", name="ck_workflow_runs_mode"),
        sa.CheckConstraint(
            "provider_profile IN ('mock', 'configured')", name="ck_workflow_runs_provider_profile"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'partial', 'succeeded', 'failed', 'blocked', 'canceled')",
            name="ck_workflow_runs_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_workflow_runs_data_origin",
        ),
    )
    op.create_table(
        "analysis_input_manifests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("market_products.id"), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), sa.ForeignKey("product_snapshots.id"), nullable=True),
        sa.Column(
            "personalization_config_id",
            sa.Uuid(),
            sa.ForeignKey("personalization_configs.id"),
            nullable=True,
        ),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("input_hash", sa.CHAR(64), nullable=False),
        sa.Column("manifest", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_analysis_input_manifests_data_origin",
        ),
        sa.UniqueConstraint("input_hash", "policy_version"),
    )
    op.create_index(
        "ix_analysis_input_manifests_product_id_created_at",
        "analysis_input_manifests",
        ["product_id", "created_at"],
    )
    op.create_table(
        "market_opportunity_scores",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "manifest_id", sa.Uuid(), sa.ForeignKey("analysis_input_manifests.id"), nullable=False
        ),
        sa.Column("scoring_version", sa.Text(), nullable=False),
        sa.Column("status", sa.String(21), nullable=False),
        sa.Column("score", sa.Numeric(6, 4), nullable=True),
        sa.Column("coverage", sa.Numeric(5, 4), nullable=False),
        sa.Column("components", JSONB(), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('scored', 'insufficient_evidence')",
            name="ck_market_opportunity_scores_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_market_opportunity_scores_data_origin",
        ),
        sa.UniqueConstraint("manifest_id", "scoring_version"),
    )
    op.create_table(
        "product_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "manifest_id", sa.Uuid(), sa.ForeignKey("analysis_input_manifests.id"), nullable=False
        ),
        sa.Column("cache_key", sa.Text(), unique=True, nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("result", JSONB(), nullable=True),
        sa.Column("error", JSONB(), nullable=True),
        sa.Column("usage", JSONB(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("cost_status", sa.String(9), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'invalid')",
            name="ck_product_analyses_status",
        ),
        sa.CheckConstraint(
            "cost_status IN ('actual', 'estimated', 'unknown')",
            name="ck_product_analyses_cost_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_product_analyses_data_origin",
        ),
    )
    op.create_table(
        "suppliers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.Text(), unique=True, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("approval_status", sa.String(9), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "approval_status IN ('candidate', 'approved', 'suspended')",
            name="ck_suppliers_approval_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_suppliers_data_origin",
        ),
    )
    op.create_table(
        "supplier_imports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("supplier_id", sa.Uuid(), sa.ForeignKey("suppliers.id"), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("file_hash", sa.CHAR(64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("report", JSONB(), nullable=False),
        sa.Column("normalized_rows", JSONB(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('previewed', 'committed', 'failed', 'discarded')",
            name="ck_supplier_imports_status",
        ),
        sa.CheckConstraint("format IN ('csv', 'json')", name="ck_supplier_imports_format"),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_supplier_imports_data_origin",
        ),
    )
    op.create_table(
        "supplier_blanks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("supplier_id", sa.Uuid(), sa.ForeignKey("suppliers.id"), nullable=False),
        sa.Column("sku", sa.Text(), nullable=False),
        sa.Column("variant_key", sa.Text(), nullable=False),
        sa.Column("current_revision_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("supplier_id", "sku", "variant_key"),
    )
    op.create_table(
        "blank_revisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("blank_id", sa.Uuid(), sa.ForeignKey("supplier_blanks.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("spec", JSONB(), nullable=False),
        sa.Column("product_type", sa.Text(), nullable=True),
        sa.Column("material", sa.Text(), nullable=True),
        sa.Column("shape", sa.Text(), nullable=True),
        sa.Column("market", sa.Text(), nullable=False),
        sa.Column("approval_status", sa.String(9), nullable=False),
        sa.Column("availability", sa.String(11), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 4), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=True),
        sa.Column("content_hash", sa.CHAR(64), nullable=False),
        sa.Column("import_id", sa.Uuid(), sa.ForeignKey("supplier_imports.id"), nullable=True),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "approval_status IN ('candidate', 'approved', 'suspended')",
            name="ck_blank_revisions_approval_status",
        ),
        sa.CheckConstraint(
            "availability IN ('available', 'limited', 'unavailable', 'unknown')",
            name="ck_blank_revisions_availability",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_blank_revisions_data_origin",
        ),
        sa.UniqueConstraint("blank_id", "revision"),
        sa.UniqueConstraint("blank_id", "content_hash"),
    )
    op.create_index(
        "ix_blank_revisions_product_type_material_shape_market",
        "blank_revisions",
        ["product_type", "material", "shape", "market"],
    )
    op.create_table(
        "print_templates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "blank_revision_id", sa.Uuid(), sa.ForeignKey("blank_revisions.id"), nullable=False
        ),
        sa.Column("region_key", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("geometry", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('verified', 'unverified', 'template_unknown')",
            name="ck_print_templates_status",
        ),
        sa.UniqueConstraint("blank_revision_id", "region_key"),
    )
    op.create_table(
        "supplier_matches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "manifest_id", sa.Uuid(), sa.ForeignKey("analysis_input_manifests.id"), nullable=False
        ),
        sa.Column("analysis_id", sa.Uuid(), sa.ForeignKey("product_analyses.id"), nullable=True),
        sa.Column(
            "blank_revision_id", sa.Uuid(), sa.ForeignKey("blank_revisions.id"), nullable=False
        ),
        sa.Column("matcher_version", sa.Text(), nullable=False),
        sa.Column("status", sa.String(23), nullable=False),
        sa.Column("score", sa.Numeric(6, 4), nullable=True),
        sa.Column("components", JSONB(), nullable=False),
        sa.Column("comparisons", JSONB(), nullable=False),
        sa.Column("reason_codes", JSONB(), nullable=False),
        sa.Column("review_status", sa.String(8), nullable=False),
        sa.Column("reviewed_by", sa.Text(), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('exact_verified', 'compatible_with_changes', 'candidate_unverified', 'incompatible')",
            name="ck_supplier_matches_status",
        ),
        sa.CheckConstraint(
            "review_status IN ('pending', 'accepted', 'rejected')",
            name="ck_supplier_matches_review_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_supplier_matches_data_origin",
        ),
        sa.UniqueConstraint("manifest_id", "blank_revision_id", "matcher_version"),
    )
    op.create_table(
        "sourcing_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "manifest_id", sa.Uuid(), sa.ForeignKey("analysis_input_manifests.id"), nullable=False
        ),
        sa.Column("matcher_version", sa.Text(), nullable=False),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("reason_codes", JSONB(), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')", name="ck_sourcing_requests_status"
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_sourcing_requests_data_origin",
        ),
        sa.UniqueConstraint("manifest_id", "matcher_version"),
    )
    op.create_table(
        "concept_families",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("product_type", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.CHAR(64), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_concept_families_data_origin",
        ),
        sa.UniqueConstraint("data_origin", "product_type", "fingerprint"),
    )
    op.create_table(
        "product_ideas",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "concept_family_id", sa.Uuid(), sa.ForeignKey("concept_families.id"), nullable=False
        ),
        sa.Column("fingerprint", sa.CHAR(64), nullable=False),
        sa.Column("pipeline_status", sa.String(17), nullable=False),
        sa.Column("review_status", sa.String(13), server_default="pending", nullable=False),
        sa.Column("current_revision_id", sa.Uuid(), nullable=True),
        sa.Column("workflow_run_id", sa.Uuid(), sa.ForeignKey("workflow_runs.id"), nullable=True),
        sa.Column("score", sa.Numeric(6, 4), nullable=True),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "pipeline_status IN ('draft', 'validation_failed', 'needs_review', 'review_ready', 'sourcing_required')",
            name="ck_product_ideas_pipeline_status",
        ),
        sa.CheckConstraint(
            "review_status IN ('pending', 'approved', 'rejected', 'needs_changes', 'saved')",
            name="ck_product_ideas_review_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_product_ideas_data_origin",
        ),
        sa.UniqueConstraint("data_origin", "fingerprint"),
    )
    op.create_index(
        "ix_product_ideas_pipeline_status_review_status_created_at",
        "product_ideas",
        ["pipeline_status", "review_status", "created_at"],
    )
    op.create_table(
        "idea_revisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("idea_id", sa.Uuid(), sa.ForeignKey("product_ideas.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "parent_revision_id", sa.Uuid(), sa.ForeignKey("idea_revisions.id"), nullable=True
        ),
        sa.Column("spec", JSONB(), nullable=False),
        sa.Column("spec_hash", sa.CHAR(64), nullable=False),
        sa.Column(
            "blank_revision_id", sa.Uuid(), sa.ForeignKey("blank_revisions.id"), nullable=True
        ),
        sa.Column("validation_status", sa.Text(), nullable=False),
        sa.Column("validation", JSONB(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "validation_status IN ('passed', 'failed', 'needs_review')",
            name="ck_idea_revisions_validation_status",
        ),
        sa.UniqueConstraint("idea_id", "revision"),
        sa.UniqueConstraint("idea_id", "spec_hash"),
    )
    op.create_table(
        "idea_references",
        sa.Column(
            "idea_revision_id",
            sa.Uuid(),
            sa.ForeignKey("idea_revisions.id"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "manifest_id",
            sa.Uuid(),
            sa.ForeignKey("analysis_input_manifests.id"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("analysis_id", sa.Uuid(), sa.ForeignKey("product_analyses.id"), nullable=True),
        sa.Column("match_id", sa.Uuid(), sa.ForeignKey("supplier_matches.id"), nullable=True),
        sa.Column("evidence_ids", JSONB(), nullable=False),
    )
    op.create_table(
        "idea_visuals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "idea_revision_id", sa.Uuid(), sa.ForeignKey("idea_revisions.id"), nullable=False
        ),
        sa.Column("role", sa.String(15), nullable=False),
        sa.Column(
            "image_generation_id", sa.Uuid(), sa.ForeignKey("image_generations.id"), nullable=False
        ),
        sa.Column("qa", JSONB(), nullable=True),
        sa.Column("qa_status", sa.Text(), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "role IN ('concept_artwork', 'product_mockup')", name="ck_idea_visuals_role"
        ),
        sa.CheckConstraint(
            "qa_status IN ('pending', 'passed', 'flagged', 'failed')",
            name="ck_idea_visuals_qa_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_idea_visuals_data_origin",
        ),
        sa.UniqueConstraint("idea_revision_id", "role", "image_generation_id"),
    )
    op.create_table(
        "idea_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("idea_id", sa.Uuid(), sa.ForeignKey("product_ideas.id"), nullable=False),
        sa.Column(
            "idea_revision_id", sa.Uuid(), sa.ForeignKey("idea_revisions.id"), nullable=False
        ),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("decision", sa.String(13), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=True),
        sa.Column("reason_text", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected', 'needs_changes', 'saved')",
            name="ck_idea_reviews_decision",
        ),
    )
    op.create_table(
        "workflow_stage_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("workflow_runs.id"), nullable=False),
        sa.Column("stage", sa.String(22), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("dedup_key", sa.Text(), unique=True, nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("input_refs", JSONB(), nullable=False),
        sa.Column("output_refs", JSONB(), nullable=False),
        sa.Column("last_error", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "stage IN ('select_candidates', 'enrich', 'match_blank', 'propose', 'validate', 'generate_visual', 'visual_qa', 'publish_to_review_feed')",
            name="ck_workflow_stage_jobs_stage",
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'running', 'retry_wait', 'succeeded', 'skipped', 'blocked', 'failed', 'canceled', 'ambiguous')",
            name="ck_workflow_stage_jobs_state",
        ),
    )
    op.create_index(
        "ix_workflow_stage_jobs_state_available_at",
        "workflow_stage_jobs",
        ["state", "available_at"],
    )
    op.create_table(
        "workflow_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("workflow_runs.id"), nullable=False),
        sa.Column(
            "stage_job_id", sa.Uuid(), sa.ForeignKey("workflow_stage_jobs.id"), nullable=True
        ),
        sa.Column("stage", sa.String(22), nullable=True),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("reason_code", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("usage", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "stage IN ('select_candidates', 'enrich', 'match_blank', 'propose', 'validate', 'generate_visual', 'visual_qa', 'publish_to_review_feed')",
            name="ck_workflow_events_stage",
        ),
    )
    op.create_index(
        "ix_workflow_events_run_id_created_at", "workflow_events", ["run_id", "created_at"]
    )
    op.create_table(
        "ai_usage_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("operation", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("workflow_run_id", sa.Uuid(), sa.ForeignKey("workflow_runs.id"), nullable=True),
        sa.Column(
            "stage_job_id", sa.Uuid(), sa.ForeignKey("workflow_stage_jobs.id"), nullable=True
        ),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("images", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("cost_status", sa.String(9), nullable=False),
        sa.Column("data_origin", sa.String(17), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cost_status IN ('actual', 'estimated', 'unknown')",
            name="ck_ai_usage_events_cost_status",
        ),
        sa.CheckConstraint(
            "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
            name="ck_ai_usage_events_data_origin",
        ),
    )
    op.create_table(
        "ai_budget_reservations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope_key", sa.Text(), nullable=False),
        sa.Column("workflow_run_id", sa.Uuid(), sa.ForeignKey("workflow_runs.id"), nullable=True),
        sa.Column(
            "stage_job_id",
            sa.Uuid(),
            sa.ForeignKey("workflow_stage_jobs.id"),
            unique=True,
            nullable=True,
        ),
        sa.Column("amount_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("actual_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("status", sa.String(9), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('reserved', 'consumed', 'released', 'uncertain')",
            name="ck_ai_budget_reservations_status",
        ),
    )
    op.create_foreign_key(
        "fk_supplier_blanks_current_revision_id",
        "supplier_blanks",
        "blank_revisions",
        ["current_revision_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_product_ideas_current_revision_id",
        "product_ideas",
        "idea_revisions",
        ["current_revision_id"],
        ["id"],
    )
    op.add_column(
        "image_generations", sa.Column("provider", sa.Text(), nullable=False, server_default="muse")
    )
    op.add_column("image_generations", sa.Column("model", sa.Text()))
    op.add_column("image_generations", sa.Column("request_hash", sa.CHAR(64)))
    op.add_column("image_generations", sa.Column("data_origin", sa.String(17)))
    op.create_check_constraint(
        "ck_image_data_origin",
        "image_generations",
        "data_origin IN ('fixture', 'authorized_live', 'authorized_import')",
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_analysis_input_manifests() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM market_products WHERE id=NEW.product_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM market_products WHERE id=NEW.product_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT p.data_origin FROM product_snapshots s JOIN market_products p ON p.id=s.product_id WHERE s.id=NEW.snapshot_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT p.data_origin FROM product_snapshots s JOIN market_products p ON p.id=s.product_id WHERE s.id=NEW.snapshot_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT p.data_origin FROM personalization_configs c JOIN market_products p ON p.id=c.product_id WHERE c.id=NEW.personalization_config_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT p.data_origin FROM personalization_configs c JOIN market_products p ON p.id=c.product_id WHERE c.id=NEW.personalization_config_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON analysis_input_manifests FOR EACH ROW EXECUTE FUNCTION p2a_origin_analysis_input_manifests();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_market_opportunity_scores() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON market_opportunity_scores FOR EACH ROW EXECUTE FUNCTION p2a_origin_market_opportunity_scores();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_product_analyses() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON product_analyses FOR EACH ROW EXECUTE FUNCTION p2a_origin_product_analyses();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_supplier_imports() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM suppliers WHERE id=NEW.supplier_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM suppliers WHERE id=NEW.supplier_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON supplier_imports FOR EACH ROW EXECUTE FUNCTION p2a_origin_supplier_imports();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_blank_revisions() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT s.data_origin FROM supplier_blanks b JOIN suppliers s ON s.id=b.supplier_id WHERE b.id=NEW.blank_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT s.data_origin FROM supplier_blanks b JOIN suppliers s ON s.id=b.supplier_id WHERE b.id=NEW.blank_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM supplier_imports WHERE id=NEW.import_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM supplier_imports WHERE id=NEW.import_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON blank_revisions FOR EACH ROW EXECUTE FUNCTION p2a_origin_blank_revisions();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_supplier_matches() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM product_analyses WHERE id=NEW.analysis_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM product_analyses WHERE id=NEW.analysis_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM blank_revisions WHERE id=NEW.blank_revision_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM blank_revisions WHERE id=NEW.blank_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON supplier_matches FOR EACH ROW EXECUTE FUNCTION p2a_origin_supplier_matches();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_sourcing_requests() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON sourcing_requests FOR EACH ROW EXECUTE FUNCTION p2a_origin_sourcing_requests();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_product_ideas() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM concept_families WHERE id=NEW.concept_family_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM concept_families WHERE id=NEW.concept_family_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM workflow_runs WHERE id=NEW.workflow_run_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM workflow_runs WHERE id=NEW.workflow_run_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON product_ideas FOR EACH ROW EXECUTE FUNCTION p2a_origin_product_ideas();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_idea_revisions() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM blank_revisions WHERE id=NEW.blank_revision_id) AND ((SELECT data_origin FROM product_ideas WHERE id=NEW.idea_id)) IS DISTINCT FROM (SELECT data_origin FROM blank_revisions WHERE id=NEW.blank_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON idea_revisions FOR EACH ROW EXECUTE FUNCTION p2a_origin_idea_revisions();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_idea_references() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) AND ((SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id)) IS DISTINCT FROM (SELECT data_origin FROM analysis_input_manifests WHERE id=NEW.manifest_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM product_analyses WHERE id=NEW.analysis_id) AND ((SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id)) IS DISTINCT FROM (SELECT data_origin FROM product_analyses WHERE id=NEW.analysis_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM supplier_matches WHERE id=NEW.match_id) AND ((SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id)) IS DISTINCT FROM (SELECT data_origin FROM supplier_matches WHERE id=NEW.match_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON idea_references FOR EACH ROW EXECUTE FUNCTION p2a_origin_idea_references();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_idea_visuals() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT data_origin FROM image_generations WHERE id=NEW.image_generation_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM image_generations WHERE id=NEW.image_generation_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON idea_visuals FOR EACH ROW EXECUTE FUNCTION p2a_origin_idea_visuals();"
    )
    op.execute(
        "CREATE FUNCTION p2a_origin_ai_usage_events() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF EXISTS (SELECT data_origin FROM workflow_runs WHERE id=NEW.workflow_run_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT data_origin FROM workflow_runs WHERE id=NEW.workflow_run_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nIF EXISTS (SELECT r.data_origin FROM workflow_stage_jobs j JOIN workflow_runs r ON r.id=j.run_id WHERE j.id=NEW.stage_job_id) AND (NEW.data_origin) IS DISTINCT FROM (SELECT r.data_origin FROM workflow_stage_jobs j JOIN workflow_runs r ON r.id=j.run_id WHERE j.id=NEW.stage_job_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF;\nRETURN NEW; END $$; CREATE TRIGGER p2a_origin_guard BEFORE INSERT OR UPDATE ON ai_usage_events FOR EACH ROW EXECUTE FUNCTION p2a_origin_ai_usage_events();"
    )
    op.execute(
        "CREATE FUNCTION p2a_reviews_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'idea_reviews_append_only' USING ERRCODE='23514'; END $$; CREATE TRIGGER p2a_reviews_append_only BEFORE UPDATE OR DELETE ON idea_reviews FOR EACH ROW EXECUTE FUNCTION p2a_reviews_immutable();"
    )

    op.execute(
        "CREATE FUNCTION p2a_link_origins() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF TG_TABLE_NAME = 'supplier_blanks' THEN IF EXISTS (SELECT data_origin FROM suppliers WHERE id=NEW.supplier_id) AND EXISTS (SELECT data_origin FROM blank_revisions WHERE id=NEW.current_revision_id) AND (SELECT data_origin FROM suppliers WHERE id=NEW.supplier_id) IS DISTINCT FROM (SELECT data_origin FROM blank_revisions WHERE id=NEW.current_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF; END IF; IF TG_TABLE_NAME = 'product_ideas' THEN IF EXISTS (SELECT data_origin FROM concept_families WHERE id=NEW.concept_family_id) AND EXISTS (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.current_revision_id) AND (SELECT data_origin FROM concept_families WHERE id=NEW.concept_family_id) IS DISTINCT FROM (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.current_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF; END IF; IF TG_TABLE_NAME = 'idea_revisions' THEN IF EXISTS (SELECT data_origin FROM product_ideas WHERE id=NEW.idea_id) AND EXISTS (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.parent_revision_id) AND (SELECT data_origin FROM product_ideas WHERE id=NEW.idea_id) IS DISTINCT FROM (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.parent_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF; END IF; IF TG_TABLE_NAME = 'idea_reviews' THEN IF EXISTS (SELECT data_origin FROM product_ideas WHERE id=NEW.idea_id) AND EXISTS (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id) AND (SELECT data_origin FROM product_ideas WHERE id=NEW.idea_id) IS DISTINCT FROM (SELECT i.data_origin FROM idea_revisions r JOIN product_ideas i ON i.id=r.idea_id WHERE r.id=NEW.idea_revision_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF; END IF; IF TG_TABLE_NAME = 'workflow_events' THEN IF EXISTS (SELECT data_origin FROM workflow_runs WHERE id=NEW.run_id) AND EXISTS (SELECT r.data_origin FROM workflow_stage_jobs j JOIN workflow_runs r ON r.id=j.run_id WHERE j.id=NEW.stage_job_id) AND (SELECT data_origin FROM workflow_runs WHERE id=NEW.run_id) IS DISTINCT FROM (SELECT r.data_origin FROM workflow_stage_jobs j JOIN workflow_runs r ON r.id=j.run_id WHERE j.id=NEW.stage_job_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF; END IF; IF TG_TABLE_NAME = 'ai_budget_reservations' THEN IF EXISTS (SELECT data_origin FROM workflow_runs WHERE id=NEW.workflow_run_id) AND EXISTS (SELECT r.data_origin FROM workflow_stage_jobs j JOIN workflow_runs r ON r.id=j.run_id WHERE j.id=NEW.stage_job_id) AND (SELECT data_origin FROM workflow_runs WHERE id=NEW.workflow_run_id) IS DISTINCT FROM (SELECT r.data_origin FROM workflow_stage_jobs j JOIN workflow_runs r ON r.id=j.run_id WHERE j.id=NEW.stage_job_id) THEN RAISE EXCEPTION 'mixed_data_origin' USING ERRCODE='23514'; END IF; END IF; RETURN NEW; END $$; CREATE TRIGGER p2a_link_origin_guard BEFORE INSERT OR UPDATE ON supplier_blanks FOR EACH ROW EXECUTE FUNCTION p2a_link_origins(); CREATE TRIGGER p2a_link_origin_guard BEFORE INSERT OR UPDATE ON product_ideas FOR EACH ROW EXECUTE FUNCTION p2a_link_origins(); CREATE TRIGGER p2a_link_origin_guard BEFORE INSERT OR UPDATE ON idea_revisions FOR EACH ROW EXECUTE FUNCTION p2a_link_origins(); CREATE TRIGGER p2a_link_origin_guard BEFORE INSERT OR UPDATE ON idea_reviews FOR EACH ROW EXECUTE FUNCTION p2a_link_origins(); CREATE TRIGGER p2a_link_origin_guard BEFORE INSERT OR UPDATE ON workflow_events FOR EACH ROW EXECUTE FUNCTION p2a_link_origins(); CREATE TRIGGER p2a_link_origin_guard BEFORE INSERT OR UPDATE ON ai_budget_reservations FOR EACH ROW EXECUTE FUNCTION p2a_link_origins(); "
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_supplier_blanks_current_revision_id", "supplier_blanks", type_="foreignkey"
    )
    op.drop_constraint("fk_product_ideas_current_revision_id", "product_ideas", type_="foreignkey")
    op.drop_column("image_generations", "data_origin")
    op.drop_column("image_generations", "request_hash")
    op.drop_column("image_generations", "model")
    op.drop_column("image_generations", "provider")
    op.drop_table("ai_budget_reservations")
    op.drop_table("ai_usage_events")
    op.drop_table("workflow_events")
    op.drop_table("workflow_stage_jobs")
    op.drop_table("idea_reviews")
    op.drop_table("idea_visuals")
    op.drop_table("idea_references")
    op.drop_table("idea_revisions")
    op.drop_table("product_ideas")
    op.drop_table("concept_families")
    op.drop_table("sourcing_requests")
    op.drop_table("supplier_matches")
    op.drop_table("print_templates")
    op.drop_table("blank_revisions")
    op.drop_table("supplier_blanks")
    op.drop_table("supplier_imports")
    op.drop_table("suppliers")
    op.drop_table("product_analyses")
    op.drop_table("market_opportunity_scores")
    op.drop_table("analysis_input_manifests")
    op.drop_table("workflow_runs")
    op.execute("DROP FUNCTION p2a_origin_analysis_input_manifests()")
    op.execute("DROP FUNCTION p2a_origin_market_opportunity_scores()")
    op.execute("DROP FUNCTION p2a_origin_product_analyses()")
    op.execute("DROP FUNCTION p2a_origin_supplier_imports()")
    op.execute("DROP FUNCTION p2a_origin_blank_revisions()")
    op.execute("DROP FUNCTION p2a_origin_supplier_matches()")
    op.execute("DROP FUNCTION p2a_origin_sourcing_requests()")
    op.execute("DROP FUNCTION p2a_origin_product_ideas()")
    op.execute("DROP FUNCTION p2a_origin_idea_revisions()")
    op.execute("DROP FUNCTION p2a_origin_idea_references()")
    op.execute("DROP FUNCTION p2a_origin_idea_visuals()")
    op.execute("DROP FUNCTION p2a_origin_ai_usage_events()")
    op.execute("DROP FUNCTION p2a_reviews_immutable()")
    op.execute("DROP FUNCTION p2a_link_origins()")
