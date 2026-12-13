param(
    [Parameter(Mandatory)][int]$DesktopProcessId,
    [Parameter(Mandatory)][string]$DesktopBin,
    [switch]$Refresh
)
$ErrorActionPreference = 'Stop'
if ((Get-Process -Id $DesktopProcessId).ProcessName -ne 'PBIDesktop') {
    throw 'The target process must be Power BI Desktop.'
}
foreach ($name in @(
    'Microsoft.AnalysisServices.Server.Core.dll',
    'Microsoft.AnalysisServices.Server.Tabular.Json.dll',
    'Microsoft.AnalysisServices.Server.Tabular.dll'
)) {
    [void][Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath (Join-Path $DesktopBin $name)).Path)
}
$timer = [Diagnostics.Stopwatch]::StartNew()
$tabular = $null
$catalog = $null
do {
    $engine = Get-CimInstance Win32_Process -Filter "Name='msmdsrv.exe' AND ParentProcessId=$DesktopProcessId"
    if ($engine) {
        $listener = Get-NetTCPConnection -OwningProcess $engine.ProcessId -State Listen -ErrorAction SilentlyContinue |
            Where-Object LocalAddress -eq '127.0.0.1' | Select-Object -First 1
        if ($listener) {
            $endpoint = "localhost:$($listener.LocalPort)"
            $candidate = [Microsoft.AnalysisServices.Tabular.Server]::new()
            try {
                $candidate.Connect("Data Source=$endpoint;Connect Timeout=3")
                $model = if ($candidate.Databases.Count -eq 1) { $candidate.Databases[0].Model }
                if ($model -and $model.Tables.Contains('_Measures') -and $model.Tables.Contains('dim_snapshot')) {
                    $tabular = $candidate
                    $catalog = $candidate.Databases[0]
                }
            } catch {
                # Desktop may still be opening its Power BI Project.
            } finally {
                if (-not $tabular -and $candidate.Connected) { $candidate.Disconnect() }
            }
        }
    }
    if (-not $catalog) { Start-Sleep -Milliseconds 750 }
} until ($catalog -or $timer.Elapsed.TotalSeconds -ge 45)
if (-not $catalog) { throw 'The local Procurement model did not become ready in Power BI Desktop.' }
try {
    if ($Refresh) {
        $catalog.Model.RequestRefresh([Microsoft.AnalysisServices.Tabular.RefreshType]::Full)
        [void]$catalog.Model.SaveChanges()
    }
    [pscustomobject]@{
        server = $endpoint
        catalog = $catalog.Name
        tables = $catalog.Model.Tables.Count
        measures = $catalog.Model.Tables['_Measures'].Measures.Count
        relationships = $catalog.Model.Relationships.Count
        refreshed = [bool]$Refresh
    } | ConvertTo-Json
} finally {
    $tabular.Disconnect()
}
