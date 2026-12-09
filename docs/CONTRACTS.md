# Frozen foundation contracts (M0)

Read this file and the root handoff before changing code. This is the shared interface for
W1A–W1D. Request coordinator approval before changing schemas, models, migrations,
`app/crawlers/base`, this file, or generated frontend API types after the W0 handoff.
Do not fetch any external source during development. Live integration is unverified;
Pawfect House remains pending. Synthetic data must always have `data_origin=fixture`.

## Ownership for the next wave

| Worker | Owns |
| --- | --- |
| W1A Extraction | `backend/app/crawlers/sources/pawfecthouse/{adapter,collection,product}.py`, source `selectors.yaml`, `backend/app/crawlers/parsing/**`, `backend/tests/fixtures/pawfecthouse/**`, `backend/tests/unit/crawlers/**` |
| W1B Pipeline & Jobs | `backend/app/crawlers/pipeline/**`, `backend/app/jobs/**`, `backend/app/repositories/**` (write side), `backend/app/cli.py`, `backend/tests/integration/pipeline/**`, `backend/tests/integration/jobs/**` |
| W1C API | `backend/app/api/**` (may extend the app factory), `backend/app/services/queries/**` (read side), `backend/tests/api/**` |
| W1D Frontend | `frontend/**` except `frontend/lib/api/generated*` |

Absent directories may be created by their owner. W0 includes health/API contract smoke
tests in `tests/api/test_foundation.py`, which W1C owns next. No worker writes another
worker's scope. Do not add production AI, supplier, vector, or creative modules.

## Modules and data flow

`SourceAdapter → pipeline → PostgreSQL/ObjectStore → query services → API → UI`.

- `app/schemas/enums.py`: shared string enums. SQLAlchemy uses text + CHECK constraints
  with these exact values, not the Python member names.
- `app/schemas/extraction.py`: DB-independent adapter outputs and `ResearchExport`.
  Pydantic v2, extra fields forbidden, explicit nulls. All Decimal values serialize as
  strings. Timestamps require a timezone and normalize to UTC.
- `app/schemas/api.py`: all request/response contracts, pagination, policy, job payloads.
- `app/models/__init__.py`: 15 tables with typed `Mapped` columns, UUID identities,
  UTC timestamps, Numeric money/dimensions, JSONB for structured metadata. Use exact
  attribute names from this module. No implicit ORM relationships; use explicit joins.
- `app/db.py`: `get_engine()`, `session_factory()` (returns a sessionmaker), and the
  `get_session` FastAPI dependency. Callers own commit/rollback boundaries.
- `app/crawlers/base`: protocol, policy gate, guarded HTTP, fixtures and typed errors.
- `app/storage`: synchronous byte-oriented `ObjectStore`, `LocalObjectStore`,
  `content_key(bytes)` → `sha256/<first-two-hex>/<sha256>`. Only opaque keys leave storage.

Adapter signatures are exactly:

```python
async def discover(collection_url: str, cursor: str | None) -> DiscoveryPage: ...
async def extract_product(product_url: str) -> ExtractedProduct: ...
async def extract_personalization(product_url: str, budget: DeepCrawlBudget) -> PersonalizationSchema: ...
```

Construct an adapter with its Fetcher, source ID/run ID and parser context as needed;
constructor details belong to W1A. Do not put persistence, retries or queue logic in it.
`ExtractedProduct.market_signals` becomes a snapshot. Identity uses `source_url`,
`canonical_url`, optional `external_product_id`; title may be null for discovery-only
records. `description_raw` is transient and can only be persisted if raw scope allows.
`field_diagnostics` in the DB corresponds to `diagnostics` in extraction/API contracts.

Physical fields with no evidence remain null. `FieldEvidence.observation` is `observed`
or `inferred`, with evidence UUIDs, nullable confidence and raw value. Size variants
preserve original unit/label/value alongside mm. Unknown option lists are null; an
observed empty list is `[]`. The production option object is `PersonalizationOption`;
primitive numbers/strings also support the handoff example. Visibility and repeat
conditions describe only observed paths. No claim of all possible customization paths.

