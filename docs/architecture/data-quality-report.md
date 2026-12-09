# Fixture data quality report

Reproduce from backend: `uv run python -m app.scripts.data_quality_report`.

All extraction uses FixtureFetcher, including captured pages named pawfecthouse_live. Synthetic sets are fixture data; captured pages retain fixture origin. No live crawl or paid AI calls were made. Live: **0 / not run**.

Gallery counts mean distinct extracted product image URLs, not downloaded/decoded assets. Physical completeness lists actual known fields; absent fields remain unknown. A single captured snapshot cannot establish review growth or cross-window comparability. Market values are merchant observations, never verified sales. Personalization uses the static/campaign extractor for static fixtures and the bounded browser extractor for the dynamic set, with fixture-only browser routing. Evidence counts are extracted references, not a claim of manual source verification.

## foundation

Synthetic foundation smoke fixture; no source content downloaded

| Product / identity | Gallery | Physical known / missing | Market comparability | Personalization | Evidence / diagnostics |
| --- | --- | --- | --- | --- | --- |
| unknown title; external_id=None; URL=https://source.example/product | 0 | ; unknown: product_type, material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=None None; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=3; product_field_paths=3; sourced_spec_fields=0/0; gallery_refs=0/0; diagnostics=['missing_field', 'not_observed']; extraction=failed |

Product pages extracted: 1.

## pawfecthouse

Hand-written synthetic HTML/JSON for offline parser tests and demos; no downloaded or permission-derived content, images are metadata references only.

| Product / identity | Gallery | Physical known / missing | Market comparability | Personalization | Evidence / diagnostics |
| --- | --- | --- | --- | --- | --- |
| Best Friends Round Ceramic Ornament; external_id=synthetic-ceramic; URL=https://pawfecthouse.com/products/best-friends-ceramic-ornament | 2 | product_type=ornament; material=ceramic; shape=circle; diameter_mm=72; thickness_mm=3; print_technology=UV printing; print_sides=1; has_hanging_hole=True; size_variants=3 (variant measurements retained); unknown: width_mm, height_mm | price=18.99 USD; reviews=1204; scope=product; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=47; product_field_paths=34; sourced_spec_fields=8/8; gallery_refs=2/2; diagnostics=['conflicting_diameter_measurements: exact converted mm values 71.882, 72, 75.0; preferred native mm value 72']; extraction=complete |
| Family With Pets 2026 Acrylic Ornament; external_id=synthetic-acrylic; URL=https://pawfecthouse.com/products/family-with-pets-2026 | 3 | product_type=ornament; material=acrylic; shape=custom; size_variants=3 (variant measurements retained); unknown: width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=22.99 USD; reviews=3538; scope=product; claims=1; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=43; product_field_paths=33; sourced_spec_fields=3/3; gallery_refs=3/3; diagnostics=['conflicting_values']; extraction=complete |
| Bestie Forever Personalized Mug; external_id=synthetic-bestie-mug; URL=https://pawfecthouse.com/products/bestie-forever-mug | 1 | product_type=mug; material=ceramic; width_mm=82; height_mm=95; print_technology=Sublimation; print_sides=2; unknown: shape, diameter_mm, thickness_mm, has_hanging_hole | price=24.99 USD; reviews=412; scope=product; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=43; product_field_paths=30; sourced_spec_fields=6/6; gallery_refs=1/1; diagnostics=[]; extraction=complete |
| Custom Pet Memorial Acrylic Plaque; external_id=synthetic-pet-plaque; URL=https://pawfecthouse.com/products/custom-pet-memorial-plaque | 1 | product_type=plaque; material=acrylic; shape=rectangle; width_mm=150; height_mm=100; thickness_mm=15; print_technology=UV printing; print_sides=1; unknown: diameter_mm, has_hanging_hole | price=29.99 USD; reviews=875; scope=product; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=44; product_field_paths=31; sourced_spec_fields=8/8; gallery_refs=1/1; diagnostics=[]; extraction=complete |
| Minimal Ornament; external_id=None; URL=https://pawfecthouse.com/products/minimal-ornament | 0 | ; unknown: product_type, material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=None None; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=5; product_field_paths=5; sourced_spec_fields=0/0; gallery_refs=0/0; diagnostics=['missing_field', 'not_observed']; extraction=partial |
| Euro Ornament; external_id=synthetic-euro; URL=https://pawfecthouse.com/products/euro-ornament | 1 | product_type=ornament; unknown: material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=22.99 EUR; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=17; product_field_paths=14; sourced_spec_fields=1/1; gallery_refs=1/1; diagnostics=['not_observed']; extraction=complete |
| Euro Ornament; external_id=synthetic-euro; URL=https://pawfecthouse.com/products/euro-ornament | 1 | product_type=ornament; unknown: material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=22.99 EUR; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | not_attempted; fields=0; observed_paths=0; unexplored=[] | refs=17; product_field_paths=14; sourced_spec_fields=1/1; gallery_refs=1/1; diagnostics=['not_observed']; extraction=complete |

