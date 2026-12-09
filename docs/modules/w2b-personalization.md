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
   - Emits `EvidenceItem` (`method="rendered_dom"`, `field_path="personalization.fields[<key>]"`) for every field and optional screenshot storage via `ObjectStore`.
