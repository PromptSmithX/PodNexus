# Frozen Phase 2 contracts

P2A contract version: 2026-12-10. Coordinator approved the owned shared changes and one additive revision, and separately approved narrow legacy count-test updates. Changes after this freeze require coordinator review. Existing Phase 1 research export and Muse utility interfaces remain unchanged.

## Decisions and invariants

Gemini via official google-genai SDK performs brain work and returns TEXT/JSON only. Model IDs come exclusively from configuration. Muse through existing W6 is the sole image-generation integration; no cloud image generator is introduced. Live crawling remains gated solely by CRAWL_LIVE_ENABLED (owner decision). AI and scheduler default off. Unknown business facts remain null. Synthetic specimens are fixture-only and labeled [MOCK]/SYNTHETIC.

UUID identities, timezone-aware UTC timestamps, Numeric money and JSONB payloads are used throughout. Portable VARCHAR/text + CHECK enums follow Phase 1 (no PostgreSQL native enum types). All Pydantic contracts inherit extra=forbid and UTC validation; null values are emitted explicitly. Decimal serializes as a string. Immutable artifacts pin input/revision IDs. Mixed data origins are rejected by database provenance triggers and must also be checked by services before external work.

Origin is stored on the specified derived entities and inherited through parent FKs for supplier_blanks, print_templates, idea_revisions/references/reviews, workflow_stage_jobs/events and budget reservations. ImageGeneration.data_origin is nullable solely for existing unlinked W6 records; idea_visuals requires a matching explicit image origin. Provenance guards also cover inherited review origins, parent/current revision links and workflow event/reservation links. Parent provenance must remain immutable once referenced. Idea reviews are append-only (DB rejects UPDATE/DELETE).

## Settings and readiness

Existing MUSE_* fields are unchanged. New fields and .env.example names:

| Setting | Environment | Default |
| --- | --- | --- |
| ai_live_enabled | AI_LIVE_ENABLED | false |
| ai_workflow_enabled | AI_WORKFLOW_ENABLED | false |
| ai_vision_provider | AI_VISION_PROVIDER | mock |
| ai_vision_model | AI_VISION_MODEL | null |
| ai_reasoning_provider | AI_REASONING_PROVIDER | mock |
| ai_reasoning_model | AI_REASONING_MODEL | null |
| ai_image_provider | AI_IMAGE_PROVIDER | mock |
| gemini_api_key | GEMINI_API_KEY | null |
| ai_daily_budget_usd | AI_DAILY_BUDGET_USD | 0 |
| ai_run_budget_usd | AI_RUN_BUDGET_USD | 0 |
| ai_gemini_max_cost_per_call_usd | AI_GEMINI_MAX_COST_PER_CALL_USD | null |
| ai_gemini_price_input_per_mtok_usd | AI_GEMINI_PRICE_INPUT_PER_MTOK_USD | null |
| ai_gemini_price_output_per_mtok_usd | AI_GEMINI_PRICE_OUTPUT_PER_MTOK_USD | null |
| ai_max_images_per_idea | AI_MAX_IMAGES_PER_IDEA | 2 |
| ai_max_attempts | AI_MAX_ATTEMPTS | 3 |
| ai_request_timeout_seconds | AI_REQUEST_TIMEOUT_SECONDS | 60 |
| workflow_scheduler_enabled | WORKFLOW_SCHEDULER_ENABLED | false |
| workflow_schedule_cron | WORKFLOW_SCHEDULE_CRON | null |

`ai_live_ready(settings) -> tuple[bool, list[str]]` returns all applicable reason codes in this order: ai_live_disabled, gemini_key_missing, vision_model_missing, reasoning_model_missing, budget_zero, price_cap_missing. Both daily and run budgets must be positive; the conservative per-call cap is mandatory even when optional configured token prices are available. Empty/whitespace key or model is missing. Secrets never enter public DTOs.

## Exact enum values

| Enum | Values |
| --- | --- | --- |
| OpportunityStatus | scored, insufficient_evidence |
| AnalysisStatus | queued, running, succeeded, failed, invalid |
| ObservationBasis | observed, inferred, unknown, human_verified, conflict |
| SupplierApproval | candidate, approved, suspended |
| Availability | available, limited, unavailable, unknown |
| TemplateStatus | verified, unverified, template_unknown |
| ImportStatus | previewed, committed, failed, discarded |
| MatchStatus | exact_verified, compatible_with_changes, candidate_unverified, incompatible |
| MatchReviewStatus | pending, accepted, rejected |
| SourcingStatus | open, resolved, dismissed |
| IdeaPipelineStatus | draft, validation_failed, needs_review, review_ready, sourcing_required |
| IdeaReviewDecision | approved, rejected, needs_changes, saved |
| IdeaReviewStatus | pending, approved, rejected, needs_changes, saved |
| VisualRole | concept_artwork, product_mockup |
| WorkflowMode | fixture, live |
| ProviderProfile | mock, configured |
| WorkflowStatus | queued, running, partial, succeeded, failed, blocked, canceled |
| StageName | select_candidates, enrich, match_blank, propose, validate, generate_visual, visual_qa, publish_to_review_feed |
| StageState | queued, running, retry_wait, succeeded, skipped, blocked, failed, canceled, ambiguous |
| CostStatus | actual, estimated, unknown |
| ReservationStatus | reserved, consumed, released, uncertain |

MatchStatus intentionally has no no_match value: absence of an eligible match produces MatchOutcome.best_match_id=null and a sourcing_request_id. Human acceptance of a compatible match is separate from its computed status.

## Database freeze

One standalone DDL revision: `a2f0b17d0001`, down_revision `6f0a6e13b401`. Upgrade preserves Phase 1 rows; downgrade removes only Phase 2 tables and four nullable/defaulted image metadata columns. Cycle FKs supplier_blanks.current_revision_id and product_ideas.current_revision_id are added after both sides exist. All table rows have UUID id except idea_references, whose composite primary key is (idea_revision_id, manifest_id).

### image_generations

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| provider | TEXT | false | ; server default muse |
| model | TEXT | true |  |
| request_hash | CHAR(64) | true |  |
| data_origin | VARCHAR(17) | true |  |

INDEX ix_image_queue (image_generations.status, image_generations.available_at); UNIQUE(idempotency_key).

### analysis_input_manifests

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| product_id | CHAR(32) | false | market_products.id |
| snapshot_id | CHAR(32) | true | product_snapshots.id |
| personalization_config_id | CHAR(32) | true | personalization_configs.id |
| data_origin | VARCHAR(17) | false |  |
| policy_version | TEXT | false |  |
| input_hash | CHAR(64) | false |  |
| manifest | JSONB | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

INDEX ix_analysis_input_manifests_product_id_created_at (analysis_input_manifests.product_id, analysis_input_manifests.created_at); UNIQUE(input_hash, policy_version).

### market_opportunity_scores

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| manifest_id | CHAR(32) | false | analysis_input_manifests.id |
| scoring_version | TEXT | false |  |
| status | VARCHAR(21) | false |  |
| score | NUMERIC(6, 4) | true |  |
| coverage | NUMERIC(5, 4) | false |  |
| components | JSONB | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(manifest_id, scoring_version).

