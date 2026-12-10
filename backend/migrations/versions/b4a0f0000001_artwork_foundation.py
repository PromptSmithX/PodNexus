"""Layer-first foundation; additive to Phase 2, literal frozen DDL."""

from alembic import op

revision = "b4a0f0000001"
down_revision = "a2f0b17d0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE app_settings (
    key TEXT NOT NULL,
    value JSONB NOT NULL,
    updated_by TEXT,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (key)
)
        """)
    op.execute("""
CREATE TABLE supplier_sync_runs (
    supplier_id UUID NOT NULL,
    connector TEXT NOT NULL,
    status TEXT NOT NULL,
    trigger TEXT NOT NULL,
    workflow_run_id UUID,
    checkpoint JSONB DEFAULT '{}'::jsonb NOT NULL,
    counters JSONB DEFAULT '{}'::jsonb NOT NULL,
    error JSONB,
    lease_owner TEXT,
    lease_until TIMESTAMP WITH TIME ZONE,
    available_at TIMESTAMP WITH TIME ZONE NOT NULL,
    attempt INTEGER DEFAULT '0' NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_supplier_sync_status CHECK (status IN ('queued','running','succeeded','partial','failed','blocked')),
    CONSTRAINT ck_supplier_sync_trigger CHECK (trigger IN ('manual','schedule','run')),
    FOREIGN KEY(supplier_id) REFERENCES suppliers (id),
    FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id)
)
        """)
    op.execute(
        "CREATE UNIQUE INDEX uq_supplier_active_sync ON supplier_sync_runs (supplier_id) WHERE status IN ('queued','running')"
    )
    op.execute("""
CREATE TABLE artwork_plans (
    idea_revision_id UUID NOT NULL,
    blank_revision_id UUID NOT NULL,
    revision INTEGER NOT NULL,
    schema_version TEXT NOT NULL,
    plan JSONB NOT NULL,
    plan_hash CHAR(64) NOT NULL,
    status TEXT NOT NULL,
    blockers JSONB DEFAULT '[]'::jsonb NOT NULL,
    workflow_run_id UUID,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (idea_revision_id, plan_hash),
    UNIQUE (idea_revision_id, revision),
    CONSTRAINT ck_artwork_plan_status CHECK (status IN ('draft','executable','blocked','superseded')),
    CONSTRAINT ck_artwork_plan_revision CHECK (revision >= 1),
    FOREIGN KEY(idea_revision_id) REFERENCES idea_revisions (id),
    FOREIGN KEY(blank_revision_id) REFERENCES blank_revisions (id),
    FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id)
)
        """)
    op.execute("""
CREATE TABLE artwork_tasks (
    plan_id UUID NOT NULL,
    task_key TEXT NOT NULL,
    revision INTEGER DEFAULT '1' NOT NULL,
    operation TEXT NOT NULL,
    provider TEXT NOT NULL,
    layer_id TEXT,
    option_key TEXT,
    depends_on JSONB DEFAULT '[]'::jsonb NOT NULL,
    spec JSONB NOT NULL,
    request_hash CHAR(64) NOT NULL,
    state TEXT NOT NULL,
    blocked_reason TEXT,
    root_task_key TEXT,
    image_generation_id UUID,
    attempt INTEGER DEFAULT '0' NOT NULL,
    max_attempts INTEGER DEFAULT '1' NOT NULL,
    available_at TIMESTAMP WITH TIME ZONE NOT NULL,
    lease_owner TEXT,
    lease_until TIMESTAMP WITH TIME ZONE,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    usage JSONB DEFAULT '{}'::jsonb NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (plan_id, task_key, revision),
    CONSTRAINT ck_artwork_task_state CHECK (state IN ('queued','waiting_dependencies','running','submitted','retry_wait','succeeded','failed','blocked','ambiguous','canceled','skipped')),
    CONSTRAINT ck_artwork_task_attempt CHECK (attempt >= 0 AND max_attempts BETWEEN 1 AND 3 AND revision >= 1),
    FOREIGN KEY(plan_id) REFERENCES artwork_plans (id),
    FOREIGN KEY(image_generation_id) REFERENCES image_generations (id)
)
        """)
    op.execute(
        "CREATE INDEX ix_artwork_tasks_state_available_at ON artwork_tasks (state, available_at)"
    )
    op.execute("""
