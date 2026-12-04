# Creates (or replaces) a daily Windows scheduled task that runs run_ingestion.ps1.
# Usage:  powershell -ExecutionPolicy Bypass -File ml\scripts\install_schedule.ps1 [-Time 07:00]
# Remove with uninstall_schedule.ps1. The task runs as the current user, while logged on.
# If the computer is off at the scheduled time, the run starts as soon as possible afterwards.

param([string]$Time = '07:00')

$ErrorActionPreference = 'Stop'
$taskPath = '\SmartCompliance\'
$taskName = 'RegulationIngestion'
$script = Join-Path $PSScriptRoot 'run_ingestion.ps1'

# Passing the path as a task argument (not through schtasks) keeps spaces in folder names working.
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
# Windows' default is to hold tasks while a laptop runs on battery; the run is light, so allow it,
# otherwise an unplugged laptop would silently never update.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskPath $taskPath -TaskName $taskName -Action $action -Trigger $trigger `
    -Settings $settings -Description 'Collects new and amended regulations for the Smart Compliance Assistant.' `
    -Force | Out-Null

$logs = Join-Path (Split-Path -Parent $PSScriptRoot) 'logs'
Write-Output "Scheduled $taskPath$taskName daily at $Time."
Write-Output "Logs: $logs"
Write-Output "Run it now with: Start-ScheduledTask -TaskPath '$taskPath' -TaskName '$taskName'"
