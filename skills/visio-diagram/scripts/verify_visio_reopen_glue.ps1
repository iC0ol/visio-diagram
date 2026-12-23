[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$VsdxPath,
    [Parameter(Mandatory = $true)][string]$GroupName,
    [Parameter(Mandatory = $true)][string]$ConnectorName,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [double]$MoveDeltaIn = 0.08
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function Get-CellValue {
    param([Parameter(Mandatory = $true)][object]$Shape, [Parameter(Mandatory = $true)][string]$CellName)
    return [double]$Shape.CellsU($CellName).ResultIU
}

function Set-CellValueInches {
    param([Parameter(Mandatory = $true)][object]$Shape, [Parameter(Mandatory = $true)][string]$CellName, [Parameter(Mandatory = $true)][double]$Value)
    $invariant = [System.Globalization.CultureInfo]::InvariantCulture
    $Shape.CellsU($CellName).FormulaU = $Value.ToString('0.000000', $invariant) + ' in'
}

$app = $null
$doc = $null
$page = $null
$group = $null
$connector = $null
$result = [ordered]@{
    status = 'error'
    vsdx_path = $null
    group_name = $GroupName
    connector_name = $ConnectorName
    move_delta_in = $MoveDeltaIn
    group_member_count = 0
    connector_one_d = $false
    connector_connect_count = 0
    begin_x_before_in = $null
    end_x_before_in = $null
    begin_x_after_in = $null
    end_x_after_in = $null
    moved_endpoint_delta_in = $null
    restored = $false
    glue_and_move_verified = $false
    error = $null
}

try {
    $resolvedPath = (Resolve-Path -LiteralPath $VsdxPath -ErrorAction Stop).Path
    $result.vsdx_path = $resolvedPath
    $outputDirectory = Split-Path -Parent $OutputPath
    if (-not [string]::IsNullOrWhiteSpace($outputDirectory)) {
        [void][System.IO.Directory]::CreateDirectory($outputDirectory)
    }

    $app = New-Object -ComObject Visio.Application
    $app.Visible = $false
    $doc = $app.Documents.Open($resolvedPath)
    $page = $doc.Pages.Item(1)
    $group = $page.Shapes.ItemU($GroupName)
    $connector = $page.Shapes.ItemU($ConnectorName)

    $result.group_member_count = [int]$group.Shapes.Count
    $result.connector_one_d = [bool]$connector.OneD
    $result.connector_connect_count = [int]$connector.Connects.Count
    $originalGroupPinX = Get-CellValue $group 'PinX'
    $originalGroupFormula = [string]$group.CellsU('PinX').FormulaU
    $result.begin_x_before_in = Get-CellValue $connector 'BeginX'
    $result.end_x_before_in = Get-CellValue $connector 'EndX'

    Set-CellValueInches $group 'PinX' ($originalGroupPinX + $MoveDeltaIn)
    $result.begin_x_after_in = Get-CellValue $connector 'BeginX'
    $result.end_x_after_in = Get-CellValue $connector 'EndX'
    $beginDelta = [Math]::Abs([double]$result.begin_x_after_in - [double]$result.begin_x_before_in)
    $endDelta = [Math]::Abs([double]$result.end_x_after_in - [double]$result.end_x_before_in)
    $result.moved_endpoint_delta_in = [Math]::Max($beginDelta, $endDelta)

    $group.CellsU('PinX').FormulaU = $originalGroupFormula
    $restoredGroupPinX = Get-CellValue $group 'PinX'
    $result.restored = [Math]::Abs($restoredGroupPinX - $originalGroupPinX) -lt 0.0001
    $result.glue_and_move_verified = (
        $result.group_member_count -gt 0 -and
        $result.connector_one_d -and
        $result.connector_connect_count -ge 2 -and
        [double]$result.moved_endpoint_delta_in -ge ($MoveDeltaIn * 0.75) -and
        $result.restored
    )
    if (-not $result.glue_and_move_verified) {
        throw 'Reopen/move/glue invariants did not all hold.'
    }
    $result.status = 'pass'
}
catch {
    $result.error = $_.Exception.Message
}
finally {
    if ($null -ne $doc) {
        try { $doc.Saved = $true; $doc.Close() } catch {}
    }
    if ($null -ne $app) {
        try { $app.Quit() } catch {}
    }
    foreach ($comObject in @($connector, $group, $page, $doc, $app)) {
        if ($null -ne $comObject -and [Runtime.InteropServices.Marshal]::IsComObject($comObject)) {
            try { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($comObject) } catch {}
        }
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}

$json = $result | ConvertTo-Json -Depth 8
[System.IO.File]::WriteAllText((Resolve-Path -LiteralPath (Split-Path -Parent $OutputPath)).Path + [System.IO.Path]::DirectorySeparatorChar + [System.IO.Path]::GetFileName($OutputPath), $json + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
$json
if ($result.status -ne 'pass') { exit 1 }
