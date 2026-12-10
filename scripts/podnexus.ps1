# Run from any working directory. No command removes data or volumes.
$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $RepoRoot
$Docker = if ($env:PODNEXUS_DOCKER) { $env:PODNEXUS_DOCKER } else { 'docker' }
$Project = if ($env:PODNEXUS_PROJECT) { $env:PODNEXUS_PROJECT } else { 'pod-final' }
$CliArgs = @($args)
if ($CliArgs.Count -eq 0 -or $CliArgs[0] -in @('--help', '-h', 'help')) {
    Write-Output 'podnexus setup [-NoMuse] | doctor [--live] [--json] | run --profile offline|pilot|daily [--detach] [--json] [--timeout N] | status [--run-id ID] [--json] | resume --run-id ID [--detach] [--json] | export --idea-id ID [--out PATH] | logs | stop'
    exit 0
}
$Command = $CliArgs[0]
$Forward = @($CliArgs | Select-Object -Skip 1)
function Invoke-Docker {
    & $Docker @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
function Read-EnvValue($Key, $Default) {
    $EnvVal = [Environment]::GetEnvironmentVariable($Key)
    if ($EnvVal) { return $EnvVal.Trim().Trim('"').Trim("'") }
    $Line = Get-Content -LiteralPath '.env' | Where-Object { $_ -match "^$Key=" } | Select-Object -Last 1
    if ($Line) { return ($Line -split '=', 2)[1].Trim().Trim('"').Trim("'") }
    return $Default
}
function Wait-Url($Url) {
    for ($i = 0; $i -lt 90; $i++) {
        try { Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3 | Out-Null; return } catch { Start-Sleep -Seconds 2 }
    }
    Write-Output "Qua thoi gian cho $Url. Kiem tra podnexus logs."
    exit 4
}
try {
    switch ($Command) {
        'setup' {
            if (@($Forward | Where-Object { $_ -notin @('-NoMuse', '--no-muse') }).Count) { Write-Output 'Tham so setup khong hop le.'; exit 4 }
            & $Docker info *> $null
            if ($LASTEXITCODE -ne 0) { Write-Output 'Docker Desktop chua chay. Hay mo Docker Desktop va thu lai.'; exit 4 }
            if (-not (Test-Path -LiteralPath '.env')) {
                $Template = [IO.File]::ReadAllText((Join-Path $RepoRoot '.env.example'))
                $Template = $Template -replace '(?m)^POSTGRES_HOST_PORT=.*$', 'POSTGRES_HOST_PORT=55432'
                [IO.File]::WriteAllText((Join-Path $RepoRoot '.env'), $Template, [Text.UTF8Encoding]::new($false))
            }
            if (-not (Select-String -LiteralPath '.env' -Pattern '^POSTGRES_HOST_PORT=' -Quiet)) {
                Add-Content -LiteralPath '.env' -Value "`nPOSTGRES_HOST_PORT=55432" -Encoding UTF8
            }
            New-Item -ItemType Directory -Force -Path 'data/secrets' | Out-Null
            $SecretPath = Join-Path $RepoRoot 'data/secrets/podnexus.env'
            if (-not (Test-Path -LiteralPath $SecretPath)) { [IO.File]::WriteAllText($SecretPath, '') }
            $Identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
            & icacls (Join-Path $RepoRoot 'data/secrets') '/inheritance:r' '/grant:r' "${Identity}:(OI)(CI)F" *> $null
            if ($LASTEXITCODE -ne 0) { Write-Output 'Khong the gioi han quyen thu muc bi mat.'; exit 4 }
            & icacls $SecretPath '/inheritance:r' '/grant:r' "${Identity}:(F)" *> $null
            if ($LASTEXITCODE -ne 0) { Write-Output 'Khong the gioi han quyen tep bi mat.'; exit 4 }
            foreach ($Entry in @(@('db', 5432, (Read-EnvValue 'POSTGRES_HOST_PORT' '55432')), @('api', 8000, (Read-EnvValue 'API_HOST_PORT' '8000')), @('frontend', 3000, (Read-EnvValue 'FRONTEND_HOST_PORT' '3000')))) {
                $Listening = Get-NetTCPConnection -State Listen -LocalPort ([int]$Entry[2]) -ErrorAction SilentlyContinue
                if ($Listening) {
                    $Published = & $Docker compose -p $Project port $Entry[0] $Entry[1] 2>$null
                    if ($LASTEXITCODE -ne 0 -or -not $Published) { Write-Output "Cong $($Entry[2]) dang duoc su dung. Kiem tra .env."; exit 4 }
                }
            }
            if (-not ($Forward -contains '-NoMuse' -or $Forward -contains '--no-muse')) {
                & (Join-Path $PSScriptRoot 'start-muse.ps1')
                if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            }
            Invoke-Docker compose -p $Project up --build -d
            $ApiPort = Read-EnvValue 'API_HOST_PORT' '8000'
            $UiPort = Read-EnvValue 'FRONTEND_HOST_PORT' '3000'
            $Ui = Read-EnvValue 'PUBLIC_UI_URL' "http://localhost:$UiPort"
            Wait-Url "http://localhost:$ApiPort/api/v1/health"
            Wait-Url $Ui
            Invoke-Docker compose -p $Project exec -T api python -m app.cli seed-offline
            Write-Output "San sang: $Ui/setup"
        }
        'logs' { Invoke-Docker compose -p $Project logs --tail 200 api worker }
        'stop' { Invoke-Docker compose -p $Project stop }
        { $_ -in @('doctor', 'run', 'status', 'resume', 'export') } {
            Invoke-Docker compose -p $Project exec -T api python -m app.cli $Command @Forward
        }
        default { Write-Output 'Lenh khong hop le. Dung podnexus --help.'; exit 4 }
    }
    exit 0
} catch { Write-Output 'Khong the thuc hien lenh. Kiem tra Docker, quyen tep va podnexus logs.'; exit 4 }
