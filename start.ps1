# POD Intelligence Studio / PodNexus - one command start (wraps scripts/podnexus.ps1 setup).
# Usage:  .\start.ps1           (keep existing data)
#         .\start.ps1 -Fresh    (explicitly wipe database/object volumes first)
#         .\start.ps1 -NoMuse   (do not start the Muse host helper)
param([switch]$Fresh, [switch]$NoMuse)
$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot

# Owner decision: live crawling is on by default; an existing CRAWL_LIVE_ENABLED value is kept
# so it can be switched off (e.g. while a site rate-limits).
if (-not (Test-Path .env)) {
    $template = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '.env.example'))
    $template = $template -replace '(?m)^POSTGRES_HOST_PORT=.*$', 'POSTGRES_HOST_PORT=55432'
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot '.env'), $template, [Text.UTF8Encoding]::new($false))
}
$lines = [System.Collections.Generic.List[string]](Get-Content .env)
if (-not ($lines | Where-Object { $_ -match '^CRAWL_LIVE_ENABLED=' })) { $lines.Add('CRAWL_LIVE_ENABLED=true') }
if (-not ($lines | Where-Object { $_ -match '^POSTGRES_HOST_PORT=' })) { $lines.Add('POSTGRES_HOST_PORT=55432') }
[IO.File]::WriteAllLines((Join-Path $PSScriptRoot '.env'), $lines, [Text.UTF8Encoding]::new($false))

if ($Fresh) {
    Write-Host "==> Xoa du lieu cu (-Fresh): database va object storage" -ForegroundColor Yellow
    docker compose -p pod-final down -v
}
$forward = @('setup')
if ($NoMuse) { $forward += '-NoMuse' }
& (Join-Path $PSScriptRoot 'scripts/podnexus.ps1') @forward
exit $LASTEXITCODE
