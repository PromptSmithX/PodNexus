# Phase 2 implementation log

## Milestone A / P2A - audit and frozen foundation (2026-12-10)

Base: 4ac26d57ee84897599d5c49de9b1fc0e430c4f6a; branch PromptSmithX/p2a-foundation.

Completed the actual repository audit, offline fixture data-quality report, Phase 2 typed business/API/provider/service contracts, deterministic mock/Gemini text-JSON/Muse adapters, and five registered stub routers. Added 21 tables (37 total) and four compatible ImageGeneration metadata columns in one self-contained revision a2f0b17d0001 after 6f0a6e13b401. All 29 new operations have request/response schemas, authentication/admin enforcement and standard 501 envelopes; 49 paths/56 operations total. Exported OpenAPI and regenerated TypeScript without hand editing. The existing crawler, jobs worker, image-generation utility, frontend pages, start.ps1 and applied migrations were preserved.

Architecture decisions:

- Owner override governs live crawling: CRAWL_LIVE_ENABLED alone; prior source-approval wording is superseded. Gemini is brain-only, Muse is the sole image integration, all models are configured and live/scheduler flags default off.
- Configured fixture profiles are rejected to guarantee no paid fixture work. Mock profile always uses deterministic offline mocks, even if live config exists. Production budget reservation and service implementation belong to P2E and other wave B owners; these stubs explicitly return 501.
- Portable VARCHAR/text CHECK enums match Phase 1. The additive migration preserves old W6 rows (provider defaults muse and other new fields stay null), has cycle FKs added last, rejects mixed provenance on derived links and keeps idea_reviews append-only.
- Static/campaign fixtures use the existing static/campaign extractors; only pawfecthouse_dynamic uses the bounded browser. Gallery counts describe extracted metadata, not validated downloaded image bytes. Round ceramic fixtures already exist; dedicated invalid-claim/store-rating/blocked-page/image-rejection reusable scenarios remain P2B work.
- Coordinator explicitly approved all P2A-owned shared changes and the new revision (msg_1570797335ac), and updates to exactly two existing hardcoded-count tests (msg_6e0bcf7be167). Original 16 tables and all 27 original operations are now explicit subset assertions plus new totals. FastAPI lazy included-router wrapping required inventorying the original registered routers directly.

Validation (PowerShell, exit 0 unless explicitly stated). For assigned DB tests set `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2a'`; for Alembic inspection set `$env:DATABASE_URL=$env:TEST_DATABASE_URL`. All final checks use the assigned test DB.

| Directory | Exact command | Result |
| --- | --- | --- |
| backend | `uv sync --extra dev` | exit 0; installed missing dev dependencies before baseline |
| frontend | `npm ci --no-audit --no-fund` | exit 0; installed child-worktree dependencies |
| backend | `uv add google-genai` | exit 0; official SDK and lockfile added; no provider calls |
| backend baseline | `uv run pytest -q` | exit 0; 454 passed, one existing Starlette/httpx warning |
| backend baseline | `uv run ruff check .` / `uv run mypy app` / `uv run alembic heads` | exit 0; clean / 71 files clean / 6f0a6e13b401 |
| frontend baseline | `npm run lint` / `npm run typecheck` / `npm test` / `npm run build` | all exit 0; 52 tests, 8 files |
| backend | `uv run pytest tests/integration/migrations -q --tb=short` | exit 0; 3 passed; pre-existing Phase 1 source/product/snapshot/image rows survive upgrade, downgrade, upgrade; mixed origin, score uniqueness, inherited review origin and append-only history enforced |
| backend | `uv run pytest tests/api/test_phase2_stubs.py tests/unit/ai -q --tb=short` | exit 0; 75 passed before two additional provider cases were added |
| backend | `uv run pytest tests/unit/ai tests/unit/schemas -q` | initial focus exit 0; 26 passed before quality-report/additional provider tests |
| backend | `uv run python -m app.scripts.data_quality_report` | exit 0; 16 product pages across four sets; live 0/not run |
| backend | `uv run python -m app.scripts.export_openapi` | exit 0; OpenAPI regenerated; original operation/schema definitions retained |
| frontend | `npm run gen:api` | exit 0; generated client regenerated and formatted |
| backend | `uv run pytest -q --tb=short` | exit 0; 542 passed (before two additional AI tests), 162.43s |
| backend final (before inherited-link guard expansion) | `uv run pytest -q` | exit 0; 544 passed, 114.32s; explicit pod_test_p2a |
| backend final delivery | `uv run pytest -q` | exit 0; 545 passed, 111.76s; explicit pod_test_p2a |
| backend final | `uv run pytest tests/api/test_foundation.py::test_openapi_has_all_endpoint_contracts tests/unit/schemas/test_fixture_quality.py -q --tb=short` | exit 0; 2 passed after strengthening route inventory and evidence coverage |
| backend final | `uv run pytest tests/unit/schemas/test_fixture_quality.py -q` | exit 0; 1 passed after treating explicit unknown enum values as missing in the report |
| backend final | `uv run ruff check .` | exit 0; all checks passed |
| backend final | `uv run mypy app` | exit 0; 92 source files clean |
| backend final | `uv run alembic heads` | exit 0; a2f0b17d0001 sole head |
| backend final | `uv run alembic check` | exit 0; no new upgrade operations detected |
| frontend final | `npm run lint` | exit 0 |
| frontend final | `npm run typecheck` | exit 0, including after final regeneration |
| frontend final | `npm test` | exit 0; 52 passed, 8 files |
| frontend final | `npm run build` | exit 0; existing pages build |
| root | `git diff --check` | exit 0 |

