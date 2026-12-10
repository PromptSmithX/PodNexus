# Master spec v4 implementation progress

## M4H — End-to-end integration, offline E2E, Playwright & docs (2026-12-10)

Implemented on child worktree `m4h-integration` on top of local `main` (`64c8426`).
No live Gemini, Muse, Printify or competitor calls, no push, no main merge, and
no `pod-final` database modifications were performed. All backend pytest runs
explicitly set `TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4h`
and ran serially. Playwright E2E ran against an isolated `PODNEXUS_PROJECT=pod-m4h-e2e`
compose stack (`55433`/`8001`/`3001`, `CRAWL_LIVE_ENABLED=false`), stopped afterwards.

### What works

- **Layer-first stage wiring (`backend/app/workflows/stages/handlers.py`, `backend/app/workflows/engine.py`)**:
  - `handle_match_blank` waits on active `SupplierSyncRun`s, propagates sync
    credentials blockers, auto-accepts non-incompatible Printify candidates for
    `layer_first` draft execution, and returns `BLOCKED_NO_MATCH` when no match exists.
  - `handle_validate` routes `layer_first` runs to `plan_artwork -> execute_artwork -> compose_qa -> export_package -> publish_to_review_feed`.
  - `handle_plan_artwork` handles blocked geometry plans, reuses completed plans safely across runs, and updates `RunCountersV2` (`sync_artwork_counters`) from persisted rows.
  - `handle_execute_artwork` drives `tick_plan` (deferred until terminal; maps `blocked`/`ambiguous`).
  - `handle_compose_qa` triggers at most `artwork_qa_retry_max` targeted retries via `retry_task(..., allow_succeeded=True)` on failing generative tasks, then advances to `export_package` -> `publish_to_review_feed`.
- **Offline Printify transport & compose integration (`backend/app/suppliers/connectors/printify_fixture.py`, `backend/app/suppliers/sync.py`, `backend/app/setup/runs.py`, `backend/app/cli.py`, `scripts/podnexus.ps1`, `scripts/podnexus.sh`)**:
  - In-process `fixture_printify_transport()` selected by `offline` profile on `WorkflowRun` (never by missing credentials).
  - `seed-offline` CLI command seeds `pawfecthouse` fixture market idempotently during `podnexus setup`.
  - `PODNEXUS_PROJECT` env override added to `scripts/podnexus.ps1`/`.sh`.
- **Integration defect fixes**:
  - Unified duplicate `idea_plan` / `_plan` helpers in `backend/app/api/artwork.py`.
  - Added `workflow_run_id` query filter to `GET /api/v1/ideas` (`backend/app/api/ideas.py`, `backend/app/creative/queries.py`), regenerated `backend/openapi.json` and `frontend/lib/api/generated.ts`, and wired it in `frontend/components/ideas.tsx` and `frontend/components/development-runs.tsx`.
  - Fixed circular import in `backend/app/suppliers/{matching,importer,registry}.py` when `worker` imports `default_registry()`.
  - Guarded empty `geometry.safe` in `backend/app/creative/validation.py` and Printify placeholder pixel fallback (`canvas_w`/`canvas_h` > 1) in `backend/app/artwork/layer_planner.py`.
  - Allowed `uv_print` <-> `sublimation` adaptation in `backend/app/suppliers/matching.py`.
  - Fixed `resume_run` in `backend/app/setup/runs.py` to retry `max_attempts=1` failed `generate` tasks and skip descendants already reset by `retry_task`.
  - Scoped `muse_max_submissions_per_day` in `backend/app/artwork/budget.py` so `profile == "offline"` runs are not blocked by the live `0` default while still enforcing `max_muse_submissions` (and `frontend/components/run-center.tsx` sends `4` for offline).
- **Tests & Docs**:
  - `backend/tests/integration/e2e/test_master_offline.py` (4 E2E tests covering §15.2 assertions, failure+resume, negative cases, ambiguous no-resubmit, and local `doctor`).
  - `frontend/e2e/master.spec.ts` (`E2E_MASTER=1`) verified against `pod-m4h-e2e` with screenshots in `docs/architecture/screenshots/master-*.png`.
  - Updated `README.md` Quickstart, `docs/CONTRACTS.md`, and `docs/implementation/live-pilot.md`.

### Exact verification commands and results

- Backend full suite (`cd backend; $env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4h"; uv run python -m pytest -q`): **796 passed, 2 skipped** (8m09s).
- Backend lint (`cd backend; uv run ruff check .`): **All checks passed!**
- Backend format check on touched files (`uv run ruff format --check ...`): **0 diffs**.
- Backend mypy on touched files (`uv run mypy ...`): **Success: no issues found in 14 source files**.
- Alembic heads (`cd backend; uv run alembic heads`): `b4a0f0000001 (head)` (single head).
- Frontend checks (`cd frontend; npm run lint; npm run typecheck; npm test; npm run build`): **eslint 0 errors, tsc 0 errors, vitest 11 files / 84 passed, next build 15 routes**.
- Playwright E2E (`cd frontend; $env:E2E_MASTER="1"; $env:E2E_BASE_URL="http://localhost:3001"; npm run e2e -- e2e/master.spec.ts`): **1 passed (11.0s)**.
- Local doctor (`powershell -File .\scripts\podnexus.ps1 doctor --json`): **exit 0** (no paid/network calls).

## M4A — frozen foundation (2026-12-10)

Implemented on the child worktree containing local main `cccf587`. M4A provides
the typed foundation for the next six workers; it does not implement their
Printify, setup/CLI, planning, execution, processing/QA/export or frontend flows.
No live Gemini, Muse, Printify or competitor calls, no push, no main merge, and
no application database reset were performed. Every pytest invocation below
explicitly selected `pod_test_m4a` and ran serially with live HTTP forbidden.

### What works

- Six versioned schemas, strict layer/geometry/choice/text validators, normalized
  planner drafts, prompt contracts, cycle-aware DAG validation/topological order,
  deterministic QA aggregation, exact proposed Layra camelCase serialization,
  shared blocker/error types, JSON schema exporter and SYNTHETIC fixtures.
- Additive migration `b4a0f0000001` after `a2f0b17d0001`: ten new tables, supplier
  connector and blank identity/geometry/link metadata, widened stage checks,
  partial active-sync uniqueness, immutable task-attempt snapshots and the
  specified plan/task/QA/package/quota keys. Populated Phase 2 rows survive two
  upgrade cycles with a downgrade between them; base roundtrip also passes.
- Restricted setup dotenv source takes priority over env and `.env`; settings
  reload on path/mtime/size change. Atomic updates preserve/delete keys and
  roundtrip quotes, slashes, newlines and literal dollar interpolation syntax.
  Unknown settings log names only; new responses contain no secret fields.
- Added all 18 operations on 16 paths with typed success contracts, authentication,
  admin mutations, and the requested top-level Vietnamese 501 error payload.
  PUT is permitted by CORS. The API retains all 49 previous paths exactly.
- Added workflow fields with legacy defaults and eight zero-default counters.
  Regenerated OpenAPI/TypeScript. Existing frontend request creation remains
  compatible, the read-model alias survives OpenAPI input/output splitting, and
  the eight counters have Vietnamese labels.
