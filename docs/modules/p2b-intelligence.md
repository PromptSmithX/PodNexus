# P2B — Market Intelligence & AI Vision (Text-Only)

## Owned Scope
- `backend/app/intelligence/**`:
  - `manifests.py`: `build_manifest`, `load_bundle`, `latest_snapshot`, `image_allowed`, `safe_title`
  - `scoring.py`: `score_manifest`, `compute_score`, `raw_components`, `comparable_group` (`score.v1`)
  - `vision.py`: `analyze`, `enqueue_analysis`, `check_result`, `analysis_image`, `cache_key`
  - `prompts/vision_v1.py`: `PROMPT_VERSION = "vision.v1"`
  - `mock_fixtures.py`: deterministic `[MOCK]` / `SYNTHETIC` `ProductAnalysisV1` fixture factory
  - `queries.py`: `list_opportunities`, `opportunity_detail`, `analysis_item`, `match_item`
  - `service.py`: `IntelligenceServiceImpl` implementing frozen `IntelligenceService`
  - `runner.py`: `run_pending_analyses(sessions, providers, limit)`
- `backend/app/api/intelligence.py`: `/opportunities`, `/opportunities/{id}`, `/products/{id}/analyses`, `/opportunities/{id}/matches`
- `backend/tests/fixtures/pawfecthouse_p2/**`: synthetic Phase 2 fixture suite
- `backend/tests/intelligence/**`: unit, integration, and API tests

## Architecture & Invariants
- **Pinned manifests (`AnalysisInputManifestV1`)**: Captures `snapshot_id`, `snapshot_captured_at`, `personalization_config_id`, `personalization_hash`, `evidence_ids`, 2–4 informative images (hero first, deduplicated against thumbnails, metadata-only fallback with `content_key_hash=None` + `metadata_only` diagnostic), `physical_spec` (with `description_raw`/`specification_raw` stripped), and `market_context`. Canonical bundle stored in `ObjectStore` under `sha256/<prefix>/<digest>` and idempotent on `(input_hash, policy_version)`.
- **Transparent scoring (`score.v1`)**: Weights: `purchase_claim=0.30`, `review_growth=0.25`, `collection_rank=0.15`, `freshness=0.10`, `personalization_relevance=0.10`, `evidence_quality=0.10`. Normalizes within comparable `(source_id, product_type, context_key, currency, data_origin, 30d_window)` cohorts. Unknowns stay `None` (excluded from weighted mean, excluded from coverage). `coverage < 0.60` or zero demand evidence sets `status=insufficient_evidence` and `score=None`.
- **Vision analysis (`vision.v1`)**: Claims `ProductAnalysis` row (`queued -> running`), loads and resizes images to `<=1024px` PNG outside any DB transaction, calls `VisionProvider` outside any DB transaction, validates `ProductAnalysisV1` via `validate_structured` with at most one repair attempt, enforces manifest evidence membership, marks contradicting physical hypotheses as `ObservationBasis.CONFLICT` without mutating `ProductSpec`, and persists `AIUsageEvent` + `ProductAnalysis` (`succeeded`/`failed`/`invalid`).

## Spec §4.2 Fixture Mapping
| §4.2 Case | Fixture File | Origin |
| --- | --- | --- |
| Round ceramic ornament (snapshot 1) | `tests/fixtures/pawfecthouse/ceramic.html` | `fixture` |
| Round ceramic ornament (snapshot 2, review growth) | `tests/fixtures/pawfecthouse_p2/ceramic-v2.html` | `fixture` |
| Custom-shape acrylic | `tests/fixtures/pawfecthouse/acrylic.html` | `fixture` |
| Missing specs | `tests/fixtures/pawfecthouse/minimal.html` | `fixture` |
| Duplicated product across collections | `tests/fixtures/pawfecthouse_p2/collection-dup-a.html`, `collection-dup-b.html` | `fixture` |
| Conditional human/pet fields | `tests/fixtures/pawfecthouse_p2/conditional-human-pet.html` | `fixture` |
| Invalid purchase claim | `tests/fixtures/pawfecthouse_p2/invalid-purchase-claim.html` | `fixture` |
| Rating scoped to store | `tests/fixtures/pawfecthouse_p2/store-scoped-rating.html` | `fixture` |
| Blocked page | `tests/fixtures/pawfecthouse_p2/blocked-page.html` | `fixture` |
| Image rejection | `tests/fixtures/pawfecthouse_p2/image-rejection.html` | `fixture` |