### product_analyses

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| manifest_id | CHAR(32) | false | analysis_input_manifests.id |
| cache_key | TEXT | false | ; unique |
| provider | TEXT | false |  |
| model | TEXT | true |  |
| prompt_version | TEXT | false |  |
| schema_version | TEXT | false |  |
| status | VARCHAR(9) | false |  |
| result | JSONB | true |  |
| error | JSONB | true |  |
| usage | JSONB | true |  |
| latency_ms | INTEGER | true |  |
| cost_usd | NUMERIC(12, 6) | true |  |
| cost_status | VARCHAR(9) | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| finished_at | DATETIME | true |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(cache_key).

### suppliers

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| code | TEXT | false | ; unique |
| name | TEXT | false |  |
| approval_status | VARCHAR(9) | false |  |
| data_origin | VARCHAR(17) | false |  |
| source_ref | TEXT | true |  |
| notes | TEXT | true |  |
| created_at | DATETIME | false |  |
| updated_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(code).

### supplier_imports

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| supplier_id | CHAR(32) | false | suppliers.id |
| status | VARCHAR(9) | false |  |
| format | TEXT | false |  |
| file_hash | CHAR(64) | false |  |
| row_count | INTEGER | false |  |
| report | JSONB | false |  |
| normalized_rows | JSONB | false |  |
| actor | TEXT | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| committed_at | DATETIME | true |  |
| id | CHAR(32) | false | ; primary key |

### supplier_blanks

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| supplier_id | CHAR(32) | false | suppliers.id |
| sku | TEXT | false |  |
| variant_key | TEXT | false |  |
| current_revision_id | CHAR(32) | true | blank_revisions.id |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(supplier_id, sku, variant_key).

### blank_revisions

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| blank_id | CHAR(32) | false | supplier_blanks.id |
| revision | INTEGER | false |  |
| spec | JSONB | false |  |
| product_type | TEXT | true |  |
| material | TEXT | true |  |
| shape | TEXT | true |  |
| market | TEXT | false |  |
| approval_status | VARCHAR(9) | false |  |
| availability | VARCHAR(11) | false |  |
| unit_cost | NUMERIC(12, 4) | true |  |
| currency | CHAR(3) | true |  |
| content_hash | CHAR(64) | false |  |
| import_id | CHAR(32) | true | supplier_imports.id |
| data_origin | VARCHAR(17) | false |  |
| effective_at | DATETIME | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

INDEX ix_blank_revisions_product_type_material_shape_market (blank_revisions.product_type, blank_revisions.material, blank_revisions.shape, blank_revisions.market); UNIQUE(blank_id, content_hash); UNIQUE(blank_id, revision).

### print_templates

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| blank_revision_id | CHAR(32) | false | blank_revisions.id |
| region_key | TEXT | false |  |
| status | VARCHAR(16) | false |  |
| geometry | JSONB | true |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(blank_revision_id, region_key).

### supplier_matches

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| manifest_id | CHAR(32) | false | analysis_input_manifests.id |
| analysis_id | CHAR(32) | true | product_analyses.id |
| blank_revision_id | CHAR(32) | false | blank_revisions.id |
| matcher_version | TEXT | false |  |
| status | VARCHAR(23) | false |  |
| score | NUMERIC(6, 4) | true |  |
| components | JSONB | false |  |
| comparisons | JSONB | false |  |
| reason_codes | JSONB | false |  |
| review_status | VARCHAR(8) | false |  |
| reviewed_by | TEXT | true |  |
| review_reason | TEXT | true |  |
| reviewed_at | DATETIME | true |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(manifest_id, blank_revision_id, matcher_version).

### sourcing_requests

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| manifest_id | CHAR(32) | false | analysis_input_manifests.id |
| matcher_version | TEXT | false |  |
| status | VARCHAR(9) | false |  |
| reason_codes | JSONB | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| resolved_at | DATETIME | true |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(manifest_id, matcher_version).

### concept_families

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| product_type | TEXT | false |  |
| fingerprint | CHAR(64) | false |  |
| label | TEXT | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(data_origin, product_type, fingerprint).

### product_ideas

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| concept_family_id | CHAR(32) | false | concept_families.id |
| fingerprint | CHAR(64) | false |  |
| pipeline_status | VARCHAR(17) | false |  |
| review_status | VARCHAR(13) | false | ; server default pending |
| current_revision_id | CHAR(32) | true | idea_revisions.id |
| workflow_run_id | CHAR(32) | true | workflow_runs.id |
| score | NUMERIC(6, 4) | true |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| updated_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

INDEX ix_product_ideas_pipeline_status_review_status_created_at (product_ideas.pipeline_status, product_ideas.review_status, product_ideas.created_at); UNIQUE(data_origin, fingerprint).

### idea_revisions

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| idea_id | CHAR(32) | false | product_ideas.id |
| revision | INTEGER | false |  |
| parent_revision_id | CHAR(32) | true | idea_revisions.id |
| spec | JSONB | false |  |
| spec_hash | CHAR(64) | false |  |
| blank_revision_id | CHAR(32) | true | blank_revisions.id |
| validation_status | TEXT | false |  |
| validation | JSONB | false |  |
| provider | TEXT | false |  |
| model | TEXT | true |  |
| prompt_version | TEXT | false |  |
| created_by | TEXT | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(idea_id, revision); UNIQUE(idea_id, spec_hash).

### idea_references

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| idea_revision_id | CHAR(32) | false | idea_revisions.id; primary key |
| manifest_id | CHAR(32) | false | analysis_input_manifests.id; primary key |
| analysis_id | CHAR(32) | true | product_analyses.id |
| match_id | CHAR(32) | true | supplier_matches.id |
| evidence_ids | JSONB | false |  |

### idea_visuals

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| idea_revision_id | CHAR(32) | false | idea_revisions.id |
| role | VARCHAR(15) | false |  |
| image_generation_id | CHAR(32) | false | image_generations.id |
| qa | JSONB | true |  |
| qa_status | TEXT | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(idea_revision_id, role, image_generation_id).

### idea_reviews

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| idea_id | CHAR(32) | false | product_ideas.id |
| idea_revision_id | CHAR(32) | false | idea_revisions.id |
| actor | TEXT | false |  |
| decision | VARCHAR(13) | false |  |
| reason_code | TEXT | true |  |
| reason_text | TEXT | true |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

### workflow_runs

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| mode | VARCHAR(7) | false |  |
| provider_profile | VARCHAR(10) | false |  |
| status | VARCHAR(9) | false |  |
| data_origin | VARCHAR(17) | false |  |
| params | JSONB | false |  |
| counters | JSONB | false |  |
| schedule_key | TEXT | true | ; unique |
| budget_usd | NUMERIC(12, 4) | false |  |
| requested_by | TEXT | false |  |
| error | JSONB | true |  |
| cancel_requested_at | DATETIME | true |  |
| created_at | DATETIME | false |  |
| started_at | DATETIME | true |  |
| finished_at | DATETIME | true |  |
| idempotency_key | TEXT | true | ; unique |
| id | CHAR(32) | false | ; primary key |

UNIQUE(idempotency_key); UNIQUE(schedule_key).