CREATE TABLE artwork_task_attempts (
    task_id UUID NOT NULL,
    attempt INTEGER NOT NULL,
    state TEXT NOT NULL,
    provider_handle JSONB DEFAULT '{}'::jsonb NOT NULL,
    request_hash CHAR(64) NOT NULL,
    error JSONB,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (task_id, attempt),
    CONSTRAINT ck_artwork_attempt_state CHECK (state IN ('queued','waiting_dependencies','running','submitted','retry_wait','succeeded','failed','blocked','ambiguous','canceled','skipped')),
    CONSTRAINT ck_artwork_attempt_number CHECK (attempt >= 1),
    FOREIGN KEY(task_id) REFERENCES artwork_tasks (id)
)
        """)
    op.execute("""
CREATE TABLE artwork_assets (
    plan_id UUID NOT NULL,
    task_id UUID NOT NULL,
    layer_id TEXT,
    option_key TEXT,
    role TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    mime TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    mode TEXT,
    has_alpha BOOLEAN NOT NULL,
    parent_asset_ids JSONB DEFAULT '[]'::jsonb NOT NULL,
    provenance JSONB DEFAULT '{}'::jsonb NOT NULL,
    rights JSONB DEFAULT '{}'::jsonb NOT NULL,
    stale BOOLEAN DEFAULT false NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(plan_id) REFERENCES artwork_plans (id),
    FOREIGN KEY(task_id) REFERENCES artwork_tasks (id)
)
        """)
    op.execute(
        "CREATE INDEX ix_artwork_assets_plan_layer_option ON artwork_assets (plan_id, layer_id, option_key)"
    )
    op.execute("""
CREATE TABLE artwork_qa_runs (
    plan_id UUID NOT NULL,
    input_hash CHAR(64) NOT NULL,
    rules_version TEXT NOT NULL,
    report JSONB NOT NULL,
    overall TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (plan_id, input_hash, rules_version),
    CONSTRAINT ck_artwork_qa_overall CHECK (overall IN ('pass','warn','fail','unknown')),
    FOREIGN KEY(plan_id) REFERENCES artwork_plans (id)
)
        """)
    op.execute("""
CREATE TABLE artwork_packages (
    plan_id UUID NOT NULL,
    idea_id UUID NOT NULL,
    export_key CHAR(64) NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    layra_status TEXT NOT NULL,
    manifest JSONB NOT NULL,
    manifest_sha256 CHAR(64),
    zip_storage_key TEXT,
    zip_sha256 CHAR(64),
    size_bytes INTEGER,
    validation JSONB DEFAULT '{}'::jsonb NOT NULL,
    stale BOOLEAN DEFAULT false NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_artwork_package_status CHECK (status IN ('draft','package_validated','invalid')),
    CONSTRAINT ck_artwork_package_layra_status CHECK (layra_status IN ('waiting_layra_import','layra_imported')),
    UNIQUE (idea_id, version),
    FOREIGN KEY(plan_id) REFERENCES artwork_plans (id),
    FOREIGN KEY(idea_id) REFERENCES product_ideas (id),
    UNIQUE (export_key)
)
        """)
    op.execute("""
CREATE TABLE layra_receipts (
    package_id UUID NOT NULL,
    package_sha256 CHAR(64) NOT NULL,
    template_id TEXT NOT NULL,
    schema_revision TEXT NOT NULL,
    result JSONB NOT NULL,
    received_at TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(package_id) REFERENCES artwork_packages (id)
)
        """)
    op.execute("""
