# Bundled Muse4AI

Source: https://github.com/andrew-babo/muse4ai (MIT), pinned in `UPSTREAM` to
`00b898bbb8c91d190d45d430205724454c232524`, version `2.1.0-beta.3`.
`git ls-remote` verified both HEAD and `refs/tags/v2.1.0-beta.3` at this SHA.
The sister project `<sister video project>` was used read-only as the integration reference.

Run `node tools/muse4ai/build.mjs` from the repository root with Git, Node 24/npm,
and Python 3 (`python` on Windows, `python3` elsewhere) on PATH. The script clones
the pin into `.work`, applies patches, installs locked dependencies without install
scripts, installs esbuild's platform binary, typechecks, tests, and packages the app.
The unpacked Windows package is copied to `dist/Muse4AI.exe`, together with its
runtime, upstream MIT license, third-party licenses and a `POD-BUILD.txt` receipt.
Keep the whole `dist` folder. `ensure.mjs` builds only when that executable is missing.
Both `.work` and `dist` are ignored; no upstream release installer is used or run.

Patch disposition relative to the video project's older `c661f83` pin:

| Patch | Decision |
| --- | --- |
| 0001 vm-state-unknown | Dropped. Upstream `shared/gateway/vmState.ts` now shares `vmConnectFirst` between the gateway and page driver, accepts UNKNOWN before wake, handles DISABLED, and has bounded wake retries; `wakePoll` is already 60 seconds. Reapplying the old shortcut would undo the newer state handling. |
| 0002 pod-bootstrap | Rebased onto the new startup layout. Enables local API, provisions account/proxy, writes a one-time API key, marks health `pod: true`, disables automatic upstream updates. Key name is **POD Market Intelligence**. |
| 0003 vault-decrypt-fail-soft | Dropped. Upstream has `SecretUnreadableError`, tracks unreadable entries, preserves ciphertext, and safely skips unreadable entries in `values()` during startup. Returning null as the old patch did would hide the distinction between missing and unreadable secrets. Our helper independently fails closed on DPAPI failure. |
| 0004 pod-signout | Rebased. Removes accounts through upstream account removal, creates a fresh account on the loopback proxy and opens Muse's own sign-in window. The shared bootstrap target explicitly sets API port 47821 before enabling it, including when a previous installation saved a different port. |
| 0005 cli-graceful-exit | Added after Windows Node 24 CLI tests reproduced a native `UV_HANDLE_CLOSING` assertion. Set `process.exitCode` and allow stream/socket cleanup instead of forcing exit from nested stream callbacks. |
| 0006 windows-python-test | Added to run the upstream ZIP interoperability test using `python` on Windows, where `python3` often resolves to an unavailable Store alias. The test is no longer filtered out by the build script. |

The upstream security review in the sister project concerns the historical pin and
is not a certification of this build. Only Muse4AI talks to Muse; the host helper
exposes an authenticated, image-only allowlist. Live sign-in and image generation
are reserved for the coordinator's post-merge acceptance check.
