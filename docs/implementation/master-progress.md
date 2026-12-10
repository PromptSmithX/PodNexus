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


## M4C — One-time setup, connections/secrets, doctor & `podnexus` CLI (2026-12-10)

Implemented on a child worktree containing local `main` (`c8c29b5`). Continues and
completes the M4C setup, connections/secrets, doctor, profile/run/resume, scheduler,
worker heartbeat, operator CLI, and `podnexus` wrapper scripts on top of M4A.
No live Gemini, Muse, Printify, or competitor calls, no push, no main merge, and no
application database reset were performed. All `pytest` invocations explicitly set
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4c` and ran
serially with live HTTP forbidden.

### What works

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
