# Milestone A current state

Audit base: `4ac26d57ee84897599d5c49de9b1fc0e430c4f6a`, branch `PromptSmithX/p2a-foundation`, child of local main. Initial `git status --short` was empty. The architecture target was absent in the child and copied verbatim from D:/pod_personalized as instructed; it remains an untracked reference, excluded from the implementation commit. No user edits were overwritten.

## Baseline on unchanged application code

Dependencies were initially missing in this child worktree. The first `uv run pytest -q` exited 2 with 18 collection errors (`ModuleNotFoundError: app`); initial frontend commands each exited 1 because local executables were absent. Initial `uv run ruff check .` and `uv run mypy app` passed. After `uv sync --extra dev` and `npm ci --no-audit --no-fund` (both exit 0), all baseline commands below passed before application code changes. These setup failures were environmental, not accepted test failures.

Backend environment for baseline DB tests: `TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_p2a`. Only this assigned test database was used for the baseline; a later focused validation incident is recorded in implementation-log.md.

| Directory | Exact command | Exit | Result |
| --- | --- | --- | --- |
| backend | `uv run pytest -q` | 0 | 454 passed; one pre-existing Starlette/httpx deprecation warning; 86.20s |
| backend | `uv run ruff check .` | 0 | All checks passed |
| backend | `uv run mypy app` | 0 | 71 source files, no issues |
| backend | `uv run alembic heads` | 0 | 6f0a6e13b401 (head) |
| frontend | `npm run lint` | 0 | passed |
| frontend | `npm run typecheck` | 0 | passed |
| frontend | `npm test` | 0 | 52 passed, 8 files |
| frontend | `npm run build` | 0 | Next production build passed |

No live source, Gemini, Muse or paid provider requests were made. No tests use external network.

## Migrations and database tables

Baseline revision chain: `9c6b3b80cfb0` (initial foundation) → `6f0a6e13b401` (W6 image generations, sole head). P2A adds `a2f0b17d0001` after that head; neither existing migration is edited. Baseline test migration verifies the 16 business tables below against PostgreSQL; `alembic_version` is migration bookkeeping. No production database was inspected.

```text
collection_observations
collections
crawl_jobs
crawl_runs
image_generations
market_products
personalization_configs
product_collections
product_images
product_snapshots
product_specs
product_variants
raw_documents
source_evidence
source_permission_audit
sources
```

## Baseline route inventory

Extracted from the two original routers registered by `create_app` (research and images), recursively inspecting FastAPI dependencies; this FastAPI version wraps included routers in lazy _IncludedRouter objects. All paths are under /api/v1. Authenticated reads use existing API-key/demo rules; admin mutations use require_admin. Health is public.

| Method | Path | Role |
| --- | --- | --- |
| GET | /api/v1/health | public |
| GET | /api/v1/sources | authenticated |
| GET | /api/v1/sources/{id} | authenticated |
| PATCH | /api/v1/sources/{id} | admin |
| GET | /api/v1/collections | authenticated |
| POST | /api/v1/crawl-runs | admin |
| GET | /api/v1/crawl-runs | authenticated |
| GET | /api/v1/crawl-runs/{id} | authenticated |
| POST | /api/v1/crawl-runs/{id}/cancel | admin |
| POST | /api/v1/crawl-jobs/{id}/retry | admin |
| GET | /api/v1/products | authenticated |
| GET | /api/v1/products/{id} | authenticated |
| GET | /api/v1/products/{id}/snapshots | authenticated |
| GET | /api/v1/products/{id}/images | authenticated |
| GET | /api/v1/products/{id}/personalization | authenticated |
| GET | /api/v1/products/{id}/evidence | authenticated |
| GET | /api/v1/products/{id}/export | authenticated |
| GET | /api/v1/dashboard/summary | authenticated |
| GET | /api/v1/muse/status | authenticated |
| POST | /api/v1/muse/login | admin |
| POST | /api/v1/muse/signout | admin |
| POST | /api/v1/muse/use-bundled | admin |
| POST | /api/v1/image-generations | admin |
| GET | /api/v1/image-generations | authenticated |
| GET | /api/v1/image-generations/{generation_id} | authenticated |
| GET | /api/v1/image-generations/{generation_id}/outputs/{n} | authenticated |
| POST | /api/v1/image-generations/{generation_id}/retry | admin |

Baseline totals: 24 paths, 27 operations. P2A final totals: 49 paths, 56 operations. The 27 original operations remain explicitly checked by regression tests.

## Module tree before implementation

### backend/app