- Compose passes AI/Gemini/Printify/workflow/quota settings with safe defaults;
  API mounts the secrets directory writable and worker mounts it read-only.
  Added numpy without upgrading the existing locked packages.

### Files changed

Backend production: `app/artwork/{__init__,contracts}.py`,
`app/models/__init__.py`, `migrations/versions/b4a0f0000001_artwork_foundation.py`,
`app/schemas/{enums,workflow,setup,errors,artwork_api}.py`,
`app/core/{settings,secrets_file}.py`,
`app/api/{setup,artwork,automation,main,suppliers,development_runs}.py`,
`app/scripts/export_contract_schemas.py`, `openapi.json`, `pyproject.toml`, `uv.lock`.

Backend tests: `tests/unit/artwork/test_contracts.py`,
`tests/unit/schemas/test_m4_workflow.py`, `tests/unit/test_settings_secrets.py`,
`tests/integration/migrations/test_m4_artwork.py`, `tests/api/test_m4_stubs.py`,
`tests/api/test_foundation.py`, `tests/integration/test_database.py`,
`tests/integration/workflows/test_workflow_api.py`.

Frontend: `lib/api/generated.ts`, `lib/api/{phase2,queries}.ts`,
`components/development-run-parts.tsx`. Root config: `.env.example`,
`docker-compose.yml`. Documentation: `docs/CONTRACTS.md`,
`docs/contracts/artwork-plan-v1.md`, `docs/contracts/fixtures/{README.md,
ornament-plan.example.json,layra-brief.example.json}`,
`docs/contracts/schemas/{ArtworkPlanV1,TaskGraphV1,QAReportV1,LayraManifestV0,
LayerPlanDraftV1,PromptSetDraftV1}.json`, and this progress file.

### Exact verification commands and results

From `backend`:

```powershell
uv add 'numpy>=2,<3'
uv sync --extra dev
uv run python -m app.scripts.export_contract_schemas
uv run python -m app.scripts.export_openapi
$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4a'; uv run pytest -q
$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4a'; uv run pytest -q tests/api/test_foundation.py tests/integration/test_database.py tests/integration/workflows/test_workflow_api.py
$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4a'; uv run pytest -q tests/unit/artwork tests/unit/test_settings_secrets.py tests/unit/schemas/test_m4_workflow.py tests/api/test_m4_stubs.py tests/integration/migrations/test_m4_artwork.py
uv run ruff check .
uv run mypy app
uv run alembic heads
uv run ruff format --check app/api/artwork.py app/api/automation.py app/api/setup.py app/api/development_runs.py app/api/main.py app/api/suppliers.py app/artwork/__init__.py app/artwork/contracts.py app/core/settings.py app/core/secrets_file.py app/models/__init__.py app/schemas/enums.py app/schemas/workflow.py app/schemas/setup.py app/schemas/errors.py app/schemas/artwork_api.py app/scripts/export_contract_schemas.py migrations/versions/b4a0f0000001_artwork_foundation.py tests/api/test_foundation.py tests/api/test_m4_stubs.py tests/integration/migrations/test_m4_artwork.py tests/integration/test_database.py tests/integration/workflows/test_workflow_api.py tests/unit/artwork/test_contracts.py tests/unit/schemas/test_m4_workflow.py tests/unit/test_settings_secrets.py
```

Dependency install and schema exports: exit 0. Whole suite: **660 passed,
2 skipped in 177.85s**. Approved compatibility checks: **23 passed**.
Final focused foundation rerun after the source typing cleanup: **81 passed in 7.39s**.
Ruff: all checks passed. Mypy: no issues in 140 source files. Alembic:
`b4a0f0000001 (head)` only. Format: 26 touched Python files already formatted.

From `frontend`:

```powershell
npm ci --no-audit --no-fund
npm run gen:api
npx prettier --write lib/api/phase2.ts lib/api/queries.ts components/development-run-parts.tsx
npm run lint
npm run typecheck
npm test
npm run build
```

All exit 0 on final execution. Vitest: **10 files, 67 tests passed**. Next 16.5.1
production build compiled, typechecked and generated all 14 static pages.
From root: `git diff --check` passed after removing a trailing blank line.
Staged review also found trailing spaces inside the new migration's literal SQL;
these were removed without changing SQL semantics. Final `git diff HEAD^ --check`
passed, and `uv run ruff format --check migrations/versions/b4a0f0000001_artwork_foundation.py`
reported one file already formatted.

Earlier failed checks were fixed, not waived: the first focused invocation
reported 73 passed, 1 failed, 5 errors (missing local `.pytest_cache` parent and
an output-schema name assumption); a later invocation reported 78 passed,
1 logging-capture failure. Creating the ignored cache directory and fixing the
schema/log assertions yielded 81 focused passes. The first whole suite reported
657 passed, 2 skipped, 3 failed obsolete route/table/stage assertions. Initial
frontend typecheck/build failed on new default fields, schema splitting and
exhaustive labels; lint and 67 tests already passed. Strict typing also caught
the initial callable-source override annotation; the final source implements
`PydanticBaseSettingsSource` directly. Final commands above are clean.

### Decisions and approvals

- Detailed M4A overrides the architecture overview on Muse quota persistence:
  counts use `provider_quota_reservations`; existing USD reservations are unchanged.
- A standalone graph cannot know layer types because its frozen shape has no
  layer-type field. Compiler/executor must bind the plan using validation context
  or `validate_graph(plan)`; this rejects text generation and unknown layer IDs.
  Plan hashing, option binding, capabilities and rights are compiler obligations.
- Attempts are immutable completed snapshots; mutable running/submitted state
  stays on the task and existing image generation. Do not update attempt rows.
- Normalized boxes must have positive area and remain within the unit canvas.
  Customer labels/prompt language is a compiler/planner semantic requirement;
  the schema does not guess English from character sets.
- Direct manifest dumps omit None. Nested manifest responses should opt into
  `response_model_exclude_none=True` when implemented. No imported/rendered status
  is claimed without an actual Layra receipt.
- Settings priority: explicit constructor args, setup file, env, `.env`, file
  secrets. Explicit constructor args preserve deterministic tests. Mode 0600 is
  applied where supported; Windows directory ACL provisioning belongs to setup.
- Coordinator approval `msg_ca037542db64`: minimal compatibility edits to
  `frontend/lib/api/{phase2,queries}.ts` and counter labels. `phase2.createRun`
  derives its type from the input schema and fills the five server-default fields
  because openapi-typescript marks default properties required. The established
  ProductIdeaSpecV1 read alias points to its generated output schema.
- Coordinator approval `msg_e7d323b84418`: update three legacy test assumptions.
  They now assert exactly all 49 original paths plus 16 new paths (74 operations),
  exactly 47 tables including the ten explicitly named new ones, and exactly one
  success for each legacy stage with zero jobs in all four new stages.

### Remaining work and blockers

M4A intentionally freezes authenticated 501 stubs. Downstream workers implement
connector syncing, secret/config APIs and CLI, plan/prompt compilation, execution,
CPU processing/QA/export, scheduling and product UI on these contracts. No live
provider, exporter package, font rights, supplier geometry or Layra integration
has been validated by this foundation task. Those are downstream milestones,
not M4A success claims. No unresolved foundation test/lint/type blocker remains.