Initial attempts before dependencies were installed failed environmentally: backend pytest exit 2, 18 app-import collection errors; frontend lint/typecheck/test/build exit 1 because executables were missing. Those commands passed after dependency installation on unchanged application code, as current-state.md records. During development an early migration draft had been installed before provenance guards were added; the first draft-roundtrip attempt failed on a missing draft function and missing guard. The current draft guards were applied only to pod_test_p2a, then the full standalone downgrade/upgrade roundtrip passed; delivered migration is self-contained and no existing migration was changed. An initial report-script path error and a transient ruff import-order failure were fixed and rerun successfully.

Test-isolation incident: a later focused `uv run pytest tests/unit/ai tests/api/test_foundation.py -q --tb=short` command omitted TEST_DATABASE_URL and used repository default pod_test_w0 for its API fixture (27 passed). This may have upgraded that disposable Phase 1 test DB. No database was dropped and no production DB was accessed. Reported promptly in msg_e011f2e1c097; coordinator replied msg_c0c5cf0ba750 that no action was needed, leave pod_test_w0 untouched, and continue explicit pod_test_p2a checks. No undo was attempted. All final whole-suite and targeted commands explicitly select pod_test_p2a.

Modified files:

- `docs/architecture/implementation-log.md`
- `.env.example`
- `backend/app/ai/__init__.py`
- `backend/app/ai/base.py`
- `backend/app/ai/json_repair.py`
- `backend/app/ai/providers/__init__.py`
- `backend/app/ai/providers/gemini.py`
- `backend/app/ai/providers/mock.py`
- `backend/app/ai/providers/muse_image.py`
- `backend/app/ai/registry.py`
- `backend/app/api/ai_status.py`
- `backend/app/api/development_runs.py`
- `backend/app/api/ideas.py`
- `backend/app/api/intelligence.py`
- `backend/app/api/main.py`
- `backend/app/api/suppliers.py`
- `backend/app/core/settings.py`
- `backend/app/models/__init__.py`
- `backend/app/schemas/ai.py`
- `backend/app/schemas/creative.py`
- `backend/app/schemas/enums.py`
- `backend/app/schemas/intelligence.py`
- `backend/app/schemas/suppliers.py`
- `backend/app/schemas/workflow.py`
- `backend/app/scripts/data_quality_report.py`
- `backend/app/workflows/__init__.py`
- `backend/app/workflows/contracts.py`
- `backend/migrations/versions/a2f0b17d0001_phase2_foundation.py`
- `backend/openapi.json`
- `backend/pyproject.toml`
- `backend/tests/api/test_foundation.py`
- `backend/tests/api/test_phase2_stubs.py`
- `backend/tests/integration/migrations/test_phase2.py`
- `backend/tests/integration/test_database.py`
- `backend/tests/unit/ai/test_providers.py`
- `backend/tests/unit/schemas/spec_examples.json`
- `backend/tests/unit/schemas/test_fixture_quality.py`
- `backend/tests/unit/schemas/test_phase2_contracts.py`
- `backend/uv.lock`
- `docs/architecture/current-state.md`
- `docs/architecture/data-quality-report.md`
- `docs/architecture/phase2-contracts.md`
- `frontend/lib/api/generated.ts`

Remaining work / limitations: P2B-P2F implement business services, budgets/workflow execution and employee UI using these frozen contracts. Live crawl and paid Gemini/Muse validation were not run; live count is 0. Supplier approval/licensing, commercial pricing and production readiness remain owner decisions. No pending P2A blockers, no live calls, no merge and no push. The copied root architecture spec is an untracked reference from main and intentionally excluded from the commit.

## P2A coordinator review: Gemini JSON Schema and bad requests

Addressed review items 1 and 2 in a new commit (the foundation commit is not amended). Offline inspection of installed google-genai 3.8.0 via `types.GenerateContentConfig.model_fields` confirmed `response_json_schema` exists and accepts raw JSON Schema, including `$defs`, `$ref` and nullable `anyOf`; `response_schema` is the separate SDK OpenAPI-subset field. Gemini now sets `response_json_schema` and leaves `response_schema` unset. The injected-client request test uses a nested Pydantic schema with definitions, a reference and a nullable field, asserts exact raw-schema preservation, and verifies the other field is null.

HTTP 400 now maps to the new non-retryable AIErrorCode `invalid_request`; malformed model output continues to use `invalid_output`. Updated the frozen contract document and added a sanitized HTTP 400 regression case. Modified paths: `backend/app/ai/base.py`, `backend/app/ai/providers/gemini.py`, `backend/tests/unit/ai/test_providers.py`, `docs/architecture/phase2-contracts.md`, and this implementation log. No API DTO or database shape changed, so generated client and migration artifacts are unchanged.

Validation uses `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2a'`: whole `uv run pytest -q`, focused `uv run pytest tests/unit/ai -q`, `uv run ruff check .` and `uv run mypy app`; all exited 0: whole suite 546 passed in 116.40s, focused AI suite 19 passed in 1.03s, ruff all checks passed, and mypy no issues in 92 source files. `git diff --check` also exited 0. No network or paid API calls were made.


## Milestone C / P2C - supplier catalog, versioned import and rule matching (2026-12-10)

