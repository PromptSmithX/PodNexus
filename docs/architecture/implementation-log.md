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