### workflow_stage_jobs

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| run_id | CHAR(32) | false | workflow_runs.id |
| stage | VARCHAR(22) | false |  |
| entity_type | TEXT | false |  |
| entity_id | CHAR(32) | true |  |
| dedup_key | TEXT | false | ; unique |
| state | VARCHAR(10) | false |  |
| attempt | INTEGER | false |  |
| max_attempts | INTEGER | false |  |
| available_at | DATETIME | false |  |
| lease_owner | TEXT | true |  |
| lease_until | DATETIME | true |  |
| input_refs | JSONB | false |  |
| output_refs | JSONB | false |  |
| last_error | JSONB | true |  |
| created_at | DATETIME | false |  |
| updated_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

INDEX ix_workflow_stage_jobs_state_available_at (workflow_stage_jobs.state, workflow_stage_jobs.available_at); UNIQUE(dedup_key).

### workflow_events

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| run_id | CHAR(32) | false | workflow_runs.id |
| stage_job_id | CHAR(32) | true | workflow_stage_jobs.id |
| stage | VARCHAR(22) | true |  |
| event_type | TEXT | false |  |
| entity_id | CHAR(32) | true |  |
| reason_code | TEXT | true |  |
| duration_ms | INTEGER | true |  |
| provider | TEXT | true |  |
| model | TEXT | true |  |
| usage | JSONB | true |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

INDEX ix_workflow_events_run_id_created_at (workflow_events.run_id, workflow_events.created_at).

### ai_usage_events

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| operation | TEXT | false |  |
| provider | TEXT | false |  |
| model | TEXT | true |  |
| workflow_run_id | CHAR(32) | true | workflow_runs.id |
| stage_job_id | CHAR(32) | true | workflow_stage_jobs.id |
| entity_id | CHAR(32) | true |  |
| input_tokens | INTEGER | true |  |
| output_tokens | INTEGER | true |  |
| images | INTEGER | true |  |
| cost_usd | NUMERIC(12, 6) | true |  |
| cost_status | VARCHAR(9) | false |  |
| data_origin | VARCHAR(17) | false |  |
| created_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

### ai_budget_reservations

| Column | SQL type | Nullable | References / defaults |
| --- | --- | --- | --- |
| scope_key | TEXT | false |  |
| workflow_run_id | CHAR(32) | true | workflow_runs.id |
| stage_job_id | CHAR(32) | true | workflow_stage_jobs.id; unique |
| amount_usd | NUMERIC(12, 6) | false |  |
| actual_usd | NUMERIC(12, 6) | true |  |
| status | VARCHAR(9) | false |  |
| created_at | DATETIME | false |  |
| updated_at | DATETIME | false |  |
| id | CHAR(32) | false | ; primary key |

UNIQUE(stage_job_id).

Analysis cache key is the canonical hash of input_hash + provider + model + prompt_version + schema_version + config_hash; changing any component requires a new analysis. Manifest uniqueness is (input_hash, policy_version); score uniqueness is (manifest_id, scoring_version). SQL migration contains enum/format/validation/QA CHECK constraints. Optional money values stay null when unknown.

## Business and API DTO fields

Canonical source modules and fields follow. A nullable field without a default is required on input (explicit null), while fields with defaults may be omitted. Nested DTOs also forbid extras. All IDs inside model-generated business payloads must be filled/revalidated server-side against the manifest, supplier match and template context; an AI-supplied UUID grants no authority.

### app.schemas.intelligence

**ManifestImageV1**

| Field | Type | Required |
| --- | --- | --- |
| image_id | uuid.UUID | true |
| role | <enum 'ImageRole | true |
| content_key_hash | str \| None | true |
| width | int \| None | true |
| height | int \| None | true |

**AnalysisInputManifestV1**

| Field | Type | Required |
| --- | --- | --- |
| schema_version | Literal['1.0'] | false |
| product_id | uuid.UUID | true |
| snapshot_id | uuid.UUID \| None | true |
| snapshot_captured_at | datetime.datetime \| None | true |
| personalization_config_id | uuid.UUID \| None | true |
| personalization_hash | str \| None | true |
| evidence_ids | list[uuid.UUID] | true |
| images | list[app.schemas.intelligence.ManifestImageV1] | true |
| data_origin | <enum 'DataOrigin | true |
| policy_version | str | true |
| diagnostics | list[app.schemas.extraction.FieldDiagnostic] | true |

**ScoreComponentV1**

| Field | Type | Required |
| --- | --- | --- |
| name | str | true |
| weight | decimal.Decimal | true |
| value | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| raw | dict[str, JsonValue] | true |
| evidence_ids | list[uuid.UUID] | true |
| missing_reason | str \| None | true |

**OpportunityScoreV1**

| Field | Type | Required |
| --- | --- | --- |
| scoring_version | str | true |
| components | list[app.schemas.intelligence.ScoreComponentV1] | true |
| score | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| coverage | decimal.Decimal | true |
| status | <enum 'OpportunityStatus | true |

**PhysicalHypothesisV1**

| Field | Type | Required |
| --- | --- | --- |
| field | str | true |
| value | JsonValue | true |
| confidence | Literal['high', 'medium', 'low'] | true |
| evidence_refs | list[uuid.UUID] | true |
| basis | <enum 'ObservationBasis | true |

**CreativeFeaturesV1**

| Field | Type | Required |
| --- | --- | --- |
| niche | str \| None | true |
| recipients | list[str] | true |
| occasions | list[str] | true |
| emotional_value | str \| None | true |
| art_style | str \| None | true |
| pattern | str \| None | true |
| layout | str \| None | true |
| palette | list[str] | true |
| personalization_mechanisms | list[str] | true |
| selling_angle_hypothesis | str \| None | true |

**ProductAnalysisV1**

| Field | Type | Required |
| --- | --- | --- |
| schema_version | Literal['1.0'] | false |
| product_id | uuid.UUID | true |
| input_manifest_id | uuid.UUID | true |
| physical_hypotheses | list[app.schemas.intelligence.PhysicalHypothesisV1] | true |
| creative_features | app.schemas.intelligence.CreativeFeaturesV1 | true |
| uncertainties | list[str] | true |
| evidence_refs | list[uuid.UUID] | true |
| prompt_version | str | true |

### app.schemas.suppliers

**DimensionsMMV1**

| Field | Type | Required |
| --- | --- | --- |
| width | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | false |
| height | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | false |
| diameter | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | false |
| thickness | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | false |

**GeometryShapeV1**

| Field | Type | Required |
| --- | --- | --- |
| rect | tuple[float, float, float, float] \| None | false |
| polygon | list[tuple[float, float]] \| None | false |

**PrintRegionGeometryV1**

| Field | Type | Required |
| --- | --- | --- |
| coordinate_system | Literal['normalized_0_1', 'mm'] | true |
| canvas_w | float | true |
| canvas_h | float | true |
| safe | list[app.schemas.suppliers.GeometryShapeV1] | true |
| bleed | list[app.schemas.suppliers.GeometryShapeV1] | true |
| exclusion | list[app.schemas.suppliers.GeometryShapeV1] | true |
| side | Literal['front', 'back'] | true |

**PrintRegionV1**

| Field | Type | Required |
| --- | --- | --- |
| key | str | true |
| template_id | uuid.UUID \| None | true |
| required_dpi | int \| None | true |
| bleed_mm | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| safe_mask_ref | str \| None | true |
| exclusion_mask_ref | str \| None | true |
| allowed_formats | list[str] | true |

**BlankPrintV1**

| Field | Type | Required |
| --- | --- | --- |
| technology | str \| None | true |
| sides | int \| None | true |
| regions | list[app.schemas.suppliers.PrintRegionV1] | true |

