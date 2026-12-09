# Phase 1 Verification Report (Milestone M4 — P0 Release Candidate)

Date: 2026-12-09
Scope: Offline P0 pipeline, reliability, API, UI, and Docker Compose integration.

---

## 1. Verified Offline Capabilities

- **Foundation & Access Gate (`M0`)**:
  - 15-table PostgreSQL schema with Alembic migrations (`upgrade` / `downgrade` / `check`).
  - `AccessGate` & `HttpFetcher` SSRF defenses: live crawling disabled by default (`CRAWL_LIVE_ENABLED=false`), DNS pinning, private/loopback IP blocking, manual redirect validation, response byte caps, and `respx`/mock-transport unit tests (no live network in tests).
  - Secret/token redaction in structured JSON logs (`app.core.logging`).
- **Source Adapter & Extraction (`M1` / `M2`)**:
  - `pawfecthouse.com` adapter registered in `app.crawlers.pipeline.registry.register_default_adapters()` and wired into API lifespan, Worker startup, and CLI.
  - Synthetic offline fixture set `pawfecthouse` covering all 5 seed collection URLs (`/collections`, `/collections/trending-products`, `/collections/friendship-gifts` with 2-page pagination + loop guard, `/collections/gifts-for-bestie`, `/collections/national-pet-day-gifts`) and 5 complete synthetic products (ceramic ornament, acrylic ornament, ceramic mug, acrylic pet plaque, EUR/de-DE ornament) plus `minimal-ornament` for missing-selector tests.
  - Consistent `market_context` (`["unknown","en-us","USD","unknown"]`) across discovery and detail pages via `app.crawlers.parsing.context.observed_market_context`.
  - JSON-LD `@graph`/array selection, HTML fallback, decimal/locale currency parsing, physical spec normalization (`mm` + raw units/warnings), gallery scoping, and field-level `SourceEvidence`.
- **Pipeline, Queue & Reliability (`M1` / `M2` / `M4`)**:
  - PostgreSQL `FOR UPDATE SKIP LOCKED` job queue with lease heartbeat, expired lease recovery, bounded retry backoff, cancellation, and idempotent snapshot/collection-observation upserts.
  - Image policy (`app.storage.images.fetch_and_store_image`): fixture runs stay `metadata_only`; authorized live image fetches enforce `permission_scope.images`, `image_cdn_hosts` allowlist before fetching, size cap, magic-byte MIME sniffing, Pillow decompression-bomb guard, untouched content-addressed original blob, and separate thumbnail generation.
  - Retention job (`python -m app.jobs.retention` / `purge_expired`): purges expired `RawDocument` and `ProductImage` blobs from `ObjectStore` and clears storage keys while preserving normalized product, spec, snapshot, and evidence history.
  - Structured worker logs include `run_id`, `job_id`, `source`, `level`, `timing_ms`, and `error_code`.
- **API, UI & End-to-End (`M3` / `M4`)**:
  - FastAPI `/api/v1` endpoints with OpenAPI contract, pagination, origin-separated dashboard summary, and `ResearchExport` (`1.0`).
  - Next.js Research Dashboard (`Overview`, `Market Products`, `Collections`, `Sources`, `Crawl Runs`, `Settings`).
  - Full-stack Docker Compose (`db`, `api`, `worker`, `frontend`), backend integration E2E (`tests/integration/e2e/test_e2e_pipeline.py`), and Playwright browser E2E (`frontend/e2e/smoke.spec.ts` with external network aborted).

---

## 2. Unverified / Blocked Items

| Item | Status | Reason / Blocker |
| --- | --- | --- |
| **Pawfect House live integration (M6)** | **NOT VERIFIED (Blocked)** | Written permission from Pawfect House (`pawfecthouse.com`) has not been granted. `source.access_status` remains `pending` and `CRAWL_LIVE_ENABLED=false`. |
| **Selector registry (`selectors.yaml`)** | **`verified: false`** | Selectors are candidate HTML/JSON-LD rules tested only against synthetic fixtures; they have not been verified against live Pawfect House HTML. |
| **Dynamic personalization traversal (M5 / P1)** | **Deferred to P1** | Current `extract_personalization` performs static form presence detection only (`coverage=not_attempted`). Bounded Playwright DOM traversal is out of P0 scope. |

---

## 3. Open Decisions & Follow-ups (from Handoff §17)

1. **Source crawling & storage authorization**: Pending legal/business confirmation for `pawfecthouse.com` (HTML, images, rate limits, retention TTL).
2. **Live selector & endpoint verification**: Requires authorized small-batch validation (5–10 products) once permission is granted.
3. **Production object storage**: Local filesystem `LocalObjectStore` is active for dev; S3/MinIO backend implementation is deferred to deployment.
4. **Queue scaling**: PostgreSQL `FOR UPDATE SKIP LOCKED` queue is sufficient for MVP; Redis/Temporal only if throughput requires it.
5. **Throughput & rate limits**: Not benchmarked against live targets; conservative concurrency `1` remains default.
6. **Target markets & currencies**: Observed per page/query (`USD`, `EUR` tested); no currency conversion or default market assumption.
7. **Market scoring & supplier matching**: Out of Phase 1 scope (`ai_analysis: null`, `supplier_matches: []` in `ResearchExport`).
8. **Production authentication / SSO**: Local demo uses `DEV_DEMO_ROLE` / `API_KEYS`; organization SSO/RBAC is required before any non-local deployment.
9. **Follow-up metric — `selector_missing_rate` per run**: `RunCounters` in `app/schemas/api.py` is a frozen M0 contract; computing `selector_missing_rate` from `field_diagnostics` into `RunCounters` (or a dedicated run metrics field) is deferred to a post-M4 schema update.