`ResearchExport` is version `1.0`: product_id, source, title, description_text,
collections, market_snapshot, physical_spec, images, personalization, ai_analysis,
supplier_matches, quality and evidence_refs. `ai_analysis` is null and
`supplier_matches` is always empty. No downstream module is implemented. The executable
example is `backend/tests/fixtures/research_export.json`.

## Context and identity rules

Use only `app.schemas.extraction.context_key(MarketContext(...))` (also available as
`MarketContext.context_key()`). It produces compact JSON in the fixed order
`[country,locale,currency,variant]`. Country/currency are uppercase, locale lowercase
with underscores replaced by hyphens, variant preserves case. Every absent or empty
component is the literal `unknown`. Example:
`["VN","vi-vn","VND","unknown"]`. This encoding avoids delimiter collisions.
Use null for absent context fields in JSON; `unknown` is the key representation only.

Prefer stable external product ID within a source, then normalized canonical URL.
Normalize tracking parameters in W1A/W1B while retaining meaningful market/variant
context. Never deduplicate by title or across sources. `(source_id, canonical_url)`
is unique; the external ID index is unique only where the ID is non-null. Lock and
resolve conflicting ID/URL matches transactionally; set `merge_conflict=true` and
surface ambiguity rather than silently overwriting. Membership is many-to-many;
collection observations retain run, rank, page/cursor, sort order, context and time.

Snapshot retries are idempotent on `(product_id, crawl_run_id, context_key)`. Distinct
runs keep history. Do not replace previously observed values with null after a parser
failure. Variants are unique by `(product_id, variant_key)`; a stable external variant
ID is preferred, otherwise derive a deterministic key from observed options. Images
are unique by product + original source URL; blobs may share content-addressed keys.
Personalization configurations use increasing per-product version and content hash.

## Evidence and storage

`EvidenceItem` and `SourceEvidence` use `crawl_run_id`, `selector_or_json_path` and
`raw_excerpt` (not run_id/locator/excerpt aliases). Product is nullable for discovery
evidence. Methods: `json_ld`, `html`, `rendered_dom`, `authorized_import`, `fixture`,
`derived_rule`. Every item records source, run, URL, captured time, parser version and
origin; raw document FK is optional. Excerpts are capped at 2,000 characters.
`EVIDENCE_MAX_EXCERPT_CHARS` can reduce the policy limit but cannot increase this cap.

RawDocument records type, SHA256, opaque storage key, status/content type, captured
time, retention and origin. Never store auth headers/cookies, customer data, tokens or
unnecessary personal information. `ProductImage.metadata_json` maps to DB column
`metadata`; use its named columns for common fields. Snapshot origin is derived by
joining its crawl run; image and personalization origins are derived from the parent
product. All API responses that combine records must preserve origin boundaries.
The images endpoint uses `ImageItem` (ImageMeta plus data_origin); JobItem also
includes origin derived from its run, including standalone retry responses.
W1B enforces retention before writing; W1C authorizes opaque object serving. Do not
expose object-store filesystem paths or proxy arbitrary URLs. Metadata-only images
must not be treated as approved hotlinks; API/UI must respect source image policy.

## Access and fetch behavior

`HttpFetcher(settings, policy_provider, guard=..., transport=...)` calls a synchronous
`policy_provider() -> SourcePolicy` before every request and redirect. W1B must provide
a function that reloads the source from the DB and refreshes its identity-map state;
a stale cached policy is not sufficient. AccessGate requires global live enabled,
approved unexpired status, permission evidence, approver, rate limit and the requested
level/resource scope. `PermissionScope` has `levels`, `images`, `raw_storage`,
`screenshots`; all resource flags default false and levels default empty.