Branch: `PromptSmithX/p2c-suppliers`.

Completed the supplier registry, versioned CSV/JSON catalog importer (`MAX_BYTES = 5 MiB`, `MAX_ROWS = 5000`), immutable `BlankRevision` + `PrintTemplate` query assembly, deterministic rule-based `SupplierMatchingServiceImpl` (`matcher_version = "match.v1"`), match review workflow, synthetic fixture catalog (`DEMO-SUPPLIER` with 5 specimens), and all `/api/v1/suppliers*`, `/api/v1/blanks/{id}`, `/api/v1/matches/{id}/review`, and `/api/v1/sourcing-requests` routes. Restored four shared files (`backend/app/schemas/intelligence.py`, `backend/openapi.json`, `backend/tests/integration/migrations/test_phase2.py`, `frontend/lib/api/generated.ts`) to `main` after an earlier merge commit had dropped `main`'s P2B/P2A updates, bringing `git diff main -- backend/openapi.json` back to empty.

Architecture decisions:

- Public competitor products are never treated as suppliers; `seed_demo_catalog` enforces `data_origin == fixture` and imports `backend/tests/fixtures/suppliers/demo_catalog.csv` through the real `preview_import` and `commit_import` pipeline.
- Catalog preview is side-effect-free and idempotent by `(supplier_id, file_hash)`, normalizing `dimensions_mm` (`mm`, `cm`, `in`) to `mm` while preserving `raw_rows` in `supplier_imports.report`. Commit runs in a savepoint, creates new `BlankRevision` rows only when `content_hash` changes, and defaults missing template geometry to `template_unknown`.
- `match.v1` uses indexed SQL candidate retrieval (`product_type` + `SYNONYMS`, `market`, `approved`/`candidate` suppliers, matching `data_origin`), requires supplier-specific `tolerances.size_mm` (no universal 5% tolerance), treats `analysis.physical_hypotheses` strictly as `inferred` (never `verified`), classifies `exact_verified` / `compatible_with_changes` / `candidate_unverified` / `incompatible`, and creates idempotent `SourcingRequest` rows when no eligible match exists.
- `review_match` requires admin role and non-empty reason, enforces optimistic `review_status == pending` (409 otherwise), and blocks accepting `incompatible` matches.

Modified / added files:

- `backend/app/suppliers/__init__.py`
- `backend/app/suppliers/registry.py`
- `backend/app/suppliers/importer.py`
- `backend/app/suppliers/queries.py`
- `backend/app/suppliers/matching.py`
- `backend/app/suppliers/demo.py`
- `backend/app/api/suppliers.py`
- `backend/tests/fixtures/suppliers/README.md`
- `backend/tests/fixtures/suppliers/demo_catalog.csv`
- `backend/tests/integration/suppliers/test_catalog_matching.py`
- `backend/tests/api/suppliers/test_suppliers_api.py`
- `docs/modules/p2c-suppliers.md`
- `docs/architecture/implementation-log.md`

Validation (PowerShell, `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2c'`):

| Directory | Exact command | Result |
| --- | --- | --- |
| backend | `uv run pytest -q tests/api/suppliers/test_suppliers_api.py tests/integration/suppliers/test_catalog_matching.py tests/integration/migrations/test_phase2.py` | exit 0; 32 passed in 6.22s |
| backend | `uv run pytest -q` | exit 0; 533 passed in 167.35s |
| backend | `uv run ruff check .` | exit 0; all checks passed |
| backend | `uv run mypy app` | exit 0; no issues found in 98 source files |
| root | `git diff main -- backend/openapi.json` | exit 0; empty diff |

Remaining blockers: none. No live crawling, no network calls, no paid API calls, no merge, and no push were performed.

## P2B — Milestone B: Market Intelligence & AI Vision (Text-Only)

Implemented the pinned market intelligence pipeline, transparent `score.v1` scoring, text-only `vision.v1` analysis with `ProductAnalysisV1` validation, mock fixtures, `IntelligenceServiceImpl`, `run_pending_analyses`, the `/opportunities` + `/products/{id}/analyses` + `/opportunities/{id}/matches` API routes, the `pawfecthouse_p2` §4.2 synthetic fixture suite, and unit/integration/API tests.

Modified/created files (all within P2B owned scope):
- `backend/app/intelligence/__init__.py`
- `backend/app/intelligence/manifests.py`
- `backend/app/intelligence/scoring.py`
- `backend/app/intelligence/prompts/__init__.py` (if present) / `backend/app/intelligence/prompts/vision_v1.py`
- `backend/app/intelligence/mock_fixtures.py`
- `backend/app/intelligence/vision.py`
- `backend/app/intelligence/queries.py`
- `backend/app/intelligence/service.py`
- `backend/app/intelligence/runner.py`
- `backend/app/api/intelligence.py`
- `backend/tests/fixtures/pawfecthouse_p2/*` (manifest + 8 synthetic HTML fixtures)
- `backend/tests/intelligence/test_scoring.py`
- `backend/tests/intelligence/test_manifests_and_vision.py`
- `backend/tests/intelligence/test_intelligence_api.py`
- `docs/modules/p2b-intelligence.md`
- `docs/architecture/implementation-log.md`

