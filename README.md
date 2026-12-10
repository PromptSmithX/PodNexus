# POD Intelligence Studio — Phase 1 (P0 Release Candidate)

Market intelligence and product research platform for Personalized Print-on-Demand (POD).
Phase 1 implements offline-safe collection discovery, product detail extraction, normalized
catalog & snapshot history, evidence/provenance tracking, image & retention policies, internal
REST APIs, and the research dashboard UI.

**Live crawling is controlled by one switch: `CRAWL_LIVE_ENABLED` (default `false`).** The owner has
permission from Pawfect House, so there is no in-app approval workflow: once the switch is `true`,
live runs are allowed for every level (pages, images, raw). SSRF protection and rate limiting
(default 1 request/second, 1000 requests/run; override via the source `rate_limit`) still apply.
Selector rules in `backend/app/crawlers/sources/pawfecthouse/selectors.yaml` are still
`verified: false` until checked against the live site.

Requires Docker Desktop (Linux containers), Python 3.12+ (tested on 3.13), `uv`, and Node 24/npm.
Contracts and module notes live in [docs/CONTRACTS.md](docs/CONTRACTS.md) and `docs/modules/`.

---

## Quickstart

From the repository root (Docker Desktop must be running):

```powershell
# 1. Start the stack and migrate DB (add -NoMuse to skip Muse host). `setup` does NOT seed fixtures.
powershell -File .\scripts\podnexus.ps1 setup

# 2. Open the UI to inspect readiness and configure keys/budgets when running live
#    http://localhost:3000/setup

# 3. Run the full layer-first pipeline offline (fixture market + fake Printify + mock Gemini/Muse)
powershell -File .\scripts\podnexus.ps1 run --profile offline

# 4. Run the live pilot (requires Gemini key, Printify token, Muse login, and approved budget in /setup)
powershell -File .\scripts\podnexus.ps1 run --profile pilot

# 5. Inspect latest run or resume a blocked/failed run
powershell -File .\scripts\podnexus.ps1 status
powershell -File .\scripts\podnexus.ps1 resume --run-id <run-id>
```

- **Offline demo (isolated stack):** the default `pod-final` stack is the operator's live stack and refuses offline runs once it holds live data (`BLOCKED_SOURCE_PERMISSION`; the Run Center offline button is disabled). The first offline run seeds SYNTHETIC fixtures automatically, only on a fixture-only/empty DB. Run the demo on a separate stack:

  ```powershell
  $env:PODNEXUS_PROJECT='pod-offline'; $env:POSTGRES_HOST_PORT='55433'; $env:API_HOST_PORT='8001'; $env:FRONTEND_HOST_PORT='3001'; $env:NEXT_PUBLIC_API_BASE_URL='http://localhost:8001/api/v1'; $env:PUBLIC_UI_URL='http://localhost:3001'; $env:FRONTEND_ORIGIN='http://localhost:3001'
  powershell -File .\scripts\podnexus.ps1 setup -NoMuse
  powershell -File .\scripts\podnexus.ps1 run --profile offline
  ```

- **Muse prerequisites (live runs):** Windows host with Node.js 24/npm; `setup` builds/starts `tools/muse-host` on port `47830` unless `-NoMuse` is passed. Open `/setup` or `/images` to complete Muse login before running `pilot`/`daily`.
- **Linux / macOS:** Use `./scripts/podnexus.sh setup --no-muse` (and `doctor`, `run`, `status`, `resume`, `export`, `logs`, `stop`). Muse's desktop host helper is Windows-only; set `MUSE_HOST_URL` to a supported Windows host helper for live image generation.

---

## Quick Start (Legacy Phase 1/2)

From the repository root (Docker Desktop must be running):

```powershell
.\start.ps1          # or double-click start.cmd
.\start.ps1 -Fresh   # same, but wipes the database first
```

It sets `CRAWL_LIVE_ENABLED=true` (only when `.env` has no value yet; an existing `false` is kept) and `POSTGRES_HOST_PORT=55432` in `.env`, builds and starts the
stack (`docker compose -p pod-final`), seeds the source, and opens http://localhost:3000/sources.
Press **Chạy live crawl** on `pawfecthouse.com` to crawl, follow progress under **Lượt thu thập**.
Stop with `docker compose -p pod-final down`.

