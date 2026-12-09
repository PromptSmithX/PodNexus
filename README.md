# POD Intelligence Studio — Foundation M0

Shared backend/data contracts and a frontend shell for Phase 1 market research.
This milestone includes PostgreSQL models/migration, safe fetch interfaces, offline
fixtures, storage, health, seed tooling, generated API types and tests. Business API
routes return **501** and shell pages say “Not implemented in foundation”. Extraction,
queue processing, read APIs and research UI are the next wave; no live integration
or selectors have been verified. Pawfect House stays pending and live access is off.

Requires Docker Desktop with Linux containers; local development also uses Python
3.12+ (tested on 3.13), uv and Node 24/npm. Source/API/UI contracts and next-wave
ownership are documented in [docs/CONTRACTS.md](docs/CONTRACTS.md).

## Quick start

From the repository root:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose exec api python -m app.cli seed
curl.exe http://localhost:8000/api/v1/health
```

API: http://localhost:8000, OpenAPI UI: http://localhost:8000/docs,
frontend: http://localhost:3000. DB is exposed on localhost:5432 with local credentials
pod/pod, DB pod. Set `POSTGRES_HOST_PORT` (default 5432) in root `.env` to change
the exposed DB port, and update local database URLs to match. These are local
development services; admin authentication/SSO is
not implemented in M0 and mutations are 501. Do not expose this stack publicly.
API runs `alembic upgrade head` on start. Worker logs “no job handlers registered yet”
and exits successfully; W1B will replace that entrypoint. Data uses named volumes.
`docker compose down` stops services while keeping volumes.

## Backend development and tests

```powershell
docker compose up -d db
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run python -m app.cli seed
uv run python -m app.cli seed
uv run uvicorn app.api.main:app --reload
```

Local defaults use localhost:5432/pod; Compose overrides database/object paths for
containers. To override local settings, set environment variables or place a `.env`
in backend (Pydantic reads `.env` relative to the current directory). Root `.env`
provides Compose interpolation. All options are listed in `.env.example`.

In another terminal, from backend:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://pod:pod@localhost:5432/pod_test_w0'
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run alembic check
```

The test fixture creates only its dedicated pod_test_* database, migrates once and
rolls each test back. Unit tests run offline without DB using
`uv run pytest tests/unit -q`. Pytest temp files stay under `.pytest_cache/tmp` to
avoid host-specific shared Temp permissions. The migration test upgrades/downgrades
only the dedicated test DB. To manually verify a fresh application database before
loading data (downgrade removes all tables/data in that database):

```powershell
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head
```

Seed inserts one pending pawfecthouse.com source and five reference collection URLs
as configuration only; repeated seed does not modify existing permissions or fetch.
The foundation fixture set is `foundation`; see its manifest and the ResearchExport
example in `backend/tests/fixtures/`. W1A owns and creates fixture_set `pawfecthouse`
for extraction and demo runs; API/UI demo defaults must use `pawfecthouse`.
`pawfecthouse-demo` is only an example identifier, not the demo default or a provided
fixture set. No pipeline run command exists until W1B.

### Parallel workers

Workers must NOT start their own Compose stack. Use the shared PostgreSQL already
running on localhost:5432, started by the coordinator from main, with a distinct
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_<worker>`
for each worker. `tests/conftest.py` creates that database automatically. The
`docker compose up -d db` command above is for standalone development or the
coordinator only. `POSTGRES_HOST_PORT` makes standalone stacks configurable; it
does not change the shared worker convention. W0 stops its stack after validation
with `docker compose down`, preserving volumes and freeing port 5432 for main.

## Frontend development and generated contracts

```powershell
cd backend
uv run python -m app.scripts.export_openapi
cd ../frontend
npm install
npm run gen:api
npm run lint
npm run typecheck
npm test
npm run build
npm run dev
```

`NEXT_PUBLIC_API_BASE_URL` defaults to http://localhost:8000/api/v1. Next.js public
variables are fixed at build time; rebuild after changing the API URL. Tailwind v4,
shadcn-style Radix Separator and strict TypeScript form the shell. Navigation follows
the six Phase 1 destinations; no fake KPIs or action buttons are included.

## API contract inventory

All paths below use `/api/v1`; schemas are committed in backend/openapi.json and
frontend/lib/api/generated.ts. Responses use explicit nulls, decimal strings, UTC
timestamps and cursor pages. Only health is operational in the foundation.

| Method | Path |
| --- | --- |
| GET | /health |
| GET | /sources |
| GET, PATCH | /sources/{id} |
| GET | /collections |
| POST, GET | /crawl-runs |
| GET | /crawl-runs/{id} |
| POST | /crawl-runs/{id}/cancel |
| POST | /crawl-jobs/{id}/retry |
| GET | /products |
| GET | /products/{id} |
| GET | /products/{id}/snapshots |
| GET | /products/{id}/images |
| GET | /products/{id}/personalization |
| GET | /products/{id}/evidence |
| GET | /products/{id}/export |
| GET | /dashboard/summary |

For implementation boundaries, job payloads, context/dedup rules, statuses and fixture
mapping, read [CONTRACTS.md](docs/CONTRACTS.md). Phase 1 deliberately leaves ai_analysis
null and supplier_matches empty. Live authorization and selector validation remain
open blockers for later authorized source integration, not for offline development.
