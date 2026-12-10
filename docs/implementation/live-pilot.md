# M6 Live Pilot — Status: Pending Credentials

Live pilot execution has not been run yet because live provider credentials and operator budget approval are pending.

## Prerequisites & Resume Steps

1. Start the stack with Muse host:
   ```powershell
   powershell -File .\scripts\podnexus.ps1 setup
   ```
2. Open `http://localhost:3000/setup`, enter:
   - Gemini API key + `AI_VISION_MODEL` / `AI_REASONING_MODEL`
   - Printify API token (`catalog.read`)
   - Complete Muse login (`Kết nối Muse`)
   - Approve live budget caps (`muse_max_per_run <= 4`, `muse_max_per_day`, `gemini_run_usd`, `gemini_daily_usd`, `gemini_max_call_usd`) and enable `Cho phép chạy live`.
3. Verify all live probes:
   ```powershell
   powershell -File .\scripts\podnexus.ps1 doctor --live
   ```
4. Launch the 1-idea live pilot:
   ```powershell
   powershell -File .\scripts\podnexus.ps1 run --profile pilot
   ```
5. If a run is blocked (e.g. `BLOCKED_MUSE_AUTH`, `BLOCKED_BUDGET`), resolve the blocker in `/setup` and resume:
   ```powershell
   powershell -File .\scripts\podnexus.ps1 resume --run-id <run-id>
   ```