Verification commands and results:
- `cd backend; uv run ruff check .` -> `All checks passed!` (exit 0)
- `cd backend; uv run mypy app` -> `Success: no issues found in 102 source files` (exit 0)
- `cd backend; $env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2b"; uv run pytest -q` -> `522 passed in 129.37s (0:02:09)` (exit 0)
- OpenAPI check (`create_app().openapi() == json.loads(Path('openapi.json').read_text())`) -> `MATCH: True`, `PATH DIFFS: []`

Architecture decisions:
- Pinned `physical_spec` (with `description_raw`/`specification_raw` stripped) and `market_context` onto `AnalysisInputManifestV1` in `manifests.py` to match `main` commit `74b8c50`.
- `POST /opportunities/{id}/matches` uses a local `get_registry` dependency in `app/api/intelligence.py` (raises 503 until P2E/P2G wires the shared `ServiceRegistry`; tests override `get_registry`).
- `check_result` treats any non-null `ProductSpec` field whose `field_evidence` observation is `"observed"` or unspecified as authoritative, marking contradicting model hypotheses as `ObservationBasis.CONFLICT` without mutating `ProductSpec`.

Remaining blockers: None. No paid API calls, no network in tests, no merge, no push.

## Milestone E (P2E): Workflow Orchestration, Budget, Muse Visuals, and Provider Status

### Completed functionality
- **AI Budget & Usage (`app/ai/budget.py`, `app/ai/usage.py`)**: Atomic budget reservation using `pg_advisory_xact_lock` on `day:<Asia/Ho_Chi_Minh date>` and `WorkflowRun` row locks, zero reservation for mock profile, conservative `ai_gemini_max_cost_per_call_usd` reservation for configured calls, token-based cost reconciliation (`reconcile_reservation`), unused release (`release_reservation`), uncertain reservation retention (`mark_reservation_uncertain`), and `AIUsageEvent` recording.
- **Muse Visuals & QA (`app/workflows/visuals.py`)**: `VisualServiceImpl` implementing `VisualService`, `visual_prompts.v1` prompt builder (never using competitor images or final customer names), idempotent `ImageGeneration` + `IdeaVisual` creation respecting `ai_max_images_per_idea` and run `max_images`, and `VisualQARubricV1`.
- **Workflow Queue, Registry & Stages (`app/workflows/registry.py`, `app/workflows/queue.py`, `app/workflows/stages/`)**: Lazy `ServiceRegistry` (`default_registry()`, `get_registry()`), `FOR UPDATE SKIP LOCKED` stage queue with lease owner fencing, heartbeat, expired lease recovery, and `AIProviderError` classification. Stage handlers for `select_candidates`, `enrich`, `match_blank`, `propose`, `validate`, `generate_visual` (with `concept_artwork` -> `product_mockup` dependency and `available_at` polling), `visual_qa`, and `publish_to_review_feed`.
- **Engine, Scheduler, Worker Hook & CLI (`app/workflows/engine.py`, `app/workflows/scheduler.py`, `app/jobs/worker.py`, `app/cli.py`)**: `create_run`, `refresh_run`, `cancel_run`, `retry_stage_job` (enforcing `confirm_ambiguous=true` for `AMBIGUOUS` stage jobs), `drain_workflow`, optional `WorkflowScheduler` (`WORKFLOW_SCHEDULER_ENABLED`), round-robin tick fairness in `Worker.drain()`, and `python -m app.cli dev-run`.
- **REST API (`app/api/development_runs.py`, `app/api/ai_status.py`)**: Implemented `/development-runs*` (HTTP 202 on create, `Idempotency-Key`, cursor pagination, cancel, stage retry) and `/ai/providers/status`, `/ai/usage` without altering `backend/openapi.json`.

### Modified / Added files
- `backend/app/ai/budget.py`, `backend/app/ai/usage.py`
- `backend/app/workflows/errors.py`, `backend/app/workflows/registry.py`, `backend/app/workflows/queue.py`, `backend/app/workflows/visuals.py`, `backend/app/workflows/engine.py`, `backend/app/workflows/scheduler.py`
- `backend/app/workflows/stages/__init__.py`, `backend/app/workflows/stages/context.py`, `backend/app/workflows/stages/handlers.py`
- `backend/app/jobs/worker.py`, `backend/app/cli.py`
- `backend/app/api/development_runs.py`, `backend/app/api/ai_status.py`
- `backend/tests/integration/workflows/*`
- `docs/modules/p2e-workflow.md`, `docs/architecture/implementation-log.md`

### Architecture decisions
- `POST /api/v1/development-runs` sets `response.status_code = 202` at runtime while preserving the frozen OpenAPI `"200"` response schema in `backend/openapi.json` so Wave B schema compatibility is preserved.
- `day:<Asia/Ho_Chi_Minh date>` budget cap checks use `pg_advisory_xact_lock` alongside `FOR UPDATE` on `AIBudgetReservation` and `WorkflowRun` so concurrent reservations serialize even when no prior rows exist for the day.
- `generate_visual` defers via `RETRY_WAIT` + `available_at` without consuming retry `attempt`s while polling W6 `ImageGeneration` ticks, and enforces `concept_artwork` completion before requesting `product_mockup`.

## Milestone D / P2D - AI Creative Engine, validation, dedup, reviews, designer brief (2026-12-10)

Branch: `PromptSmithX/p2d-creative`.