Product pages extracted: 7.

## pawfecthouse_dynamic

Synthetic JS-rendered personalization fixtures modelled on handoff §3.3 A/B and §7.5; plain HTML + inline JS only, no external scripts.

| Product / identity | Gallery | Physical known / missing | Market comparability | Personalization | Evidence / diagnostics |
| --- | --- | --- | --- | --- | --- |
| Best Friends Round Ceramic Ornament; external_id=None; URL=https://pawfecthouse.com/products/best-friends-ceramic-ornament | 0 | ; unknown: product_type, material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=None None; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | complete_for_observed_scope; fields=4; observed_paths=3; unexplored=[] | refs=12; product_field_paths=7; sourced_spec_fields=0/0; gallery_refs=0/0; diagnostics=['missing_field', 'not_observed']; extraction=partial |
| Family With Pets 2026 Acrylic Ornament; external_id=None; URL=https://pawfecthouse.com/products/family-with-pets-2026 | 0 | ; unknown: product_type, material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=None None; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | complete_for_observed_scope; fields=11; observed_paths=9; unexplored=[] | refs=19; product_field_paths=7; sourced_spec_fields=0/0; gallery_refs=0/0; diagnostics=['missing_field', 'not_observed']; extraction=partial |
| Loading Stuck Ornament; external_id=None; URL=https://pawfecthouse.com/products/loading-stuck | 0 | ; unknown: product_type, material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=None None; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | failed; fields=0; observed_paths=0; unexplored=['form_root_timeout'] | refs=8; product_field_paths=7; sourced_spec_fields=0/0; gallery_refs=0/0; diagnostics=['missing_field', 'not_observed']; extraction=partial |
| Plain Ceramic Ornament; external_id=None; URL=https://pawfecthouse.com/products/no-personalization | 0 | ; unknown: product_type, material, shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=None None; reviews=None; scope=unknown; claims=0; one snapshot, growth not comparable | failed; fields=0; observed_paths=0; unexplored=['form_root_missing'] | refs=6; product_field_paths=5; sourced_spec_fields=0/0; gallery_refs=0/0; diagnostics=['missing_field', 'not_observed']; extraction=partial |

Product pages extracted: 4.

## pawfecthouse_live

Real Pawfect House pages captured 2026-12-09 (owner has permission) for offline selector development; served offline only. Includes Teeinblue campaign JSON (api.teeinblue.com) and one rendered DOM snapshot for reference.