```text
backend/app/__init__.py
backend/app/api/__init__.py
backend/app/api/auth.py
backend/app/api/decimal_responses.py
backend/app/api/images.py
backend/app/api/main.py
backend/app/api/pagination.py
backend/app/api/routes.py
backend/app/api/run_control.py
backend/app/api/source_permissions.py
backend/app/cli.py
backend/app/core/__init__.py
backend/app/core/logging.py
backend/app/core/settings.py
backend/app/crawlers/__init__.py
backend/app/crawlers/base/__init__.py
backend/app/crawlers/base/access.py
backend/app/crawlers/base/adapter.py
backend/app/crawlers/base/context.py
backend/app/crawlers/base/errors.py
backend/app/crawlers/base/fetcher.py
backend/app/crawlers/base/fixture.py
backend/app/crawlers/base/url_guard.py
backend/app/crawlers/browser/__init__.py
backend/app/crawlers/browser/runner.py
backend/app/crawlers/parsing/__init__.py
backend/app/crawlers/parsing/context.py
backend/app/crawlers/parsing/document.py
backend/app/crawlers/parsing/jsonld.py
backend/app/crawlers/parsing/prices.py
backend/app/crawlers/parsing/specs.py
backend/app/crawlers/parsing/urls.py
backend/app/crawlers/pipeline/__init__.py
backend/app/crawlers/pipeline/normalize.py
backend/app/crawlers/pipeline/registry.py
backend/app/crawlers/sources/__init__.py
backend/app/crawlers/sources/pawfecthouse/__init__.py
backend/app/crawlers/sources/pawfecthouse/adapter.py
backend/app/crawlers/sources/pawfecthouse/collection.py
backend/app/crawlers/sources/pawfecthouse/personalization.py
backend/app/crawlers/sources/pawfecthouse/product.py
backend/app/crawlers/sources/pawfecthouse/teeinblue.py
backend/app/db.py
backend/app/imagegen/__init__.py
backend/app/imagegen/provider.py
backend/app/imagegen/worker.py
backend/app/jobs/__init__.py
backend/app/jobs/errors.py
backend/app/jobs/handlers.py
backend/app/jobs/queue.py
backend/app/jobs/retention.py
backend/app/jobs/runs.py
backend/app/jobs/scheduler.py
backend/app/jobs/service.py
backend/app/jobs/worker.py
backend/app/models/__init__.py
backend/app/repositories/__init__.py
backend/app/repositories/catalog.py
backend/app/schemas/__init__.py
backend/app/schemas/api.py
backend/app/schemas/enums.py
backend/app/schemas/extraction.py
backend/app/schemas/imagegen.py
backend/app/scripts/__init__.py
backend/app/scripts/export_openapi.py
backend/app/services/__init__.py
backend/app/services/queries/__init__.py
backend/app/services/queries/operations.py
backend/app/services/queries/products.py
backend/app/storage/__init__.py
backend/app/storage/images.py
```

### frontend/app

```text
frontend/app/collections/page.tsx
frontend/app/crawl-runs/[id]/page.tsx
frontend/app/crawl-runs/page.tsx
frontend/app/globals.css
frontend/app/images/page.tsx
frontend/app/layout.tsx
frontend/app/page.tsx
frontend/app/products/[id]/page.tsx
frontend/app/products/page.tsx
frontend/app/settings/page.tsx
frontend/app/sources/[id]/page.tsx
frontend/app/sources/page.tsx
```

### frontend/components

```text
frontend/components/collections.tsx
frontend/components/common.tsx
frontend/components/evidence-drawer.tsx
frontend/components/images.tsx
frontend/components/inspector-data.tsx
frontend/components/inspector.tsx
frontend/components/overview.tsx
frontend/components/personalization-tree.tsx
frontend/components/product-filters.tsx
frontend/components/products.tsx
frontend/components/providers.tsx
frontend/components/run-actions.tsx
frontend/components/runs.tsx
frontend/components/settings.tsx
frontend/components/sidebar.tsx
frontend/components/sources.tsx
frontend/components/ui/button.tsx
frontend/components/ui/dialog.tsx
frontend/components/ui/separator.tsx
```

## Worker and job types

`Worker.drain` executes at most one `app.imagegen.worker.process_next` tick, then claims one crawl job before looping. Image polling persists available_at and releases leases, so a waiting generation yields to crawling. `drain(run_id=...)` deliberately processes crawl-only work. Existing fairness regression tests cover crawling between image polls. P2A does not change the worker.

Existing crawl JobType values: `discover_collection`, `extract_product`, `extract_personalization`. W6 also has source-independent `job_type=generate_image` in image_generations, with queued/submitting/running/succeeded/failed/ambiguous/canceled states. No workflow execution existed at baseline.

