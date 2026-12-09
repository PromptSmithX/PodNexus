# W1B pipeline and jobs

This module persists `SourceAdapter` outputs and runs an offline-first PostgreSQL
queue. It does not import or depend on the Pawfect House extractor. No live source
was fetched, and no selector is claimed to be verified.

## Integration points

Register a factory in `app.crawlers.pipeline.registry` with
`register("pawfecthouse.com", PawfectHouseAdapter)` after importing the adapter.
Factories receive `(fetcher, ExtractionContext)` and return `SourceAdapter` objects.
The worker supplies source/run/origin identity before extraction. Production startup
must load the registration; this branch intentionally supplies no Pawfect adapter.
Tests use `tests/fakes/adapter.py` and `tests/fakes/tiny/manifest.json`, containing
only hand-built synthetic contract data.

The API imports these synchronous, flush-only services from `app.jobs.service`:

- `create_run(session, body, *, actor) -> CrawlRun`
- `cancel_run(session, run_id, *, reason=None, actor="system") -> CrawlRun`
- `retry_job(session, job_id, *, reason=None, actor="system") -> CrawlJob`

Callers commit or roll back. Errors in `app.jobs.errors` expose `code`, `message`,
`details`, and `status_code`: permission 403, conflicting run/job state 409, invalid
configuration 422, missing entity 404. Actor and redacted reasons are logged.
Failed/retry_wait jobs can be explicitly retried with a fresh bounded attempt window;
blocked jobs additionally require current source approval and global live enablement.
Canceled runs cannot be restarted. A different active run prevents retrying an old one.
All runs enumerate configured collection seeds, so live policy must also permit
discovery when only detail/personalization was requested.

## Persistence behavior

Database writes for a job and follow-up enqueues share one transaction. Source-row
locks serialize absent identity creation; matching product rows are also locked.
Stable source/external ID is preferred, with normalized canonical URL as fallback.
Only tracking parameters are removed. Titles never determine identity. Conflicting
ID/URL matches or origins flag `merge_conflict` with diagnostics and preserve both
identities. Discovery titles do not downgrade a completed detail title.

Missing values retain previous observations and produce diagnostics. First-seen time
is immutable; last-seen time advances. Failed/partial extraction cannot erase a
completed status. Memberships are many-to-many. Observation retries upsert
`(run, collection, product, page)`; missing page numbers use the job's 1-based page.
Snapshots upsert `(product, run, context_key)` and preserve history across runs.
Capture times come from the adapter's FetchResult timestamps. Currency/market/variant
context keys always use the frozen contract helper.

Evidence UUIDs are persisted unchanged before dependent records, with provenance and
JSON reference checks. Excerpts obey the configured limit, capped at 2,000 characters.
Physical values lacking field evidence are omitted with diagnostics. Variants prefer
external IDs, then deterministic observed options, then the adapter's stable key when
options are absent. Images are metadata-only; adapter-provided storage references are
not trusted. Image download counts therefore remain zero.

Personalization versions increase only when observed content changes; evidence UUID
changes alone do not create versions. Partial/failed observations preserve previous
known values. The frozen personalization-only return type has no EvidenceItem list:
such schemas must reference already persisted product evidence or leave references
empty; dangling references fail validation. Detail results can carry new evidence and
personalization together in the same transaction.

Raw pages use content-addressed ObjectStore keys and SHA256, with source retention and
capture time. Fixture raw storage is permitted, still honoring `raw_days=0`. Live raw
storage requires current raw permission and an explicit retention duration. Headers,
cookies and credentials are never copied into raw-document metadata. Object writes
precede DB commit; an interrupted job can leave an unreferenced content-addressed blob,
which can be garbage-collected separately without affecting relational history.

## Queue and worker

Higher integer priority runs first, followed by `available_at` and UUID. Discovery
priority is 10; detail and personalization default to 0. Source locks and
`FOR UPDATE SKIP LOCKED` coordinate claimers. Leases, owner-checked heartbeats,
expired-lease recovery, and attempt limits are implemented. Default concurrency is
one per source; multiple worker processes may use `CRAWL_DEFAULT_CONCURRENCY` to
increase it. The worker drains serially within each process.

Timeouts, network errors, 429 and 5xx retry with bounded exponential backoff and
jitter (2.5–5 seconds initially, 300-second normal cap). A valid Retry-After delay
can exceed the normal cap and is honored. 401/403/CAPTCHA/policy denials block the
run and pending source work. 404 records an unavailable/stale diagnostic and keeps
history. Parse failures roll back the result transaction and record a failed job.

HttpFetcher receives a provider that reloads source and run state in a fresh DB
transaction for every request and redirect. Cancellation/revocation stops subsequent
requests while safe in-flight persistence may finish. Policy is checked again before
raw storage. SIGINT/SIGTERM stop claims and subsequent fetches safely.