CREATE TABLE provider_quota_reservations (
    scope_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    workflow_run_id UUID,
    artwork_task_id UUID,
    units INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    id UUID NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_provider_quota_status CHECK (status IN ('reserved','consumed','released','uncertain')),
    CONSTRAINT ck_provider_quota_units CHECK (units > 0),
    FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id),
    UNIQUE (artwork_task_id),
    FOREIGN KEY(artwork_task_id) REFERENCES artwork_tasks (id)
)
        """)
    op.execute(
        "CREATE INDEX ix_provider_quota_scope_provider ON provider_quota_reservations (scope_key, provider)"
    )
    op.execute(
        "ALTER TABLE suppliers ADD COLUMN connector TEXT, ADD COLUMN connector_config JSONB NOT NULL DEFAULT '{}'::jsonb"
    )
    op.execute(
        "ALTER TABLE blank_revisions ADD COLUMN external_ids JSONB NOT NULL DEFAULT '{}'::jsonb, ADD COLUMN geometry_status TEXT NOT NULL DEFAULT 'unknown', ADD COLUMN product_url TEXT, ADD COLUMN url_kind TEXT NOT NULL DEFAULT 'unknown', ADD COLUMN url_verified_at TIMESTAMPTZ, ADD COLUMN url_evidence JSONB NOT NULL DEFAULT '{}'::jsonb"
    )
    op.execute(
        "ALTER TABLE blank_revisions ADD CONSTRAINT ck_blank_geometry_status CHECK (geometry_status IN ('verified','partial','unknown')), ADD CONSTRAINT ck_blank_url_kind CHECK (url_kind IN ('product_detail','catalog_fallback','unknown'))"
    )
    op.execute("ALTER TABLE workflow_stage_jobs DROP CONSTRAINT ck_workflow_stage_jobs_stage")
    op.execute(
        "ALTER TABLE workflow_stage_jobs ADD CONSTRAINT ck_workflow_stage_jobs_stage CHECK (stage IN ('select_candidates', 'enrich', 'match_blank', 'propose', 'validate', 'plan_artwork', 'execute_artwork', 'compose_qa', 'export_package', 'generate_visual', 'visual_qa', 'publish_to_review_feed'))"
    )
    op.execute("ALTER TABLE workflow_events DROP CONSTRAINT ck_workflow_events_stage")
    op.execute(
        "ALTER TABLE workflow_events ADD CONSTRAINT ck_workflow_events_stage CHECK (stage IN ('select_candidates', 'enrich', 'match_blank', 'propose', 'validate', 'plan_artwork', 'execute_artwork', 'compose_qa', 'export_package', 'generate_visual', 'visual_qa', 'publish_to_review_feed'))"
    )
    op.execute(
        "CREATE FUNCTION m4a_attempt_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'artwork_task_attempts_append_only' USING ERRCODE='23514'; END $$"
    )
    op.execute(
        "CREATE TRIGGER m4a_attempt_immutable BEFORE UPDATE OR DELETE ON artwork_task_attempts FOR EACH ROW EXECUTE FUNCTION m4a_attempt_immutable()"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE workflow_stage_jobs DROP CONSTRAINT ck_workflow_stage_jobs_stage")
    op.execute(
        "ALTER TABLE workflow_stage_jobs ADD CONSTRAINT ck_workflow_stage_jobs_stage CHECK (stage IN ('select_candidates', 'enrich', 'match_blank', 'propose', 'validate', 'generate_visual', 'visual_qa', 'publish_to_review_feed'))"
    )
    op.execute("ALTER TABLE workflow_events DROP CONSTRAINT ck_workflow_events_stage")
    op.execute(
        "ALTER TABLE workflow_events ADD CONSTRAINT ck_workflow_events_stage CHECK (stage IN ('select_candidates', 'enrich', 'match_blank', 'propose', 'validate', 'generate_visual', 'visual_qa', 'publish_to_review_feed'))"
    )
    op.drop_column("blank_revisions", "external_ids")
    op.drop_column("blank_revisions", "geometry_status")
    op.drop_column("blank_revisions", "product_url")
    op.drop_column("blank_revisions", "url_kind")
    op.drop_column("blank_revisions", "url_verified_at")
    op.drop_column("blank_revisions", "url_evidence")
    op.drop_column("suppliers", "connector_config")
    op.drop_column("suppliers", "connector")
    op.drop_table("provider_quota_reservations")
    op.drop_table("layra_receipts")
    op.drop_table("artwork_packages")
    op.drop_table("artwork_qa_runs")
    op.drop_table("artwork_assets")
    op.drop_table("artwork_task_attempts")
    op.drop_table("artwork_tasks")
    op.drop_table("artwork_plans")
    op.drop_table("supplier_sync_runs")
    op.drop_table("app_settings")
    op.execute("DROP FUNCTION m4a_attempt_immutable()")