## Baseline settings and environment

| Setting | Environment | Default |
| --- | --- | --- |
| app_env | APP_ENV | `development` |
| database_url | DATABASE_URL | `postgresql+psycopg://pod:pod@localhost:5432/pod` |
| object_storage_backend | OBJECT_STORAGE_BACKEND | `local` |
| object_storage_path | OBJECT_STORAGE_PATH | `data\objects` |
| muse_host_url | MUSE_HOST_URL | `http://host.docker.internal:47830` |
| muse_host_token_file | MUSE_HOST_TOKEN_FILE | `\run\muse-host\token` |
| muse_provider | MUSE_PROVIDER | `host` |
| muse_poll_deadline_seconds | MUSE_POLL_DEADLINE_SECONDS | `900.0` |
| crawl_live_enabled | CRAWL_LIVE_ENABLED | `False` |
| crawl_default_concurrency | CRAWL_DEFAULT_CONCURRENCY | `1` |
| crawl_scheduler_enabled | CRAWL_SCHEDULER_ENABLED | `False` |
| crawl_max_attempts | CRAWL_MAX_ATTEMPTS | `3` |
| app_timezone | APP_TIMEZONE | `Asia/Ho_Chi_Minh` |
| crawl_max_response_bytes | CRAWL_MAX_RESPONSE_BYTES | `5000000` |
| crawl_max_image_bytes | CRAWL_MAX_IMAGE_BYTES | `10000000` |
| crawl_timeout_seconds | CRAWL_TIMEOUT_SECONDS | `30.0` |
| crawl_max_redirects | CRAWL_MAX_REDIRECTS | `5` |
| crawl_user_agent | CRAWL_USER_AGENT | `POD-Market-Intelligence-Crawler/0.1` |
| evidence_max_excerpt_chars | EVIDENCE_MAX_EXCERPT_CHARS | `2000` |

API-specific environment: `APP_ENV=development`, `API_KEYS` (server-only credential mapping, absent values not logged here), `DEV_DEMO_ROLE=researcher`, `FRONTEND_ORIGIN=http://localhost:3000`. Tests use `TEST_DATABASE_URL`; storage, image and browser constraints come from the settings above. Existing MUSE_* settings and defaults remain unchanged.

## Owner decision: live gate drift resolved

Intentional owner decision (common.md #3): **CRAWL_LIVE_ENABLED is the single live-crawl opt-in switch**. `app/crawlers/base/access.py:AccessGate.check` discards source approval/scope arguments and checks only that switch. README documents this behavior. The older AccessGate/source-approval wording in docs/CONTRACTS.md and older module notes is superseded by the owner decision; architecture spec §1.3 drift is resolved in favor of that decision. Host allowlists, SSRF controls, pacing, retention, bounded dynamic traversal and image validation still apply through their existing code. P2A does not reintroduce approval workflows or alter crawler/start.ps1 behavior.

## Gap matrix against target §1.2 (baseline, from inspected code)

| Area | State | Evidence and remaining work |
| --- | --- | --- |
| Source adapter/crawl | exists | pawfecthouse adapter, discovery/detail/personalization extractors and fixture/browser tests; live certification not performed |
| Raw/normalized/snapshots/evidence | exists | typed models, pipeline persistence, read queries and ResearchExport v1.0; downstream manifests absent |
| Dynamic personalization | partial | bounded browser runner plus Teeinblue campaign parser and persisted coverage; representative live correctness remains unverified |
| Live permissions | exists | owner-approved single switch in AccessGate; prior docs superseded as above |
| Opportunity scoring | missing | MarketSignals stores observations; no scoring service/table/routes existed |
| Vision/AI enrichment | missing | ResearchExport.ai_analysis is None; no brain provider adapter or persisted analysis existed |
| Supplier catalog/matching | missing | ResearchExport.supplier_matches has max_length=0; no supplier registry/import/matcher existed |
| Creative engine | missing | no structured ideas, revisions, validation, briefs or reviews existed |
| Image generation | exists | W6 Muse provider, standalone image queue, APIs and /images UI; idea linkage/provider abstraction absent |
| Orchestration | partial | crawl DB leases, heartbeat, recovery, scheduler and fair image ticks exist; R&D stage dependencies/budgets absent |
| UI | partial | research dashboard/inspector/sources/runs/images exist; opportunity/idea/catalog/development-run screens absent |
| Learning/print-ready | missing | no human idea review store, downstream sales learning or deterministic print renderer |

P2A freezes contracts and creates explicit 501 stubs; it does not claim these wave B services have been implemented. Fixture findings and missing reusable cases are in data-quality-report.md.
