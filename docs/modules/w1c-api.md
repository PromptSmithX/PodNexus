# W1C: Internal REST API

All 18 frozen operations under `/api/v1` now execute their declared behavior, including
health readiness. No request/response schemas, models, migrations, generated types or
dependencies changed. The existing foundation description and documented response codes
in OpenAPI remain unchanged to preserve the frozen file exactly.

## Implemented behavior

- Products: source/collection, literal case-insensitive title/description search, physical
  type/material/shape, personalization true/false/unknown, extraction status, origin and
  currency filters; all five sorts; hero-role image with position fallback; latest snapshot
  by capture time and ID; latest personalization coverage or `not_attempted`.
- Pagination: opaque base64 keyset cursors contain sort value, UUID and a query scope hash;
  the primary sort always places nulls last and UUID ascending breaks ties. Cursors cannot
  be reused with a different endpoint, filter or sort. Default limit is 25, maximum 100.
  Traversal is stable for unchanged sort values, including equal keys and nulls.
- Price sorting: an explicit currency filter or one known currency across matching latest
  snapshots is required; incompatible or unknown snapshot currencies return 422. Products
  with no snapshot remain last when no currency filter is applied. No conversion occurs.
- Decimal response values use exact plain strings without trailing fractional zeros or
  exponent notation: `22.990000` becomes `22.99`, `72.000000` becomes `72`, and `0E-6`
  becomes `0`. One response converter handles market prices/ratings, variant prices and
  nested physical dimensions across product list/detail, snapshot history and research
  export. It copies validated models and retains Decimal values with a response-only
  string representation for the frozen serializers; it uses no floats or context-sensitive
  Decimal normalization. Database scale, raw text and numeric-looking strings stay intact.
- Product detail includes collections with actual counts, variants, spec, diagnostics and
  extraction versions. Snapshot history supports exact context key, country, locale,
  currency and case-sensitive variant filters. Images sort by position, nulls last.
- Personalization returns the latest version, or explicit null metadata when absent.
  Evidence `field_path` uses **exact equality only**, per CONTRACTS.md and the coordinator's
  clarification; no prefix or wildcard expansion is implemented.
- Research export validates through `ResearchExport` 1.0 and includes all product images,
  collections, latest market data, spec, personalization, missing fields and evidence UUIDs;
  `ai_analysis` stays null and `supplier_matches` stays empty.
- Sources include the latest run, latest successful completion and latest retained job
  error. Collections count only same-source, same-origin memberships. Read queries use
  explicit joins; snapshots and evidence also enforce the parent product's source/origin.
- Source PATCH locks the row, distinguishes omitted fields from explicit nulls and writes
  permission changes and their reason to `source_permission_audit` in the same transaction.
  `config`, `access_status` and `permission_scope` cannot be null because their database
  columns are not nullable. Optional permission fields can be cleared. An explicitly
  supplied `approved_by` must equal the authenticated admin; permission changes record
  that identity as approver and audit actor.
- Runs expose actual job-state counts, paged jobs, all run errors and actual `total_jobs`
  (including zero). No progress percentage is inferred. Dashboard product totals, windowed
  newly discovered counts, latest observed personalization, missing-field counts and job
  totals are grouped by origin. Only `newly_discovered` uses the inclusive `[from_at,to_at]`
  window; other counts reflect current stored state. Source filtering applies throughout.
  Dashboard/source errors carry origin, run ID and job ID in `details`; original error
  details are retained under `service_details`.
- Only content-addressed `sha256/<prefix>/<digest>` storage references leave the API;
  filesystem paths and arbitrary thumbnail URLs are suppressed. Images remain metadata
  responses; no object download or arbitrary URL proxy endpoint was added.

## Demo-grade authentication and CORS

Configure `API_KEYS="key1:admin:alice,key2:researcher:bob"`. Both roles can read and export;
only admins can PATCH sources, create/cancel runs or retry jobs. Invalid/missing keys
return 401 when keys are configured. Credentials are read from `X-API-Key` using the
existing Request dependency so the frozen OpenAPI parameters do not change.

With `APP_ENV=development` and no configured keys, `DEV_DEMO_ROLE=researcher` is the
default. Local demos that create fixture runs from the UI must set `DEV_DEMO_ROLE=admin`;
the admin identity is `demo-admin`. Responses using this fallback carry `X-Demo-Mode: true`.
Outside development, empty or whitespace-only `API_KEYS` blocks every route except
`GET /api/v1/health` with a 401 `auth_not_configured` error envelope, regardless of the
demo role or supplied header. This also protects documentation and OpenAPI routes, and
the application logs an `auth_not_configured` warning at startup. Configured researcher
and admin keys retain their read/export and mutation permissions respectively.
This is internal demo-grade RBAC, not an SSO implementation.

`FRONTEND_ORIGIN` defaults to `http://localhost:3000`. CORS allows that exact origin,
GET/POST/PATCH/OPTIONS, API-key/request-ID/content-type headers, and exposes request ID
and demo-mode headers. Error responses retain the standard envelope and request ID;
even an unexpected 500 remains readable by the configured frontend without exposing
internal exception messages.

## Run-control integration boundary

`app/api/run_control.py` defines `RunControl` and `get_run_control`. Tests inject a fake;
the default adapter lazily imports W1B's `app.jobs.service` only when an action executes.
The coordinator confirmed these exact signatures:

```python
create_run(session, body: CrawlRunCreate, *, actor: str) -> CrawlRun
cancel_run(session, run_id: UUID, *, reason: str | None, actor: str) -> CrawlRun
retry_job(session, job_id: UUID, *, reason: str | None, actor: str) -> CrawlJob
```