**Tạo ảnh với Muse:** lần chạy đầu `start.ps1` build Muse4AI từ source đã ghim (cần Node.js 24/npm), rồi khởi động dịch vụ Muse host trên Windows. Mở **Tạo ảnh** (`/images`), bấm **Đăng nhập Muse** và đăng nhập trong cửa sổ Muse4AI trên máy chủ; khi báo **Sẵn sàng**, nhập mô tả, tùy chọn ảnh tham chiếu và tạo 1–4 ảnh. Ảnh được lưu trong kho của ứng dụng. Dùng `-NoMuse` để bỏ qua build/khởi động Muse (vẫn chạy crawler); đặt `MUSE_PROVIDER=mock` khi phát triển offline. Không rõ kết quả gửi yêu cầu sẽ yêu cầu bạn kiểm tra trong Muse trước khi gửi lại để tránh tạo trùng. Xem [tài liệu tích hợp](docs/modules/w6-muse-images.md).

## Manual start (Docker Compose)

From the repository root:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose exec api python -m app.cli seed
curl.exe http://localhost:8000/api/v1/health
```

- **Frontend UI**: http://localhost:3000
- **Backend API**: http://localhost:8000 (OpenAPI docs: http://localhost:8000/docs)
- **PostgreSQL**: `localhost:5432` (`pod` / `pod`, database `pod`; configurable via `POSTGRES_HOST_PORT`)

On startup, `api` runs `alembic upgrade head` and starts `uvicorn`; `worker` runs the leased
job loop (`python -m app.jobs.worker`). Both register built-in source adapters (`pawfecthouse.com`).

### Running a Fixture Crawl

- **Via UI**: Open http://localhost:3000/crawl-runs, click **Chạy fixture crawl**, select
  `pawfecthouse.com` (default `fixture_set: pawfecthouse`), and click **Xác nhận Demo / fixture**.
  Once the worker finishes, run a second fixture crawl with `fixture_set: pawfecthouse_dynamic`
  and only **Cá nhân hóa** (`personalization`) checked to populate dynamic personalization trees.
  Inspect KPIs on `/`, products on `/products`, personalization trees & evidence on `/products/[id]`,
  and export JSON.
- **Via API**:
  ```powershell
  # 1. Discovery + detail (replace <SOURCE_ID> with the pawfecthouse.com UUID from GET /api/v1/sources)
  curl.exe -X POST http://localhost:8000/api/v1/crawl-runs `
    -H "Content-Type: application/json" `
    -d '{"source_id":"<SOURCE_ID>","mode":"fixture","fixture_set":"pawfecthouse","levels":["discovery","detail"]}'

  # 2. Dynamic personalization on already-known products
  curl.exe -X POST http://localhost:8000/api/v1/crawl-runs `
    -H "Content-Type: application/json" `
    -d '{"source_id":"<SOURCE_ID>","mode":"fixture","fixture_set":"pawfecthouse_dynamic","levels":["personalization"]}'
  ```
- **Via CLI** (runs and drains synchronously):
  ```powershell
  docker compose exec api python -m app.cli run-fixture --fixture-set pawfecthouse
  docker compose exec api python -m app.cli run-fixture --fixture-set pawfecthouse_dynamic --levels personalization
  ```

> **Docker image size note**: `backend/Dockerfile` installs Playwright Chromium and its OS
> dependencies (`playwright install --with-deps chromium`), which adds roughly 400–500 MB to the
> `api` and `worker` images so dynamic personalization runs work out of the box in Compose.

To stop the stack while keeping volumes: `docker compose down` (add `-v` to wipe volumes).

---

## Local Development (Without Compose App Containers)

Start PostgreSQL only (or use an existing Postgres 16 instance):

```powershell
docker compose up -d db
```

### Backend

```powershell
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run python -m app.cli seed
uv run uvicorn app.api.main:app --reload
```

In a second terminal, run the worker:

```powershell
cd backend
uv run python -m app.jobs.worker
```

Run retention purge (deletes expired blobs from `ObjectStore` and clears storage keys while
preserving normalized product/snapshot history):

```powershell
cd backend
uv run python -m app.jobs.retention
```

### Frontend

```powershell
cd frontend
npm ci
npm run dev
```

To regenerate OpenAPI and TypeScript client types after an approved schema change:

```powershell
cd backend
uv run python -m app.scripts.export_openapi
cd ../frontend
npm run gen:api
npm run typecheck
```

---

## Tests & Quality Checks

### Backend

```powershell
cd backend
$env:TEST_DATABASE_URL = "postgresql+psycopg://pod:pod@localhost:5432/pod_test_w2a"
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run alembic check
```

Unit tests run offline without PostgreSQL: `uv run pytest tests/unit -q`.

### Frontend

