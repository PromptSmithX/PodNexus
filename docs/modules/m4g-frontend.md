# M4G — Operator UI (Layer-First Frontend)

## Overview

M4G extends `frontend/` for the layer-first workflow (`Master Spec v4.0` §12, M5) on top of the frozen M4A OpenAPI client (`frontend/lib/api/generated.ts`), React Query, and existing Phase 2 UI primitives. All UI copy is in Vietnamese with English product/choice labels where required. Unknown business values are rendered as `Chưa rõ`, `fixture` records remain explicitly labeled `FIXTURE · SYNTHETIC`, and secrets are never prefilled or echoed.

## Typed API Wrapper (`frontend/lib/api/master.ts`)

Uses `openapi-fetch` with `X-API-Key` injection and Vietnamese `{message, action}` error extraction for:
- Setup & connections: `status`, `connection`, `check`, `budgets`, `schedule`, `setSchedule`
- Run center: `run` (with per-click `Idempotency-Key` header), `resume`
- Idea artwork: `plan`, `assets`, `qa`, `packages`, `retry`, `preview` (blob), `asset` (blob), `download` (blob), and `saveBlob`
- Supplier sync: `sync`, `syncs`

## Routes and Components

- **Setup & Connections** (`/setup` — `frontend/app/setup/page.tsx`, `frontend/components/setup-connections.tsx`, `frontend/components/sidebar.tsx`):
  - Top sidebar group `Bắt đầu` → `/setup` (`Thiết lập & Kết nối`).
  - Provider cards for Gemini, Printify, and Muse with Vietnamese state badges (`Chưa cấu hình`, `Đã kết nối`, `Cần đăng nhập`, `Lỗi`, `Chưa xác minh`), check/ok timestamps, `type="password"` `autoComplete="off"` secret inputs cleared after save (showing only `· đã lưu`, never prefilled), collapsed advanced Gemini model fields, Muse `Kết nối Muse` (`POST /muse/login`), `Kiểm tra`, and `Kiểm tra live` with quota confirmation dialog.
  - Budget card (`gemini_run_usd`, `gemini_daily_usd`, `gemini_max_call_usd`, `muse_max_per_run`, `muse_max_per_day`, `Cho phép chạy live (đã duyệt ngân sách)`), readiness list with Vietnamese message/action, and Layra exporter/importer boundary card.
- **Run Center & Run Detail** (`frontend/components/run-center.tsx`, `frontend/components/development-overview.tsx`, `frontend/components/development-runs.tsx`):
  - Readiness strip, single primary `Chạy end-to-end` button (`profile: "pilot"`, `pipeline: "layer_first"`, per-click `Idempotency-Key`) with explicit `run_disabled_reason`, secondary `Chạy offline (dữ liệu mẫu)` button (`profile: "offline"`, labeled `FIXTURE · SYNTHETIC`), and `Tự động hằng ngày` toggle (`GET/PUT /automation/schedule` with static hint `Bật sau khi chạy thử live thành công` and API 409 message/action display).
  - Run detail (`/development-runs/[id]`): live banner, `Thử lại các bước lỗi` (`POST /development-runs/{id}/resume`), `RunCenterArtworkCounters` for `layer_first` runs, stage timeline including `plan_artwork`, `execute_artwork`, `compose_qa`, `export_package`, 3s polling while active, and link to `/ideas?workflow_run_id=...`.
- **Idea Artwork Workspace & Feed** (`frontend/components/idea-artwork.tsx`, `frontend/components/sandbox-artwork.tsx`, `frontend/components/idea-tabs.tsx`, `frontend/components/idea-artwork-feed.tsx`, `frontend/components/idea-card.tsx`, `frontend/components/idea-filters.tsx`, `frontend/components/ideas.tsx`):
  - `Artwork` tab on `/ideas/[id]` (default when `artwork-plan` exists): composed preview via `POST /ideas/{id}/artwork-preview`, ordered layer tree (`01..NN`, type, option count, state badge), layer inspector (authenticated blob thumbnail, dimensions, alpha, SHA256, provenance lineage, task/attempt/state, QA findings, `Tạo lại lớp này` with confirm + ambiguous checkbox, `Tải asset`).
  - Personalization sandbox: choice selects, text inputs with `maxLength` validation before calling the composer, photo selector (`none`/`portrait`/`landscape`), 350ms debounced preview, labeled `Xem trước QA - không phải bản render Layra`.
  - Supplier strip (`SupplierLinkBadge`): Printify external IDs with copy buttons, `geometry_status`, and honest link badge (`Link chi tiết đã xác minh` vs `Link catalog chung - chưa xác minh` warning).
  - `Prompts` / `QA` / `Packages` tabs with `Tải gói Layra` gated to non-stale `draft` (`Bản nháp`) or `package_validated` packages and explicit `Đang chờ Layra import` status.
  - Ideas feed cards & filters: artwork preview/status, supplier/link badge, and `QA` / `Gói Layra` filters.
- **Supplier Sync & Blank Metadata** (`frontend/components/supplier-sync.tsx`, `frontend/components/suppliers.tsx`, `frontend/components/supplier-detail.tsx`, `frontend/components/blank-detail.tsx`):
  - Printify sync card (`Đồng bộ ngay`, freshness/stale status, sync history table with real counters and error/action), CSV/JSON import collapsed under `Nhập thủ công (tùy chọn)`, and `SupplierBlankMetadata` on `/blanks/[id]` showing `geometry_status`, honest link badge, and external IDs when exposed.

## Tests

- Unit/component tests: `frontend/tests/master-screens.test.tsx` (17 tests) and updated `frontend/tests/sidebar.test.tsx`.
- E2E vertical slice placeholder: `frontend/e2e/master.spec.ts` (skipped unless `E2E_MASTER=1`, finalized in Wave C).
