# W6 validation and handoff

Branch: `PromptSmithX/w6-muse-images`. Worktree: `<worker worktree>`.

Implemented the pinned Muse4AI source bundle, Windows host helper, DPAPI bridge-key
storage, additive image-generation model/migration and durable Postgres queue,
worker integration, API/OpenAPI/types, Vietnamese `/images` UI, Compose/startup
wiring and documentation. Reference project `<sister video project>` was read only.
The coordinator explicitly approved shared additions and the source-independent
queue design; existing `CrawlJob.run_id` and crawl contracts were retained.

Patch decisions: **0001 dropped** (new shared upstream VM-state/wake handling),
**0002 ported** (bootstrap, local API, health marker, key name POD Market Intelligence),
**0003 dropped** (upstream typed unreadable-secret handling and safe startup traversal),
**0004 ported** (signout/account recreation/login window), **0005 added** (graceful
CLI exit fixes reproduced Windows Node native shutdown failures), **0006 added**
(use Windows `python` for the upstream ZIP verification test). Details and the
full SHA are in `tools/muse4ai/README.md` and `UPSTREAM`.

Final verification commands and results:

| Directory | Exact command | Result |
| --- | --- | --- |
| root | `git ls-remote https://github.com/andrew-babo/muse4ai.git HEAD refs/tags/v2.1.0-beta.3` | Both resolve to `00b898bbb8c91d190d45d430205724454c232524` |
| root | `node tools/muse4ai/build.mjs` | PASS: patches apply from fresh clone, upstream typecheck, **1256 tests passed**, 8 upstream conditional skips; renderer/main builds and Windows package produced |
| root | `node --test tools/muse-host/*.test.mjs` | **11 passed**, zero skips/failures, including real Windows DPAPI round trip using public test data |
| backend | `uv sync --extra dev` | PASS, lock includes python-multipart |
| backend | `uv run python -m app.scripts.export_openapi` | PASS, committed generated OpenAPI |
| frontend | `npm ci --no-audit --no-fund` | PASS |
| frontend | `npm run gen:api` | PASS, committed generated TypeScript |
| backend | `$env:TEST_DATABASE_URL='postgresql+psycopg://pod:pod@localhost:5432/pod_test_w6'; uv run pytest -q --tb=short` | **441 passed**, one existing Starlette/httpx deprecation warning |
| backend | `uv run ruff check .` | PASS |
| backend | `uv run mypy app` | PASS, 71 source files |
| backend | `$env:DATABASE_URL=$env:TEST_DATABASE_URL; uv run alembic check` | PASS, no new upgrade operations; test database only |
| frontend | `npm run lint` | PASS |
| frontend | `npm run typecheck` | PASS |
| frontend | `npm test` | **52 passed**, 8 files |
| frontend | `npm run build` | PASS, `/images` included |
| root | `docker compose config --quiet` | PASS |
| root | `$parseErrors=$null; [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PWD 'start.ps1'),[ref]$null,[ref]$parseErrors)` | PASS, no PowerShell parse errors |
| root | `git diff --check` | PASS |

The upstream conditional skips are its real tunnel/Caddy/Chromium integration
checks, Windows-inapplicable shell/POSIX permissions checks, and CLI test requiring
an installed development Electron runtime. No test is excluded by our build
script's default invocation; the ZIP test now executes on Windows. The Windows
package itself contains Electron. Its executable is `tools/muse4ai/dist/Muse4AI.exe`
(250831360 bytes), and `dist/POD-BUILD.txt` lists the exact pin and four applied
patches. Distribution files and `.work` remain ignored.

The first bundle build exposed Windows Node CLI shutdown failures (fixed by 0005).
Initial backend failures were the foundation's fixed endpoint/table counts, now
updated for the additive feature, and a corrected detached-session test assertion.
The final full suites above pass. Queue tests cover alternating image/crawl work,
ambiguous submit without automatic replay, expired submitting lease, recovery of
both running and submitting rows with recorded job IDs, login/quota/refusal errors,
stored outputs, request validation, pagination and mutation authorization.

Changed scopes: `tools/muse4ai/**`, `tools/muse-host/**`,
`backend/app/{imagegen,api/images.py,api/main.py,core/settings.py,jobs/worker.py,models/__init__.py,schemas/imagegen.py}`,
`backend/migrations/versions/6f0a6e13b401_image_generations.py`, backend tests,
`backend/{pyproject.toml,uv.lock,openapi.json}`, frontend `/images`, component,
API wrapper/types and tests, `.env.example`, `docker-compose.yml`, `start.ps1`,
README and W6 module/validation documents.

Not performed: live Muse sign-in, real image generation, or a full Compose startup
against the Windows helper. Per the task, the coordinator performs live acceptance
after merge; unit/integration tests have no external network calls. No upstream
release installer was downloaded/run, no Pawfect House requests were made, no
other worktree/database was modified, and nothing was merged or pushed.