The service flushes; the API commits on success or rolls back on failure. Errors exposing
`status_code`, `code`, `message` and optional `details` map to 403/404/409/422 envelopes
without importing W1B's errors at module load time. Create returns only `{id,status}`
with status `queued` and HTTP 202. Cancel returns the frozen RunListItem; retry returns
the frozen JobItem with origin from its run and HTTP 202. Queue logic and live-source
policy decisions remain entirely in W1B's service. No client flag bypasses policy.

## Changed files

- `backend/app/api/{auth,pagination,run_control,source_permissions}.py`: new API boundaries.
- `backend/app/api/decimal_responses.py`: shared exact Decimal response conversion.
- `backend/app/api/{main,routes}.py`: middleware, error mapping and all endpoint handlers.
- `backend/app/services/__init__.py`, `backend/app/services/queries/{__init__,products,operations}.py`:
  read-side queries and response construction.
- `backend/tests/api/{__init__,conftest,factories,test_auth_run_control,test_operations,test_products}.py`:
  direct ORM factories and API acceptance tests.
- `backend/tests/api/test_foundation.py`: preserve health/envelope coverage, remove the
  obsolete 501 expectation, add byte-exact OpenAPI regression coverage.
- `backend/tests/api/test_decimal_responses.py`: canonical decimal strings through all
  four response paths, exact precision, nested dimensions and unchanged stored values.
- `docs/modules/w1c-api.md`: this module and validation report.

## Validation

Commands ran from `backend/` on Windows PowerShell:

```powershell
uv sync --extra dev
$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_w1c'
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run python -m app.scripts.export_openapi
git diff --exit-code -- openapi.json
```

Initial implementation: **210 tests passed**, including direct PostgreSQL API tests, plus the
existing unit/integration suite; ruff passed; mypy passed on all 36 app source files;
OpenAPI export exited successfully and the file is byte-identical to the base Git blob.
The only pytest warning is the existing Starlette/httpx deprecation warning. OpenAPI
SHA256: `0220843b329a7f63030e1bb891362d49293abdbf0bcb0b969e59ed90956ec85c`.

During development, `uv run pytest tests/api -q --tb=short` passed all 110 API tests at
that checkpoint; additional edge cases were included in the final full-suite run.
`uv run ruff check app/api app/services tests/api --fix` and
`uv run ruff format app/api app/services tests/api` formatted the owned files.
Initial type-check findings were fixed. The first database attempt failed because
the shared Postgres service was down; the coordinator restored it, and all subsequent
database checks used only `pod_test_w1c`. This worker did not start Compose or touch
another worker's database.

Run-control routes and the lazy adapter are tested with injected fakes and module
substitution; the real W1B queue implementation is developed in another branch and
requires the coordinator's merged integration run. No live URL was fetched, and no
source selectors or live integration are claimed verified. No outstanding API-scope
blockers or contract change requests remain.

### Coordinator review: authentication configuration

Removed the anonymous researcher fallback outside development. A guard now checks
authentication configuration before routing, including docs/OpenAPI and mutation body
validation, while keeping `GET /api/v1/health` public. Startup logs a warning for missing
keys outside development. Tests cover production/staging, empty/whitespace keys, both
demo roles, supplied/missing headers, every frozen business operation, public health,
documentation protection, CORS/error envelopes, configured roles, startup logging and
unchanged development researcher/admin demos.

Using the same `TEST_DATABASE_URL` above, the final review validation ran:

```powershell
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run python -m app.scripts.export_openapi
git diff --exit-code -- openapi.json
```

Result: **228 tests passed**, one existing Starlette/httpx deprecation warning; ruff
passed; mypy passed all 36 app source files; regenerated OpenAPI remains byte-identical.
The earlier focused command
`uv run pytest tests/api/test_auth_run_control.py tests/api/test_foundation.py -q --tb=short`
passed 71 tests before the final four development-matrix cases were added. No dependencies,
shared contracts, Docker Compose files or other worker scopes changed in this correction.

### Coordinator follow-up: canonical Decimal responses

Merged `main` (fast-forward to `8420f64`) before making this correction. Added
`app/api/decimal_responses.py` and applied its shared converter at the four product
response boundaries in `app/services/queries/products.py`. The converter recursively
copies validated response models and wraps only Decimal values with an exact plain
string representation. The frozen `PlainSerializer(str)` contracts and ordinary FastAPI
response validation continue to run. There is no float conversion, rounding, schema/DB
change or rewrite of raw strings that happen to look numeric.

Added 21 regression cases in `tests/api/test_decimal_responses.py`: actual PostgreSQL
list/detail/snapshot/export responses, prices/ratings/variant prices, nested dimensions,
null/zero distinctions, very small and large exponents, negative zero, exact 20-digit
values and low Decimal context precision. Checks also confirm original model values,
database scale and raw strings remain unchanged.

Commands ran from `backend/` with the dedicated `pod_test_w1c` database:

```powershell
$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_w1c'
uv run pytest tests/api/test_decimal_responses.py tests/api/test_products.py tests/api/test_foundation.py -q --tb=short
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run python -m app.scripts.export_openapi
git diff --exit-code -- openapi.json
```

The focused command passed 66 tests before the final four high-precision market cases
were added. Final merged backend result: **370 tests passed**, one existing Starlette/httpx
deprecation warning; ruff passed; mypy passed all 58 app source files. The regenerated
OpenAPI file also matched the base Git blob byte-for-byte, with the unchanged SHA256
`0220843b329a7f63030e1bb891362d49293abdbf0bcb0b969e59ed90956ec85c`.
No outstanding work, dependency changes or frozen contract changes remain for this follow-up.
