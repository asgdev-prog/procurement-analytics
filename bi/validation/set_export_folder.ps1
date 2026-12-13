param(
    [Parameter(Mandatory)][string]$Server,
    [Parameter(Mandatory)][string]$Catalog,
    [Parameter(Mandatory)][string]$DesktopBin,
    [AllowEmptyString()][string]$Folder = ''
)
$ErrorActionPreference = 'Stop'
if ($Server -notmatch '^(localhost|127\.0\.0\.1):\d+$') { throw 'Use an isolated local Power BI Desktop model.' }
if ($Folder) {
    $Folder = (Resolve-Path -LiteralPath $Folder).Path
    if (-not (Test-Path -LiteralPath (Join-Path $Folder 'manifest.json'))) { throw 'A BI export manifest is required.' }
}
foreach ($name in @(
    'Microsoft.AnalysisServices.Server.Core.dll',
    'Microsoft.AnalysisServices.Server.Tabular.Json.dll',
    'Microsoft.AnalysisServices.Server.Tabular.dll'
)) {
    [void][Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath (Join-Path $DesktopBin $name)).Path)
}
$tom = [Microsoft.AnalysisServices.Tabular.Server]::new()
$tom.Connect("Data Source=$Server;Connect Timeout=10")
try {
    $model = $tom.Databases.FindByName($Catalog).Model
    if (-not $model.Tables.Contains('dim_snapshot') -or -not $model.Expressions.Contains('ExportFolder')) {
        throw 'Expected the Procurement semantic model.'
    }
    $mValue = '"' + $Folder.Replace('"', '""') + '" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=false]'
    $model.Expressions['ExportFolder'].Expression = $mValue
    [void]$model.SaveChanges()
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $model.RequestRefresh([Microsoft.AnalysisServices.Tabular.RefreshType]::Full)
    [void]$model.SaveChanges()
    $timer.Stop()
    [pscustomobject]@{mode=if ($Folder) {'csv'} else {'embedded'}; refresh_seconds=$timer.Elapsed.TotalSeconds} |
        ConvertTo-Json
} finally {
    $tom.Disconnect()
}