## M4G — Operator UI (2026-12-10)

Implemented on child worktree `PromptSmithX/m4g-frontend` on top of merged M4A
(`c8c29b5`). M4G delivers the Vietnamese operator UI for setup/connections,
Run Center one-click execution, Idea Artwork workspace/sandbox/packages, and
Printify supplier sync against the frozen Wave A OpenAPI types (`frontend/lib/api/generated.ts`).
No backend files were modified, no paid/live calls were made, and `frontend/e2e/master.spec.ts`
remains gated by `E2E_MASTER=1` for Wave C integration.

### What works

- `/setup` (`Thiết lập & Kết nối`) with Gemini, Printify, and Muse connection cards,
  masked non-prefilled `password` inputs (`autocomplete="off"`, cleared on save,
  showing only `· đã lưu`), collapsed advanced Gemini model inputs, Muse login
  button, `Kiểm tra` and `Kiểm tra live` with quota confirmation dialog, budget
  caps + live approval checkbox, readiness blockers, and Layra exporter/importer
  boundary card.
- Overview and `/development-runs` Run Center with readiness strip, single primary
  `Chạy end-to-end` (`profile: "pilot"`, per-click `Idempotency-Key`) and
  `run_disabled_reason` display, secondary `Chạy offline (dữ liệu mẫu)` labeled
  `FIXTURE · SYNTHETIC`, `Tự động hằng ngày` schedule toggle, `/development-runs/[id]`
  stage timeline (`plan_artwork`, `execute_artwork`, `compose_qa`, `export_package`),
  real counters, `Thử lại các bước lỗi` (`POST /development-runs/{id}/resume`),
  and `/ideas?workflow_run_id=...` link.
- `/ideas/[id]` `Artwork` tab (default when a plan exists) with ordered layer tree,
  authenticated blob asset preview/download, layer retry confirmation (with
  ambiguous-task checkbox), personalization sandbox (`maxLength` validation +
  350ms debounced `POST /ideas/{id}/artwork-preview` labeled `Xem trước QA - không phải bản render Layra`),
  honest `SupplierLinkBadge` (`Link chi tiết đã xác minh` vs `Link catalog chung - chưa xác minh`),
  `Prompts` / `QA` / `Packages` tabs with `Tải gói Layra` gated to non-stale
  `draft`/`package_validated` packages, plus `/ideas` feed cards and `QA` / `Gói Layra` filters.
- `/suppliers`, `/suppliers/[id]`, and `/blanks/[id]` Printify sync card (`Đồng bộ ngay`,
  freshness, sync history), collapsed `Nhập thủ công (tùy chọn)` CSV/JSON import,
  and honest blank geometry/link/external ID metadata display.

### Files changed

- Frontend routes & API: `frontend/app/setup/page.tsx`, `frontend/lib/api/master.ts`.
- New components: `frontend/components/{setup-connections,run-center,idea-artwork,idea-artwork-feed,sandbox-artwork,supplier-sync}.tsx`.
- Additive component edits: `frontend/components/{sidebar,development-overview,development-runs,idea-tabs,idea-card,idea-filters,ideas,suppliers,supplier-detail,blank-detail}.tsx`.
- Tests & docs: `frontend/tests/master-screens.test.tsx`, `frontend/tests/sidebar.test.tsx`,
  `frontend/e2e/master.spec.ts`, `docs/modules/m4g-frontend.md`, `docs/implementation/master-progress.md`.

### Exact verification commands and results

From `frontend`:

```powershell
npm run lint
npm run typecheck
npm test
npm run build
```

- `npm run lint`: exit 0 (`eslint .`).
- `npm run typecheck`: exit 0 (`tsc --noEmit`).
- `npm test`: exit 0 (**11 test files, 84 passed** including 17 tests in `tests/master-screens.test.tsx`).
- `npm run build`: exit 0 (Next.js 16.5.1 production build, 15 routes generated).

### Decisions and approvals

- Coordinator approval (`msg_d801bb09a0ff`): additive edits to `components/ideas.tsx`,
  `idea-card.tsx`, `idea-filters.tsx`, `blank-detail.tsx`; automation toggle uses
  `GET`/`PUT /automation/schedule` with static hint `Bật sau khi chạy thử live thành công`
  and surfaces API 409 message/action; run-to-ideas links to `/ideas` with `workflow_run_id`
  in URL state (M4H adds backend filter).

### Remaining work and blockers

- Wave C (`m4h-integration`) wires backend endpoints behind the Wave A stubs and
  finalizes `frontend/e2e/master.spec.ts` under `E2E_MASTER=1`.
- No frontend lint, typecheck, unit test, or production build blockers remain.

## M4F — QA, visual review & Layra candidate export (2026-12-10)

Implemented on child worktree `m4f-qa-export` on top of `main` (`c8c29b5`).
No live Gemini, Muse, Printify or competitor calls, no push, no main merge, and
no application database reset were performed. All pytest runs used
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4f` serially.

### What works

- **Fonts**: Copied Geist TTF/WOFF2 fonts from `frontend/node_modules/next/...`
  and added full SIL OFL 1.1 `LICENSE.txt` under `backend/app/artwork/fonts/`.
- **Composer (`backend/app/artwork/composer.py`)**: Deterministic `qa_preview`
  PNG/JPEG renderer (`compose`, `ComposeLayer`, `jpeg`, `png`, `text_font`,
  `font_path`) stacking stored layer PNGs bottom-to-top, cover-fitting
  synthetic portrait/landscape test photos through stored masks, and rendering
  Geist text with outlines, alignment, transforms, and width/height auto-shrink.
- **Artwork QA (`backend/app/artwork/qa.py`)**: `run_artwork_qa` persists
  `artwork_qa_runs` keyed by plan hash, asset hashes, and `artwork-qa.v1.0`.
  Deterministic checks cover required outputs, PNG 8-bit RGBA/sRGB geometry,
  alpha & black/white edge matte risk, choice alignment & protected pixels,
  photo mask IoU/coverage, licensed font/coverage/boundary text, contrast,
  box overlap, upscale ratio, provenance/rights, and asset hash integrity.
  Generates finite stress previews and runs advisory Gemini structured visual
  QA (`VisualQAResponseV1`) via `budgeted_vision` with USD budget reservation.
  Exports `handle_compose_qa` stage adapter for Wave C registration.
- **Layra Export & Validation (`backend/app/artwork/layra_export.py`,
  `backend/app/artwork/package_validation.py`)**: `export_package` creates
  idempotent `layra-artwork-package.v0` ZIPs (sorted entries, 1980-01-01
  timestamps, `manifest.json`, `preview.jpg`, `layers/`, `fonts/`, `source/`,
  `podnexus-sidecar.json`), fails closed on restricted provenance, labels
  `draft` vs `package_validated` and `waiting_layra_import`, and validates via
  `validate_package_zip` (sandbox extraction, path/symlink/size safety,
  `LayraManifestV0` schema, checksums, and recomposed preview comparison).
  Exports `handle_export_package` stage adapter for Wave C registration.
- **API Routes (`backend/app/api/artwork.py`)**: Implemented
  `GET /ideas/{id}/artwork-qa`, `POST /ideas/{id}/artwork-preview`,
  `GET /ideas/{id}/packages`, and `GET /ideas/{id}/packages/{package_id}/download`,
  keeping the remaining four M4E routes as 501 stubs.

### Files changed

- Backend production: `backend/app/artwork/{composer,qa,layra_export,package_validation}.py`,
  `backend/app/artwork/fonts/{geist-regular.ttf,geist-latin.woff2,geist-latin-ext.woff2,LICENSE.txt}`,
  `backend/app/api/artwork.py`.
- Backend tests: `backend/tests/unit/artwork/test_composer_qa_export.py`,
  `backend/tests/integration/artwork/test_export_services.py`,
  `backend/tests/api/test_m4_stubs.py`.
- Documentation: `docs/modules/m4f-qa-export.md`, `docs/implementation/master-progress.md`.

## M4E — DAG executor, Muse binding, CPU processors, budgets & retry (2026-12-10)

Implemented on branch `PromptSmithX/m4e-execution` (child of local `main` `c8c29b5`).
No live Gemini, Muse, Printify or competitor calls, no push, no main merge, and
no application database reset were performed. All pytest runs used
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4e`

