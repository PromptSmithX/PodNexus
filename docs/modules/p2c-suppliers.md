# P2C — Supplier Catalog & Rule Matching

## Overview

The supplier subsystem (`app/suppliers/`) manages an independent supplier registry, versioned blank catalog imports with print-template geometry validation, deterministic rule-based matching (`match.v1`), human match review, and open sourcing requests. Public competitor products are never treated as suppliers, and v1 matching uses no AI/network I/O.

## Modules

- `backend/app/suppliers/registry.py` — `create_supplier`, `change_approval`, `supplier`, `admin`, `CatalogError`. Enforces unique supplier `code`, defaults new suppliers to `candidate`, requires admin role for writes, and appends JSON audit entries (`actor`, `reason`, `from`, `to`, `at`) to `suppliers.notes` on approval changes.
- `backend/app/suppliers/importer.py` — `preview_import`, `commit_import`, `normalize`, `validate_template`, `revision_spec`.
  - Limits: `MAX_BYTES = 5 * 1024 * 1024` (5 MiB, HTTP 413), `MAX_ROWS = 5000`.
  - Preview parses CSV/JSON without writing catalog rows, normalizes `dimensions_mm` units (`mm`, `cm`, `in`) to `mm` while retaining `raw_rows` in `supplier_imports.report`, checks duplicate `(sku, variant_key)` within the file and flags existing blanks as `info`, validates enums (`ProductType`, `Material`, `Shape`), currency-with-cost rules, region keys, and template geometry bounds/polygons. Re-previewing the same `file_hash` for a supplier returns the existing `SupplierImport` idempotently.
  - Commit runs inside a savepoint (`session.begin_nested()`), requires `status == previewed` with `blocking_errors == 0` and matching `data_origin`, creates `SupplierBlank` rows and new immutable `BlankRevision` rows only when `content_hash` changes, updates `current_revision_id`, creates `PrintTemplate` rows (`template_unknown` when geometry is missing; `verified` only with `source_ref` and `geometry.safe`), and records `committed_by`, `revision_ids`, and `template_sources` in `report`. Re-committing a `committed` import returns it idempotently.
- `backend/app/suppliers/queries.py` — `templates_for`, `blank_item`, `blank_detail`. Assembles `BlankItem` (including `supplier_code`, `revision`, `approval_status`, `availability`, `template_readiness`) and `BlankDetail` (including immutable `revisions` ordered descending with typed `templates`).
- `backend/app/suppliers/matching.py` — `SupplierMatchingServiceImpl` (`matcher_version = "match.v1"`), `evaluate`, `match_item`, `review_match`.
  - Matching reads pinned `physical_spec` and `market_context`, never legacy `observed_spec`/`market` aliases. Malformed facts/evidence remain unverified; analysis hypotheses fill unknown fields as inferred without mutating the manifest. The source-title product type and owner-approved US market default remain authoritative.
  - Candidate retrieval: indexed SQL on `BlankRevision.product_type` (using `SYNONYMS` for `ornament`, `mug`, `plaque`, `blanket`, `t_shirt`), `BlankRevision.market`, `Supplier.approval_status` (`approved` or `candidate`), and matching `data_origin`.
  - Hard checks & classification: `incompatible` when family, non-substituted material, shape, print technology, print sides, market, or availability (`unavailable`) conflict; `candidate_unverified` when critical observed attributes/evidence, supplier tolerance (`BlankRevisionV1.tolerances.size_mm`), approval (`approved`), availability, `PrintTemplate` (`verified` with `safe`), or `source_evidence_refs` are missing/unverified (including `analysis.physical_hypotheses`, which enter only as `inferred`); `compatible_with_changes` when `ceramic <-> acrylic` substitution or size adaptation outside supplier tolerance is required; `exact_verified` otherwise.
  - Ranking: configurable 5-component weights (`physical_similarity` 0.35, `printable_area` 0.20, `material_technique` 0.20, `cost_fulfillment` 0.10, `evidence_completeness` 0.15) summing to 1.0, storing `components`, `comparisons`, `reason_codes`, and `required_changes`.
  - Idempotent on `(manifest_id, blank_revision_id, matcher_version)`. When no `exact_verified` or `accepted` `compatible_with_changes` match exists, creates an idempotent `SourcingRequest` (`status = "open"`, `reason_codes = ["no_eligible_blank"]`).
  - `review_match`: admin-only, requires non-empty `reason`, enforces `review_status == pending` (409 otherwise), and blocks accepting `incompatible` matches (409).
