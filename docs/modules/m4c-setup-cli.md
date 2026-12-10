# M4C — One-Time Setup, Connections, Doctor & `podnexus` CLI

## Backend Setup & Run Services (`backend/app/setup/`)

- **`connections.py`**:
  - `connection_status(session, settings, provider)` inspects `Settings` and `app_settings["connection_checks"]` without ever returning secret values.
  - `update_connection(session, settings, provider, body)` (admin-only via `PUT /settings/connections/{gemini|printify|muse}`):
    - `gemini`: validates non-empty `AI_VISION_MODEL`, `AI_REASONING_MODEL`, `AI_VISION_PROVIDER="gemini"`, `AI_REASONING_PROVIDER="gemini"`, and single-line non-empty `GEMINI_API_KEY`; writes atomically via `app.core.secrets_file.write_secrets` to `podnexus.env`.
    - `printify`: validates single-line non-empty `PRINTIFY_API_TOKEN` and writes atomically via `write_secrets`.
    - `muse`: rejects secret/settings payloads (Muse uses host-helper login, never `MUSE_API_KEY`); invokes `HostProvider.action("ensure" | "status" | "login")` and records status.
  - `update_budgets(session, settings, body)` (`PUT /settings/budgets`): writes `AI_*` budget caps and `MUSE_MAX_SUBMISSIONS_*` to `podnexus.env` via `write_secrets` and stores `live_approved` in `app_settings`.
- **`doctor.py`**:
  - `probe_connection(sessions, settings, provider, *, live, transport=None)` (`POST /settings/connections/{provider}/check?live=false|true`):
    - `live=false`: local configuration check only (no network/API calls; does not overwrite prior live check timestamps).
    - `live=true`: Printify `GET https://api.printify.com/v1/catalog/blueprints.json` (1 read-only request); Muse `/pod/status` (no generation); Gemini bounded 16-token structured probe through `app.ai.registry.build_providers` with `reserve_budget` (`ai_gemini_max_cost_per_call_usd`, refused with `BLOCKED_BUDGET` if unapproved or `<= 0`).
  - `run_doctor(sessions, settings, *, live)` returns `DoctorReportV1` combining live/local probes with `setup_status`.
- **`service.py`**:
  - `setup_status(session, settings)` (`GET /setup/status`) returns `SetupStatusV1` with readiness items (`app`, `db`, `migration`, `worker`, `storage`, `market`, `gemini`, `printify`, `muse`, `catalog`, `budgets`, `geometry`, `layra_exporter`, `layra_importer`), `can_run_pilot`, and `run_disabled_reason` naming the first blocking `BlockerCode`.
- **`profiles.py` & `runs.py`**:
  - `build_profile(session, settings, profile)` builds `DevelopmentRunCreate` (`pipeline=layer_first`, `market_mode=existing`) for `offline` (fixture/mock), `pilot` (1 idea, live), and `daily` (target from `daily_idea_target`, quota from `automation_schedule`). Live profiles refuse with `BLOCKED_NO_CREDENTIALS`, `BLOCKED_MUSE_AUTH`, `BLOCKED_BUDGET`, or `BLOCKED_SOURCE_PERMISSION` rather than downgrading to offline.
  - `start_run(session, settings, *, profile, actor, idempotency_key)` serializes idempotent requests and delegates to `app.workflows.engine.create_run`; for live profiles, requests a Printify catalog sync via `app.suppliers.sync.request_sync`.
  - `resume_run(session, run_id, *, actor)` (`POST /development-runs/{id}/resume`) re-queues retryable `failed`/`blocked` artwork tasks (root only, never `ambiguous` or `succeeded`) and stage jobs; returns 409 `nothing_to_resume` when nothing is eligible.
- **`schedule.py` & `worker.py`**:
  - `get_schedule` / `put_schedule` (`GET/PUT /automation/schedule`): stores `AutomationScheduleV1` in `app_settings["automation_schedule"]` (default disabled, `0 2 * * *`, `Asia/Ho_Chi_Minh`, `daily`); enabling requires `app_settings["live_pilot_passed"] is True` (409 otherwise).
  - `WorkerSetupHooks` (`backend/app/jobs/worker.py`) updates `app_settings["worker_heartbeat"]` and ticks `WorkflowScheduler` (`backend/app/workflows/scheduler.py`).

## Operator CLI & Wrappers

- **`backend/app/setup/cli.py` & `backend/app/cli.py`**:
  - Adds `doctor [--live] [--json]`, `run --profile offline|pilot|daily [--detach] [--json] [--timeout N]`, `status [--run-id ID] [--json]`, `resume --run-id ID [--detach] [--json] [--timeout N]`, and `export --idea-id ID [--out PATH]`, while preserving legacy `seed`, `dev-run`, and `demo-phase2`.
  - Exit codes: `0` succeeded/detached, `2` blocked, `3` failed/partial/canceled, `4` usage/config error, `5` follow timeout (run continues).
- **`scripts/podnexus.ps1`, `scripts/podnexus.sh`, `scripts/start-muse.ps1`, `start.ps1`**:
  - Work from any working directory (`PODNEXUS_DOCKER` override supported for tests).
  - `setup` is idempotent and never resets DB/volumes: creates `.env` (preserving `POSTGRES_HOST_PORT=55432`) and `data/secrets/podnexus.env` (owner-only ACL via `icacls` / `chmod 600`), starts Muse host unless `-NoMuse`/`--no-muse`, runs `docker compose -p pod-final up --build -d`, waits for `/api/v1/health` and UI, and runs `python -m app.cli seed`.
  - `start.ps1` delegates to `scripts/podnexus.ps1 setup` and rejects `-Fresh` with exit code `4`.
