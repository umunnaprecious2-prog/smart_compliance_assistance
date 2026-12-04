# Runs every ingestion source once and appends the output to ml\logs\ingestion-YYYY-MM-DD.log.
# Used by the daily scheduled task (see install_schedule.ps1); can also be run by hand.
# The app must be running (npm start); if it is not, the run stops and says so in the log.

$ErrorActionPreference = 'Continue'
$ml = Split-Path -Parent $PSScriptRoot
$python = Join-Path $ml '.venv\Scripts\python.exe'
$logs = Join-Path $ml 'logs'
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs ('ingestion-{0}.log' -f (Get-Date -Format 'yyyy-MM-dd'))

Set-Location $ml
"=== Run started $(Get-Date -Format s) ===" | Add-Content -Encoding utf8 $log
& $python -m ingestion run-all 2>&1 | ForEach-Object { "$_" } | Add-Content -Encoding utf8 $log
$code = $LASTEXITCODE
"=== Run finished $(Get-Date -Format s), exit code $code (0 = ok, 1 = some items failed, 2 = app not running) ===" | Add-Content -Encoding utf8 $log

# Keep 30 days of logs.
Get-ChildItem $logs -Filter 'ingestion-*.log' |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
    Remove-Item -ErrorAction SilentlyContinue

exit $code