Completed the AI Creative Engine (`app/creative/*`) and `/api/v1/ideas*` routes (`app/api/ideas.py`):
- Context assembly (`app/creative/context.py`): assembles manifest, latest succeeded analysis creative features (without competitor artwork), eligible supplier match (`exact_verified`, or `compatible_with_changes`/`candidate_unverified` with accepted human review), blank revision, print templates, and prior summaries in the same origin.
- Proposal (`app/creative/service.py`, `app/creative/prompts/creative_v1.py`): bounded candidate generation (`max_ideas <= 10`) with exploration-only strategy mix guidance, external provider calls outside DB transactions, `AIUsageEvent`/`WorkflowEvent` recording, one bounded envelope/candidate repair attempt before dropping with recorded reason, server-side ID filling, per-idea transactions with `pg_advisory_xact_lock`, and idempotent replay.
- Validation (`app/creative/validation.py`, `app/creative/geometry.py`): deterministic `ValidationReportV1` covering schema, declarative `visible_when`, dependency/repeat cycles, defaults, count bounds and layout variant coverage, asset slots, normalized zone bounds, template safe region and hole exclusions, physical readability (`min_type_pt`), missing template (`needs_review` + `concept_only`), and IP heuristic warnings.
- Deduplication (`app/creative/dedup.py`): canonical SHA-256 fingerprint for exact duplicate reuse (`creative.duplicate_rejected`) and token-Jaccard near-duplicate detection (`>= near_threshold`) linking to the existing `ConceptFamily` with `needs_review` and persisted comparison breakdown.
- Revisions, reviews, briefs, and API (`app/creative/brief.py`, `app/creative/queries.py`, `app/api/ideas.py`): immutable revisions with parent pinning and revalidation, append-only reviews with `expected_revision_id` optimistic check (`409 stale_revision`), rejection reason enforcement (`422`), `review_ready` approval gate (`409`), approval-gated `DesignerBriefV1` + Markdown brief (`"concept only - not print-ready"` + Vietnamese designer guidance), cursor pagination/filtering, and `POST /ideas/{id}/visuals` delegating to `get_registry().visuals.request_visuals`.
- Mock fixtures (`app/creative/mock_fixtures.py`): deterministic `[MOCK]`/`SYNTHETIC` fixture ideas grounded in blank geometry for `DataOrigin.FIXTURE`.

Architecture decisions:
- Fixed `MockStructuredProvider` JSON serialization compatibility by emitting `list(rect)` instead of `tuple` in `mock_fixtures.py`.
- Added `review_id` and `revision_id` optional parameters to `CreativeServiceImpl.review` / `revise` so `POST /ideas/{id}/reviews` and `/revisions` enforce `Idempotency-Key` deterministically under `ProductIdea` row lock.
- Used `Annotated[..., Depends(...)]` aliases in `app/api/ideas.py` to satisfy ruff `B008` while keeping OpenAPI identical to `backend/openapi.json`.

Modified / added files:
- `backend/app/creative/__init__.py`
- `backend/app/creative/errors.py`
- `backend/app/creative/context.py`
- `backend/app/creative/geometry.py`
- `backend/app/creative/validation.py`
- `backend/app/creative/dedup.py`
- `backend/app/creative/brief.py`
- `backend/app/creative/mock_fixtures.py`
- `backend/app/creative/queries.py`
- `backend/app/creative/service.py`
- `backend/app/creative/prompts/__init__.py`
- `backend/app/creative/prompts/creative_v1.py`
- `backend/app/api/ideas.py`
- `backend/tests/unit/creative/test_validation_and_dedup.py`
- `backend/tests/integration/creative/test_creative_service_and_api.py`
- `docs/modules/p2d-creative.md`
- `docs/architecture/implementation-log.md`

Validation (`$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2d"`):
- `cd backend; uv run pytest tests/unit/creative tests/integration/creative -q --tb=short`: exit 0; 16 passed (11 unit, 5 integration).
- `cd backend; uv run pytest -q --tb=short`: exit 1; 547 passed, 1 failed (`tests/integration/migrations/test_phase2.py::test_phase1_rows_survive_upgrade_downgrade_upgrade`, which hardcodes `assert database_url.endswith("/pod_test_p2a")`).
- `cd backend; uv run ruff check .`: exit 0; all checks passed.
- `cd backend; uv run mypy app`: exit 0; no issues found in 103 source files.
- OpenAPI comparison against `backend/openapi.json`: `MATCH: True`.

## Milestone F / P2F - Employee UI (2026-12-10)

Completed the Phase 2 frontend workspace on top of the frozen OpenAPI client (`frontend/lib/api/generated.ts`), keeping all existing Phase 1 routes, components, and tests intact.

