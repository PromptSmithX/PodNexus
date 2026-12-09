# W2B Dynamic Personalization (Milestone M5 backend, handoff §9)

## Overview

W2B adds bounded Playwright Chromium dynamic personalization extraction for Pawfect House while preserving the offline-first, policy-gated architecture from M0/W1A/W1B.

### Setup

Playwright (`playwright>=1.50,<2`) is declared in `backend/pyproject.toml`. Install the Chromium binary once after syncing dependencies:

```powershell
cd backend
uv sync --extra dev
uv run playwright install chromium
```

## Components

1. **Evidence Transport (`app/schemas/extraction.py`, `app/jobs/handlers.py`)**
   - `PersonalizationResult(PersonalizationSchema)` carries `evidence: list[EvidenceItem]` and `captured_at: datetime | None` with `exclude=True`, keeping `SourceAdapter.extract_personalization` annotated as `PersonalizationSchema` and `backend/openapi.json` byte-identical.
   - `app/jobs/handlers.py` persists `result.evidence` (preserving adapter-generated UUIDs) and uses `result.captured_at` before calling `CatalogRepository.personalization`.
   - When `Adapter` has no `browser_runner`, its static `extract_personalization` fallback attaches presence evidence (`attach_evidence=True`) and returns `PersonalizationResult`.

2. **Policy-Enforcing Browser Runner (`app/crawlers/browser/runner.py`)**
   - `PlaywrightBrowserRunner` wraps async Playwright Chromium with a fresh, non-persistent context per product (`en-US`, `UTC`, `1280x900`, `accept_downloads=False`, `service_workers="block"`, no cookies persisted).
   - Every request (main frame, redirects, subresources) is intercepted via `context.route("**/*", ...)`:
     - Unsafe methods (`POST`, `PUT`, `PATCH`, `DELETE`) and sensitive paths (`/cart`, `/checkout`, `/account`) are aborted.
     - Fixture mode serves only entries in `FixtureFetcher` and aborts all external/unmapped requests.
     - Live mode checks `AccessGate(level=CrawlLevel.PERSONALIZATION)` + `UrlGuard` before launching Chromium (pending/disabled/out-of-scope sources never launch a browser) and routes every request through `HttpFetcher` with per-request policy re-evaluation so mid-page revocation aborts immediately.
   - Screenshots are only captured when `allow_screenshots=True` (and `permission_scope.screenshots=True` in live mode) and explicitly requested.

3. **Synthetic Dynamic Fixtures (`tests/fixtures/pawfecthouse_dynamic/`)**
   - Plain HTML + inline JS only (no external scripts):
     - `best_friends.html`: delayed load (`Loading customization options`), `people_count` 2–6 image radios, `Choose Quote` select, repeated `#N` skin color `[role="radiogroup"]` swatches and name text inputs (`maxlength=12`), plus an unclicked Add to Cart button.
     - `family_pets.html`: Human/Pet and Man/Woman `[role="radio"]` branches, hidden-until-selected `custom_quote_text`, repeated member fields, and a `file` input (recorded, never used).
     - `loading_stuck.html` & `no_personalization.html`: verify sentinel timeout / missing root yields `has_personalization=None` and `coverage=failed`.

4. **Dynamic Extractor & Bounded Traversal (`app/crawlers/sources/pawfecthouse/personalization.py`)**
   - Waits for `[data-personalization-form]` with bounded timeout (no fixed sleeps).
   - Extracts native and custom controls, labels, required flags, defaults/selected, `maxlength`, option lists (`value_raw`, `label_raw`, `position`, `selected`), `parent_group`, `index`, `repeat_by`, and observed `visible_when`.
   - Explores only allowlisted branch controls (`people_count` min & max, `member_type`, `gender`, `quote_mode`) using `session.fresh_page()` per branch within `DeepCrawlBudget` (`max_depth=3`, `max_interactions=15`, `max_branches=10`, `timeout_seconds=60`).
   - Collapses repeated `#N` fields and uses field-signature fingerprinting to avoid enumerating combinations.
   - Derives `visible_when` by comparing field sets across explored sibling branches of each control (`{control_key: [observed_values]}`); fields present in all explored branches remain `null`.
   - Emits `EvidenceItem` (`method="rendered_dom"`, `field_path="personalization.fields[<key>]"`) for every field and optional screenshot storage via `ObjectStore`.

## Production Wiring (for W2A Registration)

