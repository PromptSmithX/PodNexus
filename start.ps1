# Compatibility entry point; setup always preserves existing data.
param([switch]$NoMuse, [switch]$Fresh)
if ($Fresh) { Write-Output '-Fresh is no longer supported. Setup preserves all data.'; exit 4 }
$Forward = @('setup')
if ($NoMuse) { $Forward += '-NoMuse' }
& (Join-Path $PSScriptRoot 'scripts/podnexus.ps1') @Forward
exit $LASTEXITCODE