**BlankRevisionV1**

| Field | Type | Required |
| --- | --- | --- |
| schema_version | Literal['1.0'] | false |
| supplier_id | uuid.UUID | true |
| sku | str | true |
| variant_key | str | true |
| product_type | str \| None | true |
| material | str \| None | true |
| shape | str \| None | true |
| shape_mode | Literal['fixed', 'custom', 'unknown'] | true |
| dimensions_mm | app.schemas.suppliers.DimensionsMMV1 | true |
| print | app.schemas.suppliers.BlankPrintV1 | true |
| market | str | true |
| unit_cost | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| currency | str \| None | true |
| shipping_cost | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| lead_time_days | int \| None | true |
| availability | <enum 'Availability | true |
| approval_status | <enum 'SupplierApproval | true |
| source_evidence_refs | list[str] | true |

**CatalogImportRowV1**

| Field | Type | Required |
| --- | --- | --- |
| schema_version | Literal['1.0'] | false |
| supplier_id | uuid.UUID | true |
| sku | str | true |
| variant_key | str | true |
| product_type | str \| None | true |
| material | str \| None | true |
| shape | str \| None | true |
| shape_mode | Literal['fixed', 'custom', 'unknown'] | true |
| dimensions_mm | app.schemas.suppliers.DimensionsMMV1 | true |
| print | app.schemas.suppliers.BlankPrintV1 | true |
| market | str | true |
| unit_cost | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| currency | str \| None | true |
| shipping_cost | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| lead_time_days | int \| None | true |
| availability | <enum 'Availability | true |
| approval_status | <enum 'SupplierApproval | true |
| source_evidence_refs | list[str] | true |

**MatchComparisonV1**

| Field | Type | Required |
| --- | --- | --- |
| field | str | true |
| market_value | JsonValue | true |
| supplier_value | JsonValue | true |
| compatible | bool \| None | true |
| reason_code | str \| None | true |
| evidence_refs | list[str] | true |

**MatchResultV1**

| Field | Type | Required |
| --- | --- | --- |
| status | <enum 'MatchStatus | true |
| score | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| components | list[app.schemas.intelligence.ScoreComponentV1] | true |
| comparisons | list[app.schemas.suppliers.MatchComparisonV1] | true |
| reason_codes | list[str] | true |
| required_changes | list[str] | true |

### app.schemas.creative

**VisibleWhenV1**

| Field | Type | Required |
| --- | --- | --- |
| field | str | true |
| op | Literal['eq', 'ne', 'in', 'gte', 'lte'] | true |
| value | JsonValue | true |

**IdeaTargetV1**

| Field | Type | Required |
| --- | --- | --- |
| niche | str | true |
| recipient | str | true |
| occasion | list[str] | true |
| emotion | str | true |

**IdeaConceptV1**

| Field | Type | Required |
| --- | --- | --- |
| story | str | true |
| selling_angle | str | true |
| difference | str | true |

**ArtDirectionV1**

| Field | Type | Required |
| --- | --- | --- |
| style | str | true |
| pattern | str | true |
| palette | list[str] | true |
| typography | str | true |

**LayoutZoneV1**

| Field | Type | Required |
| --- | --- | --- |
| id | str | true |
| rect | tuple[float, float, float, float] | true |
| asset_keys | list[str] | false |

**LayoutVariantV1**

| Field | Type | Required |
| --- | --- | --- |
| count_range | tuple[int, int] | true |
| strategy | str | true |

**IdeaLayoutV1**

| Field | Type | Required |
| --- | --- | --- |
| coordinate_system | Literal['normalized_0_1', 'mm'] | true |
| print_region | str | true |
| template_revision_id | uuid.UUID \| None | true |
| zones | list[app.schemas.creative.LayoutZoneV1] | true |
| layout_variants | list[app.schemas.creative.LayoutVariantV1] | true |

**IdeaFieldV1**

| Field | Type | Required |
| --- | --- | --- |
| key | str | true |
| type | Literal['integer_select', 'enum', 'text', 'number', 'boolean', 'image'] | true |
| options | list[JsonValue] \| None | false |
| required | bool | true |
| repeat_by | str \| None | false |
| max_length | int \| None | false |
| min | int \| None | false |
| max | int \| None | false |
| visible_when | app.schemas.creative.VisibleWhenV1 \| None | false |
| layer_slots | list[str] | false |

**IdeaDependencyV1**

| Field | Type | Required |
| --- | --- | --- |
| field | str | true |
| visible_when | app.schemas.creative.VisibleWhenV1 | true |

**IdeaPersonalizationV1**

| Field | Type | Required |
| --- | --- | --- |
| fields | list[app.schemas.creative.IdeaFieldV1] | true |
| dependencies | list[app.schemas.creative.IdeaDependencyV1] | true |
| overflow_policy | Literal['fit_then_reject', 'reject'] | true |
| defaults | dict[str, JsonValue] | true |

**AssetPlanV1**

| Field | Type | Required |
| --- | --- | --- |
| key | str | true |
| kind | str | true |
| variants | list[str] | false |
| anchor | str \| None | false |
| layer_order | int | true |

**VisualRequestV1**

| Field | Type | Required |
| --- | --- | --- |
| role | <enum 'VisualRole | true |
| reference_policy | Literal['blank_geometry_only', 'original_artwork_plus_blank'] | true |

**ProductionV1**

| Field | Type | Required |
| --- | --- | --- |
| status | Literal['concept_only'] | true |
| complexity | Literal['low', 'medium', 'high'] | true |
| risks | list[str] | true |
| designer_checks | list[str] | true |

**ProductIdeaSpecV1**

| Field | Type | Required |
| --- | --- | --- |
| schema_version | Literal['1.0'] | false |
| title_en | str | true |
| summary_vi | str | true |
| market_reference_ids | list[uuid.UUID] | true |
| evidence_refs | list[uuid.UUID] | true |
| blank_revision_id | uuid.UUID | true |
| target | app.schemas.creative.IdeaTargetV1 | true |
| concept | app.schemas.creative.IdeaConceptV1 | true |
| art_direction | app.schemas.creative.ArtDirectionV1 | true |
| layout | app.schemas.creative.IdeaLayoutV1 | true |
| personalization | app.schemas.creative.IdeaPersonalizationV1 | true |
| asset_plan | list[app.schemas.creative.AssetPlanV1] | true |
| visual_requests | list[app.schemas.creative.VisualRequestV1] | true |
| production | app.schemas.creative.ProductionV1 | true |

**ValidationCheckV1**

| Field | Type | Required |
| --- | --- | --- |
| code | str | true |
| passed | bool | true |
| severity | Literal['error', 'warning'] | true |
| message | str | true |
| path | str | true |

**ValidationReportV1**

| Field | Type | Required |
| --- | --- | --- |
| checks | list[app.schemas.creative.ValidationCheckV1] | true |

**DesignerBriefV1**

| Field | Type | Required |
| --- | --- | --- |
| schema_version | Literal['1.0'] | false |
| idea_id | uuid.UUID | true |
| idea_revision_id | uuid.UUID | true |
| revision | int | true |
| spec | app.schemas.creative.ProductIdeaSpecV1 | true |
| validation | app.schemas.creative.ValidationReportV1 | true |
| constraints | list[str] | true |
| evidence_refs | list[uuid.UUID] | true |
| designer_checks | list[str] | true |

