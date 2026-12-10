# M4F — QA and Layra candidate export

The deterministic composer stacks stored PNG bytes in plan order, cover-fits synthetic portrait/landscape photos through stored masks, and renders approved Geist text with outlines, alignment and width/height shrinking. PNG previews are marked `qa_preview`; JPEG previews are bounded to 2048 pixels. Sandbox requests validate option keys, text layer IDs and maximum lengths and persist no customer input.

`run_artwork_qa(sessions, settings, store, *, plan_id, vision) -> UUID` persists a report keyed by plan hash, asset IDs/hashes and `artwork-qa.v1.0`. Checks cover required outputs, PNG RGBA geometry/profile, transparency and black/white edge matte risk, choice alpha/protected pixels, photo shape IoU/coverage, approved font/license/boundary text/glyph masks, contrast, overlap, upscale ratio, provenance and actual object hashes. Each check has a version and retry targets. Stress previews are linear in option count: default, portrait, landscape, every individual option, long/short names and Vietnamese accents. Visual review uses strict `VisualQAResponseV1`, the supplied registry vision provider and existing USD reservations/usage accounting outside database transactions. Missing/invalid vision is unknown; advisory findings cannot erase deterministic failures.

`export_package(sessions, settings, store, *, plan_id) -> UUID` serializes exports per idea/plan, reuses the immutable export key, and stores an actual deterministic ZIP. It exports ordered choice/image/mask PNGs, original generate-task assets, manifest-only text definitions, generation provenance and Geist webfonts/OFL. It includes no customer photo placeholder or supplier mockup because no licensed blank is provided. The sidecar records that blocker, supplier facts, geometry, plan/QA hashes, draft grade and `waiting_layra_import`. Physical unknowns remain absent from the strict manifest. The sidecar hashes every other file; its own hash is excluded to avoid a recursive checksum definition. ZIP bytes have a separate persisted SHA256.

`validate_package_zip(data: bytes) -> PackageValidationV1` rejects unsafe/duplicate paths, symlinks, multiple roots and oversized inventories, extracts in a temporary sandbox, validates `LayraManifestV0`, referenced layers/fonts/mockups, file inventory and hashes, and recomposes the default artwork from packaged layers. The packaged default preview deliberately leaves runtime customer text/photo empty; portrait/name stress previews remain separate QA artifacts. JPEG mean error must be <=1. Production requires the plan's production grade, non-fixture origin, no plan blockers, verified geometry, complete asset source rights and a current passing QA report; other valid candidates remain draft. This is package validation, never a Layra engine/import receipt or physical print test.

## Wave C stage registration

Both adapters are implemented in owned modules without changing the shared stage map:

- `async app.artwork.qa.handle_compose_qa(ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob) -> StageResult`: reads `job.input_refs["plan_id"]` (fallback: `entity_id`), calls QA with `ctx.providers.vision`, returns `plan_id`, `qa_run_id`, `overall`.
- `async app.artwork.layra_export.handle_export_package(ctx: StageContext, run: WorkflowRun, job: WorkflowStageJob) -> StageResult`: resolves the same plan reference and returns `plan_id`, `package_id`, `status`.

M4H registers these in `STAGE_HANDLERS`, queues transitions and updates run counters under its existing job fencing. Services accept a callable producing SQLAlchemy sessions. M4D supplies `app.artwork.fonts_registry.APPROVED_FONTS`; only tests inject a local registry fake. M4E supplies non-stale final assets per layer/option; latest output wins while original task assets are retained for source export. The exporter fails closed on prohibited provenance rather than shipping restricted material.

## Boundaries and decisions

- Local Pillow rendering approximates the agreed subset; it is not the Layra renderer.
- Alpha matte detection conservatively flags near-white partially transparent edge pigment. It is evidence of a matte risk, not semantic proof; an intentionally translucent white decoration may require a revised asset or reviewed rule version.
- Without fontTools, the specified Pillow fallback tests nonempty glyph masks, records its method and does not prove that every mask differs from a missing-glyph box.
- Optional curved text is blocked by text QA because this renderer implements the required straight, single-line subset.
- Supplier product URLs in exports are limited to HTTPS Printify domains, with query/fragment removed. Production provenance rejects external URLs and secret/session/competitor markers.
- The coordinator approved removing only the four implemented M4F routes from the obsolete M4A stub-response matrix (message `msg_1b92c962924f`). Authenticated HTTP service tests replace those assertions.
