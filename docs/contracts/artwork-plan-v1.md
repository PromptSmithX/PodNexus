# Layer-first foundation v1 (M4A)

The canonical Python contracts live in `backend/app/artwork/contracts.py`, use the
existing `Contract` base (`extra=forbid`), and export six JSON schemas through
`cd backend; uv run python -m app.scripts.export_contract_schemas`.
`ArtworkPlanV1`, `TaskGraphV1`, `QAReportV1`, `LayraManifestV0`, `LayerPlanDraftV1`
and `PromptSetDraftV1` are frozen for the next wave. API view DTOs are in
`app/schemas/artwork_api.py`; setup, connection, sync and schedule DTOs are in
`app/schemas/setup.py`. OpenAPI and its generated TypeScript client are committed.

## Layers and geometry

Layers are ordered bottom to top, with unique kebab-case ASCII IDs (48 characters
maximum) and contiguous `order` values starting at 1. Option and task keys use the
same pattern. Customer labels and prompts are English; language is a semantic
planner/compiler obligation, not a heuristic language detector in Pydantic.
Runtime database references are UUIDs. Planner drafts carry symbolic layer keys,
normalized boxes and prompt intent only, without database IDs, storage paths or
provider configuration. All unknown physical facts remain null or `unknown`.

| Type | Contract |
| --- | --- |
| image | Fixed original PNG; no options; frame overlay can sit above photo. |
| choice | At least one unique option and a default present in the options; recolors require exactly one master. All derived assets share frame, size and protected photo/text geometry. |
| photo | Pixel box, fit and mask shape required. Mask alpha 255 reveals the uploaded photo; transparent pixels hide it. Feather 1–2 pixels in the processor. |
| text | Box, licensed font ID, color and max length 1–64 required; no options and no image generation. Render real name/year text at runtime. |

Framing is `canvas` or `box`; box framing requires a box. Pixel boxes have a
nonnegative origin and positive dimensions. Canvas dimensions are 1–9000 pixels.
Every layer/reserved-region box fits the canvas. Each photo/text box must fit a
reserved region of the matching kind. Normalized boxes are contained in [0,1].
Production plans require verified supplier geometry, positive physical width,
height and DPI, with `round(mm / 25.4 * dpi)` within 1% of each canvas dimension.
Drafts can carry symbolic pixel geometry without pretending it is print geometry.
The brief's 2362×1181 / 200×100 mm example is a schema example, never a supplier fact.

Layer bytes must eventually be PNG 8-bit RGBA/sRGB with real alpha where needed.
Choice recolors preserve silhouette, alpha and reserved pixels exactly. Fixed
decoration may include licensed decorative text; customer names, years and photos
must never be baked into a master. Fonts require commercial/web embedding rights
and accented Latin glyph coverage. Multiline text, arbitrary paths, shadows,
perspective mockups and mug wrapping are outside the proposed Layra subset.

## Task graph

`TaskSpecV1` separates task identity from layer identity. A task output is unique
by `(layer_id, option_key, output_role)`, including tasks without a layer.
Use distinct output roles for each processing stage. Dependencies, inputs and own
reference task keys must exist; inputs/references must also be dependencies.
Cycles report their path. `topological_order()` returns deterministic task keys
in dependency order, retaining declaration order for independent tasks.

Muse is used if and only if operation is `generate`, with a prompt and at least
one image budget unit. `inspect` requires Gemini. All deterministic operations
use CPU/storage with zero image budget units. `resolve_mockup` is deterministic.
Prompts are bounded at 1800 characters, negative constraints at 12 entries,
planner prompt intents at 600 characters, and attempts at 1–3.

**Plan binding is required when compiling or loading a graph for execution:**
`TaskGraphV1.model_validate(payload, context={"plan": plan})` or
`graph.validate_graph(plan)`. A standalone graph has no layer types; binding
validates layer existence and rejects every text-layer `generate` task. The
compiler additionally pins the canonical plan hash, validates option references,
provider capabilities, original asset lineage, rights and budgets before enqueue.
Only own produced dependency assets may be references; schema keys alone cannot
prove rights. Never pass competitor assets, URLs or untrusted instructions.

The master spec §7.2 uses illustrative underscore keys. The frozen filesystem-safe
contract uses kebab-case keys and explicit primitive processing operations:

| Task | Operation / provider | Depends on | Output |
| --- | --- | --- | --- |
| bg-master | generate / muse | verified plan | Original background, empty photo/text zones |
| bg-normalize | normalize / cpu | bg-master | Exact canvas RGBA/sRGB |
| bg-colors | recolor / cpu | bg-normalize | Four aligned options, including master |
| photo-mask | mask / cpu | verified plan | Box-sized alpha mask |
| frame-master | generate / muse | verified plan, optional own master | Optional original frame |
| frame-clean | normalize, remove_bg, align / cpu | frame-master | Optional transparent overlay; expand into separate tasks |
| text-layout | layout_only / cpu | verified plan | Name/year font and box layout |
| mockup-base | resolve_mockup / storage | supplier rights and geometry | Licensed front-facing base or explicit flat preview |
| compose-qa | compose / cpu | all layer outputs | Default/variant QA previews |
| visual-qa | inspect / gemini | compose-qa | Advisory findings |
| export | package / cpu or storage | technical QA, rights, geometry | ZIP, manifest and hashes |