Call `fetch(url, level=CrawlLevel.DETAIL, resource="page")`. Other resources are
`image`, `raw`, `screenshot`. Gate checks are also available separately before raw
storage/browser actions. Pages use `allowed_hosts`; images can additionally use
explicit `image_cdn_hosts`. Hosts are exact matches, no wildcard/suffix matching.
Only HTTP/HTTPS, ports 80/443, no URL credentials or sensitive query parameters.
DNS resolves every hop and all returned addresses must be public, including IPv6.
The request connects to a validated pinned IP with the original Host/SNI, preventing
DNS rebinding. In MockTransport/respx tests the request URL host is therefore the
pinned IP; the Host header carries the approved source hostname.

Redirects are manual, scope and DNS checks repeat, response headers are allowlisted,
cookies/auth/proxies are never inherited, and decoded response bytes are bounded.
An overall deadline covers DNS and the complete redirect chain, in addition to HTTPX
connection/read/write/pool timeouts.
The HTTP client is created per hop to avoid cookie replay. No generic browser fetch
is provided: any later browser implementation must enforce equivalent policy on
every page/subresource request, including redirects, and abort on revocation.

Errors: `AccessDenied` / `PolicyBlocked` are terminal policy denials; `FetchError`
has `code`, `status`, `retryable`, `retry_after`. Codes include timeout,
network_error, rate_limited, upstream_error, access_restricted, not_found,
captcha_suspected, response_too_large, http_error,
redirect_limit_or_missing_location and fixture_url_not_found. Retry only bounded
transient errors, honor Retry-After; never bypass restrictions.
Per-host pacing/request budget enforcement belongs to W1B before each fetch.

## Fixture runs

`CrawlRunCreate` requires `mode="fixture"` plus a safe `fixture_set` identifier.
Fixture runs use `FixtureFetcher`, bypassing the live gate by using only local files.
This is not an HTTP-gate bypass: FixtureFetcher contains no network code and refuses
unmapped URLs. Every persisted product/run/evidence/raw item is `fixture`, regardless
of the source domain. Live mode forbids fixture_set and must validate policy server-side.

Fixture root: `backend/tests/fixtures/<fixture_set>/manifest.json`. Convention:

```json
{
  "data_origin": "fixture",
  "description": "Synthetic/sanitized fixture provenance and permission notes",
  "urls": {
    "https://source.example/product": {
      "file": "product.html",
      "status": 200,
      "content_type": "text/html",
      "fetched_at": "2026-01-01T00:00:00Z"
    }
  }
}
```

URL keys are exact and may include meaningful query strings. `file` is relative to
the fixture set. Traversal/symlink escapes are rejected. `status` defaults 200 and
`fetched_at` defaults to the deterministic fixture instant 2026-01-01 UTC. Foundation
smoke set is `foundation`; W1A owns `pawfecthouse` for extraction fixtures. If an API
fixture_set such as `pawfecthouse-demo` is desired, create that directory/manifest
explicitly and coordinate its ownership; do not silently alias fixture identifiers.

## Jobs and lifecycle

Run: `queued → running → succeeded | partial | failed | blocked | canceled`.
Job: `queued → running → succeeded | partial | retry_wait | failed | blocked | canceled`.
`retry_wait → queued/running` when available_at is reached; expired running leases may
be reclaimed with bounded attempts. Defaults are concurrency 1, max attempts 3,
scheduler off, live off. Run timestamps and lease/available times are UTC;
`APP_TIMEZONE=Asia/Ho_Chi_Minh` only controls scheduling/display.

Types and JSON payload contracts are in `app.schemas.api`:

| Job type | Payload |
| --- | --- |
| `discover_collection` | `DiscoverCollectionPayload`: collection_url, nullable collection_id/cursor, page (1-based), visited_cursors |
| `extract_product` | `ExtractProductPayload`: product_url, nullable product_id/collection_id, market_context |
| `extract_personalization` | `ExtractPersonalizationPayload`: product_url, product_id, budget |

