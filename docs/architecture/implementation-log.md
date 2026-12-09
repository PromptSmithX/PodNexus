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
