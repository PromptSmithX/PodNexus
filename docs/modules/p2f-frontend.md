# P2F — Employee UI (Phase 2 Frontend)

## Overview

Phase 2 adds the product-development workspace to `frontend/` on top of the frozen OpenAPI client (`frontend/lib/api/generated.ts`), React Query, and existing Phase 1 UI primitives (`frontend/components/common.tsx`, `frontend/components/ui/*`). All copy is in Vietnamese with English product/brief field names where required by the spec. Unknown business values are rendered as `Chưa rõ` (never fabricated `0`, `""`, or fake percentages), and `fixture` records display an explicit `FIXTURE · SYNTHETIC` banner.

## Routes and Components

- **Navigation** (`frontend/components/sidebar.tsx`): Organized into Nghiên cứu (`/`, `/products`, `/opportunities`, `/collections`), Phát triển (`/ideas`, `/suppliers`, `/development-runs`), Tiện ích (`/images`), and Cài đặt (`/sources`, `/crawl-runs`, `/settings/ai`, `/settings`).
- **Overview additions** (`frontend/components/development-overview.tsx` on `/`): Displays `ProviderStatus`, missing-catalog warning, and the latest `DevelopmentRunItem` `RunCountersV2` with explicit data-freshness timestamp and no fake aggregate totals.
- **Opportunities** (`/opportunities`, `/opportunities/[id]` — `frontend/components/opportunities.tsx`, `frontend/components/opportunity-detail.tsx`):
  - Grid/table toggle, URL-synced API filters (`OpportunityQuery`), `ImagePlaceholder` thumbnails, observed price/reviews with scope, raw `Merchant claim` labels, score + coverage + `insufficient_evidence` badge, match/analysis badges.
  - Detail view shows pinned manifest snapshot, score breakdown table with per-component `EvidenceDrawer` links, AI analysis (`observed` vs `inferred` vs `conflict` basis labels), supplier match comparisons with `MatchReviewActions` (accept/reject + required reason), related idea links, and admin `Phân tích` / `Ghép phôi` triggers.
- **Ideas feed & detail** (`/ideas`, `/ideas/[id]` — `frontend/components/ideas.tsx`, `frontend/components/idea-detail.tsx`, `frontend/components/idea-review.tsx`, `frontend/components/idea-layout.tsx`, `frontend/components/idea-visual.tsx`):
  - Feed defaults to `review_ready` + `pending`, responsive 3–5 columns, URL-synced filters, keyboard navigation (`j`/`k`/arrows + `Enter`), selection + sequential `BulkApprove` with per-item error reporting (e.g. HTTP 409 stale revision), reject modal requiring reason code + explanation, and save action.
  - Detail view provides the 3-column comparison header (market reference, matched blank, concept visual labeled `concept only`), 7 tabs (`Tổng quan`, `Thị trường`, `Phôi`, `Artwork`, `Cá nhân hóa`, `QA`, `Brief`), SVG `ZoneOverlay` from persisted layout rects, `PersonalizationBlueprint` labeled `Bản thiết kế tĩnh, không phải preview`, authenticated `StoredVisual` + `VisualGeneration` with ambiguous retry confirmation, revision history, review notes, and approval-gated `DesignerBrief` `.md` download.
- **Suppliers & blanks** (`/suppliers`, `/suppliers/[id]`, `/blanks/[id]` — `frontend/components/suppliers.tsx`, `frontend/components/supplier-import.tsx`):
  - Supplier list + admin creation modal, sourcing requests tab, supplier blanks table with API filters (`BlankQuery`), template readiness badges, missing-geometry warnings, 2-step CSV/JSON import wizard (`preview` → explicit `commit`), and blank revision/template history.
- **Run center & AI settings** (`/development-runs`, `/development-runs/[id]`, `/settings/ai` — `frontend/components/development-runs.tsx`, `frontend/components/ai-settings.tsx`):
  - Run creation modal with server validation error display, React Query polling while active, honest unknown-total counters, event log, cancel, ambiguous stage-retry confirmation, translated provider readiness reason codes (without exposing secrets), and paginated AI usage table.

## Typed API Client & Tests

- Typed wrapper: `frontend/lib/api/phase2.ts` using `openapi-fetch` and `frontend/lib/api/generated.ts`.
- Unit/component tests: `frontend/tests/phase2-actions.test.tsx`, `frontend/tests/phase2-pages.test.tsx` (Vitest + Testing Library, deterministic `SYNTHETIC` fixtures, network blocked).
- E2E vertical slice spec: `frontend/e2e/phase2.spec.ts` (skipped unless `E2E_PHASE2=1`).