### app.schemas.workflow

**DevelopmentRunCreate**

| Field | Type | Required |
| --- | --- | --- |
| mode | <enum 'WorkflowMode | true |
| provider_profile | <enum 'ProviderProfile | false |
| market_source_ids | list[uuid.UUID] | true |
| supplier_ids | list[uuid.UUID] | true |
| market | str | true |
| target_ideas | int | true |
| max_candidates | int | true |
| max_images | int | true |
| max_cost_usd | decimal.Decimal | true |
| snapshot_cutoff | datetime.datetime \| None | true |
| reuse_existing_crawl | bool | false |

**RunCountersV2**

| Field | Type | Required |
| --- | --- | --- |
| eligible | int | false |
| analyzed | int | false |
| matched | int | false |
| sourcing_required | int | false |
| ideas_proposed | int | false |
| duplicate_rejected | int | false |
| validation_failed | int | false |
| qa_failed | int | false |
| images_succeeded | int | false |
| review_ready | int | false |

### app.schemas.ai

**ProviderImage**

| Field | Type | Required |
| --- | --- | --- |
| data | bytes | true |
| mime | Literal['image/png', 'image/jpeg', 'image/webp'] | true |

**StructuredRequest**

| Field | Type | Required |
| --- | --- | --- |
| system_instruction | str | true |
| untrusted_data_blocks | list[str] | true |
| response_json_schema | dict[str, JsonValue] | true |
| max_output_tokens | int | true |

**VisionRequest**

| Field | Type | Required |
| --- | --- | --- |
| system_instruction | str | true |
| untrusted_data_blocks | list[str] | true |
| response_json_schema | dict[str, JsonValue] | true |
| max_output_tokens | int | true |
| images | list[app.schemas.ai.ProviderImage] | true |

**ProviderUsage**

| Field | Type | Required |
| --- | --- | --- |
| input_tokens | int \| None | false |
| output_tokens | int \| None | false |

**StructuredResult**

| Field | Type | Required |
| --- | --- | --- |
| parsed_json | dict[str, JsonValue] | true |
| raw_text | str | true |
| usage | app.schemas.ai.ProviderUsage | true |
| provider | str | true |
| model | str \| None | true |
| latency_ms | int | true |
| finish_reason | str \| None | true |

**ProviderCapabilities**

| Field | Type | Required |
| --- | --- | --- |
| references | bool | true |
| aspect_ratio | bool | true |
| size | bool | true |
| transparent_background | bool | true |
| structured_json | bool | true |
| idempotency | bool | true |
| usage | bool | true |
| supported_inputs | list[str] | true |

**ImageRequest**

| Field | Type | Required |
| --- | --- | --- |
| prompt | str | true |
| repeat | int | false |
| reference | app.schemas.ai.ProviderImage \| None | false |
| idempotency_key | str | true |

**ProviderHandle**

| Field | Type | Required |
| --- | --- | --- |
| job_ids | list[str] | true |

**ProviderOutput**

| Field | Type | Required |
| --- | --- | --- |
| asset_id | str | true |

**GenerationState**

| Field | Type | Required |
| --- | --- | --- |
| status | str | true |
| outputs | list[app.schemas.ai.ProviderOutput] | true |

**VerifiedImage**

| Field | Type | Required |
| --- | --- | --- |
| data | bytes | true |
| mime | str | true |

**OpportunityListItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| product_id | uuid.UUID | true |
| data_origin | <enum 'DataOrigin | true |
| score | app.schemas.intelligence.OpportunityScoreV1 \| None | true |
| created_at | datetime.datetime | true |

**OpportunityDetail**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| product_id | uuid.UUID | true |
| data_origin | <enum 'DataOrigin | true |
| score | app.schemas.intelligence.OpportunityScoreV1 \| None | true |
| created_at | datetime.datetime | true |
| manifest | app.schemas.intelligence.AnalysisInputManifestV1 | true |

**AnalysisCreate**

| Field | Type | Required |
| --- | --- | --- |
| provider_profile | <enum 'ProviderProfile | false |
| policy_version | str | false |

**AnalysisItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| manifest_id | uuid.UUID | true |
| status | <enum 'AnalysisStatus | true |
| provider | str | true |
| model | str \| None | true |
| result | app.schemas.intelligence.ProductAnalysisV1 \| None | true |
| error | dict[str, JsonValue] \| None | true |
| cost_usd | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| cost_status | <enum 'CostStatus | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |

**MatchCreate**

| Field | Type | Required |
| --- | --- | --- |
| analysis_id | uuid.UUID \| None | false |

**MatchItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| manifest_id | uuid.UUID | true |
| analysis_id | uuid.UUID \| None | true |
| blank_revision_id | uuid.UUID | true |
| matcher_version | str | true |
| result | app.schemas.suppliers.MatchResultV1 | true |
| review_status | <enum 'MatchReviewStatus | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |

**SupplierCreate**

| Field | Type | Required |
| --- | --- | --- |
| code | str | true |
| name | str | true |
| approval_status | <enum 'SupplierApproval | false |
| data_origin | <enum 'DataOrigin | true |
| source_ref | str \| None | false |
| notes | str \| None | false |

**SupplierItem**

| Field | Type | Required |
| --- | --- | --- |
| code | str | true |
| name | str | true |
| approval_status | <enum 'SupplierApproval | false |
| data_origin | <enum 'DataOrigin | true |
| source_ref | str \| None | false |
| notes | str \| None | false |
| id | uuid.UUID | true |
| created_at | datetime.datetime | true |
| updated_at | datetime.datetime | true |

**BlankItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| supplier_id | uuid.UUID | true |
| sku | str | true |
| variant_key | str | true |
| current_revision_id | uuid.UUID \| None | true |
| spec | app.schemas.suppliers.BlankRevisionV1 \| None | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |

**ImportPreview**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| supplier_id | uuid.UUID | true |
| status | <enum 'ImportStatus | true |
| row_count | int | true |
| report | dict[str, JsonValue] | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |

**ImportCommit**

| Field | Type | Required |
| --- | --- | --- |
| confirm | bool | true |

**MatchReview**

| Field | Type | Required |
| --- | --- | --- |
| review_status | <enum 'MatchReviewStatus | true |
| reason | str | true |

**SourcingRequestItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| manifest_id | uuid.UUID | true |
| status | <enum 'SourcingStatus | true |
| matcher_version | str | true |
| reason_codes | list[str] | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |
| resolved_at | datetime.datetime \| None | true |

**IdeaListItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| concept_family_id | uuid.UUID | true |
| pipeline_status | <enum 'IdeaPipelineStatus | true |
| review_status | <enum 'IdeaReviewStatus | true |
| current_revision_id | uuid.UUID \| None | true |
| score | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |
| updated_at | datetime.datetime | true |

**IdeaRevisionCreate**

| Field | Type | Required |
| --- | --- | --- |
| parent_revision_id | uuid.UUID | true |
| spec | app.schemas.creative.ProductIdeaSpecV1 | true |

**IdeaRevisionItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| idea_id | uuid.UUID | true |
| revision | int | true |
| parent_revision_id | uuid.UUID \| None | true |
| spec | app.schemas.creative.ProductIdeaSpecV1 | true |
| validation | app.schemas.creative.ValidationReportV1 | true |
| created_at | datetime.datetime | true |