### Completed functionality
- **Navigation & Overview**: Sidebar groups (Nghiên cứu, Phát triển, Tiện ích, Cài đặt) and `DevelopmentOverview` on `/` showing `ProviderStatus`, missing-catalog warning, and latest run `RunCountersV2` with explicit freshness note and no fake totals.
- **Opportunities** (`/opportunities`, `/opportunities/[id]`): Grid/table toggle, URL-synced API filters, `ImagePlaceholder` thumbnails, observed price/reviews with scope, raw `Merchant claim` labels, score/coverage + `insufficient_evidence` badge, pinned manifest snapshot, score breakdown with `EvidenceDrawer` links, AI analysis (`observed` vs `inferred` vs `conflict`), supplier match comparisons with `MatchReviewActions`, related ideas, and admin `Phân tích` / `Ghép phôi` actions.
- **Ideas feed & detail** (`/ideas`, `/ideas/[id]`): Default `review_ready` + `pending` feed, responsive 3–5 columns, URL-synced filters, keyboard navigation (`j`/`k`/arrows + `Enter`), `BulkApprove` with per-item error reporting (including 409 stale revision), reject modal requiring reason code + explanation, 3-column comparison header (`concept only` label), 7 tabs (`Tổng quan`, `Thị trường`, `Phôi`, `Artwork`, `Cá nhân hóa`, `QA`, `Brief`), SVG `ZoneOverlay`, `PersonalizationBlueprint` (`Bản thiết kế tĩnh, không phải preview`), authenticated `StoredVisual` + `VisualGeneration` with ambiguous retry confirmation, revision history, review notes, and approval-gated `DesignerBrief` `.md` download.
- **Suppliers & Blanks** (`/suppliers`, `/suppliers/[id]`, `/blanks/[id]`): Supplier list & creation modal, sourcing requests tab, blanks table with API filters, template readiness badges and missing-geometry warnings, 2-step CSV/JSON import wizard (`preview` -> explicit `commit`), and blank revision/template history.
- **Run Center & AI Settings** (`/development-runs`, `/development-runs/[id]`, `/settings/ai`): Create run dialog with server validation error display, polling while active, honest unknown-total counters, event log, cancel, ambiguous stage retry confirmation, translated provider readiness codes without secrets, and paginated AI usage table.
- **Tests & Docs**: Added `frontend/tests/phase2-pages.test.tsx`, `frontend/e2e/phase2.spec.ts` (skipped unless `E2E_PHASE2=1`), and `docs/modules/p2f-frontend.md`.

### Modified / Added files
- `frontend/app/opportunities/page.tsx`, `frontend/app/opportunities/[id]/page.tsx`, `frontend/app/ideas/page.tsx`, `frontend/app/ideas/[id]/page.tsx`, `frontend/app/suppliers/page.tsx`, `frontend/app/suppliers/[id]/page.tsx`, `frontend/app/blanks/[id]/page.tsx`
- `frontend/components/opportunities.tsx`, `frontend/components/opportunity-detail.tsx`, `frontend/components/suppliers.tsx`, `frontend/components/idea-detail.tsx`, `frontend/components/idea-visual.tsx`
- `frontend/lib/api/phase2.ts`, `frontend/tests/phase2-pages.test.tsx`, `frontend/e2e/phase2.spec.ts`
- `docs/modules/p2f-frontend.md`, `docs/architecture/implementation-log.md`

### Verification commands and results
- `cd frontend; npm run lint` -> exit 0 (0 errors, 0 warnings)
- `cd frontend; npm run typecheck` -> exit 0
- `cd frontend; npm test` -> exit 0 (10 test files, 67 passed)
- `cd frontend; npm run build` -> exit 0 (18 routes built)

### Architecture decisions & remaining blockers
- Reused `ImagePlaceholder` for market product thumbnails and `outputBlob` (`StoredVisual`) for authenticated Muse-generated assets so no external URLs or opaque storage keys are ever used as `<img>` sources.
- Phase 2 Playwright E2E spec (`frontend/e2e/phase2.spec.ts`) is gated behind `E2E_PHASE2=1` until P2G integrates the backend routes.


## P2F review round 1: Prettier formatting and component decomposition (2026-12-10)

Addressed all review items in a new commit without changing behaviour:
1. Ran `npx prettier --write` on every created/modified file under `frontend/` (`app/**`, `components/**`, `lib/api/phase2.ts`, `e2e/phase2.spec.ts`, `tests/**`).
2. Split oversized components so each component stays concise and focused:
   - `frontend/components/ideas.tsx` -> `idea-filters.tsx`, `idea-card.tsx` (`IdeaCard`, `handleIdeaGridKeyDown`), `ideas.tsx`.
   - `frontend/components/development-runs.tsx` -> `development-run-form.tsx` (`CreateDevelopmentRun`), `development-run-parts.tsx` (`DevelopmentCounters`, `StageRetry`, `RunEventItem`), `development-runs.tsx`.
   - `frontend/components/idea-detail.tsx` -> `idea-brief.tsx` (`DesignerBrief`, `IdeaComparisonHeader`, `IdeaAuditPanels`), `idea-tabs.tsx` (`IdeaTabs`, `IdeaArtworkTab`, `IdeaQaTab`), `idea-detail.tsx`.
   - `frontend/components/opportunities.tsx` -> `opportunity-views.tsx` (`MerchantClaimsList`, `OpportunityFilters`, `OpportunityCard`, `OpportunitiesTable`), `opportunities.tsx`.
   - `frontend/components/opportunity-detail.tsx` -> `opportunity-matches.tsx` (`MatchReviewActions`, `OpportunityMatchesSection`), `opportunity-sections.tsx` (`OpportunityScoreSection`, `OpportunityAnalysisSection`), `opportunity-detail.tsx` (`OpportunitySummary`, `OpportunityDetail`).
   - `frontend/components/suppliers.tsx` -> `supplier-detail.tsx` (`BlankFilters`, `BlanksTable`, `SupplierDetail`), `blank-detail.tsx` (`BlankDetailView`), `suppliers.tsx`.
3. Removed stray `0.26.0` file from the worktree root.
4. Kept the honest `Chi phí theo bước: chưa rõ` placeholder in `RunEventItem` (`development-run-parts.tsx`) without faking stage totals or spend.
5. Re-ran in `frontend/`: `npm run lint` (0 errors, 0 warnings), `npm run typecheck` (exit 0), `npm test` (10 files, 67 passed), `npm run build` (18 routes built).

