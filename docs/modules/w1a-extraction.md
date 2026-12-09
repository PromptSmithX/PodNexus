# W1A extraction: offline Pawfect House source adapter

`backend/app/crawlers/sources/pawfecthouse.Adapter(fetcher, context)` implements
the frozen SourceAdapter protocol. It fetches only through the injected Fetcher,
with the appropriate discovery/detail/personalization level and `resource="page"`.
It has no database, storage, HTTP client, retries, queue, browser or download code.
FixtureFetcher requires a fixture-origin ExtractionContext to prevent synthetic
observations being mislabeled. No shared contracts or dependencies were changed.

## Fixture integration

Use `FixtureFetcher("pawfecthouse")`; the manifest lives in
`backend/tests/fixtures/pawfecthouse/manifest.json`. Every document is hand-written
synthetic content, with no downloaded or permission-derived source content.
All image URLs are synthetic metadata references; no image files are fetched.
The manifest deliberately omits fixed timestamps. FetchResult.fetched_at propagates
to evidence, market snapshots, discovery observations and images on every fetch.
Tests inject an aware clock for deterministic assertions.

Seed collections (all URLs below have the host `https://pawfecthouse.com`):

| Collection path | Behavior |
| --- | --- |
| `/collections/friendship-gifts` | Two grid products, duplicate tracking link, banner and recommendation links outside grid |
| `/collections/friendship-gifts?page=2` | Minimal and EUR products; next points back to page one |
| `/collections/trending-products` | Acrylic product also present in friendship; no next cursor |

Product paths are `/products/best-friends-ceramic-ornament`,
`/products/family-with-pets-2026`, `/products/minimal-ornament` and
`/products/euro-ornament`. The EUR document is additionally mapped at
`/products/euro-ornament?currency=EUR&locale=de-DE`.
These synthetic paths are the supported manifest URLs, not verified storefront URLs.

## Parsing behavior and boundaries

- Registry version is `0.1.0`, always `verified: false`. Every populated selector
  matches a synthetic fixture. Rules declare mode, attribute, scope, fallback and
  cardinality. Product fields are scoped to the product root; gallery images only
  come from its media root. Collection ranks come only from cards inside the grid.
- JSON-LD handles objects, arrays, `@graph` and multiple blocks, including malformed
  blocks. Product URL, @id or mainEntityOfPage must match a known document identity;
  unmatched recommended products are never used. Canonical identity has priority
  over requested aliases. Decimal JSON literals retain their text precision.
- Field priority is JSON-LD, metadata/OG, then HTML. Evidence keeps all observed raw
  candidates, and conflicting parsed values produce diagnostics. Raw HTML description
  is transient; persistence must apply the existing raw retention permission policy.
- `normalize_url` resolves relative URLs, lowercases scheme/host, drops fragments,
  sorts query pairs and drops case-insensitive `utm_*`, `_pos`, `_sid`, `_ss`,
  `fbclid`, `gclid`, `dclid`, `msclkid`, `mc_cid`, `mc_eid`. All other parameters
  remain, including `variant`, `locale`, `currency`, `market`, `country`, `page`,
  `sort_by`, `width` and CDN version parameters. This helper does not replace the
  Fetcher/AccessGate URL security checks.
- Discovery is stateless. `next_cursor` is the actual normalized next link; a self
  loop is stopped with a diagnostic. The synthetic two-page loop exposes page one's
  URL again so the pipeline must compare it with its run/job `visited_cursors` and
  stop. Positions are one-based within the observed page; duplicates keep their
  first grid position. Separate calls retain separate collection membership.
- Money uses Decimal and observed ISO currency codes; locale/grouping forms include
  `$22.99`, `22,99 EUR`, `22,99 €`, `1.234,56` and `1,234.56`. A bare `$` does not
  establish USD. No currency conversion occurs. Variant prices remain separate from
  displayed product prices. Review and rating counts remain distinct, and `5K+`
  is never parsed as an exact count. Product rating scope requires matching Product
  JSON-LD or a product-scoped HTML observation.
- Purchase claims retain raw text, unknown scope and source_displayed_claim status.
  `5K+ bought in past month` yields lower_bound=5000, exact_count=null and an
  approximate period_days=30. Trending/bestseller badges remain separate.
