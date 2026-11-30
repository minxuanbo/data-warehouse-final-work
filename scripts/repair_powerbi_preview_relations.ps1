param(
    [Parameter(Mandatory=$true)][int]$Port,
    [Parameter(Mandatory=$true)][string]$DefinitionPath,
    [Parameter(Mandatory=$true)][string]$OutputPath,
    [int]$ApprovedMainRelease=0,
    [string]$DesktopBin='C:\Program Files\Microsoft Power BI Desktop\bin'
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$localRoot=[IO.Path]::GetFullPath((Join-Path $root '.local'))+[IO.Path]::DirectorySeparatorChar
$resolved=[IO.Path]::GetFullPath($DefinitionPath)
$mainRepair=$ApprovedMainRelease -gt 0
if ($mainRepair) {
    $selection=Get-Content -LiteralPath (Join-Path $root 'dashboards/powerbi/release_selection.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($selection.release_id -ne $ApprovedMainRelease -or $selection.database -ne 'recruitment_dw_dev_expansion_v1') { throw 'Approved main release does not match current report selection' }
} elseif (-not $resolved.StartsWith($localRoot,[StringComparison]::OrdinalIgnoreCase)) { throw 'Only .local preview definitions are allowed without an explicitly approved main release' }
$definition=Get-Content -LiteralPath $resolved -Raw -Encoding UTF8 | ConvertFrom-Json
if (@($definition.model.relationships | Where-Object { $_.name -notlike 'DW_*' }).Count -or @($definition.model.relationships).Count -ne 17) { throw 'Expected exactly 17 explicit DW relationships in the pre-refresh contract' }
$expressions=@($definition.model.tables | ForEach-Object { $_.partitions[0].source.expression -join "`n" })
$databasePattern=if ($mainRepair) {'database='+[regex]::Escape($selection.database)+';'} else {'database=recruitment_dw_dev_repro_'}
if (@($expressions | Where-Object { $_ -notmatch $databasePattern }).Count) { throw 'All queries must use the selected preview or approved main database' }
if ($mainRepair) {
    $snapshot=$definition.model.tables | Where-Object name -eq 'SnapshotJobs'
    if (($snapshot.partitions[0].source.expression -join "`n") -notmatch ('release_id='+$ApprovedMainRelease+'\b')) { throw 'Expected definition does not pin the approved main release' }
}
[Reflection.Assembly]::LoadFrom((Join-Path $DesktopBin 'Microsoft.PowerBI.Tabular.dll')) | Out-Null
$server=New-Object Microsoft.AnalysisServices.Tabular.Server
$server.Connect("localhost:$Port")
try {
    $models=@($server.Databases | Where-Object { $_.Model.Tables.Contains('Jobs') -and $_.Model.Tables.Contains('Builds') })
    if ($models.Count -ne 1) { throw 'Expected one Recruitment preview model' }
    $model=$models[0].Model
    foreach($t in $definition.model.tables) {
        $expected=$t.partitions[0].source.expression -join "`n"
        $actual=$model.Tables[$t.name].Partitions[0].Source.Expression
        if ($expected.Replace("`r`n","`n") -cne $actual.Replace("`r`n","`n")) { throw "Unexpected loaded query: $($t.name)" }
    }
    $expectedKeys=@($definition.model.relationships | ForEach-Object { "$($_.fromTable)|$($_.fromColumn)|$($_.toTable)|$($_.toColumn)" })
    $removed=@()
    foreach($relation in @($model.Relationships)) {
        $key="$($relation.FromTable.Name)|$($relation.FromColumn.Name)|$($relation.ToTable.Name)|$($relation.ToColumn.Name)"
        if ($expectedKeys -cnotcontains $key) {
            if ($relation.Name -notlike 'AutoDetected_*') { throw "Refusing unknown nonautomatic relation: $($relation.Name)" }
            $removed+=@{name=$relation.Name;key=$key;filter=$relation.CrossFilteringBehavior.ToString()}
        } elseif ($relation.CrossFilteringBehavior.ToString() -ne 'OneDirection') { throw 'Expected explicit relation was modified; inspect manually' }
    }
    $kept=@($model.Relationships | Where-Object { $_.Name -notin $removed.name })
    if ($kept.Count -ne $expectedKeys.Count) { throw 'Missing explicit relationships; inspect manually' }
    foreach($item in $removed) { $model.Relationships.Remove($item.name) }
    if ($removed.Count) { $model.SaveChanges() }
    $record=@{status='checked_explicit_relations';checked_at_utc=[DateTime]::UtcNow.ToString('o');definition=$resolved;removed=$removed;remaining=$model.Relationships.Count;main_report_target=$mainRepair;main_changed=($mainRepair -and $removed.Count -gt 0);approved_main_release=$ApprovedMainRelease}
    [IO.File]::WriteAllText([IO.Path]::GetFullPath($OutputPath),($record | ConvertTo-Json -Depth 8)+"`n",[Text.UTF8Encoding]::new($false))
    Write-Output "Selected report: removed $($removed.Count) automatic relations; kept $($model.Relationships.Count) explicit relations"
} finally { $server.Disconnect() }