## Milestones E/F / P2G — integrated offline vertical slice (2026-12-10)

Base: `e5a423c642af07e3ec2fc705ffc4df16b1d47994`; branch `PromptSmithX/p2g-integration`. Verified `git merge-base --is-ancestor e5a423c HEAD` exited 0 before work. Resumed the previous worker's uncommitted integration changes, reviewed them, removed its stray untracked `0.26.0`, and completed the remaining acceptance work.

Completed functionality and decisions:

- Intelligence/ideas routes now use the shared real service registry while retaining FastAPI dependency overrides. Matching is synchronous; image requests use the existing W6 queue.
- Vision and creative proposal use `app.ai.budget` with the same configured Asia/Ho_Chi_Minh daily cap and workflow run cap. Async stage context reuses the first reservation; a repair reserves additional budget on the same run. Mock reservations are zero. Invalid/content-blocked output retains conservative consumed cost; timeouts/network/unknown outcomes retain uncertain cost. Explicit refusals release unused reservations. External calls stay outside transactions; failed analyses cannot advance as successful enrichment.
- The shared worker gives pending product analyses one tick per round alongside image/workflow/crawl work. Queued mock and configured rows remain provider/model separated; configured processing requires live readiness. The acceptance test forces a new manifest policy and asserts `queued` before draining, then `succeeded` afterward.
- Registry mock QA returns a schema-valid labeled rubric. Intelligence and creative services register context-bound fixture factories, producing six distinct original labeled concepts grounded in the demo circle blank. Five new SYNTHETIC ceramic products supply distinct niches; no quota padding or invented business observations were added. The canonical ceramic fixture URL now resolves its second snapshot instead of producing a missing-fixture error.
- Rule matching normalizes observed print-technology spelling and equivalent circle diameter/width/height comparisons. Market filtering may use the observed locale region when country is absent, rejecting conflicting US currency; it does not rewrite observed specs.
- `demo-phase2 --target-ideas 5` runs fixture crawls, seeds the synthetic catalog, creates a fixture/mock workflow, drains it in-process, and prints actual counters, run-scoped idea IDs, and blocked reasons. It restores temporary source seed URLs. Repetition creates crawl/workflow history but reuses products, ideas, visuals and reviews; all budget reservations are zero. Run counters describe outcomes, including reused artifacts; run spend/image-request totals describe work charged/created in that run, so replay can report twelve reused successful images with zero new image requests.
- Run-scoped drains filter image ticks by the linked workflow, leaving unrelated image work untouched. A regression test proves that an unrelated queued Muse image is not claimed.
- Run detail renders real stage counts/timestamps/spend and total reservations/consumption/uncertainty. Event rows use available stage spend and retain unknown text where absent. Existing opportunity and idea actions work against the real API.
- Browser acceptance covers fixture labels, market/blank/artwork tabs, loaded stored image bytes, approval and reload, actual Markdown download contents, supplier SKU, opportunity score/coverage, and run stages/spend. Every browser request outside localhost/127.0.0.1 (apart from local blob/data URLs) is aborted. Eight PNG screenshots at 1440px desktop and 390px mobile are saved under `docs/architecture/screenshots/`; mobile captures scroll to the main page content. Screenshots were visually inspected; mock image bytes are deterministic color placeholders, not a live artwork-quality claim.
- Test isolation now clears the validated worker-specific test DB at session start and around tests using independently committed sessions. Transaction/savepoint tests retain their original rollback isolation and assertions. No application DB, migration, model, frozen schema, generated API client or OpenAPI file changed. Playwright transient output directories are ignored.

Validation environment (PowerShell): every pytest command explicitly set `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2g'`; pytest was serial throughout. Demo and API commands explicitly set `$env:DATABASE_URL` to that same URL, `MUSE_PROVIDER=mock`, `AI_IMAGE_PROVIDER=mock`, `AI_VISION_PROVIDER=mock`, `AI_REASONING_PROVIDER=mock`, `AI_LIVE_ENABLED=false`, `AI_WORKFLOW_ENABLED=false`, and `CRAWL_LIVE_ENABLED=false`.

| Directory | Exact command | Result |
| --- | --- | --- |
| backend | `uv run pytest -q --tb=short` | Final exit 0: **575 passed, 2 skipped in 188.77s (0:03:08)**; preceding successful full run: 575 passed, 2 skipped in 179.84s |
| backend | `uv run pytest tests/integration/e2e/test_vertical_slice.py -q --tb=short` | Final exit 0: **8 passed in 30.66s**, including the strengthened queued-analysis assertion; earlier focused run: 8 passed in 31.95s |
| backend | `uv run ruff check .` | Exit 0: All checks passed |
| backend | `uv run mypy app` | Exit 0: Success, no issues in 130 source files |
| backend | `uv run python -` with `assert create_app().openapi() == json.loads(Path('openapi.json').read_text(encoding='utf-8'))` | Exit 0: True; frozen contract unchanged |
| frontend | `npx --no-install prettier --write components/development-runs.tsx components/development-run-parts.tsx e2e/phase2.spec.ts` | Exit 0; final E2E formatting rerun also exit 0 |
| frontend | `npm run lint` | Exit 0, no errors/warnings |
| frontend | `npm run typecheck` | Exit 0 |
| frontend | `npm test` | Exit 0: **10 test files, 67 passed** |
| frontend | `$env:NEXT_PUBLIC_API_BASE_URL='http://localhost:8010/api/v1'; npm run build` | Exit 0; optimized production build, existing and Phase 2 routes |
| backend | `uv run python -m app.cli demo-phase2 --target-ideas 5` | Exit 0 twice; both succeeded, identical six idea IDs, six ready ideas, twelve images, five sourcing-required, zero budget dollars |
| backend | `uv run uvicorn app.api.main:create_app --factory --host 127.0.0.1 --port 8010` | Ready against pod_test_p2g; `DEV_DEMO_ROLE=admin`, `APP_ENV=development`, empty API_KEYS, `FRONTEND_ORIGIN=http://localhost:3010`, mock-only flags above |
| frontend | `npm run start -- --port 3010` | Ready; production build points to port 8010 |
| frontend | `$env:E2E_PHASE2='1'; $env:E2E_BASE_URL='http://localhost:3010'; npm run e2e -- e2e/phase2.spec.ts` | Exit 0: **1 passed (6.9s)**; preceding browser run: 1 passed (5.7s) |
| root | `git diff --check` | Exit 0 |

