# P2E: Workflow Orchestration, Budget, Muse Visuals, and Provider Status

## Overview
Milestone E implements the Phase 2 durable workflow engine, atomic AI budget and usage tracking, idea-linked Muse visual generation and Vision QA rubric, provider status/usage endpoints, optional daily scheduler, worker round-robin fairness hook, and `dev-run` CLI subcommand.

## Key Modules
- `app/ai/budget.py`: Atomic reservation (`reserve_budget`) using `pg_advisory_xact_lock` on `day:<Asia/Ho_Chi_Minh date>` and `WorkflowRun` row locks, reconciling actual token-estimated costs (`reconcile_reservation`), releasing unused reservations (`release_reservation`), and keeping ambiguous submissions reserved (`mark_reservation_uncertain`).
- `app/ai/usage.py`: Records `AIUsageEvent` rows for vision enrichment, creative proposal, image generation, and visual QA.
- `app/workflows/visuals.py`: `VisualServiceImpl` implements `VisualService`, building `visual_prompts.v1` prompts (never using competitor reference images or final customer names), enforcing `ai_max_images_per_idea` and run `max_images`, creating idempotent `ImageGeneration` and `IdeaVisual` rows, and defining `VisualQARubricV1`.
- `app/workflows/registry.py`: `default_registry()` lazy-imports the four Wave B service implementations and `get_registry()` provides the FastAPI dependency.
- `app/workflows/queue.py`: PostgreSQL `FOR UPDATE SKIP LOCKED` queue for `workflow_stage_jobs` with lease owner fencing, heartbeat, expired lease recovery, and `AIProviderError` retry/terminal classification.
- `app/workflows/stages/`: Stage handlers for `select_candidates`, `enrich`, `match_blank`, `propose`, `validate`, `generate_visual` (with `concept_artwork` -> `product_mockup` dependency and `available_at` polling), `visual_qa`, and `publish_to_review_feed`.
- `app/workflows/engine.py`: `create_run`, `refresh_run`, `cancel_run`, `retry_stage_job` (enforcing `confirm_ambiguous=true` for `AMBIGUOUS` jobs), `process_next_workflow_job`, and `drain_workflow`.
- `app/workflows/scheduler.py`: Optional `WorkflowScheduler` (`WORKFLOW_SCHEDULER_ENABLED` default `false`, `Asia/Ho_Chi_Minh` cron, UTC storage, unique `schedule_key` per window).
- `app/jobs/worker.py`: Round-robin tick fairness across image, workflow, pending product analysis, and crawl queues (`workflow` ticks only when `AI_WORKFLOW_ENABLED=true` or run is fixture/mock). Pending analyses use `app.intelligence.runner.run_pending_analyses` with one row per round; configured vision is processed only when live readiness passes. Matching is synchronous, and visual requests use the existing image queue.
- `app/api/development_runs.py` & `app/api/ai_status.py`: Implements `/development-runs*` and `/ai/providers/status`, `/ai/usage` without altering `backend/openapi.json`.
- `app/cli.py`: Adds `dev-run` and the fixture-only `demo-phase2` subcommand. A run-specific workflow drain scopes image ticks to that run. Vision and creative calls reuse the stage reservation through an async context variable; repair calls reserve additional budget against the same run/day. Unknown charges from timeouts/network errors stay uncertain; invalid provider output retains its conservative cost reservation.