## M4C — One-time setup, connections/secrets, doctor & `podnexus` CLI (2026-12-10)

Implemented on a child worktree containing local `main` (`c8c29b5`). Continues and
completes the M4C setup, connections/secrets, doctor, profile/run/resume, scheduler,
worker heartbeat, operator CLI, and `podnexus` wrapper scripts on top of M4A.
No live Gemini, Muse, Printify, or competitor calls, no push, no main merge, and no
application database reset were performed. All `pytest` invocations explicitly set
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4c` and ran
serially with live HTTP forbidden.

### What works

- `backend/app/artwork/executor.py`: `tick_plan` and `retry_task` with row-locked
  DAG scheduling (`SELECT ... FOR UPDATE SKIP LOCKED`), dependency failure
  propagation (`blocked` + `root_task_key`), run cancellation handling, up to 4
  ready CPU tasks per tick, Muse capability probing outside transactions,
  own-generated reference lineage checks (`_own_generated`), `ImageGeneration`
  submission/observation, `BLOCKED_MUSE_AUTH` mapping, immutable
  `artwork_task_attempts` snapshots, deterministic jittered exponential backoff,
  ambiguous non-resubmission, and targeted descendant/QA/package invalidation on
  retry.
- `backend/app/artwork/budget.py`: `reserve_image` / `settle_image` using
  `provider_quota_reservations` with `pg_advisory_xact_lock` and row locks,
  enforcing run `max_muse_submissions` and daily `muse_max_submissions_per_day`
  (0 refuses with `BLOCKED_BUDGET`).
- `backend/app/artwork/processors.py`: deterministic Pillow + NumPy processors
  (`inspect_image`, `normalize`, `recolor`, `photo_mask`,
  `remove_flat_background`, `align`, `layout_text`) with decompression-bomb/MIME
  guards, ICC -> sRGB conversion, byte-identical alpha and protected-mask
  preservation on `recolor`, and edge/seed-box connectivity flood fill on
  `remove_flat_background`.
- `backend/app/artwork/assets.py`: content-addressed asset storage and API views.
- `backend/app/imagegen/provider.py`, `backend/app/imagegen/worker.py`,
  `backend/app/ai/providers/muse_image.py`, `tools/muse-host/supervisor.mjs`:
  `MuseCapabilitiesV1` / `probe_capabilities`, multi-reference `reference_ids`
  upload, `generate_artwork` workflow scoping and cancellation checks,
  `needs_login -> BLOCKED_MUSE_AUTH` mapping, and deterministic 1024x1024
  `MockProvider` test art (with `#ffffff` variant).
- `backend/app/api/artwork.py`: implemented `GET /ideas/{id}/artwork-plan`,
  `GET /ideas/{id}/artwork-assets`, `GET /artwork-assets/{id}/content`, and
  `POST /ideas/{id}/artwork-tasks/{task_key}/retry`.

### Files changed

- Backend production: `app/artwork/{assets,budget,executor,processors}.py`,
  `app/ai/providers/muse_image.py`, `app/api/artwork.py`,
  `app/imagegen/{provider,worker}.py`.
- Muse host: `tools/muse-host/{supervisor.mjs,muse-host.test.mjs}`.
- Backend tests: `tests/unit/artwork/test_processors.py`,
  `tests/integration/artwork/test_executor.py`, `tests/api/test_m4_stubs.py`.
- Documentation: `docs/modules/m4e-execution.md`,
  `docs/implementation/master-progress.md`.

## M4D — Gemini layer planner, prompt compiler, task DAG compiler (2026-12-10)

