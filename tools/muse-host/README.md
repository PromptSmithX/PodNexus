# Windows Muse host

Run `node tools/muse-host/muse-host.mjs` from the repository root, or use `start.ps1`.
This stdlib-only process listens on **127.0.0.1:47830**. `MUSE_HOST_PORT` changes the
listener; change backend `MUSE_HOST_URL` to the same port. `MUSE_BRIDGE_PORT` defaults
to 47821; the bundled bootstrap's loopback forward proxy uses 47822.

First start creates a random 32-byte bearer token in `data/muse-host/token`. Compose
mounts this directory read-only at `/run/muse-host` in API and worker. For native
backend development set `MUSE_HOST_URL=http://127.0.0.1:47830` and
`MUSE_HOST_TOKEN_FILE` to the absolute token-file path. The Muse bridge key is only
used by the host; its persisted copy is DPAPI CurrentUser ciphertext. PowerShell
receives secret input via stdin, and encryption failure has no plaintext fallback.

All requests require the host bearer token. Any `Origin` header is rejected. The
only routes are `GET /pod/status`, `POST /pod/{ensure,login,signout,use-bundled}`,
`GET /v1/status`, image-only `POST /v1/jobs`, raw-image `POST /v1/references`,
`GET /v1/jobs/{id}`, and `GET /v1/assets/{id}/content`. No arbitrary URLs,
redirects, videos, chat, cancellation, or other bridge operations are forwarded.
Reference and asset bytes are capped at 20 MiB; job JSON at 32 KiB; bridge JSON at
2 MiB. Connections have total deadlines. The host does not log request bodies,
prompts, keys, tokens or image bytes.

Run the offline tests with `node --test tools/muse-host/*.test.mjs`. They use fake
bridges and fake executable launchers; the Windows-only DPAPI test uses public test
data. No real Muse generation or login happens during tests.
