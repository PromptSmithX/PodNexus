# Module W2A — Integration, Reliability, E2E & Docs (M4)

## Summary of Changes

1. **Adapter Registration (`app/crawlers/pipeline/registry.py`, `api/main.py`, `jobs/worker.py`, `cli.py`)**:
   - Added `register_default_adapters()` in `app/crawlers/pipeline/registry.py` registering `pawfecthouse.com -> build_adapter` (attaching `PlaywrightBrowserRunner` for dynamic personalization).
   - Wired `register_default_adapters()` into FastAPI `lifespan`, `Worker.__init__`, and `cli.main`.
2. **Personalization-Only Runs & Docker Chromium (`app/jobs/service.py`, `app/cli.py`, `backend/Dockerfile`)**:
   - `create_run` supports `levels == [CrawlLevel.PERSONALIZATION]` by enqueuing `EXTRACT_PERSONALIZATION` jobs for already-known `MarketProduct` rows of the source (filtered by `collection_ids` and fixture manifest when applicable, bounded by `limits.max_products`), raising `RunInvalid` if none exist.
   - `backend/Dockerfile` runs `python -m playwright install --with-deps chromium` (adding ~400–500 MB to `api`/`worker` images) so dynamic personalization works in Compose.
2. **Fixture Completeness & Locale Consistency (`tests/fixtures/pawfecthouse/`, `app/crawlers/parsing/context.py`, `collection.py`, `product.py`)**:
   - Added synthetic fixture pages for `/collections`, `/collections/gifts-for-bestie`, `/collections/national-pet-day-gifts`, `/products/bestie-forever-mug`, and `/products/custom-pet-memorial-plaque`, reusing existing products to exercise dedup.
   - Extracted shared `observed_market_context(document, url, currency=...)` in `app/crawlers/parsing/context.py` so both `collection.py` and `product.py` stamp `html[lang]` and meaningful query parameters (`locale`, `country`, `variant`), ensuring discovery and detail snapshots share a single `context_key` (`["unknown","en-us","USD","unknown"]`).
   - Replaced `minimal-ornament` in `friendship-2.html` with `bestie-forever-mug` so default 5-seed fixture runs end `succeeded` while `minimal-ornament` remains in `manifest.json` for missing-selector unit tests.
3. **Image Policy (`app/storage/images.py`, `tests/unit/test_image_policy.py`)**:
   - Implemented `fetch_and_store_image` and `sniff_mime` using `Pillow` (`pillow>=11,<12` in `pyproject.toml`).
   - Fixture runs and `permission_scope.images=False` stay `metadata_only` with zero fetches.
   - Unapproved CDN hosts are `blocked` before fetching; fetched images are checked for byte size cap, magic-byte MIME, and `MAX_IMAGE_PIXELS` decompression-bomb limits; untouched original bytes and a separate PNG thumbnail are stored under content-addressed `ObjectStore` keys.
4. **Retention (`app/jobs/retention.py`, `tests/integration/jobs/test_retention.py`)**:
   - Implemented `purge_expired(session, store, now=...)` and `python -m app.jobs.retention`.
   - Purges expired `RawDocument` and `ProductImage` blobs from `ObjectStore` (checking shared content-addressed references first) and clears storage keys while preserving all normalized product, spec, snapshot, and evidence history.
5. **Compose & E2E (`docker-compose.yml`, `.env.example`, `tests/integration/e2e/`, `frontend/e2e/`)**:
   - Configured `docker-compose.yml` with `DEV_DEMO_ROLE=admin`, `FRONTEND_ORIGIN`, and configurable host ports (`POSTGRES_HOST_PORT`, `API_HOST_PORT`, `FRONTEND_HOST_PORT`).
   - Added backend E2E test (`tests/integration/e2e/test_e2e_pipeline.py`) and Playwright smoke test (`frontend/e2e/smoke.spec.ts`, `npm run e2e`) blocking all external network requests.
6. **Structured Logs & Metrics**:
   - Confirmed `Worker.execute` emits structured logs with `run_id`, `job_id`, `source`, `level`, `timing_ms`, and `error_code`.
   - Documented `selector_missing_rate` per run as a follow-up in `docs/verification-report.md` to preserve the frozen `RunCounters` schema.