Final Playwright result line: `1 passed (6.9s)`.

Earlier diagnostics, all resolved: the first full run returned 28 failed/542 passed/2 skipped because one new assertion still expected two matches after expansion to six, and committed E2E rows leaked into later tests; the existing tests were not weakened. An overly broad truncate-before-every-test run was interrupted and replaced with the narrower committed-session isolation above. Temporary mypy errors from the SQL filter/type narrowing and a frontend optional-stage TypeScript error were fixed and checks rerun. An ad-hoc OpenAPI comparison initially omitted explicit UTF-8 on Windows; the explicit UTF-8 comparison passes, and there is no OpenAPI diff.

Modified paths:

- `.env.example`, `.gitignore`, `README.md`
- `backend/app/ai/{budget,registry}.py`
- `backend/app/api/{ideas,intelligence}.py`
- `backend/app/cli.py`
- `backend/app/creative/{mock_fixtures,service}.py`
- `backend/app/imagegen/worker.py`
- `backend/app/intelligence/{manifests,mock_fixtures,runner,vision}.py`
- `backend/app/jobs/worker.py`
- `backend/app/suppliers/matching.py`
- `backend/app/workflows/engine.py`, `backend/app/workflows/stages/handlers.py`
- `backend/tests/conftest.py`, `backend/tests/integration/e2e/test_vertical_slice.py`
- `backend/tests/fixtures/pawfecthouse_p2/{manifest.json,collection-dup-a.html,coastal-ceramic-circle-ornament.html,family-ceramic-circle-ornament.html,memorial-ceramic-circle-ornament.html,pet-ceramic-circle-ornament.html,winter-ceramic-circle-ornament.html}`
- `frontend/components/{development-runs,development-run-parts}.tsx`, `frontend/e2e/phase2.spec.ts`
- `docs/modules/p2e-workflow.md`, this log, and the eight PNGs in `docs/architecture/screenshots/`

Remaining limitations: no offline acceptance blockers. Live Gemini/Muse pilot was not run and requires owner approval/keys; a real supplier catalog is absent; live crawl remains paused. No paid provider calls, external network, compose stack, applied migration edits, merge into main, or push occurred. The dedicated test DB is left seeded for review; test app servers are stopped after acceptance.

Final demo stdout (first execution and replay):
```json
{"run_id": "d185bb8c-a91c-4700-a1f4-7c8cd600ae57", "status": "succeeded", "data_origin": "fixture", "counters": {"matched": 6, "analyzed": 11, "eligible": 11, "qa_failed": 0, "review_ready": 6, "ideas_proposed": 6, "images_succeeded": 12, "sourcing_required": 5, "validation_failed": 0, "duplicate_rejected": 0}, "idea_ids": ["d0447b2b-137e-4516-ab0c-90544b4771d4", "c228b98d-9f67-4d4f-9f5b-5a453c3dbaa3", "e891fa94-12bc-4195-9e80-fb489aa47372", "2f815dc5-21b5-4500-a29a-77e32bec96c3", "ec158d40-1caf-4ce1-b591-904ce5f5b282", "78ad265b-3312-468d-9838-bcf61d5f997d"], "blocked_reasons": []}
{"run_id": "6e9e87d5-f086-4704-aa06-0a1b7d052305", "status": "succeeded", "data_origin": "fixture", "counters": {"matched": 6, "analyzed": 11, "eligible": 11, "qa_failed": 0, "review_ready": 6, "ideas_proposed": 6, "images_succeeded": 12, "sourcing_required": 5, "validation_failed": 0, "duplicate_rejected": 0}, "idea_ids": ["d0447b2b-137e-4516-ab0c-90544b4771d4", "c228b98d-9f67-4d4f-9f5b-5a453c3dbaa3", "e891fa94-12bc-4195-9e80-fb489aa47372", "2f815dc5-21b5-4500-a29a-77e32bec96c3", "ec158d40-1caf-4ce1-b591-904ce5f5b282", "78ad265b-3312-468d-9838-bcf61d5f997d"], "blocked_reasons": []}
```

Post-browser database verification (`uv run python -` with SQLAlchemy count queries against the explicit DATABASE_URL): 12 market products, 6 product ideas, 12 idea visuals, 12 image generations, 1 persisted review, and total reservation amount USD 0.000000.
