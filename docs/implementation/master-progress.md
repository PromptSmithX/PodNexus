# Master spec v4 implementation progress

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

### Exact verification commands and results

From `backend`:

```powershell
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
