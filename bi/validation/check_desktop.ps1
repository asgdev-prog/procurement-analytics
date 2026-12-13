param(
    [Parameter(Mandatory)][string]$Server,
    [Parameter(Mandatory)][string]$Catalog,
    [Parameter(Mandatory)][string]$ClientAssembly,
    [Parameter(Mandatory)][string]$Targets,
    [Parameter(Mandatory)][string]$Output,
    [string]$MeasureSource,
    [string]$SmokeOutput
)
$ErrorActionPreference = 'Stop'
if ($Server -notmatch '^(localhost|127\.0\.0\.1):\d+$') { throw 'Use the local Power BI Desktop model.' }
[void][Reflection.Assembly]::LoadFrom((Resolve-Path -LiteralPath $ClientAssembly).Path)
$connection = [Microsoft.AnalysisServices.AdomdClient.AdomdConnection]::new(
    "Data Source=$Server;Initial Catalog=$Catalog;Connect Timeout=10"
)
$culture = [Globalization.CultureInfo]::InvariantCulture
$targetCases = Get-Content -Raw -Encoding utf8 -LiteralPath $Targets | ConvertFrom-Json
$results = [Collections.Generic.List[object]]::new()
try {
    $connection.Open()
    if ($MeasureSource -and $SmokeOutput) {
        $names = [regex]::Matches([IO.File]::ReadAllText((Resolve-Path $MeasureSource)),
            '(?m)^-- @measure (.*?) \|') | ForEach-Object { $_.Groups[1].Value }
        $smoke = [Collections.Generic.List[object]]::new()
        $probe = $connection.CreateCommand()
        try {
            foreach ($name in $names) {
                try {
                    $probe.CommandText = 'EVALUATE ROW ("result", [' + $name + '])'
                    $rowReader = $probe.ExecuteReader()
                    try {
                        if (-not $rowReader.Read()) { throw 'Expected a scalar row' }
                        [void]$rowReader.GetValue(0)
                    } finally { $rowReader.Dispose() }
                    $status = 'EXECUTED'
                    $issue = ''
                } catch {
                    $status = 'ERROR'
                    $issue = $_.Exception.GetBaseException().Message
                }
                $smoke.Add([pscustomobject]@{measure=$name;status=$status;issue=$issue})
            }
        } finally { $probe.Dispose() }
        $smoke | Export-Csv -Encoding utf8 -LiteralPath $SmokeOutput
        if ($smoke.status -contains 'ERROR') { throw 'At least one DAX measure did not execute' }
    }
    foreach ($case in $targetCases) {
        $command = $connection.CreateCommand()
        $command.CommandText = $case.dax
        $reader = $null
        try {
            $reader = $command.ExecuteReader()
            if (-not $reader.Read() -or $reader.FieldCount -ne $case.checks.Count) {
                throw 'Expected one data row with exactly the requested measures.'
            }
            for ($index = 0; $index -lt $case.checks.Count; $index++) {
                $check = $case.checks[$index]
                $expected = $check.expected
                $actual = if ($reader.IsDBNull($index)) { $null } else { $reader.GetValue($index) }
                $deviation = $null
                $status = 'FAIL'
                $expectedDecimal = [decimal]0
                $actualDecimal = [decimal]0
                if ($null -eq $expected) {
                    if ($null -eq $actual) { $status = 'PASS' }
                } elseif ($null -ne $actual) {
                    $expectedIsNumeric = [decimal]::TryParse([string]$expected, [Globalization.NumberStyles]::Float, $culture, [ref]$expectedDecimal)
                    $actualIsNumeric = [decimal]::TryParse([Convert]::ToString($actual, $culture), [Globalization.NumberStyles]::Float, $culture, [ref]$actualDecimal)
                    if ($expectedIsNumeric -and $actualIsNumeric) {
                        $deviation = [Math]::Abs($actualDecimal - $expectedDecimal)
                        $tolerance = [decimal]::Parse([string]$check.tolerance, [Globalization.NumberStyles]::Float, $culture)
                        if ($deviation -le $tolerance) { $status = 'PASS' }
                    } elseif ([string]$actual -ceq [string]$expected) {
                        $status = 'PASS'
                    }
                }
                $results.Add([pscustomobject]@{
                    scenario = $case.scenario
                    measure = $check.measure
                    sql_source = $check.sql_source
                    expected = if ($null -eq $expected) { 'BLANK' } else { [Convert]::ToString($expected, $culture) }
                    power_bi = if ($null -eq $actual) { 'BLANK' } else { [Convert]::ToString($actual, $culture) }
                    absolute_deviation = if ($null -ne $deviation) { $deviation.ToString($culture) }
                    tolerance = $check.tolerance
                    status = $status
                })
            }
        } finally {
            if ($reader) { $reader.Dispose() }
            $command.Dispose()
        }
    }
} finally {
    $connection.Dispose()
}
$results | Export-Csv -Encoding utf8 -LiteralPath $Output
$results | Group-Object status | Select-Object Name, Count | Format-Table
if ($results.status -contains 'FAIL') { exit 1 }
