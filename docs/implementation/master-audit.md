# Master Spec v4.0 — M0 audit

Audited on 2026-12-10 by Claude (coordinator) before any v4.0 change.

## Baseline

| Item | Value |
|---|---|
| Branch / HEAD | `main` @ `34c18d300b5dd7c9e41af270e79ad1ce208314f6` |
| Dirty files at start | only the untracked specs `PodNexus_Architecture_Review_and_Implementation_Spec.md` and `PodNexus_Master_Spec_Layer_First_End_to_End.md` (kept untracked) |
| Alembic | `9c6b3b80cfb0` → `6f0a6e13b401` → `a2f0b17d0001` (single head) |
| Backend tests | 579 passed, 2 skipped (wave-0 included); ruff check clean; mypy clean (130 files); `ruff format --check` reports 26 pre-existing files |
| Frontend | `npm run lint` exit 0, `npm run typecheck` exit 0, `npm test` 10 files / 67 tests passed |

Baseline commands (Windows, shared Postgres `pod-shared-db-1` on :5432):

```text
cd backend
$env:TEST_DATABASE_URL="postgresql+psycopg://pod:pod@localhost:5432/pod_test_m4w0"
uv run pytest -q        # 579 passed, 2 skipped (with the wave-0 pacing tests; 575 before)
uv run ruff check .
uv run mypy app
uv run alembic heads
cd ../frontend; npm run lint; npm run typecheck; npm test
```

## Module inventory (what exists and is reused)

| Area | Existing code | v4.0 use |
|---|---|---|
| Crawler | `app/crawlers/*`, `app/jobs/{queue,worker,service}.py`, Playwright `crawlers/browser/runner.py` | unchanged market source; `existing` market mode reads its DB rows |
| Crawl pacing | `jobs/worker.py` `policy_provider()` per-source pacing file | **changed in wave 0**: random 3–8 s delay + 60–180 s site-wide cooldown after 429 |
| Intelligence | `app/intelligence/*` (manifest, scoring, Gemini vision analyses) | reused for Vision Analyst stage |
| AI registry | `app/ai/{base,registry,budget,usage,json_repair}.py`, `providers/{gemini,mock,muse_image}.py` | reused for planner, prompt generator, visual QA; budgets extended with Muse image-count quota |
| Muse | `tools/muse-host` (Node helper :47830, token file), `app/imagegen/{provider,worker}.py`, `image_generations` table, `/images`, `/muse/*` | reused as the only image provider; each `generate` task = one `image_generations` row |
| Suppliers | `app/suppliers/{registry,importer,matching,queries}.py`, tables suppliers/supplier_blanks/blank_revisions/print_templates/supplier_matches | Printify connector maps into these via the importer normalize path; CSV stays optional |
| Creative | `app/creative/*` (`CreativeServiceImpl.propose/validate/brief`, dedup) | reused for Creative Director; layer planner consumes `ProductIdeaSpecV1` |
| Workflow | `app/workflows/{engine,queue,registry,scheduler}.py`, `stages/handlers.py` | extended with `plan_artwork → execute_artwork → compose_qa → export_package` |
| Storage | `app/storage` `LocalObjectStore`, `content_key` | all assets, previews, ZIPs |
| CLI | `app/cli.py` (`seed`, `run-fixture`, `dev-run`, `demo-phase2`, …), `start.ps1`/`start.cmd` | wrapped by `scripts/podnexus.ps1|.sh` (setup/doctor/run/status/resume) |
| Frontend | Next 16 app: `/ideas`, `/ideas/[id]`, `/development-runs`, `/suppliers`, `/settings/ai`, `/images` | extended: `/setup`, Run Center, artwork tab |

Routers registered in `app/api/main.py`: `routes.py` (health, sources, crawl runs/jobs, products, dashboard), `images.py`, `ai_status.py`, `intelligence.py`, `suppliers.py`, `ideas.py`, `development_runs.py`, `run_control.py`, `source_permissions.py`.

## Missing before v4.0 (verified by reading code)

- No Printify (or any supplier API) client; catalog only via CSV/JSON import.
- No setup/secret store or connection API; settings are env-only; compose does not pass `AI_*`/`GEMINI_API_KEY`/`WORKFLOW_*` to containers.
- No layer plan, task DAG, recolor/mask/compose, artwork QA, Layra manifest or ZIP export code.
- Muse helper accepts up to 4 `reference_ids` but the backend sends one `reference_id`.
- Muse capabilities: text + reference image only — no size, aspect ratio, transparency or usage reporting. Transparent overlays therefore need a CPU background processor with QA; opaque full-canvas masters are preferred.
- No `setup`/`doctor`/`status`/`resume` commands.

## Spec conflicts and resolution

| Conflict | Resolution |
|---|---|
| Phase 2 visual path (concept image + AI mockup) vs v4.0 layer-first | legacy stages kept for old runs; new runs use `pipeline=layer_first` |
| Phase 2 spec CSV-first supplier vs v4.0 Printify API | Printify connector is the default; CSV is an optional fallback |
| Spec suggests `MUSE_*` API key | not invented: Muse uses the existing host helper + logged-in session (`BLOCKED_MUSE_AUTH` when it is not) |
| Brief's 2362×1181 example canvas | never used as real geometry; canvas comes from pinned Printify placeholder + verified physical size |
| Brief manifest is a proposal | exporter writes `layra-artwork-package.v0`; package status stops at `package_validated` + `waiting_layra_import` |
| Live crawl approval workflow (old spec) | owner decision: gated only by `CRAWL_LIVE_ENABLED` |

## Wave 0 change (coordinator)

Competitor-site pacing: `Settings.crawl_min_delay_seconds=3`, `crawl_max_delay_seconds=8`, `crawl_rate_limit_cooldown_{min,max}_seconds=60/180`. Live requests to one source are spaced by `max(1/requests_per_second, uniform(3, 8))`; a 429 pushes that source's pacing file to `now + max(Retry-After, uniform(60, 180))`, so every job and the browser runner wait. Fixture runs are not delayed. Tests: `backend/tests/integration/jobs/test_crawl_pacing.py`.