**IdeaDetail**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| concept_family_id | uuid.UUID | true |
| pipeline_status | <enum 'IdeaPipelineStatus | true |
| review_status | <enum 'IdeaReviewStatus | true |
| current_revision_id | uuid.UUID \| None | true |
| score | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |
| updated_at | datetime.datetime | true |
| revisions | list[app.schemas.ai.IdeaRevisionItem] | true |

**IdeaReviewCreate**

| Field | Type | Required |
| --- | --- | --- |
| idea_revision_id | uuid.UUID | true |
| decision | <enum 'IdeaReviewDecision | true |
| reason_code | str \| None | false |
| reason_text | str \| None | false |

**IdeaReviewItem**

| Field | Type | Required |
| --- | --- | --- |
| idea_revision_id | uuid.UUID | true |
| decision | <enum 'IdeaReviewDecision | true |
| reason_code | str \| None | false |
| reason_text | str \| None | false |
| id | uuid.UUID | true |
| idea_id | uuid.UUID | true |
| actor | str | true |
| created_at | datetime.datetime | true |

**IdeaVisualCreate**

| Field | Type | Required |
| --- | --- | --- |
| idea_revision_id | uuid.UUID | true |
| roles | list[app.schemas.enums.VisualRole] | true |

**IdeaVisualItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| idea_revision_id | uuid.UUID | true |
| image_generation_id | uuid.UUID | true |
| role | <enum 'VisualRole | true |
| qa_status | Literal['pending', 'passed', 'flagged', 'failed'] | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |

**DevelopmentRunItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| mode | <enum 'WorkflowMode | true |
| provider_profile | <enum 'ProviderProfile | true |
| status | <enum 'WorkflowStatus | true |
| data_origin | <enum 'DataOrigin | true |
| counters | app.schemas.workflow.RunCountersV2 | true |
| budget_usd | decimal.Decimal | true |
| created_at | datetime.datetime | true |
| started_at | datetime.datetime \| None | true |
| finished_at | datetime.datetime \| None | true |

**StageStateCounts**

| Field | Type | Required |
| --- | --- | --- |
| queued | int | false |
| running | int | false |
| retry_wait | int | false |
| succeeded | int | false |
| skipped | int | false |
| blocked | int | false |
| failed | int | false |
| canceled | int | false |
| ambiguous | int | false |

**WorkflowStageSummary**

| Field | Type | Required |
| --- | --- | --- |
| stage | app.schemas.enums.StageName | true |
| counts | app.schemas.ai.StageStateCounts | false |
| first_started_at | datetime.datetime \| None | false |
| last_finished_at | datetime.datetime \| None | false |
| reserved_usd | Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')] | false |
| consumed_usd | Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')] | false |
| uncertain_usd | Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')] | false |

**WorkflowSpendSummary**

| Field | Type | Required |
| --- | --- | --- |
| reserved_usd | Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')] | false |
| consumed_usd | Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')] | false |
| uncertain_usd | Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')] | false |
| images_requested | int | false |
| images_succeeded | int | false |

**DevelopmentRunDetail**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| mode | <enum 'WorkflowMode | true |
| provider_profile | <enum 'ProviderProfile | true |
| status | <enum 'WorkflowStatus | true |
| data_origin | <enum 'DataOrigin | true |
| counters | app.schemas.workflow.RunCountersV2 | true |
| budget_usd | decimal.Decimal | true |
| created_at | datetime.datetime | true |
| started_at | datetime.datetime \| None | true |
| finished_at | datetime.datetime \| None | true |
| params | app.schemas.workflow.DevelopmentRunCreate | true |
| error | dict[str, JsonValue] \| None | true |
| cancel_requested_at | datetime.datetime \| None | true |
| stages | list[app.schemas.ai.WorkflowStageSummary] | false |
| spend | app.schemas.ai.WorkflowSpendSummary | false |

**WorkflowEventItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| run_id | uuid.UUID | true |
| stage_job_id | uuid.UUID \| None | true |
| stage | app.schemas.enums.StageName \| None | true |
| event_type | str | true |
| entity_id | uuid.UUID \| None | true |
| reason_code | str \| None | true |
| duration_ms | int \| None | true |
| provider | str \| None | true |
| model | str \| None | true |
| usage | app.schemas.ai.ProviderUsage \| None | true |
| created_at | datetime.datetime | true |

**RunCancel**

| Field | Type | Required |
| --- | --- | --- |
| reason | str \| None | false |

**StageRetry**

| Field | Type | Required |
| --- | --- | --- |
| confirm_ambiguous | bool | false |

**StageRetryResult**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| run_id | uuid.UUID | true |
| state | str | true |

**AIProviderStatus**

| Field | Type | Required |
| --- | --- | --- |
| operation | Literal['vision', 'reasoning', 'image'] | true |
| provider | str | true |
| model | str \| None | true |
| ready | bool | true |
| reason_codes | list[str] | true |

**AIUsageItem**

| Field | Type | Required |
| --- | --- | --- |
| id | uuid.UUID | true |
| operation | str | true |
| provider | str | true |
| model | str \| None | true |
| workflow_run_id | uuid.UUID \| None | true |
| stage_job_id | uuid.UUID \| None | true |
| usage | app.schemas.ai.ProviderUsage | true |
| images | int \| None | true |
| cost_usd | Optional[Annotated[decimal.Decimal, PlainSerializer(func=str, return_type=str, when_used='json')]] | true |
| cost_status | <enum 'CostStatus | true |
| data_origin | <enum 'DataOrigin | true |
| created_at | datetime.datetime | true |

PrintRegionGeometryV1: canvas_w/h > 0; safe, bleed and exclusion each contain rect [x,y,w,h] or polygon [[x,y],...] shapes, exactly one shape encoding per item; coordinate system is normalized_0_1 or mm and side front/back. Unknown geometry is null on print_templates, with template_unknown blocking automated readiness.

CatalogImportRowV1 uses the BlankRevisionV1 field names as CSV column headers: schema_version (optional default 1.0), supplier_id, sku, variant_key, product_type, material, shape, shape_mode, dimensions_mm, print, market, unit_cost, currency, shipping_cost, lead_time_days, availability, approval_status, source_evidence_refs. CSV dimensions_mm/print/source_evidence_refs cells are JSON; missing optional scalar values normalize to null (never invented zero). JSON imports use the nested DTO directly. Currency is exactly three uppercase letters and is required iff any unit/shipping cost is quoted; quoting cost also requires a nonempty destination market.

Creative visible_when is ONLY {field, op, value}; op ∈ eq/ne/in/gte/lte. No executable expressions or eval. Semantic dependency-cycle, layout/mask/default-option and ownership validation belongs to CreativeService. Layout asset_keys/layer_slots allow deterministic mapping; ProductIdeaSpecV1 production.status remains concept_only. DesignerBriefV1 carries the immutable idea revision, full spec, validation, evidence and checks; Markdown is a rendering of this JSON artifact.

## Provider protocols and behavior

Frozen provider types live in app/ai/base.py and transport DTOs in app/schemas/ai.py. All methods below are async, including capabilities.

