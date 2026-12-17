# Ornament crawler and personalization refactor

Date: 2026-12-15

Migration: `c8a0f0000001`, directly after `b7a0f0000001`.

## Delivered behavior

- Seeds now start from `https://pawfecthouse.com/pages/ornament`. Page discovery reads product links inside `main`, discovers ornament collection links, strips collection query/trailing-slash duplicates, and enqueues collection discovery once per canonical URL per run. Standard collection cards and pagination remain supported. Offline demos keep their recorded collection entry point.
- Product extraction includes the main thumbnail URL, gallery metadata, Shopify/Teeinblue variants, size, price, observed bestseller badges, and product tags.
- A shared canonicalizer retains slot #1 as the repeated field template, removes the other numbered slots and divider fields, and records count links and repeat limits. Count labels take precedence over numeric dependency IDs when calculating repeat limits.
- Teeinblue grouped clipart works for `type=clipart` with `form_type=grouped_clipart`. Category branches retain their complete swatch catalogs, without the previous positional merging or 60-style truncation.
- Bounded hybrid extraction uses rendered labels for numeric additional options and branch choices, while preserving campaign swatches, CDN URLs, text limits/defaults/placeholders, and JSON dependency relationships. It records rendered-DOM evidence and reports unexplored branches when a budget is reached.
- Photo-upload products remain persisted with `has_photo_upload=true`, `is_prompt_eligible=false`, and `personalization_kind=photo_upload`. Intelligence candidate selection excludes either photo-upload or ineligible products.
- New relational `personalization_fields` and `personalization_options` tables have the requested keys, uniqueness constraints, cascading product/field deletion, parent option and repeater links, order, and timestamps. Persistence replaces the current tree atomically and keeps the versioned legacy config canonical. Existing configs and tags are backfilled by the migration; downgrade removes the added schema cleanly.
- Product list/detail/personalization responses expose the new metadata and normalized tree; list filters support photo upload, prompt eligibility, kind, and exact tag membership. OpenAPI and generated TypeScript types are regenerated.
- Product cards show thumbnails, tags, and eligibility badges. Filters and the inspector expose the new fields. The normalized tree nests fields under option branches, displays remote swatches directly, and shows repeater ranges.
- `uv run python -m app.cli reset-catalog --yes` truncates crawler catalog/run tables and dependent records while preserving `sources` and `alembic_version`. It was exercised only against the isolated test database.

## Safety and verification

All database verification used `postgresql+psycopg://pod:pod@localhost:55432/pod_test_codex`. Database creation connected to the `postgres` administration database, never `pod`. No Docker Compose startup or live Pawfect House crawl was run. The protected files listed in the task have no changes.

Backend commands ran from `backend` with `DATABASE_URL` and `TEST_DATABASE_URL` set to the isolated URL and `PODNEXUS_SECRETS_FILE` set to a nonexistent test-only path.

| Command | Final result |
| --- | --- |
| `uv run alembic upgrade head` | Exit 0; isolated database at head |
| `uv run alembic heads` | `c8a0f0000001 (head)`; single head |
| `uv run ruff check .` | `All checks passed!` |
| `uv run mypy app` | `Success: no issues found in 184 source files` |
| `uv run pytest tests/unit tests/integration/migrations tests/integration/jobs tests/api -q` | `687 passed, 2 skipped in 225.27s (0:03:45)`; exit 0 |
| `uv run python -m app.scripts.export_openapi` | Exit 0 |
| `npm run gen:api` | Exit 0; generated TypeScript formatted |
| `npm run lint` | Exit 0; no warnings/errors |
| `npm run typecheck` | Exit 0 |
| `npm test` | `12 passed` files, `88 passed` tests; 7.02 seconds |
| `npm run build` | Exit 0; Next.js 16.5.1, compiled successfully, 15/15 static pages generated |
| `git diff --check` | Exit 0 |

New tests cover ornament page discovery, canonical collection enqueueing, ten-slot collapse, count labels vs dependency IDs, grouped clipart, full CDN swatches, text defaults/limits, photo detection, Shopify metadata, hybrid HUMAN/PET and MAN/WOMAN label resolution, normalized persistence/replacement/API filters, intelligence exclusion, reset preservation, migration downgrade/upgrade/backfill, and hierarchical frontend rendering.

Existing tests were updated where the requested contract intentionally replaces per-slot fields and truncated swatches. Historical migration tests now insert historical product columns with literal SQL instead of using the current ORM against an old schema; their imports also avoid conflicting nested `conftest` modules during the requested combined suite.

Static-only extraction cannot invent labels omitted from the campaign JSON; it preserves canonical fields and marks those option labels as unresolved. Browser traversal remains bounded by the supplied budget. There are no known implementation blockers; deployment and live crawling were not part of this isolated verification.

## Exact changed files

```text
backend/app/api/routes.py
backend/app/cli.py
backend/app/crawlers/sources/pawfecthouse/adapter.py
backend/app/crawlers/sources/pawfecthouse/collection.py
backend/app/crawlers/sources/pawfecthouse/hybrid.py
backend/app/crawlers/sources/pawfecthouse/personalization.py
backend/app/crawlers/sources/pawfecthouse/product.py
backend/app/crawlers/sources/pawfecthouse/selectors.yaml
backend/app/crawlers/sources/pawfecthouse/teeinblue.py
backend/app/intelligence/service.py
backend/app/jobs/handlers.py
backend/app/jobs/service.py
backend/app/models/__init__.py
backend/app/personalization.py
backend/app/repositories/catalog.py
backend/app/schemas/api.py
backend/app/schemas/extraction.py
backend/app/services/queries/products.py
backend/migrations/versions/c8a0f0000001_ornament_personalization.py
backend/openapi.json
backend/tests/api/test_ornament_catalog.py
backend/tests/integration/jobs/test_ornament_discovery.py
backend/tests/integration/migrations/test_m4_artwork.py
backend/tests/integration/migrations/test_m7_link_kind.py
backend/tests/integration/migrations/test_ornament_migration.py
backend/tests/integration/migrations/test_phase2.py
backend/tests/unit/browser/test_ornament_hybrid.py
backend/tests/unit/browser/test_personalization.py
backend/tests/unit/crawlers/test_ornament.py
backend/tests/unit/crawlers/test_teeinblue.py
backend/tests/unit/crawlers/test_teeinblue_groups.py
docs/reports/ornament-refactor.md
frontend/components/inspector.tsx
frontend/components/personalization-tree.tsx
frontend/components/product-filters.tsx
frontend/components/products.tsx
frontend/components/sources.tsx
frontend/lib/api/generated.ts
frontend/tests/fixtures.ts
frontend/tests/ornament.test.tsx
frontend/tests/w2c-ui.test.tsx
```
