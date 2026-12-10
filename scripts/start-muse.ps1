$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $RepoRoot
function Write-Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }
    if (-not (Get-Command node -ErrorAction SilentlyContinue) -or -not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Host "Muse4AI can Node.js 24 va npm. Cai Node.js hoac dung .\start.ps1 -NoMuse." -ForegroundColor Red
        exit 1
    }
    if (-not (Test-Path tools/muse4ai/dist/Muse4AI.exe)) {
        Write-Step "Build Muse4AI tu ma nguon da ghim (lan dau co the mat vai phut)"
        node tools/muse4ai/build.mjs
        if ($LASTEXITCODE -ne 0) { Write-Host "Build Muse4AI that bai. Xem loi phia tren." -ForegroundColor Red; exit 1 }
    }
    # Reuse only our authenticated helper. The token is never put in a command line.
    $helperReady = $false
    $helperPort = if ($env:MUSE_HOST_PORT) { $env:MUSE_HOST_PORT } else { "47830" }
    $helperUrl = "http://127.0.0.1:$helperPort/pod/status"
    if (Test-Path data/muse-host/token) {
        try {
            $headers = @{ Authorization = "Bearer $((Get-Content -Raw data/muse-host/token).Trim())" }
            Invoke-RestMethod -Uri $helperUrl -Headers $headers -TimeoutSec 5 | Out-Null
            $helperReady = $true
        } catch { }
    }
    if (-not $helperReady) {
        Write-Step "Khoi dong Muse host"
        Start-Process -FilePath (Get-Command node).Source -ArgumentList ('"' + (Join-Path $RepoRoot 'tools/muse-host/muse-host.mjs') + '"') -WorkingDirectory $RepoRoot -WindowStyle Hidden
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 500
            if (Test-Path data/muse-host/token) {
                try {
                    $headers = @{ Authorization = "Bearer $((Get-Content -Raw data/muse-host/token).Trim())" }
                    Invoke-RestMethod -Uri $helperUrl -Headers $headers -TimeoutSec 2 | Out-Null
                    $helperReady = $true
                    break
                } catch { }
            }
        }
        if (-not $helperReady) { Write-Host "Muse host khong khoi dong duoc; kiem tra cong $helperPort." -ForegroundColor Red; exit 1 }
    }
exit 0