Implemented on top of merged M4A (`c8c29b5`). M4D implements the layer-first
planning, prompt compilation, sanitization, pixel geometry, and task DAG
compilation services and mock fixtures; workflow stage handler wiring belongs
to M4H, and executor/composer/QA/export belong to M4E/M4F. No live Gemini, Muse,
Printify, or competitor calls were made. Every pytest command explicitly set
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4d` and
ran serially with live HTTP forbidden.

### What works

- `app/artwork/sanitize.py`: `creative_context(...)` and `source_denylist(...)`
  keep only abstract insight fields and strip URLs, domains, HTML, image refs,
  competitor/brand names, and instruction-like text.
- `app/artwork/geometry_px.py`: deterministic `NormBox -> Box` pixel conversion
  (floor origin, ceil extent, clamp to canvas) and `validate_boxes(...)`
  checking text height (>= 3% canvas), text-photo overlap, photo aspect ratio
  ([0.6, 1.67]), safe-area containment, and exclusion overlap.
- `app/artwork/layer_planner.py`: `plan_artwork(sessions, settings, *, idea_revision_id, run_id, reasoning) -> UUID`
  resolves pinned DB inputs, derives canvas from explicit pixel metadata or
  physical dimensions + supplier DPI (respecting `artwork_max_canvas_px` without
  violating DPI), runs budgeted Gemini calls outside DB transactions with at
  most one schema/semantic repair round, enforces the ornament MVP template
  guard using `APPROVED_FONTS["geist-regular"]`, and idempotently persists
  `artwork_plans` (`executable` or `blocked` diagnostic plan).
- `app/artwork/prompt_compiler.py` and `app/artwork/prompts/`: versioned
  `art_direction.v1`, `layer_plan.v1`, and `task_prompts.v1` templates;
  `compile(...)` produces `GenerationPromptV1` with shared art direction, aspect
  wording, verbalized reserved zones, overlay flat-white background instruction,
  denylist enforcement, and strict 1800-char contract bound.
- `app/artwork/task_graph.py`: `compile_task_graph(plan, prompts) -> TaskGraphV1`
  and idempotent `persist_task_graph(session, plan_id, graph) -> list[UUID]`.
  Text, mask, and recolor tasks never map to Muse or consume image budget.
- `app/artwork/mock_fixtures.py` + registration in `app/ai/registry.py`:
  explicit `SYNTHETIC` fixtures for `LayerPlanDraftV1` and `PromptSetDraftV1`.

### Files changed

- Backend production: `app/ai/registry.py`, `app/artwork/fonts_registry.py`,
  `app/artwork/geometry_px.py`, `app/artwork/layer_planner.py`,
  `app/artwork/mock_fixtures.py`, `app/artwork/prompt_compiler.py`,
  `app/artwork/prompts/{__init__,art_direction_v1,layer_plan_v1,task_prompts_v1}.py`,
  `app/artwork/sanitize.py`, `app/artwork/task_graph.py`.
- Backend tests: `tests/unit/artwork/test_{planner,prompt,sanitize,task_graph}.py`,
  `tests/integration/artwork/test_planner_service.py`.
- Documentation: `docs/modules/m4d-planning.md`, `docs/implementation/master-progress.md`.

## M4B — Printify official API connector, catalog sync, product link, geometry status (2026-12-10)

Implemented on the `m4b-printify` child worktree of local `main` (`c8c29b5`). All tests
ran serially against `pod_test_m4b` with `forbid_live_http` active, SYNTHETIC fixtures,
`httpx.MockTransport`, deterministic RNG/sleep, and no paid/live API calls.

### What works

- **Printify connector** (`backend/app/suppliers/connectors/base.py`, `printify.py`):
  `SupplierConnector` protocol and `PrintifyConnector` over `httpx.AsyncClient`
  (`trust_env=False`, 30 s timeout, Bearer auth never logged/redacted in errors,
  `User-Agent` from settings, injectable `transport`). GET-only endpoints:
  `blueprints.json`, `blueprints/{id}.json`, `blueprints/{id}/print_providers.json`,
  `blueprints/{id}/print_providers/{pp}/variants.json?show-out-of-stock=1`, and
  `blueprints/{id}/size_guide.json` (404 treated as absent). Bounded concurrency,
  uniform politeness delay, sync-wide request budget, 401/403 -> `BLOCKED_NO_CREDENTIALS`
  (Vietnamese action), 429 Retry-After + jitter (max 5), 5xx/transport backoff (max 3).
- **Catalog sync & worker integration** (`backend/app/suppliers/sync.py`,
  `backend/app/jobs/worker.py`): `ensure_printify_supplier`, idempotent `request_sync`,
  and leased `process_next_sync` (`FOR UPDATE SKIP LOCKED`, fenced owner, network
  outside transactions). Two-phase index -> relevant blueprint enrichment (keyword
  table + recent `product_analyses`), content-addressed index evidence, per-blueprint
  checkpoints, partial failure preservation, `schedule_refresh` slot dedup, and
  round-robin `process_next_sync` tick in `Worker.drain()`.
- **Normalization, geometry, approvals, and matching** (`importer.py`, `queries.py`,
  `matching.py`): `bp{blueprint}-pp{provider}` / `v{variant}` identity, content-hash
  idempotent revisions, preserved approvals and `manual_overrides`, explicit
  placeholder `canvas_w`/`canvas_h` with `normalized_0_1` coordinates, physical mm
  only from explicit unit options or exact `size_guide` ranges (`from == to`),
  `geometry_status` (`verified` / `partial` / `unknown` with 1% DPI axis check),
  and candidate matching exposing `geometry_status`, `url_kind`, `external_ids`, and
  `BLOCKED_GEOMETRY` for unverified Printify geometry.
- **Public link resolver** (`backend/app/suppliers/link_resolver.py`): SSRF-guarded
  GET against allowlisted `printify.com` only (live sync only, 1–3 s delay, 7-day
  per-blueprint cache); `product_detail` only on 200 + title match, otherwise
  `catalog_fallback` (`https://printify.com/app/catalog`) with
  `supplier_product_link_unverified`.
- **Sync API & schemas** (`backend/app/api/suppliers.py`, `backend/app/schemas/ai.py`):
  implemented `POST /suppliers/{id}/sync-runs` (202, active-run idempotent),
  `GET /suppliers/{id}/sync-runs` (paged), and `GET /suppliers/{id}/sync-runs/{run_id}`
  (scoped) with top-level Vietnamese error contract; added `last_sync_at`/`stale` on
  `SupplierItem` and `geometry_status`/`url_kind`/`product_url`/`url_verified_at`/
  `external_ids` on `BlankItem`/`BlankRevisionItem`; regenerated `backend/openapi.json`
  and `frontend/lib/api/generated.ts`.

### Files changed

- Backend production: `app/suppliers/connectors/{__init__,base,printify}.py`,
  `app/suppliers/{sync,link_resolver,importer,matching,queries}.py`,
  `app/api/suppliers.py`, `app/jobs/worker.py`, `app/schemas/ai.py`, `openapi.json`.
- Backend tests & fixtures: `tests/fixtures/printify/**`,
  `tests/unit/suppliers/test_printify_connector.py`,
  `tests/integration/suppliers/test_printify_sync.py`,
  `tests/api/test_m4_stubs.py`.
- Frontend: `lib/api/generated.ts`, `tests/phase2-pages.test.tsx`.
- Docs: `docs/modules/m4b-printify.md`, `docs/implementation/master-progress.md`.

- **Connections, secrets & budgets** (`backend/app/setup/connections.py`, `backend/app/api/setup.py`):
  - `PUT /settings/connections/{gemini|printify|muse}` (admin-only): writes `GEMINI_API_KEY`,
    `PRINTIFY_API_TOKEN`, and model/provider settings atomically to `data/secrets/podnexus.env`
    via `write_secrets`; never echoes secrets in responses or DB. Muse connects via
    `HostProvider.action("ensure" | "status" | "login")` without inventing `MUSE_API_KEY`.
  - `PUT /settings/budgets` (admin-only): writes `AI_*` and `MUSE_MAX_SUBMISSIONS_*`
    to `podnexus.env` and `live_approved` to `app_settings`.
  - `GET /setup/status`: returns `SetupStatusV1` with readiness checks (`app`, `db`,
    `migration`, `worker`, `storage`, `market`, `gemini`, `printify`, `muse`, `catalog`,
    `budgets`, `geometry`, `layra_exporter`, `layra_importer`), `can_run_pilot`, and
    `run_disabled_reason`.
- **Doctor & connection probes** (`backend/app/setup/doctor.py`):
  - `POST /settings/connections/{provider}/check?live=false|true` and `run_doctor`:
    local checks make zero network/API calls and preserve prior live check timestamps;
    live probes perform 1 Printify `GET /v1/catalog/blueprints.json`, Muse `/pod/status`,
    and a 16-token Gemini structured call with `reserve_budget` (`BLOCKED_BUDGET` if
    unapproved or `<= 0`).