`CrawlJob.run_id` links to `CrawlRun.id`; payload excludes run settings. Load mode,
fixture_set, limits and origin from the run. Recommended dedup key: compact JSON
`[str(run_id), job_type, canonical_target_url, cursor_or_context_key]`; it is unique
globally, including run identity so future runs retain history. Discovery jobs include
cursor to avoid suppressing next pages. Job priority is integer; W1B documents whether
higher values run first. Use `FOR UPDATE SKIP LOCKED`, lease_owner/lease_until and
heartbeat. Cancellation stops new requests and releases safe in-flight work.

Counters are actual event/job counts, never estimates. RunCounters exposes discovered,
deduped, extracted, partial, failed, blocked, queued, running, succeeded, canceled,
retry_wait and images_downloaded. W1B updates counters transactionally with persisted
results; W1C may derive current state counts from jobs. Unknown total_jobs is null;
do not fabricate percentage progress. Extraction status is discovered/partial/complete/
failed. Personalization coverage is not_attempted/partial/complete_for_observed_scope/
failed. Access status is pending/approved/revoked. Data origin is fixture/authorized_live/
authorized_import. Image roles, download states and rating scopes are in enums.py.

## API and frontend integration

M0 has a working `GET /api/v1/health` (200 ready, 503 degraded). All 17 other
operations are intentionally 501 with the standard error envelope, while complete
request/response contracts appear in OpenAPI. W1C implements these routes without
changing the response schema. Source PATCH uses model_fields_set to distinguish
omitted fields from explicit null and writes permission changes to
source_permission_audit with actor/reason. Never trust approved_by from an
unauthenticated requester; enforce admin authentication before enabling mutations.

`Page[T] = {items, next_cursor, has_more, limit}`. Limit defaults 25, maximum 100.
`ErrorEnvelope = {code,message,details,request_id}`; X-Request-ID is returned.
Sorts use a stable ID tie-break, nulls last. Price sort requires one compatible currency
or explicit currency filter. Do not invent sales scores. API ProductListItem contains
hero_image, source_domain, type/material/shape, latest_market_snapshot (money/rating/
reviews/claims), extraction/personalization status, origin and first/last seen.
ProductDetail adds description, variants, collections, spec, diagnostics and versions.
Dashboard is grouped `by_origin`; each group holds unique/new products, detail complete/
partial, personalization observed, failed/blocked jobs, counters, missing fields and
last update time. Never combine fixture and live totals without an explicit label.

The frontend shell has the six handoff navigation links, Vietnamese accessibility/
supporting copy and foundation-only page bodies. No business actions or fake metrics.
`frontend/lib/api/client.ts` is an openapi-fetch client with typed methods and an
ApiError carrying the standard envelope; generated paths already include `/api/v1`.
`NEXT_PUBLIC_API_BASE_URL` accepts an API root or `/api/v1` suffix.

Regenerate in this order after coordinator-approved contract changes:

```powershell
cd backend
uv run python -m app.scripts.export_openapi
cd ../frontend
npm run gen:api
npm run typecheck
```

Commit both `backend/openapi.json` and `frontend/lib/api/generated.ts`; W1D must not
hand-edit generated types. `ResearchExport` and money use serialization schemas.
OpenAPI export is offline and does not connect to the database or any source.

## Test and migration conventions

Use PostgreSQL 16 from Compose. `tests/conftest.py` creates the worker's
`TEST_DATABASE_URL` if missing, upgrades migrations once per session and gives
`db_session` a connection-level transaction with savepoint-aware Session. Even a
test's session.commit() is rolled back at test end. Names must start `pod_test_`;
W0 uses `pod_test_w0`. Never drop another worker's database. Migration roundtrip
test is serial and must not run alongside transactional tests on the same database.
Unit tests forbid real HTTP transports. Fixture tests do not require DB connectivity;
run them with `uv run pytest tests/unit -q`.

The initial Alembic revision is self-contained DDL (does not import current ORM
metadata). Run Alembic from backend. Future structural changes require coordinator
approval and a new migration; never mutate the initial revision after wave 1 starts.
