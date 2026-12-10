# M4B: Printify read-only catalog sync

The connector uses the official [Printify v1 catalog contract](https://developers.printify.com/),
inspected on 2026-12-10. It performs GET requests only, using the configured
`printify_api_base`, Bearer token, user agent, 30-second timeout and no environment
proxies or redirects. No product, order, upload, shipping or paid generation call
is implemented. Token values and upstream error bodies are never retained in errors.

Endpoints and parsed payloads:

| Endpoint below `/v1/catalog/` | Contract |
| --- | --- |
| `blueprints.json` | Array of blueprints: integer ID, title, optional nullable description; extra evidence retained. |
| `blueprints/{id}.json` | Single blueprint; optional brand/images/features retained as raw evidence. |
| `blueprints/{id}/print_providers.json` | Array of providers: ID and title; extra evidence retained. |
| `blueprints/{id}/print_providers/{provider}/variants.json?show-out-of-stock=1` | Object with `variants` array, including options and position/width/height placeholders. The documented parameter includes out-of-stock variants; absent availability stays unknown. |
| `blueprints/{id}/size_guide.json` | `sizes` and measurement `types`, each with units and ranges aligned with sizes. Empty arrays and HTTP 404 mean no size guide. |

`SupplierConnector` defines these five typed operations. Pydantic evidence models
allow extra keys without assuming their meaning. The connector bounds in-flight
requests by `printify_max_concurrency` and serializes request starts with the configured
uniform politeness delay. It enforces the sync-wide request budget, including retries
and requests already persisted by earlier ticks. HTTP 401/403 block with
`BLOCKED_NO_CREDENTIALS` and Vietnamese token/scope guidance. A 429 honors seconds
or HTTP-date Retry-After plus jitter, with at most five retries. Transport errors
and 5xx use exponential backoff plus jitter with at most three retries. Other
non-success statuses, malformed JSON and invalid payloads become bounded errors.

## Sync and recovery

`ensure_printify_supplier(session)` creates one approved catalog-listing supplier
with code/connector `printify`. The existing live-origin enum value is
`authorized_live`; fixture transport changes an empty catalog to `fixture` and
labels it SYNTHETIC. A populated live catalog cannot be relabeled. A fixture
catalog cannot run without its explicit transport. Listing approval does not
approve a blank for production.

`request_sync(session, supplier_id, *, trigger, workflow_run_id=None)` serializes on
the supplier and returns its queued/running sync if present. `process_next_sync`
claims one ready run with `FOR UPDATE SKIP LOCKED`, assigns a unique fenced owner,
and commits before HTTP. One tick indexes the catalog; subsequent ticks enrich one
blueprint each. Every request durably increments the request counter and renews
the lease. Backoff extends the lease through the wait, including long Retry-After.
Catalog revisions and the completed blueprint checkpoint/counters commit together.
A crashed tick can resume after lease expiry; a stale owner cannot save outputs.

Index evidence is content-addressed in the existing object store. Checkpoints
contain phase, cursor, selected blueprints, completed blueprint IDs, index key and
item error codes. Existing rows are never deleted. Per-provider/detail failures
produce partial results while preserving other records. Counters distinguish
indexed/enriched blueprints, providers, variants, created/unchanged revisions,
errors, requests and skipped items. Terminal authentication failures are blocked;
an exhausted request budget ends failed/partial with a retryable error.

Relevance uses a deterministic keyword table (ornament, mug, plaque, blanket,
t-shirt, canvas, poster, keychain) supplemented by product-type hypotheses in the
100 most recent successful analyses of the same origin. Enrichment is capped at
50 matching blueprints per sync. Unsupported product families remain in index
evidence and are counted as skipped: the frozen ProductType/import contracts
currently support ornament, mug, plaque, blanket and t-shirt only. No unsupported
family is relabeled to force an import.

The existing jobs worker runs one sync tick per round-robin iteration. When a
token is configured and the last full success is older than the configured
interval, it requests one scheduled refresh per UTC interval slot. Failed slots
are not retried in a burst; manual/run triggers remain available. A partial sync
does not make an old catalog fresh. Freshness is computed from the last fully
successful persisted sync.

## Identity, geometry and approvals

All variants pass through the existing importer `normalize` and shared
`upsert_catalog_row` helper. Blank identity is `bp{blueprint}-pp{provider}` plus
`v{variant}`. Normalized row plus stable raw connector evidence determine the
revision content hash; replays create no revisions. Changes produce new immutable
revisions. Current approval is preserved, along with explicit per-blank manual
spec overrides in `supplier.connector_config.manual_overrides["sku:variant_key"]`.
Imported reports retain blueprint, provider, variant, size-guide and DPI provenance.

Physical dimensions come only from explicit unit-bearing size options or exact
size-guide ranges (`from == to`); ranges are not averaged. Unknown physical sizes,
prices, lead times, tolerances, safe areas, holes and bleed stay null/unknown.
Each placeholder gets a template. `canvas_w` and `canvas_h` preserve its integer
pixel width/height explicitly. The coordinate system is `normalized_0_1` because
the frozen template contract supports only normalized coordinates or mm; pixels
are never mislabeled as mm. Raw placeholder evidence also records pixel dimensions.
Safe/bleed/exclusion arrays remain empty and template status remains unverified.

Geometry status is verified when physical size and known shape reconcile with
every placeholder (both calculated DPI axes agree within 1%), partial when only
some geometry is known, and unknown when none is known. This dimensional status
does not assert safe areas, supplier print tolerances or production approval.
Matching includes these revisions through the existing candidate query, adds
supplier IDs/link/geometry in its `supplier_catalog` comparison, and records
`BLOCKED_GEOMETRY` for unverified Printify geometry. Existing template/approval
gates also continue to apply.

## Public links and API

The candidate page pattern is
`https://printify.com/app/products/{blueprint}/{brand-slug}/{title-slug}` based on
the [public Printify catalog](https://printify.com/app/products/537/generic-brand/ceramic-ornament).
It remains a candidate until a guarded GET returns 200 and contains the blueprint
title. DNS is validated with the existing URL guard; requests use the validated
public address, pinned Host/SNI, no credentials/proxies/redirects, a 1–3 second
delay and a 2 MiB response cap. No arbitrary page-supplied URL is fetched.
Resolution occurs only during live sync. Success/failure evidence is cached per
blueprint for seven days; otherwise the generic `https://printify.com/app/catalog`
link has kind `catalog_fallback` and warning `supplier_product_link_unverified`.
Fixture syncs keep the fallback; separate MockTransport tests exercise verification.

The three frozen sync paths now execute their declared behavior: admin POST
returns 202 and the active run, authenticated GET list accepts bounded limit/offset
pagination while retaining its frozen list response, and GET detail is scoped to
the supplier. New domain errors use the top-level artwork error shape with Vietnamese
message/action; shared authentication behavior is preserved.

Coordinator approval `msg_3e85718bd8c7` permits additive fields in `schemas/ai.py`:
supplier `last_sync_at` and `stale`; blank/revision `geometry_status`, `url_kind`,
`product_url`, `url_verified_at` and `external_ids`. Fields have backward-compatible
defaults. OpenAPI and generated frontend types are deliberately left for M4H.

## Verification boundary

Tests use SYNTHETIC fixtures, httpx.MockTransport, an injected public DNS resolver
for link tests, deterministic RNG/fake sleep, real dedicated PostgreSQL and local
object storage. The existing autouse live-HTTP prohibition is unchanged. No live
catalog sync, production geometry, supplier link, supplier offer or paid provider
success is claimed by these tests.