- **Profiles, run/resume & automation schedule** (`backend/app/setup/{profiles,runs,schedule,worker}.py`, `backend/app/api/{automation,development_runs}.py`, `backend/app/workflows/scheduler.py`, `backend/app/jobs/worker.py`):
  - `build_profile` builds `DevelopmentRunCreate` (`pipeline=layer_first`) for `offline`,
    `pilot`, and `daily`, refusing live runs with `BLOCKED_NO_CREDENTIALS`,
    `BLOCKED_MUSE_AUTH`, `BLOCKED_BUDGET`, or `BLOCKED_SOURCE_PERMISSION` without
    downgrading to `offline`.
  - `start_run` / `resume_run` (`POST /development-runs/{id}/resume`) and `GET/PUT /automation/schedule`
    (gated on `live_pilot_passed=True`, else 409). `WorkerSetupHooks` records throttled
    `worker_heartbeat` (<= 1 write / 15 s) and ticks `WorkflowScheduler` (~30 s).
- **Operator CLI & wrappers** (`backend/app/setup/cli.py`, `backend/app/cli.py`, `scripts/podnexus.ps1`, `scripts/podnexus.sh`, `scripts/start-muse.ps1`, `start.ps1`):
  - `python -m app.cli` adds `doctor`, `run`, `status`, `resume`, `export` with exit
    codes `0`/`2`/`3`/`4`/`5` and `--json` single-object output, preserving legacy commands.
  - `scripts/podnexus.ps1` and `scripts/podnexus.sh` work from any cwd, preserve existing
    `.env` and `data/secrets/podnexus.env` (restrictive ACL via `icacls` / `chmod 600`),
    never reset DB/volumes, and `start.ps1` delegates to `scripts/podnexus.ps1 setup`.

### Files changed

- Backend production: `backend/app/setup/{__init__,cli,connections,doctor,errors,profiles,runs,schedule,service,state,worker}.py`,
  `backend/app/api/{setup,automation,development_runs}.py`, `backend/app/cli.py`,
  `backend/app/jobs/worker.py`, `backend/app/workflows/scheduler.py`.
- Backend tests: `backend/tests/api/setup/test_setup_routes.py`,
  `backend/tests/integration/setup/test_services.py`, `backend/tests/unit/test_cli_podnexus.py`,
  `backend/tests/api/test_m4_stubs.py`.
- Scripts & docs: `scripts/{podnexus.ps1,podnexus.sh,start-muse.ps1}`, `start.ps1`,
  `docs/modules/m4c-setup-cli.md`, `docs/implementation/master-progress.md`.

### Exact verification commands and results

From `backend`:

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4f"; uv run pytest tests/unit/artwork/test_composer_qa_export.py tests/integration/artwork/ tests/api/test_m4_stubs.py -q
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4f"; uv run pytest -q
uv run ruff check .
uv run ruff format --check app/artwork/composer.py app/artwork/qa.py app/artwork/layra_export.py app/artwork/package_validation.py app/api/artwork.py tests/unit/artwork/test_composer_qa_export.py tests/integration/artwork/test_export_services.py tests/api/test_m4_stubs.py
uv run mypy app
uv run alembic heads
uv run python -m app.scripts.export_openapi
```

- Focused M4F + stubs suite: **39 passed in 85.96s**
- Full backend suite: **679 passed, 2 skipped in 747.45s**
- `ruff check .`: **All checks passed!**
- `ruff format --check`: **8 files already formatted**
- `mypy app`: **Success: no issues found in 144 source files**
- `alembic heads`: **b4a0f0000001 (head)**
- `export_openapi`: **exit 0, no diff on `backend/openapi.json`**

### Decisions and blockers

- Documented in `docs/modules/m4f-qa-export.md`: `handle_compose_qa` and
  `handle_export_package` stage adapters await Wave C wiring in
  `workflows/stages/handlers.py`; `app.artwork.fonts_registry` is provided by M4D
  (unit tests inject a local registry fake); curved text is blocked by text QA
  as outside the supported subset; no licensed blank mockup is included so
  packages record `licensed_mockup_unavailable` and `waiting_layra_import`.
- Coordinator approval (`msg_1b92c962924f` / `msg_2f0d1a4c1869`): removed the
  4 implemented M4F routes from `backend/tests/api/test_m4_stubs.py`.

$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4e"; uv run pytest tests/unit/artwork tests/integration/artwork tests/api/test_m4_stubs.py -v
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4e"; uv run pytest -q
uv run ruff check .
uv run mypy app
uv run alembic heads
uv run ruff format --check app/artwork/assets.py app/artwork/budget.py app/artwork/executor.py app/artwork/processors.py app/ai/providers/muse_image.py app/api/artwork.py app/imagegen/provider.py app/imagegen/worker.py tests/api/test_m4_stubs.py tests/unit/artwork/test_processors.py tests/integration/artwork/test_executor.py
uv run python -m app.scripts.export_openapi
```

- Focused artwork + stub suite: **88 passed in 184.07s**.
- Full backend suite: **675 passed, 2 skipped in 834.39s**.
- `uv run ruff check .`: **All checks passed!**
- `uv run mypy app`: **Success: no issues found in 144 source files**.
- `uv run alembic heads`: `b4a0f0000001 (head)` only.
- `uv run ruff format --check ...`: **11 files already formatted**.
- `uv run python -m app.scripts.export_openapi`: no diff on `backend/openapi.json`.

From root:

```powershell
node --test tools/muse-host/muse-host.test.mjs
```

- Muse host tests: **14 passed, 0 failed**.

### Decisions and approvals

- Coordinator approval (handoff `msg_1ef4c306ab5e`): remove M4E's 4 route cases
  from `tests/api/test_m4_stubs.py`, and allow `tools/muse-host/supervisor.mjs` +
  its test to expose allowlisted boolean capabilities derived from helper
  enforcement.
- `artwork_budget`: historical retries in `provider_quota_reservations` remain
  counted conservatively against daily/run caps until/unless a per-attempt ledger
  is introduced.

### Remaining work and blockers

- Stage handler wiring (`execute_artwork` in `workflows/stages/handlers.py`)
  belongs to Wave C (`m4h-integration`).
- Live Muse host capability and generation checks await M6 live pilot with real
  credentials. No unresolved M4E test/lint/type blocker remains.

$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4d"; uv run pytest tests/unit/artwork tests/integration/artwork -q
uv run ruff check .
uv run mypy app
uv run alembic heads
uv run ruff format --check app/ai/registry.py app/artwork/fonts_registry.py app/artwork/geometry_px.py app/artwork/layer_planner.py app/artwork/mock_fixtures.py app/artwork/prompt_compiler.py app/artwork/prompts/__init__.py app/artwork/prompts/art_direction_v1.py app/artwork/prompts/layer_plan_v1.py app/artwork/prompts/task_prompts_v1.py app/artwork/sanitize.py app/artwork/task_graph.py tests/integration/artwork/test_planner_service.py tests/unit/artwork/test_planner.py tests/unit/artwork/test_prompt.py tests/unit/artwork/test_sanitize.py tests/unit/artwork/test_task_graph.py
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4d"; uv run pytest -q
```

- Artwork unit + integration tests: **93 passed in 100.85s**.
- Ruff check: **All checks passed!**.
- Mypy: **Success: no issues found in 151 source files**.
- Alembic heads: **`b4a0f0000001 (head)`** (single head).
- Ruff format check: **17 files already formatted**.
- Full backend pytest suite: **700 passed, 2 skipped in 802.57s** (2 pre-existing skips from M4A baseline).

### Decisions and notes

- `GenerationPromptV1.prompt` in the frozen M4A contract has `max_length=1800`,
  stricter than the 3800-char helper target in the task spec; `prompt_compiler.compile`
  enforces `<= 1800` and rejects longer prompts rather than truncating constraints.
- Fixed `test_missing_canvas_persisted_blocked_without_calls` to clear both
  `blank.external_ids` and `blank.spec["dimensions_mm"]` so `canvas_from_geometry`
  does not fall back to seeded physical dimensions + DPI.

### Remaining blockers

None for M4D. Downstream M4E/M4F/M4H workers wire execution, composition/QA/export,
and workflow stage handlers.

uv run python -m app.scripts.export_openapi
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4b"; uv run pytest -q tests/unit/test_image_worker_fairness.py
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4b"; uv run pytest -q
uv run ruff check .
uv run ruff format --check app/api/suppliers.py app/jobs/worker.py app/schemas/ai.py app/suppliers/importer.py app/suppliers/matching.py app/suppliers/queries.py app/suppliers/sync.py app/suppliers/link_resolver.py app/suppliers/connectors/ tests/api/test_m4_stubs.py tests/integration/suppliers/test_printify_sync.py tests/unit/suppliers/
uv run mypy app
uv run alembic heads
```