| Product / identity | Gallery | Physical known / missing | Market comparability | Personalization | Evidence / diagnostics |
| --- | --- | --- | --- | --- | --- |
| Custom Long Distance Acrylic Ornament - Personalized Christmas Birthday Gifts For Family - Connected By Heart Never Apart; external_id=None; URL=https://pawfecthouse.com/products/custom-long-distance-acrylic-ornament-personalized-christmas-birthday-gifts-for-mom-dad-brother-sister-connected-by-heart-never-apart | 6 | product_type=ornament; material=acrylic; thickness_mm=3.0; size_variants=3 (variant measurements retained); unknown: shape, width_mm, height_mm, diameter_mm, print_technology, print_sides, has_hanging_hole | price=22.99 USD; reviews=288; scope=product; claims=0; one snapshot, growth not comparable | complete_for_observed_scope; fields=10; observed_paths=7; unexplored=[] | refs=53; product_field_paths=34; sourced_spec_fields=3/3; gallery_refs=6/6; diagnostics=['conflicting_thickness_measurements: exact converted mm values 3.048, 3.0; preferred cm value 0.3 (3.0 mm)', 'conflicting_values', 'dynamic_provider:teeinblue', 'not_observed', 'social_proof_randomized(min=5,max=10)']; extraction=complete |
| Custom Photo Elf Family Christmas Gifts for Kids, Baby - Personalized Ornament; external_id=None; URL=https://pawfecthouse.com/products/custom-photo-acrylic-ornament-personalized-christmas-birthday-gifts-for-kids-christmas-wonder-in-tiny-hands | 9 | product_type=ornament; material=acrylic; thickness_mm=3.0; size_variants=3 (variant measurements retained); unknown: shape, width_mm, height_mm, diameter_mm, print_technology, print_sides, has_hanging_hole | price=22.99 USD; reviews=3538; scope=product; claims=0; one snapshot, growth not comparable | complete_for_observed_scope; fields=2; observed_paths=0; unexplored=[] | refs=48; product_field_paths=37; sourced_spec_fields=3/3; gallery_refs=9/9; diagnostics=['conflicting_thickness_measurements: exact converted mm values 3.048, 3.0; preferred cm value 0.3 (3.0 mm)', 'conflicting_values', 'dynamic_provider:teeinblue', 'not_observed', 'social_proof_randomized(min=5,max=10)']; extraction=complete |
| Custom Kids Blanket With Names - Personalized Birthday Gifts For Family - Wrapped In Lots Of Love; external_id=None; URL=https://pawfecthouse.com/products/custom-blanket-personalized-birthday-gifts-for-mom-dad-brother-sister-wrapped-in-lots-of-love | 8 | product_type=blanket; material=fabric; size_variants=3 (variant measurements retained); unknown: shape, width_mm, height_mm, diameter_mm, thickness_mm, print_technology, print_sides, has_hanging_hole | price=39.99 USD; reviews=41; scope=product; claims=0; one snapshot, growth not comparable | complete_for_observed_scope; fields=2; observed_paths=0; unexplored=[] | refs=48; product_field_paths=37; sourced_spec_fields=2/2; gallery_refs=8/8; diagnostics=['conflicting_values', 'dynamic_provider:teeinblue', 'not_observed', 'social_proof_randomized(min=5,max=10)']; extraction=complete |
| Custom Ceramic Ornament - Personalized Best Friend Christmas Birthday Gifts For Best Friends, Sisters, BFF - Good Vibes Great Memories; external_id=None; URL=https://pawfecthouse.com/products/custom-ceramic-ornament-personalized-best-friend-christmas-birthday-gifts-for-women-besties-sisters-bff-good-vibes-great-memories | 10 | product_type=ornament; material=ceramic; shape=circle; diameter_mm=72.0; thickness_mm=3.0; size_variants=2 (variant measurements retained); unknown: width_mm, height_mm, print_technology, print_sides, has_hanging_hole | price=22.99 USD; reviews=108; scope=product; claims=0; one snapshot, growth not comparable | complete_for_observed_scope; fields=33; observed_paths=5; unexplored=[] | refs=80; product_field_paths=38; sourced_spec_fields=5/5; gallery_refs=10/10; diagnostics=['conflicting_diameter_measurements: exact converted mm values 71.12, 72.0; preferred cm value 7.2 (72.0 mm)', 'conflicting_thickness_measurements: exact converted mm values 3.048, 3.0; preferred cm value 0.3 (3.0 mm)', 'conflicting_values', 'dynamic_provider:teeinblue', 'social_proof_randomized(min=5,max=10)']; extraction=complete |

Product pages extracted: 4.

## Round ornament and spec §4.2 coverage

Round ceramic ornament fixtures exist: pawfecthouse: best-friends-ceramic-ornament; pawfecthouse_live: custom-ceramic-ornament-personalized-best-friend-christmas-birthday-gifts-for-women-besties-sisters-bff-good-vibes-great-memories.

| Required case | Existing fixture evidence / remaining gap |
| --- | --- |
| Round ceramic | pawfecthouse/ceramic.html and pawfecthouse_live/p-ceramic.html; dimensions in captured page carry conflict warnings |
| Custom-shape acrylic | pawfecthouse/acrylic.html |
| Missing specs | pawfecthouse/minimal.html |
| Product duplicated across collections | pawfecthouse collection maps; discovery/persistence regression tests |
| Conditional human/pet | pawfecthouse_dynamic/family_pets.html, bounded traversal; incomplete branches explicitly recorded |
| Invalid purchase claim | captured pages have randomized social-proof placeholders; no standalone reusable invalid-claim product fixture |
| Store-scoped rating | inline regression test in test_ratings_signals.py only; no reusable product fixture |
| Blocked page | transport/access unit tests only; no mapped blocked-page product fixture |
| Image rejection | mocked transport/image-policy tests only; no reusable rejected-image fixture scenario |

P2B must add reusable explicit invalid purchase claim, store-scoped rating, blocked-page and rejected-image cases under tests/fixtures/pawfecthouse_p2, plus its dedicated round ceramic vertical-slice fixture. Existing ceramic captures do not verify supplier print geometry. No fixture result certifies live extraction, commercial demand, or production readiness.