```python
from typing import Literal, Protocol

from app.schemas.ai import (
    GenerationState,
    ImageRequest,
    ProviderCapabilities,
    ProviderHandle,
    ProviderOutput,
    StructuredRequest,
    StructuredResult,
    VerifiedImage,
    VisionRequest,
)

AIErrorCode = Literal[
    "auth",
    "quota",
    "rate_limited",
    "content_blocked",
    "invalid_request",
    "invalid_output",
    "timeout",
    "network",
    "unavailable",
    "disabled",
    "budget_exceeded",
]


class AIProviderError(Exception):
    def __init__(
        self,
        code: AIErrorCode,
        *,
        retryable: bool = False,
        retry_after: float | None = None,
        diagnostics: list[str] | None = None,
    ) -> None:
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after
        self.diagnostics = diagnostics or []
        super().__init__(code)


class VisionProvider(Protocol):
    async def analyze(self, request: VisionRequest) -> StructuredResult: ...


class ReasoningProvider(Protocol):
    async def generate(self, request: StructuredRequest) -> StructuredResult: ...


class ImageProvider(Protocol):
    async def capabilities(self) -> ProviderCapabilities: ...
    async def submit(self, request: ImageRequest) -> ProviderHandle: ...
    async def poll(self, handle: ProviderHandle) -> GenerationState: ...
    async def fetch_output(self, output: ProviderOutput) -> VerifiedImage: ...
```

build_providers(settings, profile, *, mode) returns Providers(vision, reasoning, image). Profile mock always returns deterministic structured mocks and the existing Muse MockProvider wrapper, regardless of configured live settings. Fixture + configured is rejected with disabled/fixture_configured_forbidden so fixture runs cannot spend money. Configured live requires ai_live_ready and both brain provider settings set to gemini; missing gates raise disabled without constructing an SDK client. There is no silent fallback. ai_image_provider=mock uses the W6 mock; muse delegates to the existing MUSE_PROVIDER choice.

GeminiProvider accepts an injected fake client for tests; production uses genai.Client(api_key=..., http_options timeout). generate_content receives response_mime_type=application/json, requested raw response_json_schema ($defs/$ref and nullable anyOf are preserved; response_schema is omitted), response_modalities=[TEXT], max_output_tokens, and image types.Part.from_bytes. System instructions are separate; untrusted blocks are JSON-encoded in explicit delimiters and never interpolated as instructions. Keys and prompts are not logged. HTTP 400 maps to non-retryable invalid_request; invalid_output is reserved for invalid model output. API, network, timeout, safety and invalid JSON failures map to sanitized AIProviderError; retry-after is retained where available. Usage tokens remain null if absent; no hardcoded model or price.

MockStructuredProvider hashes the request including image bytes, yields schema specimens with [MOCK] SYNTHETIC text, and accepts a mapping of schema title -> fixture factory(digest, schema). Registered fixture factories belong in explicit test/demo bootstrap. Enum/constant/UUID/date values retain schema-required encodings rather than impossible text prefixes. No fake business observations are stored by provider construction. json_repair.validate_structured(raw, model, repair=...) validates, permits at most one repair callback and raises invalid_output with sanitized field/type diagnostics after failure.

MuseImageProvider declares conservative capabilities and delegates to W6 submit/job/asset/reference methods; output bytes are decoded/validated with existing image limits. Underlying submit_ambiguous is nonretryable and retained in error diagnostics. P2E must persist intent before submit, fence leases and retain ambiguous state; the adapter itself does not own queue/transaction/budget behavior. Budget reservation/enforcement is the P2E owner’s responsibility before any configured external call.

## Service protocols and stage registry

Frozen contracts (including CandidateQuery, MatchOutcome and ServiceRegistry):

```python
from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import Field
from sqlalchemy.orm import Session

from app.ai.base import ReasoningProvider, VisionProvider
from app.schemas.creative import DesignerBriefV1, ValidationReportV1
from app.schemas.enums import DataOrigin, VisualRole
from app.schemas.extraction import Contract


class CandidateQuery(Contract):
    data_origin: DataOrigin
    market_source_ids: list[UUID]
    market: str
    max_candidates: int = Field(ge=1, le=200)
    snapshot_cutoff: datetime | None
    policy_version: str = "manifest.v1"


class MatchOutcome(Contract):
    match_ids: list[UUID]
    best_match_id: UUID | None
    sourcing_request_id: UUID | None


class IntelligenceService(Protocol):
    def build_manifest(
        self, session: Session, product_id: UUID, *, policy_version: str
    ) -> UUID: ...
    def score(self, session: Session, manifest_id: UUID) -> UUID: ...
    def select_candidates(self, session: Session, query: CandidateQuery) -> list[UUID]: ...
    async def analyze(
        self, sessions: Callable[[], Session], manifest_id: UUID, vision: VisionProvider
    ) -> UUID: ...


class SupplierMatchingService(Protocol):
    def match(
        self, session: Session, manifest_id: UUID, analysis_id: UUID | None
    ) -> MatchOutcome: ...


class CreativeService(Protocol):
    async def propose(
        self,
        sessions: Callable[[], Session],
        manifest_id: UUID,
        match_id: UUID,
        reasoning: ReasoningProvider,
        *,
        max_ideas: int,
        run_id: UUID | None,
    ) -> list[UUID]: ...
    def validate(self, session: Session, idea_revision_id: UUID) -> ValidationReportV1: ...
    def brief(self, session: Session, idea_id: UUID) -> DesignerBriefV1: ...


class VisualService(Protocol):
    def request_visuals(
        self,
        session: Session,
        idea_revision_id: UUID,
        *,
        roles: list[VisualRole],
        run_id: UUID | None,
    ) -> list[UUID]: ...


class ServiceRegistry(Protocol):
    """Stage handlers depend on this registry, never import another owner's implementation."""

    intelligence: IntelligenceService
    suppliers: SupplierMatchingService
    creative: CreativeService
    visuals: VisualService
```

Workflow stage handlers call only these protocols through ServiceRegistry. Service factories must not hold a DB transaction during network calls. analyze returns product_analyses.id; score returns market_opportunity_scores.id; select_candidates returns ranked manifest IDs; CreativeService.propose returns idea_revision IDs. MatchOutcome carries all match IDs, optional best eligible match, and optional sourcing request. VisualService returns image generation IDs; linkage to idea_visuals is persisted by its implementation.

## API freeze

All routes are prefixed /api/v1. Every new operation is currently an explicit 501 standard ErrorEnvelope (http_501, message, details, request_id), with successful request/response contracts in OpenAPI. Reads authenticate; mutations require existing require_admin. POST operations accept optional Idempotency-Key, implemented by owners later; CORS permits that header. Pagination reuses Page[T] with limit 1..100, default 25, nullable cursor, items/next_cursor/has_more/limit. /opportunities/{id} is a manifest ID. Markdown brief advertises text/markdown; JSON errors retain application/json.