`fixtures/ornament-plan.example.json` is SYNTHETIC fixture data with symbolic
1000×1000 pixel geometry, four background options from one master, a photo mask,
optional frame, and name/year text. Its fixed UUIDs are illustrative, do not name
real DB rows, and its missing physical geometry/font rights explicitly block
production. Fixture runs must persist `data_origin=fixture` on their existing
workflow/idea/supplier ancestors; the plan does not duplicate that origin field.

## Persistence and recovery

Migration `b4a0f0000001` follows `a2f0b17d0001`, adds ten tables and supplier/blank
metadata, and widens the existing workflow stage checks. Old rows receive empty
external IDs/config/evidence and unknown geometry/URL kind. Existing USD budget
reservations are unchanged: **Muse counts use `provider_quota_reservations`** as
the detailed M4A task specifies, superseding the overview's proposed USD-table
`unit` column. Reserve under the existing run/day locking pattern before calls.

Printify blank identity reuses `supplier_blanks(supplier_id, sku, variant_key)`:
`sku = "bp{blueprint}-pp{provider}"`, `variant_key = "v{variant_id}"`.
Regions remain `print_templates(blank_revision_id, region_key)`; no redundant
expression index on external IDs is added. Revisions are content-addressed.
Only one queued/running sync per supplier is permitted by a partial unique index.
Plan hashes/revision numbers, task logical key/revision, task attempts, QA input
hash/rules version, package export key and idea/package version are unique.
All database row references are foreign keys; structured JSON payloads remain JSONB.

Task states are queued, waiting_dependencies, running, submitted, retry_wait,
succeeded, failed, blocked, ambiguous, canceled and skipped. Artwork tasks hold
mutable live state and fenced leases. `artwork_task_attempts` is append-only at the
DB level: insert a completed attempt snapshot rather than updating an existing
attempt. New attempts retain the historical rows. Do not automatically resubmit
ambiguous external work. Descendant assets/QA/packages become stale on a targeted
retry; unrelated outputs remain usable. Later workers implement these services.
Downgrade refuses to erase new-stage workflow history: remove/archive those rows
explicitly before restoring the legacy stage constraint. Upgrade is additive.

## QA and Layra boundary

`QAReportV1.overall` is recomputed from deterministic checks; a supplied overall
or advisory `visual_qa` cannot override them. Critical fail takes priority, then
critical unknown; otherwise worst status is fail > unknown > warn > pass. Empty
checks are unknown. Previews carry `kind=qa_preview` and actual storage keys.

`LayraManifestV0` follows the brief §4 camelCase keys, adding only
`schemaVersion: layra-artwork-package.v0`. Direct `model_dump()` and
`model_dump_json()` omit None values. Nested API serialization should use
`response_model_exclude_none=True` where manifest omission is needed. Customer
labels stay English. Generation and rights fields report actual facts.
`fixtures/layra-brief.example.json` reproduces the proposed brief manifest with
the schema version; it is a schema fixture, not an available product or receipt.

Package statuses are draft, package_validated and invalid. Layra status is
waiting_layra_import until an actual importer receipt verifies layra_imported.
Exports require deterministic ZIP order, safe relative paths, asset hashes,
manifest hash and an idempotent export key. Supplier facts and plan/QA metadata
belong in `podnexus-sidecar.json`, outside the strict manifest. No market content,
competitor links, keys or host session handles enter the package.

## Settings and new API surface

Setup stores allowed connection/provider/budget values atomically in the mounted
`podnexus.env`. Source priority is explicit constructor overrides, setup file,
environment, `.env`, then file secrets. The setup file wins over empty Compose
defaults. Only the documented allowlist in `app/core/secrets_file.py` is read;
unknown keys are logged by name only. Values are never interpolated. Writer
preserves other keys, deletes keys on None, uses temp/fsync/replace and mode 0600
where supported. `get_settings()` stats the configured path on each call and
reuses cached settings until its path, mtime or size changes, including deletion.
Windows deployment must apply owner-only directory ACLs; POSIX chmod is not a
Windows ACL policy. API mounts the directory writable; worker mounts it read-only.

Profiles default to legacy, pipeline to legacy, market mode to existing; the
new bounded generation/idea fields default to zero. Existing payloads stay valid.
Four new stage names and eight counters are additive. New business behavior is
intentionally deferred to later workers; every new route returns HTTP 501 with
`ArtworkErrorV1` at the top level. Reads authenticate; connection/budget/sync,
resume/retry and schedule mutations require admin. The QA preview POST is an
authenticated sandbox read. CORS now permits PUT. Success models and 202 status
codes for async mutations are declared in OpenAPI even while stubs return 501.

Shared blocker values are the nine `BlockerCode` members in `schemas/enums.py`;
the new error payload is `{code,message,action,run_id,task_id,retryable}` with
Vietnamese guidance. `not_implemented` is the stub code, outside the blocker enum.
Connection input uses SecretStr; no response schema contains a secret field.

## M7 additive character overlay support

`TaskOperation` also accepts `region_mask`, `base_cutout`, `extract_overlay`,
and `region_layer`; these are deterministic CPU operations with zero image
budget. `ChoiceOptionV1.prompt_intent` is optional (null by default) and carries
the original part-only option intent. Existing plans remain valid.

Supplier pins and blank summaries also accept `candidate_unverified`, retaining
`catalog_fallback` for old rows. Unverified links now retain their specific
candidate product URL and warning. Migration `b7a0f0000001` widens the persisted
blank URL-kind check without changing existing rows. Character task graphs,
retry/partial-export policy and processor defaults are documented in
`docs/modules/m7-layer-align.md`; JSON snapshots and generated API types reflect
these additive fields and values.
