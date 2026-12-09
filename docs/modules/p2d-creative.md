# P2D: AI Creative Engine, Validation, Dedup, Reviews & Designer Brief

## Scope

Owned modules:
- `backend/app/creative/context.py`: prompt context assembly and blank eligibility checks.
- `backend/app/creative/prompts/creative_v1.py`: `creative.v1` prompt template, candidate wrapper schema (`CreativeCandidatesV1`), and server-side ID pinning (`fill`).
- `backend/app/creative/geometry.py`: conservative normalized-`[0, 1]` geometry containment and exclusion overlap checks.
- `backend/app/creative/validation.py`: deterministic `ValidationReportV1` checks and `IdeaPipelineStatus` mapping.
- `backend/app/creative/dedup.py`: canonical concept fingerprinting and token-Jaccard near-duplicate comparison.
- `backend/app/creative/brief.py`: approval-gated `DesignerBriefV1` and Markdown brief renderer.
- `backend/app/creative/mock_fixtures.py`: deterministic `[MOCK]` / `SYNTHETIC` fixture registration for `DataOrigin.FIXTURE`.
- `backend/app/creative/queries.py`: read DTO queries, filtering, and cursor pagination for ideas.
- `backend/app/creative/service.py`: `CreativeServiceImpl` implementing `CreativeService` (`propose`, `validate`, `revise`, `review`, `brief`).
- `backend/app/api/ideas.py`: `/api/v1/ideas*` REST endpoints.

## Key Invariants

1. **Blank eligibility & provenance**: `assemble()` refuses (`blank_not_eligible`) unless the match is `exact_verified` or (`compatible_with_changes` / `candidate_unverified` with `review_status == accepted` and `reviewed_by`/`reviewed_at` set). All inputs (`manifest`, `analysis`, `match`, `blank_revision`) must share the same `data_origin`.
2. **External calls outside transactions**: `CreativeServiceImpl.propose()` reads context in a short session, calls `ReasoningProvider.generate()` outside any DB transaction, records `AIUsageEvent` (and `WorkflowEvent` when `run_id` is set), performs at most one bounded repair attempt per envelope/candidate, and persists each valid idea in its own transaction with `pg_advisory_xact_lock` per origin.
3. **Server-side IDs & immutable revisions**: Model output excludes IDs; `fill()` pins `market_reference_ids`, `evidence_refs`, `blank_revision_id`, and `template_revision_id` from server context. `POST /ideas/{id}/revisions` creates a new immutable revision linked to `parent_revision_id`, revalidates, and resets `review_status` to `pending`.
4. **Validation**: Checks schema, declarative `visible_when`, dependency/repeat cycles, defaults, count bounds & layout variant coverage, asset slot references, normalized zone bounds, template safe region and hole exclusions, physical text readability (`min_type_pt`), missing template (`needs_review` + `concept_only`), and IP heuristic keywords (`needs_review`).
5. **Deduplication**: Exact canonical fingerprint match in the same `data_origin` reuses the existing `ProductIdea` (`creative.duplicate_rejected`). Near-duplicate token Jaccard (`>= near_threshold`, default `0.6`) links to the existing `ConceptFamily` and flags `needs_review` with persisted comparison breakdown.
6. **Reviews & Briefs**: `POST /ideas/{id}/reviews` enforces `expected_revision_id` (`409 stale_revision`), requires `reason_code` on `rejected` (`422`), and requires `pipeline_status == review_ready` on `approved` (`409`). `GET /ideas/{id}/brief` and `/brief.md` require an approved current revision (`409`) and include the `"concept only - not print-ready"` disclaimer with Vietnamese designer guidance.