- Physical parsing is conservative and rule based: explicit labeled product type,
  material, shape, dimensions and printing information. Unknown observed vocabulary
  maps to `unknown`, absent observations to null. Measurements retain raw units and
  values with Decimal millimeters; differing conversions retain every measurement
  and warn. For a scalar dimension, prefer a value stated natively in mm, then cm,
  then inch, regardless of display order; ties within one unit keep the first value.
  Native mm retains its stated precision, cm conversion is exact, and inch-to-mm
  conversion rounds to 0.1 mm with Decimal ROUND_HALF_UP. Conflict detection compares
  exact conversions before rounding and warnings name the chosen basis, such as
  `preferred native mm value 72`. All original values/units remain in raw_value and
  diameter size entries. FieldEvidence `observed` means the source states a value
  for that exact field: deterministic unit conversion remains observed, as does
  mapping a stated shape `Round` to circle. `inferred` means indirect derivation,
  such as shape_mode from a shape word or assigning a size label's dimension role
  through the `Size dimension: Width` heuristic. Size-variant field evidence follows
  the same distinction. Normalization may use derived_rule evidence independently
  of the observed/inferred classification; observed vocabulary retains its HTML/
  JSON-LD source method. Without dimension-role evidence, size labels do not become
  a guessed diameter/width. “3D effect” alone leaves is_faux_3d null.
  No printable area, bleed, safe area or DPI is derived.
- Gallery preserves DOM order and the declared rendition: data-src, then src, then
  the first srcset entry. URLs deduplicate after normalization; the first retained
  gallery image is hero and later roles remain unknown. Images are metadata_only.
- Evidence is generated once through ExtractionContext.new_evidence, with bounded
  excerpts, exact source/run/origin/capture time, product-root field paths and
  resolvable UUID references. DiscoveredProduct evidence paths are local to that
  product, not prefixed by its index in DiscoveryPage.
- Complete requires identity, title, price, gallery and description. Missing required
  fields produce partial status plus per-field diagnostics; no identity produces
  failed. Optional unobserved ratings/specs remain null with diagnostics.
- Static personalization only observes form-root presence, returns true or null,
  and always leaves coverage=not_attempted and fields empty. Product extraction
  includes presence evidence in its enclosing evidence array. The standalone frozen
  PersonalizationSchema has no evidence container, so that method returns no dangling
  evidence UUIDs. Deep fields, dynamic form traversal and previews remain later work.

## Handoff §13 coverage

| §13 fixture/test row | W1A result |
| --- | --- |
| Two collection pages, tracking, shared membership, terminating pagination | Covered; caller visited-cursor test stops the intentional page-two back-link |
| JSON-LD object/array/@graph and recommendation | Covered with identity selection, multiple blocks and raw precision |
| HTML fallback and missing selectors | Covered, including complete HTML-only parsing, partial diagnostics and identity failure |
| USD/non-USD locale prices, review grouping and 5K+ | Covered with separate price, counts, badges and purchase claims |
| Inch/cm rounding conflicts | Covered with all three raw units/values, conversions and warning |
| Hero/gallery/lazy/srcset/banner | Covered with media-root scope, order, dedup and unchanged CDN size parameters |
| Invalid MIME, oversized/unapproved image downloads | Outside W1A: no downloads; existing Fetcher/AccessGate remains the only fetch path |
| Static/dynamic form and conditional paths | Static presence only covered; dynamic extraction intentionally not attempted |
| Snapshot persistence, worker recovery, API/UI and other remaining rows | Other owners; no persistence/API/UI claims in this module |

## Validation report

Commands run from `backend/`:

```powershell
uv sync --extra dev
New-Item -ItemType Directory -Force -Path .pytest_cache | Out-Null
uv run ruff check app/crawlers/parsing app/crawlers/sources tests/unit/crawlers --fix
uv run ruff format app/crawlers/parsing app/crawlers/sources tests/unit/crawlers
uv run pytest tests/unit -q
uv run ruff check .
uv run mypy app
```

The first lint/typecheck iterations found implementation issues that were corrected.
The first full test run passed 138 tests and had 10 setup errors in pre-existing
tmp_path tests because the configured `.pytest_cache/tmp` parent did not yet exist;
creating the ignored `.pytest_cache` directory resolved those errors without changing
shared test configuration. Final acceptance: `uv run pytest tests/unit -q` passed
**160 tests** in 2.80 seconds after the measurement-semantics review corrections;
`uv run ruff check .` passed; `uv run mypy app` passed
with **39 source files** checked. Every new crawler test forbids construction of HTTP clients
and transports in addition to the foundation's network-request guard. No database,
Docker, external site or browser was accessed. Live selectors, live permissions and
image downloading remain unverified; no live blocker prevents this offline deliverable.

The review correction added assertions for observed stated thickness/diameter/shape,
inferred shape_mode and heuristic size-variant roles, preserved raw units/values,
unit priority independent of display order, and ROUND_HALF_UP inch conversion.
Review validation also ran `uv run ruff format app/crawlers/parsing/specs.py
tests/unit/crawlers/test_specs.py` and `git diff --check`, both successfully.

Changed directories: `backend/app/crawlers/parsing/`,
`backend/app/crawlers/sources/`, `backend/tests/fixtures/pawfecthouse/`,
`backend/tests/unit/crawlers/`, plus this document.