Live request reservations and pacing use small operational ObjectStore records under
`jobs/budget/` and `jobs/pacing/`, serialized by the source DB lock. These records
contain only counts/times, independently of raw-source retention permission. All
workers for the same DB must share the same ObjectStore. Each source's allowed hosts
share one conservative pacing envelope, including redirects. Reservations survive
worker restarts and can be consumed by a crash before an HTTP request is sent; they
are never refunded automatically. Invalid accounting fails closed.

`max_pages` limits discovery pages per collection, including its initial page. Every
selected seed collection receives a page-one job; seed count is independent of this
pagination budget. `max_products` remains a run-wide cap on unique discovered products.
Page counts are scoped to the run and normalized collection URL, so one collection
cannot consume another's page budget.

Visited cursors start with the normalized collection URL. URL cursors are normalized
with the same canonical helper (including tracking removal and query ordering) before
comparison and follow-up enqueue; opaque adapter tokens retain their exact value.
Loops back to page one or any previously visited page stop before another fetch.
Repeated cursors, no next page, and exhausted page/product budgets are normal stop
conditions: jobs succeed with `last_error=None` and a structured `discovery_stopped`
log containing `stop_reason` (`cursor_loop`, `no_next_page`, or `budget_exhausted`)
and the exhausted budget, when applicable. Genuine extraction diagnostics and identity
conflicts still make jobs partial.

Counters reflect actual observation insertions and current job states:
`discovered` counts discovery observations, `deduped` counts those resolving an
existing identity, `extracted` counts succeeded/partial detail jobs. Job state counts
are refreshed transactionally and do not grow on retry. Runs finish succeeded,
partial, failed, blocked or canceled according to their actual jobs.

## Local commands and validation

Run backend commands from `backend/`, using the coordinator's existing PostgreSQL;
do not start another Compose stack in a parallel worker.

```powershell
uv sync --extra dev
$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_w1b'
uv run pytest -q
uv run ruff check .
uv run mypy app
uv run python -m app.cli seed
uv run python -m app.cli run-fixture --fixture-set pawfecthouse --levels discovery,detail --max-products 20
uv run python -m app.cli retry-job <job-uuid>
uv run python -m app.cli cancel-run <run-uuid>
uv run python -m app.jobs.worker --once
```

The Pawfect fixture command requires W1A's fixture set and adapter registration by
the integration owner. `--source-domain` can select another registered source for
fixture CLI runs. `--once` drains ready work and exits; future-dated retries remain
scheduled for a continuously running worker or a later drain. The CLI prints actual
run status, origin and counters, and exits nonzero on failed/blocked runs.

Tests exercise repository identity/conflicts/null merges/history/evidence/variants/
physical validation/personalization/retention, concurrent PostgreSQL claims,
lease recovery, Retry-After/backoff, counters, cancellation, 404 history, parse
rollback, limits/cursor loops, worker heartbeat, live pending policy, mid-fetch
revocation, durable budgets, public service errors and the tiny fixture CLI.
No schema/model/base/migration changes or dependencies were needed. Cross-origin
identity conflicts require explicit operator resolution under the frozen unique keys;
fixture and live products are never silently conflated. Authorized live acceptance
remains unverified and outside this task.

## Delivery evidence

Final validation ran from `backend/` with
`TEST_DATABASE_URL=postgresql+psycopg://pod:pod@localhost:5432/pod_test_w1b`:

| Exact command | Result |
| --- | --- |
| `uv sync --extra dev` | Installed the existing locked dependencies successfully; no dependency changes |
| `uv run pytest -q` | 146 passed; one existing Starlette/httpx deprecation warning |
| `uv run ruff check .` | All checks passed |
| `uv run mypy app` | Success across 38 source files |
| `uv run python -m app.cli --help` | Exit 0; seed/run-fixture/retry-job/cancel-run exposed |
| `uv run python -m app.jobs.worker --help` | Exit 0; --once exposed |
| `git diff --check` | Clean |

Earlier focused runs used `uv run pytest tests/integration/pipeline tests/integration/jobs -q`;
iteration failures were fixed before the final full-suite run. Formatting used
`uv run ruff format app/cli.py app/crawlers/pipeline app/jobs app/repositories tests/fakes tests/integration/pipeline tests/integration/jobs`.

Changed paths: `backend/app/crawlers/pipeline/`, `backend/app/jobs/`,
`backend/app/repositories/`, `backend/app/cli.py`, `backend/tests/fakes/`,
`backend/tests/integration/pipeline/`, `backend/tests/integration/jobs/`, and this
module document. No task scope is left unfinished; integration must register W1A's
adapter and provide its fixture set, and authorized live acceptance remains pending.

Coordinator review fixes: every configured/selected seed now runs with its own page
budget; normalized loops back to the initial page are detected; normal pagination and
budget stops succeed and log non-error reasons. Added seven regression cases covering
five configured/selected collections with independent two-page budgets, normalized
first/current-page loops, no-next-page completion, the run-wide product cap, and genuine
diagnostics remaining partial. The focused command `uv run pytest tests/integration/jobs -q`
passed 32 tests; full-suite and static-check results above include these fixes.
