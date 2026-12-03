$ErrorActionPreference = "Stop"
$Names = @("RelianceEdgeV2-OptionCollector","RelianceEdgeV2-DailyArchiveBackup","RelianceEdgeV2-ShadowScanner","RelianceEdgeV2-LiveMarketFeed")
foreach ($Name in $Names) {
    $Task = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($Task) {
        Stop-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $Name -Confirm:$false
        Write-Host "Removed $Name"
    } else {
        Write-Host "$Name not found"
    }
}
