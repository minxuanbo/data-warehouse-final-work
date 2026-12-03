$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$taskName='RecruitmentDW-ReviewWarehouse-1315'
$task=Get-ScheduledTask -TaskName $taskName
if ($task.State -eq 'Running') {throw 'Processing task is running; wait before upgrading'}
$pythonExe=Join-Path $projectRoot '.venv-dbt\Scripts\pythonw.exe'
$oldArguments='-X utf8 -m scripts.daily_warehouse_v1'
$newArguments='-X utf8 -m scripts.daily_warehouse_v2'
if ($task.Actions.Execute -ne $pythonExe -or $task.Actions.WorkingDirectory -ne $projectRoot -or
    $task.Actions.Arguments -notin @($oldArguments,$newArguments)) {throw 'Unexpected processing action'}
if (@($task.Triggers).Count -ne 1 -or $task.Triggers[0].EndBoundary -ne '2026-12-10T23:59:59') {
    throw 'Unexpected processing cutoff; refusing schedule change'
}
$backup=Join-Path $projectRoot '.local\maintenance-20261202\processing_before_v2.xml'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $backup) | Out-Null
if (-not (Test-Path -LiteralPath $backup)) {Export-ScheduledTask -TaskName $taskName | Set-Content -LiteralPath $backup -Encoding UTF8}
$action=New-ScheduledTaskAction -Execute $pythonExe -Argument $newArguments -WorkingDirectory $projectRoot
Set-ScheduledTask -TaskName $taskName -Action $action | Out-Null
$updated=Get-ScheduledTask -TaskName $taskName
if ($updated.Actions.Arguments -ne $newArguments) {throw 'Processing upgrade not applied'}
$info=Get-ScheduledTaskInfo -TaskName $taskName
[PSCustomObject]@{TaskName=$taskName;State=[string]$updated.State;Arguments=$updated.Actions.Arguments;
    NextRunTime=$info.NextRunTime.ToString('o');EndBoundary=$updated.Triggers[0].EndBoundary;
    LogonType=[string]$updated.Principal.LogonType;AutomaticPublication=$false;AutomaticGitPush=$false} | ConvertTo-Json
