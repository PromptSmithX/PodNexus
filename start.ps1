# POD Intelligence Studio - one command start.
# Usage:  .\start.ps1          (keep existing data)
#         .\start.ps1 -Fresh   (wipe database/object volumes first)
param([switch]$Fresh, [switch]$NoMuse)

# Docker writes progress to stderr; rely on $LASTEXITCODE instead of treating stderr as errors.
$ErrorActionPreference = "Continue"
$Project = "pod-final"
Set-Location -Path $PSScriptRoot

function Write-Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }

# 1. Docker must be running
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker Desktop chua chay. Hay mo Docker Desktop, doi no san sang roi chay lai .\start.ps1" -ForegroundColor Red
    exit 1
}

# 2. .env with live mode on and a DB port that does not clash with other Postgres
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$wanted = [ordered]@{ "CRAWL_LIVE_ENABLED" = "true"; "POSTGRES_HOST_PORT" = "55432" }
$lines = [System.Collections.Generic.List[string]](Get-Content .env)
foreach ($key in $wanted.Keys) {
    $line = "$key=$($wanted[$key])"
    $index = -1
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match "^$key=") { $index = $i } }
    if ($index -lt 0) { $lines.Add($line) }
    # An existing CRAWL_LIVE_ENABLED is kept, so live crawling can be switched off (e.g. while a site rate-limits).
    elseif ($key -ne "CRAWL_LIVE_ENABLED") { $lines[$index] = $line }
}
Set-Content -Path .env -Value $lines -Encoding ascii
$live = ($lines | Where-Object { $_ -match "^CRAWL_LIVE_ENABLED=" } | Select-Object -Last 1)
Write-Step ".env: $live, POSTGRES_HOST_PORT=55432"

# 3. Build and start the stack
if (-not $NoMuse) {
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
        Start-Process -FilePath (Get-Command node).Source -ArgumentList ('"' + (Join-Path $PSScriptRoot 'tools/muse-host/muse-host.mjs') + '"') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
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
}

if ($Fresh) {
    Write-Step "Xoa du lieu cu (-Fresh)"
    docker compose -p $Project down -v
}
Write-Step "Build va khoi dong (lan dau co the mat vai phut)"
docker compose -p $Project up --build -d
if ($LASTEXITCODE -ne 0) { Write-Host "docker compose up that bai" -ForegroundColor Red; exit 1 }

# 4. Wait for API and UI
function Wait-Url($url, $name) {
    Write-Host -NoNewline "    Cho $name "
    for ($i = 0; $i -lt 90; $i++) {
        try {
            Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5 | Out-Null
            Write-Host " san sang" -ForegroundColor Green
            return
        } catch { Write-Host -NoNewline "."; Start-Sleep -Seconds 2 }
    }
    Write-Host " qua thoi gian cho. Xem log: docker compose -p $Project logs $name" -ForegroundColor Red
    exit 1
}
Wait-Url "http://localhost:8000/api/v1/health" "api"
Wait-Url "http://localhost:3000" "frontend"

# 5. Seed source (idempotent; also adds missing hosts to an existing source)
Write-Step "Seed nguon pawfecthouse.com"
docker compose -p $Project exec -T api python -m app.cli seed
if ($LASTEXITCODE -ne 0) { Write-Host "seed that bai" -ForegroundColor Red; exit 1 }

# 6. Open the UI
Start-Process "http://localhost:3000/sources"
Write-Host ""
Write-Host "Xong! Trinh duyet da mo http://localhost:3000/sources" -ForegroundColor Green
Write-Host "  - Bam 'Chay live crawl' o nguon pawfecthouse.com de chay that"
Write-Host "  - Theo doi o trang Luot thu thap, ket qua o San pham thi truong"
Write-Host "  - Dung he thong: docker compose -p $Project down"
