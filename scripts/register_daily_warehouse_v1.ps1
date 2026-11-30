$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$taskName='RecruitmentDW-ReviewWarehouse-1315'
$pythonExe=Join-Path $projectRoot '.venv-dbt\Scripts\pythonw.exe'
$arguments='-X utf8 -m scripts.daily_warehouse_v1'
$identity=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$backupDir=Join-Path $projectRoot '.local\automation-20261130'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$existing=Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing -and ($existing.Actions.Execute -ne $pythonExe -or $existing.Actions.Arguments -ne $arguments)) {
    throw 'Existing processing task differs; refusing to overwrite'
}
$action=New-ScheduledTaskAction -Execute $pythonExe -Argument $arguments -WorkingDirectory $projectRoot
$trigger=New-ScheduledTaskTrigger -Daily -At '13:15'
$trigger.EndBoundary='2026-12-10T23:59:59'
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 100)
if ($existing) {Set-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings | Out-Null}
else {Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'User-authorized automated technical review and review-only warehouse candidate. Ends Dec10. No human labels, publication or Git push.' | Out-Null}

# Do not change collector/config files referenced by immutable source manifests.
$collectionName='RecruitmentDW-Collect-FourSources-1118'
$collection=Get-ScheduledTask -TaskName $collectionName
if ($collection.Actions.Arguments -ne '-X utf8 -m scripts.scheduled_collection_v3') {throw 'Unexpected collection task version'}
$collectionBackup=Join-Path $backupDir 'collection_before_end_boundary.xml'
if (-not (Test-Path -LiteralPath $collectionBackup)) {Export-ScheduledTask -TaskName $collectionName | Set-Content -LiteralPath $collectionBackup -Encoding UTF8}
$collectionTriggers=@($collection.Triggers)
foreach ($item in $collectionTriggers) {$item.EndBoundary='2026-12-10T23:59:59'}
Set-ScheduledTask -TaskName $collectionName -Trigger $collectionTriggers | Out-Null

# The old 22:30 task can otherwise republish the frozen Xiaomi source set.
$oldName='RecruitmentDW-AcceptedBatch-2230'
$old=Get-ScheduledTask -TaskName $oldName -ErrorAction SilentlyContinue
if ($old) {
    if ($old.State -eq 'Running') {throw 'Old processing task is running; wait before disabling'}
    if ($old.Actions.Execute -ne $pythonExe -or $old.Actions.Arguments -notlike '*scripts.run_pipeline*warehouse\pipeline.json*') {
        throw 'Unexpected old processing task action; refusing to disable'
    }
    $oldBackup=Join-Path $backupDir 'legacy_processing_before_disable.xml'
    if (-not (Test-Path -LiteralPath $oldBackup)) {Export-ScheduledTask -TaskName $oldName | Set-Content -LiteralPath $oldBackup -Encoding UTF8}
    Disable-ScheduledTask -TaskName $oldName | Out-Null
}
$records=foreach($name in @($collectionName,$taskName,$oldName)) {
    $task=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if($task) {$info=Get-ScheduledTaskInfo -TaskName $name
        [PSCustomObject]@{TaskName=$name;State=[string]$task.State;Arguments=$task.Actions.Arguments;
            NextRunTime=$info.NextRunTime.ToString('o');LastTaskResult=$info.LastTaskResult;
            EndBoundary=@($task.Triggers | ForEach-Object EndBoundary);LogonType=[string]$task.Principal.LogonType;RunLevel=[string]$task.Principal.RunLevel}}
}
$records | ConvertTo-Json -Depth 5
