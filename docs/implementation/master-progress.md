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

### Exact verification commands and results

From `backend`:

```powershell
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