Results:
- `pytest -q tests/unit/test_image_worker_fairness.py`: **1 passed in 1.34s**.
- Whole backend `pytest -q`: **684 passed, 2 skipped in 421.68s (0:07:01)**.
- `ruff check .`: **All checks passed!**
- `ruff format --check` on all 15 touched Python files: **15 files already formatted**.
- `mypy app`: **Success: no issues found in 146 source files**.
- `alembic heads`: **`b4a0f0000001 (head)`** (single head).

From `frontend`:

```powershell
npm run gen:api
npm run lint
npm run typecheck
npm test
npm run build
```

Results:
- `npm run gen:api`: exit 0 (`lib/api/generated.ts` regenerated).
- `npm run lint`: exit 0 (`eslint .`).
- `npm run typecheck`: exit 0 (`tsc --noEmit`).
- `npm test`: **10 files, 67 passed** (`vitest run`).
- `npm run build`: exit 0 (`next build`, 14 routes).

### Decisions and approvals

- Coordinator approval `msg_3dcd036858f9` / `msg_3e85718bd8c7`: additive fields on
  `SupplierItem`, `BlankItem`, and `BlankRevisionItem` in `app/schemas/ai.py`;
  explicit placeholder `canvas_w`/`canvas_h` storage; removal of the 3 sync stub
  entries from `tests/api/test_m4_stubs.py`; separate commit for regenerated
  `backend/openapi.json` and `frontend/lib/api/generated.ts` (plus the minimal
  `geometry_status`/`url_kind` fixture update in `frontend/tests/phase2-pages.test.tsx`).
- Fixed circular import (`app.suppliers.sync` -> `app.suppliers.registry` -> `app.api.auth`)
  and `MagicMock` session handling in `process_next_sync` by locking `Supplier`
  directly and checking `isinstance(run, SupplierSyncRun)`.

### Remaining work and blockers

- Live Printify catalog sync, live product link verification, and downstream
  `plan_artwork`/`execute_artwork`/`compose_qa`/`export_package` stages belong to
  M4D–M4H and M6. No unresolved M4B test, lint, or typecheck blocker remains.

$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4c"; uv run pytest -q tests/unit/test_cli_podnexus.py
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4c"; uv run pytest -q
uv run ruff check .
uv run ruff format --check app/setup app/api/setup.py app/api/automation.py app/api/development_runs.py app/cli.py app/jobs/worker.py app/workflows/scheduler.py tests/api/setup tests/integration/setup tests/unit/test_cli_podnexus.py tests/api/test_m4_stubs.py
uv run mypy app
uv run alembic heads
```

- `tests/unit/test_cli_podnexus.py`: **21 passed in 22.83s**.
- Whole backend suite: **694 passed, 2 skipped in 424.82s (0:07:04)**.
- `ruff check .`: **All checks passed!**
- `ruff format --check`: **21 files already formatted**.
- `mypy app`: **Success: no issues found in 151 source files**.
- `alembic heads`: **`b4a0f0000001 (head)`** (single head).

### Decisions and blockers

- Added `isinstance(saved, dict)` guard in `backend/app/workflows/scheduler.py` so unit
  tests passing `MagicMock()` sessions to `Worker` do not trigger Pydantic validation
  errors on mocked `AppSetting` rows.
- Added `PODNEXUS_CURL` override in `scripts/podnexus.sh` (defaulting to `curl`) and
  passed it in `tests/unit/test_cli_podnexus.py` so Git for Windows `bash.exe`
  (which prepends `/mingw64/bin` to `PATH`) invokes the test stub instead of timing out
  on real `curl`.
- Coordinator-approved scope exceptions applied: `backend/app/workflows/scheduler.py`,
  `backend/app/jobs/worker.py` (throttled heartbeat + scheduler tick), and removing
  M4C's own routes from `backend/tests/api/test_m4_stubs.py`.
- No remaining blockers; live provider probes and live pilot execution require real
  credentials entered via `/setup` in M6.

## M7 — character layer alignment (2026-12-11)

Implemented the approved draw-on-owned-base → register → extract method in the
existing artwork DAG/executor. Character plans receive hair/skin probes, CPU
regions, cutout and skin masters, aligned style overlays, per-style recolors,
one local regeneration attempt and explicit failed-option QA with partial draft
exports. Non-character graphs retain their existing path. Planner v3/KEEP
prompts, source two-level clipart groups, shared text-bearing preview inputs,
English package titles and product-specific unverified supplier links are wired.

Files: `backend/app/artwork/{character_graph,overlay,composer,contracts,executor,
layer_planner,layra_export,package_validation,prompt_compiler,qa,task_graph}.py`,
artwork prompt modules; Teeinblue parser; creative context/prompts; link resolver;
supplier summary literals/model constraint; additive migration
`b7a0f0000001_candidate_supplier_link.py`; backend dependency/lock; related unit,
integration and migration tests; generated OpenAPI/JSON schemas/TypeScript client;
`docs/contracts/artwork-plan-v1.md` and `docs/modules/m7-layer-align.md`.

Decisions and approvals:

- Main `699cf97` was already an ancestor of this worktree HEAD.
- Prototype thresholds are defaults in `overlay.DEFAULTS`; no product-specific
  processing rule or live provider call was introduced. The twelve existing
  owned prototype edits were processed read-only with the port: 12/12 passed
  registration/extraction; observed mask fractions 0.0041–0.1504 and inliers
  496–985. Experiment files were not modified.
- Hole filling uses the prototype's exterior flood seed. Optional white
  defringing/enclosed-white removal was not added.
- Character layout ordering and shared boxes are normalized during planning.
  Combo recolors choose the style prefix; plain colour keys use the master style.
  Failed branches remain persisted as failed/blocked, with tick `needs_review`
  counters allowing other options to export; no failed asset is substituted.
- Coordinator approvals `msg_33933935b5be`, `msg_21266c8b30eb` and
  `msg_9c65638574f5` allow `candidate_unverified` in supplier literals/model check,
  its new migration, schema/OpenAPI/client regeneration, and further strictly
  required additive M7 contract changes. Added optional choice
  `prompt_intent` because M7 requires individual option intents. Old contracts
  and `catalog_fallback` rows still validate. Downgrade retains URLs/evidence and
  maps the new kind to `unknown` before restoring the old constraint.
- Only the generated frontend client changed; the coordinator owns UI label changes.
- The first complete backend run found three stale assertions already failing on
  archived unmodified `main` code/fixtures: sourcing count 6 (old expected 5),
  Teeinblue CDN host now seeded, manifest image cap 12 (old boundary 5). Updated
  those three tests to match existing production behavior and test the 12/13
  image boundary; no production CLI/intelligence implementation was changed.

Verification history (all pytest invocations serial, with
`$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_m7'`
set explicitly; commands below run in `backend` unless noted):

