# Muse image generation (W6)

The `/images` page creates 1–4 images from text and an optional PNG/JPEG/WEBP
reference. It shows Muse connection status, opens Muse4AI's own login window,
allows account switching and switching to the bundled app, polls history and
provides authenticated thumbnails, full images and downloads. No application code
calls Muse's website or its private endpoints directly.

`start.ps1` builds `tools/muse4ai` if needed, starts/reuses the authenticated
Windows helper, then runs the existing Compose flow. `-Fresh` still resets Compose
volumes; `-NoMuse` skips Muse build/start. The helper runs independently of Compose;
stopping Compose leaves the helper and Muse4AI available for reuse. A helper
restarts safely using its DPAPI-protected bridge key. See the [bundle notes](../../tools/muse4ai/README.md)
and [helper notes](../../tools/muse-host/README.md) for ports, configuration and patches.

Backend settings are `MUSE_PROVIDER=host|mock`, `MUSE_HOST_URL` (default
`http://host.docker.internal:47830`), `MUSE_HOST_TOKEN_FILE` (default
`/run/muse-host/token`), and `MUSE_POLL_DEADLINE_SECONDS` (default 900). `mock` is
offline and creates deterministic PNGs, visibly labeled in the connection card.
Reference uploads verify MIME and image content, cap input at 20 MiB, 8192 pixels
per edge and 40 million pixels, then use the existing content-addressed object store.

Endpoints under `/api/v1`:

| Method | Path |
| --- | --- |
| GET | `/muse/status` |
| POST | `/muse/login`, `/muse/signout`, `/muse/use-bundled` |
| POST | `/image-generations` (multipart `prompt`, `repeat`, optional `reference`) |
| GET | `/image-generations` (limit/cursor), `/image-generations/{id}` |
| GET | `/image-generations/{id}/outputs/{n}` (authenticated stored bytes) |
| POST | `/image-generations/{id}/retry` (JSON `confirm_ambiguous`, default false) |

All routes require the existing application authentication; mutations require the
admin role, consistent with existing job mutations. Internal storage keys, helper
tokens and bridge keys are absent from generation responses.

Migration `6f0a6e13b401` adds `image_generations`; existing crawl models and contracts
are unchanged. The coordinator approved source-independent rows carrying
`job_type=generate_image`, queue state, availability and lease metadata, claimed
with PostgreSQL `FOR UPDATE SKIP LOCKED` by the **existing Worker process**. There
is no fabricated crawl run or source. Each drain iteration executes at most one
image tick before giving crawl work a turn. A tick performs reference upload and
submit, one job status request, or one asset download. Polls store `available_at`,
release their lease and return immediately; the regression test processes a crawl
job between two polls of the same generation. Successful job asset IDs are stored
in `muse_results`, and `poll_deadline_at` preserves the overall deadline across
ticks and restarts. Each downloaded output is persisted before yielding.

Before bridge submission the worker commits `submitting`; the Idempotency-Key is
the generation UUID. A timeout, reset, 5xx, conflict or malformed acceptance means
`ambiguous`, with no automatic resend. A recovered expired `submitting` lease also
becomes ambiguous unless job IDs were recorded, in which case the worker resumes
polling. Recorded jobs are never submitted again on recovery. Definite connection
failure before send can retry up to three times with backoff; poll/download
transient errors retry with bounded backoff. Login, quota and content refusals are
terminal errors. Polling has a persisted deadline. Outputs are copied to the object store.

Retry creates a new generation and UUID, retaining the original record as history.
Ambiguous retries require both an explicit UI confirmation and backend flag, since
they can create duplicate images and consume another generation allowance. Output
requests only read stored opaque keys; no upstream URL can be passed by a client.

Tests use MockProvider, HTTPX MockTransport, temporary object storage, fake bridge
servers and fake executable launchers. No live image generation is performed.
The real Windows sign-in/generation check and Docker-to-host acceptance are left
to the coordinator after merge; no claim of live provider validation is made.