```powershell
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

### Playwright E2E (Against Running Stack)

```powershell
cd frontend
npm run e2e
```

Playwright blocks all non-localhost network requests and verifies crawl-run creation, worker
completion, Overview KPIs, Products list, Product Inspector tabs, and ResearchExport JSON download.

---

## API Endpoints (`/api/v1`)

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Liveness and DB readiness check |
| `GET` | `/api/v1/sources` | List sources, access status, and latest run |
| `GET` | `/api/v1/sources/{id}` | Source config, scope, and access policy |
| `PATCH` | `/api/v1/sources/{id}` | Admin update of config, rate limit, retention, or access policy (audited) |
| `GET` | `/api/v1/collections` | List collections and product counts |
| `POST` | `/api/v1/crawl-runs` | Queue an offline fixture run or authorized live run (`202 Accepted`) |
| `GET` | `/api/v1/crawl-runs` | List crawl runs with counters and filters |
| `GET` | `/api/v1/crawl-runs/{id}` | Crawl run detail, progress, and counters |
| `POST` | `/api/v1/crawl-runs/{id}/cancel` | Cancel pending jobs for a run |
| `POST` | `/api/v1/crawl-jobs/{id}/retry` | Retry an eligible job |
| `GET` | `/api/v1/products` | Filter, search, sort, and paginate normalized products |
| `GET` | `/api/v1/products/{id}` | Product detail, latest snapshot, variants, collections, and specs |
| `GET` | `/api/v1/products/{id}/snapshots` | Historical market snapshots |
| `GET` | `/api/v1/products/{id}/images` | Gallery metadata and opaque storage/thumbnail refs |
| `GET` | `/api/v1/products/{id}/personalization` | Latest observed personalization schema and coverage |
| `GET` | `/api/v1/products/{id}/evidence` | Field-level provenance and excerpts |
| `GET` | `/api/v1/products/{id}/export` | Versioned `ResearchExport` (`1.0`) JSON |
| `GET` | `/api/v1/dashboard/summary` | Origin-separated (`fixture` vs `authorized_live`) KPI summary |

---

## Environment Variables

See [.env.example](.env.example) for defaults:

- `APP_ENV`: `development` for local demo; non-development disables unauthenticated demo mode.
- `API_KEYS`: Comma-separated `key:role` entries (required outside `development`).
- `DEV_DEMO_ROLE`: `admin` (local demo compose) or `researcher` (read-only default).
- `FRONTEND_ORIGIN`: Allowed CORS origin (default `http://localhost:3000`).
- `DATABASE_URL` / `TEST_DATABASE_URL`: PostgreSQL connection strings (`TEST_DATABASE_URL` must use `pod_test_*`).
- `POSTGRES_HOST_PORT`, `API_HOST_PORT`, `FRONTEND_HOST_PORT`: Host port mappings for Compose.
- `OBJECT_STORAGE_BACKEND`, `OBJECT_STORAGE_PATH`: Local content-addressed object store (`sha256/<prefix>/<hash>`).
- `CRAWL_LIVE_ENABLED`: `true` enables live crawling (the only gate).
- `CRAWL_DEFAULT_CONCURRENCY`, `CRAWL_SCHEDULER_ENABLED`, `CRAWL_MAX_ATTEMPTS`, `APP_TIMEZONE`.
- `CRAWL_MAX_RESPONSE_BYTES`, `CRAWL_MAX_IMAGE_BYTES`, `CRAWL_TIMEOUT_SECONDS`, `CRAWL_MAX_REDIRECTS`, `EVIDENCE_MAX_EXCERPT_CHARS`.
- `CRAWL_MIN_DELAY_SECONDS` / `CRAWL_MAX_DELAY_SECONDS` (default 3 / 8): each live request to a competitor site waits a random delay in this range (never less than the source's `1/requests_per_second`). After an HTTP 429 every job for that site pauses for `max(Retry-After, random CRAWL_RATE_LIMIT_COOLDOWN_MIN_SECONDS..MAX_SECONDS)` (default 60–180 s).
- `NEXT_PUBLIC_API_BASE_URL`: Backend API URL for the Next.js frontend.

---

## Security & Authorization Notes

1. **Live mode is disabled by default** (`CRAWL_LIVE_ENABLED=false`). `AccessGate` blocks all
   live HTTP requests unless global live mode is enabled AND the source row in PostgreSQL is
   `approved`, unexpired, has `permission_ref` + `approved_by`, a `rate_limit`, and explicit
   `permission_scope` + `allowed_hosts` / `image_cdn_hosts`.
2. **SSRF & image protections**: `HttpFetcher` validates schemes/ports, blocks private/loopback/link-local
   IPs, pins resolved DNS per hop, disables cookies/redirects inheritance, and bounds response bytes.
   `app.storage.images` enforces approved CDN hosts before fetching, sniffs MIME from magic bytes,
   and guards against decompression bombs.
3. **Running live**: set `CRAWL_LIVE_ENABLED=true` in `.env`, restart `api` and `worker`, then create
   a run with `"mode":"live"` from the UI (**Chạy live crawl**) or `POST /api/v1/crawl-runs`.
4. **Local demo mode**: `DEV_DEMO_ROLE=admin` is for local Compose demos only; never deploy
   `APP_ENV=development` or unauthenticated admin endpoints to a public network.

---

## Phase 2 - PodNexus R&D workflow

Phase 2 extends the workspace with market opportunity scoring, vision analysis, supplier blank catalog & rule matching, AI creative ideation & validation, Muse concept/mockup generation, visual QA, and approval-gated designer briefs.

### Vietnamese UI Screens

- **Cơ hội sản phẩm** (`/opportunities`, `/opportunities/[id]`): Opportunity list with score/coverage, pinned manifest snapshot, evidence drawer, AI vision analysis (`observed` / `inferred` / `conflict`), supplier blank matches, and admin **Phân tích** / **Ghép phôi** actions.
- **Ý tưởng AI** (`/ideas`, `/ideas/[id]`): Review feed, 3-column market/blank/visual comparison, 7 detail tabs (`Tổng quan`, `Thị trường`, `Phôi`, `Artwork`, `Cá nhân hóa`, `QA`, `Brief`), approval/rejection workflow, and `.md` designer brief download.
- **Catalog phôi & nhà cung cấp** (`/suppliers`, `/suppliers/[id]`, `/blanks/[id]`): Supplier registry, CSV/JSON 2-step import (`preview` → `commit`), blank revisions, print templates, and sourcing requests.
- **Tiến độ phát triển** (`/development-runs`, `/development-runs/[id]`): Workflow run center with `RunCountersV2`, spend summary, per-stage timeline, event log, cancel, and ambiguous stage retry.
- **Cài đặt AI** (`/settings/ai`): Provider readiness diagnostics (no secrets exposed) and AI usage/cost history.

### Offline Fixture Demo (`demo-phase2`)

**No paid call happens until live Gemini/Muse gates are explicitly configured.** By default, all AI and image providers run in offline `mock` mode on `fixture` data:

```powershell
cd backend
uv run alembic upgrade head
uv run python -m app.cli demo-phase2 --target-ideas 5
```

`demo-phase2` idempotently crawls the offline fixture sets (`pawfecthouse`, `pawfecthouse_dynamic`, `pawfecthouse_p2`), seeds the `DEMO-SUPPLIER` synthetic catalog (`DEMO-CERAMIC-CIRCLE`, etc.), creates a `fixture` / `mock` development run, drains the workflow & image queues in-process, and prints `RunCountersV2`, `idea_ids`, and any `blocked_reasons`.

The shared worker gives queued product analyses one tick per round alongside image, workflow, and crawl jobs. Matching runs synchronously through the registry; visual requests enter the existing image queue. A run-specific drain processes only images linked to that run, so the offline demo leaves unrelated image work untouched. Repeating the demo may create new crawl/workflow history but reuses ideas, visuals and reviews; the target is a planning value, and the printed counts are actual persisted outcomes.

### Enabling Live Gemini & Muse Later

No paid call happens until **all** of these are set in `.env` (and only on `authorized_live` / `authorized_import` data — `fixture` origin never triggers paid calls):

- `AI_LIVE_ENABLED=true`
- `AI_WORKFLOW_ENABLED=true`
- `GEMINI_API_KEY=<your-key>`
- `AI_VISION_PROVIDER=gemini` and `AI_VISION_MODEL=<model-id>`
- `AI_REASONING_PROVIDER=gemini` and `AI_REASONING_MODEL=<model-id>`
- `AI_DAILY_BUDGET_USD=<positive-usd>` and `AI_RUN_BUDGET_USD=<positive-usd>`
- `AI_GEMINI_MAX_COST_PER_CALL_USD=<positive-usd>` (mandatory conservative per-call cap; optional token prices `AI_GEMINI_PRICE_INPUT_PER_MTOK_USD`, `AI_GEMINI_PRICE_OUTPUT_PER_MTOK_USD`)
- `AI_IMAGE_PROVIDER=muse` (with `MUSE_PROVIDER=host` for local Muse W6; no cloud image provider is used)