- `uv add 'opencv-python-headless==4.13.0.92'`, `uv sync --extra dev`,
  `uv lock --check`: installed/locked the pinned headless OpenCV, lock check clean.
- First unit selection failed at fixture setup because `.pytest_cache` did not
  yet exist (144 errors); created that local cache directory and reran.
- `uv run pytest -q tests/unit/artwork tests/unit/crawlers/test_teeinblue.py tests/unit/crawlers/test_teeinblue_groups.py tests/unit/suppliers/test_printify_connector.py --tb=short`:
  **154 passed** at that stage, after updating parser/link/preview assertions.
- First `uv run pytest -q --tb=short` (output captured to local temp):
  **846 passed, 5 failed, 2 skipped in 593.90s**. Two new tests omitted required
  `vision=None` and were fixed; the other three were the baseline assertions above.
- Baseline diagnostic: `git -C .. archive --output <temp>/main.tar main backend/app backend/tests/fixtures`,
  unpacked read-only under a new task temp directory, then
  `uv run python $env:TEMP\m7_baseline_tests.py` (explicit M7 test DB) invokes
  `pytest.main(['-q', 'tests/integration/e2e/test_vertical_slice.py::test_vertical_slice_demo_phase2_idempotent_and_review_brief', 'tests/integration/test_database.py::test_seed_merges_missing_hosts_into_existing_source', 'tests/unit/schemas/test_phase2_contracts.py::test_manifest_explicit_nulls_and_image_cap', '--tb=short'])`
  with the archived `app` first on `sys.path`: **3 failed in 17.75s**, reproducing
  those exact three stale assertions on main. Earlier diagnostic attempts used
  an incorrect archive path / lacked fixture files and were not baseline proof.
- `uv run pytest -q tests/integration/artwork/test_executor.py -k character tests/integration/migrations/test_m7_link_kind.py tests/unit/artwork/test_overlay.py tests/unit/artwork/test_character_graph.py --tb=short`:
  **4 passed, 22 deselected** (the `-k` selection applies across all supplied paths).
- Two broader mixed unit/integration selections failed collection because existing
  bare `from conftest import migration_config` resolves the crawler conftest when
  supplied alongside selected crawler test paths. Subsequent verification uses
  separate selections and the normal whole-suite collection order.
- `uv run python -m app.scripts.export_contract_schemas` and
  `uv run python -m app.scripts.export_openapi`: regenerated current contracts.
- `uv run ruff check .`: clean; `uv run mypy app`: **180 source files clean**;
  `uv run alembic heads`: **b7a0f0000001 (head)**, single head.
- Frontend `npm ci` installed dependencies; first `npm run gen:api` before install
  failed because openapi-typescript was absent. After install, `npm run gen:api`,
  `npm run lint`, `npm run typecheck`, `npm test`, `npm run build` all succeeded:
  **86 tests across 11 files**, Next production build clean. No hand-edited frontend
  implementation or model-generated business data was added.

Additional completed selections:

- `uv run pytest -q tests/integration/artwork tests/integration/migrations/test_m7_link_kind.py tests/integration/e2e/test_vertical_slice.py::test_vertical_slice_demo_phase2_idempotent_and_review_brief tests/integration/test_database.py::test_seed_merges_missing_hosts_into_existing_source --tb=short`:
  **35 passed in 118.39s**. Includes real PostgreSQL/storage, one automatic
  regeneration with distinct idempotency keys, terminal option failure and valid
  partial ZIP, no replay duplicates, and URL-kind migration roundtrip.
- `uv run pytest -q tests/unit/artwork tests/unit/crawlers/test_teeinblue.py tests/unit/crawlers/test_teeinblue_groups.py tests/unit/suppliers/test_printify_connector.py tests/unit/schemas/test_phase2_contracts.py --tb=short`:
  **168 passed in 4.73s** at that stage. Later focused checks cover the final
  whole-word variant stripping and corrupt-image QA guard.
- Final formatting scope was the 31 touched Python files (including the new
  files); `uv run ruff format --check <those files>`: **31 already formatted**.

Final verification:

- `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_m7'; uv run pytest -q --tb=short > $env:TEMP\m7-pytest-final.txt 2>&1`:
  **856 passed, 2 skipped in 582.07s (0:09:42)**, exit 0.
- During that run, final review tightened whole-word variant stripping, the
  corrupt-image choice-QA guard, and restored the prototype's exact flood-hole
  implementation. The last two regression cases were added after collection;
  they and all affected unit suites were checked serially afterward with
  `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_m7'; uv run pytest -q tests/unit/artwork tests/unit/crawlers/test_teeinblue.py tests/unit/crawlers/test_teeinblue_groups.py tests/unit/suppliers/test_printify_connector.py tests/unit/schemas/test_phase2_contracts.py --tb=short`:
  **170 passed in 5.21s**, exit 0. Shift/rotation extraction exceeds 0.85 alpha
  IoU, excludes deliberately redrawn face features and white background, and
  checks ORB/ECC fallback, masks/cutout and exact recolor alpha preservation.
- `uv run ruff check .`: **All checks passed**, exit 0.
- `$files = @(git diff HEAD --name-only -- '*.py' | Where-Object { $_.StartsWith('backend/') } | ForEach-Object { $_.Substring(8) }); uv run ruff format --check $files`:
  **31 files already formatted**, exit 0.
- `uv run mypy app`: **180 source files clean**, exit 0.
- `uv run alembic heads`: **b7a0f0000001 (head)**, single head, exit 0.
- `uv lock --check`: **71 packages resolved**, lock current, exit 0.
- `uv run python $env:TEMP\m7_local_cpu_check.py` was repeated against the final
  CPU implementation: **12/12** pre-existing owned experiment edits passed;
  no experiment writes or provider requests occurred.
- Frontend `npm run gen:api` was repeated after final schema export, exit 0;
  earlier lint/typecheck/86-test suite/production build were all green. Only the
  generated client is included in this delivery.
- `git diff --check` / staged whitespace check: clean.

No unresolved worker test/lint/typecheck blocker remains. No real Gemini, Muse,
Printify or competitor calls were made, and no push/merge was performed. The
coordinator retains live visual acceptance, live supplier verification, any
frontend unverified-link label adjustment, and Layra import verification;
packages truthfully remain candidates with `waiting_layra_import`.
