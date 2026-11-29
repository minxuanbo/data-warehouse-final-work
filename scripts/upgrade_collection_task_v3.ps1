$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$taskName='RecruitmentDW-Collect-FourSources-1118'
$task=Get-ScheduledTask -TaskName $taskName
if ($task.State -eq 'Running') { throw 'Wait for the current collection run to finish before upgrading' }
$pythonExe=Join-Path $projectRoot '.venv-dbt\Scripts\pythonw.exe'
$oldArguments='-X utf8 -m scripts.scheduled_collection_v2'
$newArguments='-X utf8 -m scripts.scheduled_collection_v3'
if ($task.Actions.Execute -ne $pythonExe -or $task.Actions.WorkingDirectory -ne $projectRoot -or
    $task.Actions.Arguments -notin @($oldArguments,$newArguments)) {
    throw 'Unexpected task action; refusing to change another task'
}
$backup=Join-Path $projectRoot '.local\meituan-20261129\task_before_upgrade.xml'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $backup) | Out-Null
if (-not (Test-Path -LiteralPath $backup)) { Export-ScheduledTask -TaskName $taskName | Set-Content -LiteralPath $backup -Encoding UTF8 }
$action=New-ScheduledTaskAction -Execute $pythonExe -Argument $newArguments -WorkingDirectory $projectRoot
Set-ScheduledTask -TaskName $taskName -Action $action | Out-Null
$updated=Get-ScheduledTask -TaskName $taskName
$info=Get-ScheduledTaskInfo -TaskName $taskName
if ($updated.Actions.Arguments -ne $newArguments) { throw 'Task upgrade was not applied' }
[PSCustomObject]@{TaskName=$taskName;State=[string]$updated.State;Arguments=$updated.Actions.Arguments;
    NextRunTime=$info.NextRunTime.ToString('o');LogonType=[string]$updated.Principal.LogonType;
    RunLevel=[string]$updated.Principal.RunLevel;MultipleInstances=[string]$updated.Settings.MultipleInstances;
    ExpectedSources=4;SourceSetVersion='expansion-meituan-v1';HeldSources=@();NetworkProbeAgainstBlockedSource=0} | ConvertTo-Json
