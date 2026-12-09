# W2C — Scheduler & P1 UI

## Backend scheduler (`backend/app/jobs/scheduler.py`)

- CLI entry: `python -m app.jobs.scheduler [--once]`.
- Disabled by default (`CRAWL_SCHEDULER_ENABLED=false`). When disabled, logs `scheduler_disabled` and exits cleanly without creating runs.
- Evaluates each source's `SourceConfig.schedule` (cron string via `croniter`) in `SourceConfig.timezone` (default `Asia/Ho_Chi_Minh`) and normalizes instants to UTC.
- Idempotency per scheduled instant: computes `due_at_utc` as the latest cron instant `<= now_utc` and compares against the latest `CrawlRun.created_at` with `trigger='schedule'` for that source (no schema or config contract changes).
- Run creation uses `app.jobs.service.create_run` and sets `trigger='schedule'` and `created_at=now_utc`.
  - Uses `mode='live'` only when `CRAWL_LIVE_ENABLED=true` and the source passes `AccessGate` (`approved`, unexpired, permission scope).
  - Otherwise uses `mode='fixture'` only if `fixture_set` is explicitly configured; otherwise skips and logs `blocked: source not approved`.
  - Skips on `RunConflict` (active queued/running run) and logs `schedule_skipped_conflict`.
  - Uses `CrawlLimits(deep_crawl_budget=config.deep_crawl_budget)`.
- Added dependency: `croniter` (and `types-croniter` dev dependency) in `backend/pyproject.toml` and `backend/uv.lock`.

## Frontend P1 UI

- `frontend/components/personalization-tree.tsx`:
  - Accordion tree grouped by `parent_group` / `repeat_by` (e.g., `Person #N · Lặp theo: people_count`) with nested conditional branch accordions from `visible_when`.
  - Shows `label_raw`, `key`, `type`, `required`, `max_length` / `constraints`, `default_value`, `visible_when` (as observed condition), `observed_in_path`, and `options` (`null` -> `chưa quan sát`, `[]` -> `không có lựa chọn (đã quan sát)`, non-empty -> count + option label/value + selected badge).
  - Shows `coverage` badge + meaning, `observed_paths`, `unexplored_paths`, and an explicit inspector-only (not live preview) notice.
  - Clicking a personalization field opens the Evidence drawer for `personalization.fields[<escaped_key>]`.
- `frontend/components/evidence-drawer.tsx`:
  - Accessible Radix Dialog side drawer (`Esc` closes, focus-trapped, ARIA labels) that fetches `GET /products/{id}/evidence?field_path=...` without leaving the current tab, while preserving the existing Evidence tab.
- `frontend/components/inspector.tsx` & `frontend/components/inspector-data.tsx`:
  - Wired `PersonalizationTree` and `EvidenceDrawer` across Overview, Physical Specs, and Personalization tabs.
- `frontend/components/sources.tsx`:
  - Displays configured cron schedule (`source.config.schedule`), timezone, and an explicit note that server-side scheduler enablement is not exposed by the API.
