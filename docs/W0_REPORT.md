# W0 Foundation verification report

Task: task_0cd9fc67a60f, milestone M0. Branch: `PromptSmithX/w0-foundation`.
Verified on Windows 11 / PowerShell, Python 3.13.12, Node 24.14.1 and Docker Desktop
Linux containers on 2026-12-09. No external source content was fetched. Dependencies
and container base images were installed from package/container registries only.

## Delivered

- Backend project, development tools/lockfile, settings, JSON logs with redaction,
  SQLAlchemy 2 typed models for all 15 tables and one self-contained initial Alembic
  revision; required uniqueness, partial index, FKs, enum CHECKs and query indexes.
- Pydantic extraction, policy, API, job payload and downstream research-export
  contracts; explicit nulls, string Decimal serialization and UTC timestamps.
  Generated OpenAPI covers all 18 handoff operations, including health.
- Permission gate with default-denied live access; guarded/pinned-IP HTTP fetcher,
  redirect-hop policy/DNS checks, IPv4/IPv6 SSRF rejection, size limits, an overall
  timeout and classified errors. Approved image-CDN hosts require explicit image scope.
- Offline FixtureFetcher URL manifests, synthetic fixture/export example, opaque
  local object storage, DB session factory, idempotent pending-source seed and a
  worker stub that logs the required message and exits successfully.
- FastAPI app factory, request IDs, exception/validation envelopes and database
  readiness health; foundation-only 501 business routes expose complete contracts.
- Next.js App Router shell with six required destinations, Vietnamese supporting
  copy, strict TS, Tailwind, shadcn-style Radix component, typed fetch client and
  committed generated OpenAPI types; ESLint, Vitest and Testing Library configured.
- Compose/Postgres/API/worker/frontend, Dockerfiles, env example, LF policy,
  quick-start README and frozen next-wave ownership/contracts documentation.

## Changed files and directories

All additions are inside the assigned W0 scope:

- Root: `.env.example`, `.gitattributes`, `.gitignore`, `README.md`, `docker-compose.yml`.
- `backend/`: `pyproject.toml`, `uv.lock`, `Dockerfile`, `.dockerignore`, `alembic.ini`,
  `openapi.json`; `app/{core,models,schemas,crawlers/base,storage,api,jobs,scripts}`,
  `app/db.py`, `app/cli.py`, package initializers; `migrations/`; `tests/conftest.py`,
  `tests/{unit,integration,api,fixtures}`.
- `frontend/`: package/lock/config files, Dockerfile/ignore, app layout/global CSS and
  seven placeholder pages, sidebar and UI Separator, utils, typed API client/generated
  types, Vitest config/setup and navigation smoke test.
- `docs/CONTRACTS.md`, `docs/W0_REPORT.md`.

## Exact validation commands and results

Commands below were run from the indicated directory. Every final validation passed.

From repository root:

```powershell
docker compose up -d db
docker compose config --quiet
docker compose up --build -d
docker compose exec api python -m app.cli seed
docker compose exec api python -m app.cli seed
docker compose exec db psql -U pod -d pod -c 'SELECT domain, access_status, count(*) FROM sources GROUP BY domain, access_status;'
curl.exe -sS -i http://localhost:8000/api/v1/health
curl.exe -sS -o NUL -w '%{http_code}' http://localhost:3000
docker compose ps -a
docker compose logs --no-color --tail 5 worker
git diff --cached --check
```

Results: Compose config valid; all three images built and services started. Postgres
healthy, API and frontend running, worker exited **0** after logging
`no job handlers registered yet`. Health returned HTTP **200**, X-Request-ID and
`{"status":"ok","liveness":"ok","database":"ready"}`. Frontend returned HTTP
**200**. Repeated seed left exactly one `pawfecthouse.com` source, **pending**.
Whitespace checks clean. Compose services/volumes were left available for review.

From `backend/`:

```powershell
uv sync --extra dev
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head
uv run python -m app.cli seed
uv run python -m app.cli seed
uv run python -m app.jobs.worker
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run alembic check
uv run python -m app.scripts.export_openapi
```

Results: upgrade/downgrade/upgrade passed against the app DB before seed; pytest also
round-tripped the migration in its own **pod_test_w0** DB. **81 tests passed**.
The suite covers policy-denial transport/DNS zero-call assertions, per-hop revocation,
private/loopback/link-local/metadata/IPv6/mixed-DNS/host rejection, pinned-IP Host/SNI,
redirect policy, cookie suppression, oversize bodies, overall deadline and error
classification; fixture/offline behavior and traversal; DB uniqueness/history/enums;
seed idempotency; context determinism; Decimal/null/options/export contracts; health
and 4xx/5xx envelopes; JSON log redaction and object storage.
Ruff clean; mypy clean across **27 app source files**; Alembic reports
`No new upgrade operations detected`; OpenAPI generated successfully.

There is one upstream Starlette TestClient deprecation warning about its HTTPX
integration, without failures. The required HTTPX-based fixture/mock path is working.
Initial test failures from the host's inaccessible shared Temp directory were fixed
by configuring pytest's temp root under `.pytest_cache`; assertions/redaction found
during the first pass were corrected before the final green runs.

From `frontend/`:

```powershell
npm install
npm install --package-lock-only
npm run gen:api
npm run lint
npm run typecheck
npm test
npm run build
```

Results: package installation succeeded with **0 audited vulnerabilities**; API types
generated; lint and strict TS check clean; **1 test passed in 1 test file**; production
build succeeded, including all shell routes and dynamic `/products/[id]`.
The same frontend production build succeeded inside its Linux Docker image.

## Assumptions, remaining work and limitations

No W0 acceptance item remains unfinished and there are no W0 blockers. Docker Desktop
was initially stopped; starting it resolved DB availability and full builds succeeded.
No subagents or helper workers were used, no branch was merged and nothing was pushed.

Business endpoint behavior is intentionally 501 and every page body is intentionally
a foundation placeholder. Extraction, persistence pipeline, leased queue, read queries,
admin authentication, authorized object serving, retention execution, pacing and the
research UI belong to the next workers per CONTRACTS.md; these are not claimed as
implemented. The foundation worker is permitted to exit cleanly and therefore does
not remain running in Compose.

Live integration, source permission and selectors remain unverified. Approval evidence,
approver, approved rate limit and resource/level scope are required in addition to the
global live toggle. Source expiration is enforced; policy providers must reload DB
state per request, as documented. No browser crawler, source selectors, AI, supplier
matching or fabricated business data was added. The only fixture set included by W0
is `foundation`; representative Pawfect House fixtures belong to W1A.

The database uses clear names from the detailed §7 contracts: `extraction_status`,
`data_origin`, `crawl_run_id`, `selector_or_json_path`, `raw_excerpt`, rather than the
shorthand column descriptions in §8. Context keys are compact ordered JSON with
explicit unknowns. Image and snapshot origin derive from their parent product/run;
API ImageItem, SnapshotItem and JobItem expose the derived origin. All decisions and
next-wave module boundaries are recorded in CONTRACTS.md.
