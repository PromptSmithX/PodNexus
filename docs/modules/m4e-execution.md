# M4E: Artwork DAG Executor, Muse Binding, CPU Processors, Budgets & Retry

M4E implements durable execution of `ArtworkPlanV1` / `TaskGraphV1` plans, Muse
image-generation binding over the existing `image_generations` queue, deterministic
CPU image processors, image-count quota accounting, capability probing, and
targeted retry/invalidation APIs.

## Modules

- `backend/app/artwork/executor.py`:
  - `tick_plan(sessions, settings, store, *, plan_id, run_id, image_provider_kind) -> ExecutorTickResult`:
    - Probes Muse capabilities outside the DB transaction when a `generate` task is
      ready to submit, caching results in `app_settings["muse_capabilities"]`.
    - Acquires `SELECT ... FOR UPDATE SKIP LOCKED` on `artwork_plans` and
      `artwork_tasks` for the current revision and validates the graph against the plan.
    - Moves `waiting_dependencies -> queued` when all dependencies succeed, or
      `blocked` with `root_task_key` and `blocked_reason` if any dependency is
      failed/blocked/canceled/ambiguous/skipped. Unrelated branches continue.
    - Enforces run cancellation (`cancel_requested_at` or `status == "canceled"`)
      without new submissions.
    - Executes up to 4 ready CPU tasks per tick (`normalize`, `recolor`, `mask`,
      `remove_bg`, `align`, `layout_only`, `resolve_mockup`).
    - For `generate` tasks: verifies capability requirements, verifies all
      `reference_task_keys` resolve to non-stale `succeeded` assets with proven
      own-generated lineage (`_own_generated`), reserves 1 image unit in
      `provider_quota_reservations`, and creates one `ImageGeneration` row
      (`job_type="generate_artwork"`, `idempotency_key=f"{task.request_hash}:{task.attempt}"`).
    - On subsequent ticks, observes `ImageGeneration` terminal states:
      - `succeeded`: stores output as `artwork_assets` (`master-original`,
        `rights={"source": "generated", "provider_terms": "Muse4AI account terms (operator)"}`),
        consumes quota reservation, marks task `succeeded`.
      - `ambiguous`: marks task `ambiguous` (`submit_ambiguous`), settles quota as
        `uncertain`, never auto-resubmits.
      - `failed`: maps `needs_login` / `BLOCKED_MUSE_AUTH` to `blocked`
        (`BLOCKED_MUSE_AUTH`); settles quota `released` when uncharged before send,
        otherwise `uncertain`; applies exponential backoff with deterministic
        hash-derived jitter for retryable failures.
    - Appends immutable `artwork_task_attempts` snapshots per attempt.
  - `retry_task(session, plan_id, task_key, *, confirm_ambiguous, actor) -> list[str]`:
    - Requires `confirm_ambiguous=True` when retrying an `ambiguous` task.
    - Rejects if any descendant task is `running` or `submitted`.
    - Resets target task to `queued` and descendants to `waiting_dependencies`,
      marks descendant `artwork_assets` as `stale=True`, `artwork_qa_runs` as
      `status="stale"`, and `artwork_packages` as `stale=True`, leaving unrelated
      layers untouched.
- `backend/app/artwork/budget.py`:
  - `reserve_image` / `settle_image` using `provider_quota_reservations` with
    `pg_advisory_xact_lock` on `"muse:" + day_scope_key(settings)` and row locks,
    enforcing both `run.params["max_muse_submissions"]` and
    `settings.muse_max_submissions_per_day` (0 refuses with `QuotaExceeded("BLOCKED_BUDGET")`).
- `backend/app/artwork/assets.py`:
  - `save_asset`, `task_view`, `asset_view` for content-addressed PNG/JSON storage
    and API projection.
- `backend/app/artwork/processors.py`:
  - Pure, deterministic Pillow + NumPy operations: `inspect_image` (MIME sniff,
    max 9000 px / 81 MP decompression-bomb guard, EXIF transpose, ICC -> sRGB),
    `normalize` (8-bit RGBA PNG, LANCZOS cover/contain, upscale ratio metadata),
    `recolor` (hue/sat shift preserving luminance, alpha, and `protected_mask`
    pixels byte-for-byte), `photo_mask` (`rect`, `rounded_rect`, `ellipse` via
    4x supersampling), `remove_flat_background` (edge + `extra_seed_boxes` flood
    fill with 5%–95% area guard, feathering, and halo unmatting), `align`, and
    `layout_text`.

## Muse Bridge & Provider Changes

- `backend/app/imagegen/provider.py`:
  - Added `MuseCapabilitiesV1`, `probe_capabilities(provider)`, and
    `decode_reference_keys`.
  - Extended `MockProvider` to return capability flags in `status` and
    deterministic 1024x1024 labeled synthetic PNGs (with a `#ffffff` plain
    background variant when requested).
- `backend/app/imagegen/worker.py`:
  - Scoped `workflow_run_id` queries to include `generate_artwork` tasks.
  - Added cancellation checks before submission, multi-reference upload
    (`reference_ids` when >1 reference), and `needs_login -> BLOCKED_MUSE_AUTH`
    error mapping for `generate_artwork`.
- `backend/app/ai/providers/muse_image.py`:
  - `MuseImageProvider.capabilities()` now reads from the probed
    `MuseCapabilitiesV1` cache.
- `tools/muse-host/supervisor.mjs`:
  - Exposes proven `capabilities` booleans on `/v1/status` without leaking
    upstream session details.

## API Routes (`backend/app/api/artwork.py`)

Replaced stubs for:
- `GET /api/v1/ideas/{id}/artwork-plan`
- `GET /api/v1/ideas/{id}/artwork-assets`
- `GET /api/v1/artwork-assets/{asset_id}/content`
- `POST /api/v1/ideas/{id}/artwork-tasks/{task_key}/retry` (admin)
