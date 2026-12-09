# W1D — Research dashboard

## Delivered

All six Phase 1 destinations now read the frozen typed API instead of foundation
placeholder bodies. Vietnamese UI copy preserves original product titles, excerpts,
quotes and source claims. No running page imports test fixtures or substitutes data
when the API is unavailable.

- `/`: summary grouped by `data_origin`, date window, linked KPIs, actual pipeline
  counters, source access state, recent runs and actionable API errors.
- `/products`: responsive four-column desktop grid, table toggle, all specified
  filters, title/description search, currency-aware price sorting and cursor paging.
  Filters, search, sort, view, cursor and a cursor stack are URL state. Browser Back
  restores the list state; changing a filter clears pagination.
- `/products/[id]`: original URL, origin, dates, extraction state and JSON export;
  accessible Radix tabs for overview, physical specs, images, personalization,
  market history and evidence. Spec/overview fields jump to exact `field_path`
  evidence queries. Raw/normalized values, inference, missing fields, diagnostics
  and unit warnings stay explicit. Personalization groups fields by parent and
  repeat key, preserving null versus empty options and unexplored paths.
- `/collections`: source/origin filters, actual counts and filtered product links.
- `/sources` and `/sources/[id]`: authorization, scope, selector version, last
  success/error, configuration and retention details. Pending, revoked, expired,
  globally disabled and empty-scope live actions have a disabled control and reason.
- `/crawl-runs` and `/crawl-runs/[id]`: fixture dialog with explicit confirmation,
  default `pawfecthouse` fixture set, levels and limits; actual counters, job errors,
  attempts, targets, cancel/retry confirmation and pagination. Active visible runs
  poll every three seconds, stopping at terminal status. Unknown job totals remain
  unknown; no fabricated percentage is shown.
- `/settings`: effective API URL, optional browser API key, connection state and
  server-driven demo notice. Keys are sent through the typed client's `X-API-Key`
  middleware, with browser storage taking priority over `NEXT_PUBLIC_API_KEY`.

## Implementation and operation

Run from `frontend/`:

```powershell
npm ci
$env:NEXT_PUBLIC_API_BASE_URL = 'http://localhost:8000/api/v1'
npm run dev
```

The base URL accepts an API root or an `/api/v1` suffix. Optionally set
`NEXT_PUBLIC_API_KEY`, or enter a key in Settings; saving an empty input removes
the browser override. `NEXT_PUBLIC_*` values are browser-visible build variables.
The shared banner appears only when a response returns `X-Demo-Mode: true`.
Cross-origin API deployments must expose that response header via CORS for browser
JavaScript to read it.

React Query owns request state, caching, cancellation and polling. All HTTP access
is through `frontend/lib/api/client.ts` and the typed endpoint wrappers in
`frontend/lib/api/queries.ts`; source crawling stays on the backend behind its
Fetcher/AccessGate. Native inputs plus shadcn-style Button/Dialog components,
Radix tabs/dialog/separator primitives, focus styles and reduced-motion support
cover keyboard interaction. No external fonts or images are requested by the UI.

Added runtime dependencies: `@tanstack/react-query`, `@radix-ui/react-dialog` and
`@radix-ui/react-tabs`. The generated API file and all backend/shared contracts
are unchanged.

## Contract limits and deliberate behavior

- The frozen SourceDetail schema has no capability or permission grant for admin
  editing. Configuration is therefore read-only; no client-side key presence is
  treated as permission. A future server-returned capability is needed before
  enabling an admin form. Existing actions show standard 403 errors gracefully.
- `thumbnail_ref` and `storage_key` are opaque references, and the frozen API has
  no authorized object-serving endpoint. Images use square placeholders and
  explicit original-source links even when metadata is present. No automatic
  hotlink, filesystem path conversion or arbitrary image proxy is introduced.
- Product queries have no date-range filter. The newly discovered KPI opens the
  matching origin sorted by first-seen time, with that limitation stated in the
  overview. Job KPI links use the API's available run-status/origin filters.
- Price history only charts two or more different capture times within one exact
  context key, origin and known currency on the loaded snapshot page. Snapshot
  pagination and exact context filtering remain available; no cross-context trend
  or sales estimate is constructed.
- Personalization is the requested basic grouped inspector; a full dependency
  tree is deferred. No live-source validation, source-selector verification,
  backend mutation testing or E2E/browser smoke is claimed by this module.

## Validation

Executed from `frontend/`:

```powershell
npm install @tanstack/react-query @radix-ui/react-dialog @radix-ui/react-tabs
npm exec --yes --package=prettier -- prettier --write app components lib/api/client.ts lib/api/queries.ts lib/download.ts lib/local-cursor.ts lib/url-state.ts tests
npm run lint
npm run typecheck
npm test
npm run build
```

Final acceptance: lint and TypeScript pass, 25 tests pass across five files, and
Next.js production build generates all ten app routes (including the framework
not-found route). Earlier test iterations exposed asynchronous mock setup and
label expectations plus unsupported Testing Library test option types; those
were fixed before final acceptance.

Tests use generated-schema-typed synthetic fixtures under `frontend/tests/` and
replace global fetch before the typed client is imported. Unhandled calls throw;
unit tests cannot access the network. Coverage includes URL/filter/back sync,
cursor stack reset, null versus zero, claim labeling, grid/table state, every
inspector section and empty state, exact export/evidence endpoints, metadata-only
image policy, personalization options, compatible history context, actual run
counts, fixture confirmation, cancel/retry confirmation, 403 handling, polling
termination, source restrictions, API key headers and demo-mode response headers.

Changed paths are confined to `frontend/**` (excluding the generated client) and
this module report. No migrations, shared contracts, external-source requests,
Compose services, AI modules or supplier modules were added or changed.