`app/crawlers/sources/pawfecthouse/__init__.py` exports `build_adapter(fetcher, context) -> Adapter`, matching the `AdapterFactory` signature (`Callable[[Fetcher, ExtractionContext], SourceAdapter]`).

W2A should register `build_adapter` in the pipeline registry bootstrap instead of `Adapter`:

```python
from app.crawlers.pipeline.registry import register
from app.crawlers.sources.pawfecthouse import build_adapter

register("pawfecthouse.com", build_adapter)
```

How `build_adapter` configures the runner:
- `Worker.execute` wraps the underlying fetcher in `GuardedFetcher(inner, before)`. `build_adapter` unwraps `getattr(fetcher, "inner", fetcher)` and forwards `getattr(fetcher, "before", None)` as `before_request`.
- If `inner` is a `FixtureFetcher`, it attaches `PlaywrightBrowserRunner(fixture_fetcher=inner, before_request=before)`.
- If `inner` is an `HttpFetcher`, it attaches `PlaywrightBrowserRunner(settings=inner.settings, policy_provider=inner.policy_provider, guard=inner.guard, transport=inner.transport, before_request=before)`. It does **not** invoke `policy_provider()` during adapter construction so rate-limit budget is only consumed during actual fetches.
- Screenshots remain off by default (`allow_screenshots=False`, `capture_screenshot=False`); in live mode `PlaywrightBrowserRunner` also requires `policy.permission_scope.screenshots=True` via `AccessGate(..., resource="screenshot")`.

## Demo Personalization Run Against `pawfecthouse_dynamic`

`tests/fixtures/pawfecthouse_dynamic/manifest.json` only maps dynamic product URLs (`/products/best-friends-ceramic-ornament`, `/products/family-with-pets-2026`, `/products/loading-stuck`, `/products/no-personalization`); collection pages live in `tests/fixtures/pawfecthouse/`.

**Current `create_run` behavior (`app/jobs/service.py`)**:
- `create_run` requires `collection_ids` or `source.config["seed_collection_urls"]` and always seeds `JobType.DISCOVER_COLLECTION` jobs (it does not yet query existing `MarketProduct` rows to seed `JobType.EXTRACT_PERSONALIZATION` directly).
- `app/jobs/handlers.py` already supports `levels=["personalization"]` once `EXTRACT_PERSONALIZATION` jobs exist (or via `DiscoveryPage` when `"detail"` is omitted from `run.levels`), and persists `PersonalizationResult.evidence` + `PersonalizationConfig` versions.

**Running a personalization-only demo run against already-known products**:
1. Ensure the source (`pawfecthouse.com`) and target `MarketProduct` rows exist (e.g., created by an initial `pawfecthouse` `["discovery", "detail"]` fixture run).
2. Create a `CrawlRun` with `mode="fixture"`, `fixture_set="pawfecthouse_dynamic"`, `levels=["personalization"]`, `data_origin=DataOrigin.FIXTURE`, and enqueue `JobType.EXTRACT_PERSONALIZATION` per product URL:

```python
from app.jobs.queue import enqueue
from app.jobs.runs import refresh_run
from app.jobs.worker import Worker
from app.models import CrawlRun
from app.schemas.api import ExtractPersonalizationPayload
from app.schemas.enums import DataOrigin, JobType, RunState
from app.schemas.extraction import DeepCrawlBudget

run = CrawlRun(
    source_id=source.id,
    mode="fixture",
    fixture_set="pawfecthouse_dynamic",
    levels=["personalization"],
    data_origin=DataOrigin.FIXTURE,
    limits={},
    status=RunState.QUEUED,
)
session.add(run)
session.flush()

for product in products:
    enqueue(
        session,
        run,
        JobType.EXTRACT_PERSONALIZATION,
        product.source_url,
        ExtractPersonalizationPayload(
            product_url=product.source_url,
            product_id=product.id,
            budget=DeepCrawlBudget(),
        ),
    )
refresh_run(session, run)
# Then drain with Worker(sessions).drain(run_id=run.id)
```

If W2A/W1B exposes personalization-only runs through `POST /api/v1/crawl-runs`, `create_run` should check `body.levels == [CrawlLevel.PERSONALIZATION]` and enqueue `JobType.EXTRACT_PERSONALIZATION` for matching `MarketProduct` rows (filtered by `body.collection_ids` when supplied) instead of requiring a collection fixture in `pawfecthouse_dynamic`.