| Method | Path | Success DTO | Body | Role | Owner |
| --- | --- | --- | --- | --- | --- |
| GET | /opportunities | app.api.intelligence.Page[OpportunityListItem] | — | authenticated | P2B |
| GET | /opportunities/{id} | app.schemas.ai.OpportunityDetail | — | authenticated | P2B |
| POST | /products/{id}/analyses | app.schemas.ai.AnalysisItem | <class 'app.schemas.ai.AnalysisCreate'> | admin | P2B |
| GET | /products/{id}/analyses | app.api.intelligence.Page[AnalysisItem] | — | authenticated | P2B |
| POST | /opportunities/{id}/matches | app.api.intelligence.Page[MatchItem] | <class 'app.schemas.ai.MatchCreate'> | admin | P2B |
| GET | /opportunities/{id}/matches | app.api.intelligence.Page[MatchItem] | — | authenticated | P2B |
| GET | /suppliers | app.api.suppliers.Page[SupplierItem] | — | authenticated | P2C |
| POST | /suppliers | app.schemas.ai.SupplierItem | <class 'app.schemas.ai.SupplierCreate'> | admin | P2C |
| GET | /suppliers/{id}/blanks | app.api.suppliers.Page[BlankItem] | — | authenticated | P2C |
| POST | /suppliers/{id}/imports/preview | app.schemas.ai.ImportPreview | multipart file | admin | P2C |
| POST | /suppliers/{id}/imports/{import_id}/commit | app.schemas.ai.ImportPreview | <class 'app.schemas.ai.ImportCommit'> | admin | P2C |
| GET | /blanks/{id} | app.schemas.ai.BlankItem | — | authenticated | P2C |
| POST | /matches/{id}/review | app.schemas.ai.MatchItem | <class 'app.schemas.ai.MatchReview'> | admin | P2C |
| GET | /sourcing-requests | app.api.suppliers.Page[SourcingRequestItem] | — | authenticated | P2C |
| GET | /ideas | app.api.ideas.Page[IdeaListItem] | — | authenticated | P2D |
| GET | /ideas/{id} | app.schemas.ai.IdeaDetail | — | authenticated | P2D |
| POST | /ideas/{id}/revisions | app.schemas.ai.IdeaRevisionItem | <class 'app.schemas.ai.IdeaRevisionCreate'> | admin | P2D |
| POST | /ideas/{id}/reviews | app.schemas.ai.IdeaReviewItem | <class 'app.schemas.ai.IdeaReviewCreate'> | admin | P2D |
| POST | /ideas/{id}/visuals | app.api.ideas.Page[IdeaVisualItem] | <class 'app.schemas.ai.IdeaVisualCreate'> | admin | P2D |
| GET | /ideas/{id}/brief | app.schemas.creative.DesignerBriefV1 | — | authenticated | P2D |
| GET | /ideas/{id}/brief.md | str | — | authenticated | P2D |
| POST | /development-runs | app.schemas.ai.DevelopmentRunItem | <class 'app.schemas.workflow.DevelopmentRunCreate'> | admin | P2E |
| GET | /development-runs | app.api.development_runs.Page[DevelopmentRunItem] | — | authenticated | P2E |
| GET | /development-runs/{id} | app.schemas.ai.DevelopmentRunDetail | — | authenticated | P2E |
| GET | /development-runs/{id}/events | app.api.development_runs.Page[WorkflowEventItem] | — | authenticated | P2E |
| POST | /development-runs/{id}/cancel | app.schemas.ai.DevelopmentRunItem | <class 'app.schemas.ai.RunCancel'> | admin | P2E |
| POST | /development-jobs/{id}/retry | app.schemas.ai.StageRetryResult | <class 'app.schemas.ai.StageRetry'> | admin | P2E |
| GET | /ai/providers/status | list[app.schemas.ai.AIProviderStatus] | — | authenticated | P2E |
| GET | /ai/usage | app.api.ai_status.Page[AIUsageItem] | — | authenticated | P2E |

backend/openapi.json is exported by `uv run python -m app.scripts.export_openapi`; frontend/lib/api/generated.ts is regenerated only with `npm run gen:api`. Wave B owners must keep schema compatibility and coordinate future regeneration.

## Wave B ownership

| Task | Owns |
| --- | --- |
| P2B Intelligence | app/intelligence/**, api/intelligence.py, tests/fixtures/pawfecthouse_p2/** (including a round ceramic ornament), tests/**/intelligence/** |
| P2C Suppliers | app/suppliers/**, api/suppliers.py, tests/fixtures/suppliers/**, tests/**/suppliers/** |
| P2D Creative | app/creative/**, api/ideas.py, tests/**/creative/** |
| P2E Workflow+Visual | app/workflows/** except contracts.py, app/ai/budget.py, api/development_runs.py, api/ai_status.py, minimal jobs/worker.py hook, app/imagegen/** additive, tests/**/workflows/** |
| P2F Frontend | frontend/** except generated.ts |

No service behavior is implied by a 501 stub. P2B–P2E implement these contracts without replacing the crawler, queue, Muse utility or existing pages. Current-state.md records the baseline; data-quality-report.md records actual fixture extraction and remaining cases.

## Coordinator-approved P2B API addition (2026-12-10)

OpportunityListItem additionally exposes title (nullable), source_id/domain/url, hero_image (Phase 1 ImageMeta, nullable), nullable product_type/material/shape, latest_price/currency/review_count/rating_scope, merchant_claims (list[SalesSignal]), nullable analysis_status and match_summary (OpportunityMatchSummary: nullable best_status, eligible_count >= 0, sourcing_required). OpportunityDetail additionally exposes nullable latest_analysis (AnalysisItem), matches (list[MatchItem]) and related_idea_ids. These fields describe persisted records; price and demand use the pinned manifest snapshot, never a later observation. Missing facts remain null.

GET /opportunities accepts optional data_origin, source_id, market, product_type, material, status (OpportunityStatus), analysis_status (AnalysisStatus), has_eligible_match (bool), min_coverage (0..1) and sort (score|created_at, default score), alongside limit/cursor. Default origin is fixture so one response cannot silently mix origins. POST /products/{id}/analyses and POST /opportunities/{id}/matches advertise 202. All other API contracts remain unchanged. Approval: coordinator message msg_05476a1ba59c.

## P2C approved additive supplier contracts (2026-12-10)

Coordinator approved these additions before implementation. `PrintTemplateV1` carries region_key, status, nullable typed geometry, and nullable source_ref; `CatalogImportRowV1.templates` defaults to an empty list (CSV JSON cell). `BlankRevisionV1.tolerances` is nullable and contains nullable nonnegative size_mm and notes; there is no universal tolerance. `BlankItem` adds supplier_code, nullable revision, approval_status, availability, and template_readiness (region_key/status). `BlankDetail` extends it with immutable revisions including spec, hash, import, timestamps and typed templates. GET /blanks/{id} returns BlankDetail. GET /suppliers/{id}/blanks adds product_type, material, shape, market, approval_status, availability, template_status and q filters. Other operations remain frozen. Supplier routes are excluded from the 501 stub behavior test.

## P2D additive domain contract (coordinator standing approval)

IdeaDetail additionally returns evidence_refs, pinned blank, visuals, validation, and reviews with backward-compatible defaults. IdeaReviewCreate adds optional expected_revision_id; absent means idea_revision_id is the optimistic revision token. Idea list adds optional pipeline_status, review_status, data_origin, product_type, niche, supplier_id, created_from, and created_to filters. Only ideas router is excluded from the obsolete 501 smoke matrix.

P2D frontend additions: nullable title_en/summary_vi/target, blank_summary, personalization_summary, complexity, qa_status, match_status, concept_visual on IdeaListItem; reviews and market_references on IdeaDetail. Queries additionally accept match_status, concept_family_id, sort=score|created_at, and include_rejected=false. All values derive from persisted pinned rows.