- `backend/app/suppliers/demo.py` — `seed_demo_catalog(session, actor, *, data_origin=DataOrigin.FIXTURE)`. Refuses non-fixture origins and imports `backend/tests/fixtures/suppliers/demo_catalog.csv` through `preview_import` + `commit_import` under `DEMO-SUPPLIER`.

## Catalog Import Format (`CatalogImportRowV1`)

CSV files use the following columns (JSON files are arrays of objects with the same keys; `schema_version`, `supplier_id`, and `templates` default when omitted):

| Column | Type / Format | Notes |
| --- | --- | --- |
| `sku` | string | Required, matches `[A-Za-z0-9][A-Za-z0-9._/-]{0,127}` |
| `variant_key` | string | Required, non-empty |
| `product_type` | `ProductType` | Required, cannot be `unknown` |
| `material` | `Material` \| null | Optional |
| `shape` | `Shape` \| null | Optional |
| `shape_mode` | `fixed` \| `custom` | Defaults per `CatalogImportRowV1` |
| `dimensions_mm` | JSON object | `{unit?: "mm"\|"cm"\|"in", width?, height?, diameter?, thickness?}` |
| `print` | JSON object | `PrintSpecV1` (`technology`, `sides`, `regions[]`) |
| `market` | string | Required, non-empty |
| `unit_cost` | Decimal string \| null | Requires `currency` when set |
| `currency` | 3-letter ISO code \| null | Required when any cost is given; disallowed when no cost is given |
| `shipping_cost` | Decimal string \| null | Requires `currency` when set |
| `lead_time_days` | int \| null | Optional |
| `availability` | `Availability` | `available`, `limited`, `unavailable`, `unknown` |
| `approval_status` | `SupplierApproval` | `candidate`, `approved`, `suspended` |
| `source_evidence_refs` | JSON array of strings | Supplier evidence references |
| `tolerances` | JSON object \| null | `{size_mm?: Decimal\|null, notes?: string\|null}` |
| `templates` | JSON array | `PrintTemplateV1[]` (`region_key`, `status`, `geometry`, `source_ref`) |

## Synthetic Fixture Catalog

`backend/tests/fixtures/suppliers/demo_catalog.csv` (see `backend/tests/fixtures/suppliers/README.md`) contains 5 SYNTHETIC `DEMO-SUPPLIER` rows:
- `DEMO-CERAMIC-CIRCLE` — ceramic circle ornament, 72mm, US, verified `front` template with safe area and hanging-hole exclusion, `0.5` mm tolerance.
- `DEMO-ACRYLIC-CIRCLE` — acrylic circle ornament, 72mm, US, verified `front` template (`compatible_with_changes` vs ceramic).
- `DEMO-CERAMIC-HEART` — ceramic heart ornament, unverified `front` template.
- `DEMO-MUG-11OZ` — ceramic mug, unverified `front` template.
- `DEMO-MISSING-GEOMETRY` — ceramic circle ornament with `template_unknown` and `geometry: null`.

## API Routes (`backend/app/api/suppliers.py`)

All routes are under `/api/v1`:
- `GET /suppliers` (authenticated, `Page[SupplierItem]`)
- `POST /suppliers` (admin, `SupplierItem`)
- `GET /suppliers/{id}/blanks` (authenticated, `Page[BlankItem]`, filters: `product_type`, `material`, `shape`, `market`, `approval_status`, `availability`, `template_status`, `q`)
- `POST /suppliers/{id}/imports/preview` (admin, multipart CSV/JSON, `ImportPreview`)
- `POST /suppliers/{id}/imports/{import_id}/commit` (admin, `ImportCommit`, `ImportPreview`)
- `GET /blanks/{id}` (authenticated, `BlankDetail`)
- `POST /matches/{id}/review` (admin, `MatchReview`, `MatchItem`)
- `GET /sourcing-requests` (authenticated, `Page[SourcingRequestItem]`)
