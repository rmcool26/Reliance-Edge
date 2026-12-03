# Run once from PowerShell in C:\Reliance-Edge-V2.
# Creates separate weekday collector and daily backup tasks for V2 only.
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Collector = Join-Path $Root "scripts\collect_option_quotes_v2.py"
$Backup = Join-Path $Root "scripts\backup_option_archive_v2.py"
$Shadow = Join-Path $Root "scripts\run_v2_shadow.py"
$LiveFeed = Join-Path $Root "scripts\collect_v2_market_feed.py"

if (!(Test-Path $Python)) { throw "V2 Python environment not found: $Python" }
if (!(Test-Path $Collector)) { throw "V2 collector not found: $Collector" }
if (!(Test-Path $Backup)) { throw "V2 backup script not found: $Backup" }
if (!(Test-Path $Shadow)) { throw "V2 shadow scanner not found: $Shadow" }
if (!(Test-Path $LiveFeed)) { throw "V2 live feed collector not found: $LiveFeed" }

$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 8) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)

$CollectorAction = New-ScheduledTaskAction -Execute $Python -Argument ('"{0}" --interval 30' -f $Collector) -WorkingDirectory $Root
$CollectorTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "9:05AM"
Register-ScheduledTask -TaskName "RelianceEdgeV2-OptionCollector" -Action $CollectorAction -Trigger $CollectorTrigger -Settings $Settings -Principal $Principal -Description "Collect Upstox V2 option-chain snapshots during NSE stock derivatives regular session only." -Force | Out-Null

$BackupAction = New-ScheduledTaskAction -Execute $Python -Argument ('"{0}"' -f $Backup) -WorkingDirectory $Root
$BackupTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "4:00PM"
Register-ScheduledTask -TaskName "RelianceEdgeV2-DailyArchiveBackup" -Action $BackupAction -Trigger $BackupTrigger -Settings $Settings -Principal $Principal -Description "Export and back up the V2 daily option archive after the NSE stock derivatives session." -Force | Out-Null

$ShadowAction = New-ScheduledTaskAction -Execute $Python -Argument ('"{0}" --interval 30' -f $Shadow) -WorkingDirectory $Root
$ShadowTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "9:30AM"
Register-ScheduledTask -TaskName "RelianceEdgeV2-ShadowScanner" -Action $ShadowAction -Trigger $ShadowTrigger -Settings $Settings -Principal $Principal -Description "Run V2 five-stock live-signal analysis every 30 seconds; paper only, no broker orders." -Force | Out-Null

$LiveFeedAction = New-ScheduledTaskAction -Execute $Python -Argument ('"{0}"' -f $LiveFeed) -WorkingDirectory $Root
$LiveFeedTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "9:05AM"
Register-ScheduledTask -TaskName "RelianceEdgeV2-LiveMarketFeed" -Action $LiveFeedAction -Trigger $LiveFeedTrigger -Settings $Settings -Principal $Principal -Description "Collect V2 Upstox Market Data Feed V3 quotes for underlying, index and near-ATM options; no orders." -Force | Out-Null

Write-Host ""
Write-Host "Created V2 tasks:" -ForegroundColor Green
Get-ScheduledTask -TaskName "RelianceEdgeV2-OptionCollector","RelianceEdgeV2-DailyArchiveBackup","RelianceEdgeV2-ShadowScanner","RelianceEdgeV2-LiveMarketFeed" | Select-Object TaskName,State
Write-Host ""
Write-Host "Collector starts at 09:05 IST, waits until 09:15, collects until 15:45, and skips weekends/holidays."
Write-Host "Live Market Data Feed V3 starts at 09:05, waits for 09:15, and disconnects at 15:45." 
Write-Host "Live-signal scanner starts at 09:30, checks every 30 seconds, and stops after the 14:45 entry cutoff." 
Write-Host "Daily CSV.GZ + SQLite backup are produced after session close and again at 16:00."
Write-Host "Keep this Windows PC powered on and the same Windows user signed in."
