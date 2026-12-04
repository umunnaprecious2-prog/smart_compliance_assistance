# Removes the daily ingestion task created by install_schedule.ps1.
Unregister-ScheduledTask -TaskPath '\SmartCompliance\' -TaskName 'RegulationIngestion' -Confirm:$false
Write-Output 'Removed the daily ingestion task.'
