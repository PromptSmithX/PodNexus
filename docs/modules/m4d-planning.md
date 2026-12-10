# M4D: layer planning, prompt compilation and task DAGs

`app.artwork.layer_planner.plan_artwork(sessions, settings, *, idea_revision_id,
run_id, reasoning) -> UUID` is the application-service seam for `plan_artwork`.
It reuses the existing reasoning provider, budget reservations, usage events,
structured JSON validator and creative eligibility/origin checks. It never
generates images. Workflow handler registration belongs to M4H, per Wave B.

## Pinned inputs and pixel geometry

The idea revision, eligible supplier match, blank identity, supplier identity,
print region and template revision must agree. All IDs are resolved from the
database. The model returns logical layer keys, never database IDs. Model calls
run outside database transactions; eligibility and pinned content are rechecked
before committing a plan.

The frozen supplier geometry contract expresses normalized or millimeter shapes,
not a pixel field. The compiler accepts explicit pinned
`blank_revisions.external_ids.canvas_width_px` / `canvas_height_px` (or aliases
`placeholder_width_px` / `placeholder_height_px`). Otherwise it derives pixels
from physical template dimensions and that region's supplier `required_dpi`.
It never treats a normalized 1x1 template as a one-pixel print canvas, never
invents DPI, and never uses the example canvas in the Layra brief.

Canvas size is capped by `artwork_max_canvas_px`. Proportional reduction is
allowed only when it preserves the supplier DPI requirement. Missing canvas
facts or an unsafe reduction persist a blocked diagnostic plan with no tasks or
model calls. Partial geometry remains a draft with `BLOCKED_GEOMETRY`, while
planning and generation of draft assets can continue. Production grading also
requires a verified print template, safe geometry and physical dimensions/DPI
that satisfy the frozen plan validator.

Normalized boxes use `floor(x * width)`, `floor(y * height)`,
`ceil(w * width)`, `ceil(h * height)`, clamping dimensions to the canvas.
Photo/text boxes become reserved regions. Validation reuses conservative polygon
checks from `app.creative.geometry`, including concave safe areas and exclusions.
Text cannot overlap a photo and must be at least 3% of canvas height. Photo aspect
is within 0.6–1.67. The ornament guard requires one four-option background choice
(one master, three recolors), a photo, name text and year text. Optional frame
overlays must sit above photos. The server selects `geist-regular` from
`fonts_registry.APPROVED_FONTS`; M4F owns the binary and OFL license.

## Untrusted data and prompts

`sanitize.creative_context` allows only abstract insight fields. URLs, domains,
HTML, image references, source brands and instruction-like values are dropped.
The planner also removes source/evidence/database identifiers from the idea data
sent to reasoning. Source identity is used only to build a denylist. Returned
model prose is checked again before it can enter task prompts.

Versioned prompts are Python modules under `app/artwork/prompts`:
`layer_plan.v1`, `task_prompts.v1` and `art_direction.v1`. The planner permits one
repair across schema and semantic layer validation; a second geometry failure
persists diagnostics as a blocked plan. Schema errors raise `AIProviderError`
with bounded diagnostics. Repairs use original sanitized inputs and error codes,
never raw invalid model output as instructions. Prompt JSON has its own single
schema repair allowance. Every additional call gets a reservation; the first
call reuses an existing workflow stage reservation when present.

`prompt_compiler.compile(task, draft, art_direction)` produces
`GenerationPromptV1`, with shared art direction, task intent, aspect wording,
reserved zones described in words and mandatory no-personalization/no-mockup
constraints. Overlays explicitly request a flat white background for CPU removal.
Muse parameters and paths are never taken from model output. The frozen
`GenerationPromptV1` maximum is **1800 characters**, stricter than the task's
3800-character helper target, so compilation rejects longer prompts instead of
truncating constraints or changing the contract.

## Graph and persistence

`compile_task_graph(plan, prompts) -> TaskGraphV1` binds exact generative prompt
keys to plan layers/options. The ornament graph is:

```text
bg-master -> bg-normalize (master option alias) -> bg-<recolor option>
photo-mask                     (CPU, no dependencies)
<text layer>-text-layout        (CPU, no dependencies)
frame-master -> frame-clean -> frame-align    (optional)
mockup-base                    (storage, flat_artwork_only)
all final assets -> compose-qa -> visual-qa -> export
```

Frame cleanup uses separate `remove_bg` and `align` tasks because the frozen
operation enum has no combined cleanup operation. Novel generated choice shapes
reference only the plan's own normalized master. Text, masks and recolors never
use Muse or consume image budget. Missing edges, cycles, duplicate output tuples,
unknown layers/options and invalid provider/operation pairs are rejected.

Task params contain the server-owned layer spec and reserved regions; generated
tasks carry normalized reserved zones and the overlay flag. `output_box` always
comes from the plan, and each generate task has one image budget unit. The
`mockup-base` task records planner input hash and model/schema/prompt versions.
It deliberately resolves to `flat_artwork_only` because supplier imagery alone
does not establish mockup rights or calibration.

`persist_task_graph(session, plan_id, graph) -> list[UUID]` locks the plan,
validates its canonical hash and inserts logical task revision 1 idempotently.
Requests hash the canonical plan, complete normalized task spec (including prompt
version/hash) and server provider configuration revision `layer-first.v1`.
Replays preserve existing task state, IDs, attempts and output references.
Planning uses an advisory lock and immutable revisions, and returns a prior plan
without model calls when the full pinned input fingerprint is unchanged.
Blocked diagnostic plans intentionally have no executable `ArtworkPlanV1` or DAG;
consumers must inspect row status before parsing or executing them.

## Offline evidence

`mock_fixtures.py` registers explicit `SYNTHETIC` layer and prompt fixtures in the
existing mock registry. Dynamic prompt keys are passed through a schema extension
for the fixture factory. Mock planning requires fixture-origin inputs; configured
providers are rejected for fixture data. No live fallback is selected.

Unit coverage lives in `tests/unit/artwork/test_{planner,prompt,sanitize,task_graph}.py`.
Database integration coverage lives in
`tests/integration/artwork/test_planner_service.py`: pinned IDs, no transactions
during calls, budget usage events, repair limits, hostile context, blocked
geometry, graph persistence and replay. Exact verification results are recorded
in `docs/implementation/master-progress.md`.
