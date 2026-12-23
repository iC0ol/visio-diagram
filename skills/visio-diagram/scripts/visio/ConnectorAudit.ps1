function Invoke-ConnectorVisibilityAudit {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Validated,
        [Parameter(Mandatory = $true)][object[]]$ConnectorObjects,
        [AllowNull()][object]$QualityResult
    )

    if ($null -eq $QualityResult) {
        return $null
    }

    Add-QualityCheck $QualityResult 'connector-visibility'
    $audit = [ordered]@{
        status = 'pass'
        connector_count_expected = @($Validated.connectors).Count
        connector_count_rendered = @($ConnectorObjects).Count
        connector_count_1d = 0
        line_or_connector_count = 0
        expected_edges = @(@($Validated.connectors) | ForEach-Object {
                [ordered]@{
                    id = [string](Get-PropertyValue $_ 'id' "$(Get-PropertyValue $_ 'from')->$(Get-PropertyValue $_ 'to')")
                    from = [string](Get-PropertyValue $_ 'from' '')
                    to = [string](Get-PropertyValue $_ 'to' '')
                    from_port = Get-PropertyValue $_ 'from_cell' (Get-PropertyValue $_ 'from_side' 'auto')
                    to_port = Get-PropertyValue $_ 'to_cell' (Get-PropertyValue $_ 'to_side' 'auto')
                }
            })
        connectors = @()
        junctions = @()
        issues = @()
    }

    if ($audit.connector_count_expected -ne $audit.connector_count_rendered) {
        $issue = [ordered]@{
            code = 'connector-render-count'
            severity = 'critical'
            expected = $audit.connector_count_expected
            actual = $audit.connector_count_rendered
            message = 'Rendered connector count does not match the compiled connector list.'
        }
        $audit.issues = @($audit.issues + $issue)
        Add-QualityIssue $QualityResult $issue
    }

    $index = 0
    foreach ($connectorDefinition in @($Validated.connectors)) {
        $connectorId = [string](Get-PropertyValue $connectorDefinition 'id' "$(Get-PropertyValue $connectorDefinition 'from')->$(Get-PropertyValue $connectorDefinition 'to')#$index")
        $expectedNameU = 'connector_' + ($connectorId -replace '[^A-Za-z0-9_]', '_')
        $connector = @($ConnectorObjects | Where-Object {
                try { [string]$_.NameU -eq $expectedNameU } catch { $false }
            } | Select-Object -First 1)
        if ($connector.Count -eq 0 -and $index -lt @($ConnectorObjects).Count) {
            $connector = @($ConnectorObjects[$index]) | Where-Object { $null -ne $_ }
        }
        if ($connector.Count -gt 0) {
            $connector = $connector[0]
        }
        $record = [ordered]@{
            id = $connectorId
            from = [string](Get-PropertyValue $connectorDefinition 'from' '')
            to = [string](Get-PropertyValue $connectorDefinition 'to' '')
            expected_name_u = $expectedNameU
            name_u = $null
            one_d = $false
            shape_type = $null
            z_order = $null
            bounding_box = $null
            line_pattern = $null
            line_weight = $null
            begin_arrow = $null
            end_arrow = $null
            begin_x = $null
            begin_y = $null
            end_x = $null
            end_y = $null
            begin_glued = $false
            end_glued = $false
            from_connects = $null
            connects = $null
            route_style = $null
            con_fixed_code = $null
            begin_formula = $null
            end_formula = $null
            connect_records = @()
        }
        if ($null -eq $connector) {
            $issue = [ordered]@{
                code = 'connector-missing-rendered-shape'
                severity = 'critical'
                connector_id = $connectorId
                message = "Connector '$connectorId' has no rendered Visio shape."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
            $audit.connectors = @($audit.connectors + $record)
            $index++
            continue
        }

        try { [void]$connector.BringToFront() } catch {}
        try { $record.name_u = [string]$connector.NameU } catch {}
        try { $record.one_d = [bool]$connector.OneD } catch {}
        try { $record.shape_type = [int]$connector.Type } catch {}
        if ($record.one_d) {
            $audit.connector_count_1d++
        }
        else {
            $issue = [ordered]@{
                code = 'connector-not-native-1d'
                severity = 'critical'
                connector_id = $connectorId
                message = "Connector '$connectorId' is not a native 1-D Visio shape."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
        try { $record.z_order = [int]$connector.Index } catch {}
        try { $record.bounding_box = Get-VisioBoundingBox $connector 1 } catch {}
        $record.line_pattern = Get-CellResultSafe $connector 'LinePattern'
        $record.line_weight = Get-CellResultSafe $connector 'LineWeight'
        $record.begin_arrow = Get-CellResultSafe $connector 'BeginArrow'
        $record.end_arrow = Get-CellResultSafe $connector 'EndArrow'
        $record.begin_x = Get-CellResultSafe $connector 'BeginX'
        $record.begin_y = Get-CellResultSafe $connector 'BeginY'
        $record.end_x = Get-CellResultSafe $connector 'EndX'
        $record.end_y = Get-CellResultSafe $connector 'EndY'
        $record.route_style = Get-CellResultSafe $connector 'ShapeRouteStyle'
        $record.con_fixed_code = Get-CellResultSafe $connector 'ConFixedCode'
        try { $record.begin_formula = [string]$connector.CellsU('BeginX').FormulaU } catch {}
        try { $record.end_formula = [string]$connector.CellsU('EndX').FormulaU } catch {}
        try { $record.from_connects = [int]$connector.FromConnects.Count } catch {}
        try { $record.connects = [int]$connector.Connects.Count } catch {}
        $record.begin_glued = $false
        $record.end_glued = $false
        try {
            foreach ($connection in @($connector.Connects)) {
                $fromCell = ''
                $toCell = ''
                try { $fromCell = [string]$connection.FromCell.Name } catch {}
                try { $toCell = [string]$connection.ToCell.Name } catch {}
                if ([string]::IsNullOrWhiteSpace($fromCell)) {
                    try { $fromCell = [string]$connection.FromCell.NameU } catch {}
                }
                if ([string]::IsNullOrWhiteSpace($toCell)) {
                    try { $toCell = [string]$connection.ToCell.NameU } catch {}
                }
                $cellNames = "$fromCell $toCell"
                $toSheetName = $null
                try { $toSheetName = [string]$connection.ToSheet.NameU } catch {}
                $record.connect_records = @($record.connect_records + [ordered]@{
                    from_cell = $fromCell
                    to_cell = $toCell
                    to_sheet_name_u = $toSheetName
                })
                if ($cellNames -match '(?i)BeginX') { $record.begin_glued = $true }
                if ($cellNames -match '(?i)EndX') { $record.end_glued = $true }
            }
        }
        catch {
            $record.begin_glued = $false
            $record.end_glued = $false
        }
        if (-not $record.begin_glued -or -not $record.end_glued) {
            $issue = [ordered]@{
                code = 'connector-endpoint-not-glued'
                severity = 'critical'
                connector_id = $connectorId
                begin_glued = $record.begin_glued
                end_glued = $record.end_glued
                message = "Connector '$connectorId' does not expose independently glued BeginX and EndX connections."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }

        $endpointLength = if (
            $null -ne $record.begin_x -and $null -ne $record.begin_y -and
            $null -ne $record.end_x -and $null -ne $record.end_y
        ) {
            [Math]::Sqrt(
                [Math]::Pow(([double]$record.end_x - [double]$record.begin_x), 2) +
                [Math]::Pow(([double]$record.end_y - [double]$record.begin_y), 2)
            )
        }
        else {
            $null
        }
        if (
            $null -eq $record.bounding_box -or
            ($null -ne $endpointLength -and $endpointLength -lt 0.01) -or
            ($null -eq $endpointLength -and [double]$record.bounding_box.width -lt 0.01 -and [double]$record.bounding_box.height -lt 0.01)
        ) {
            $issue = [ordered]@{
                code = 'connector-render-fragment'
                severity = 'critical'
                connector_id = $connectorId
                message = "Connector '$connectorId' rendered as a missing or very short fragment."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
        if ($record.line_pattern -ne $null -and [double]$record.line_pattern -eq 0) {
            $issue = [ordered]@{
                code = 'connector-invisible-line'
                severity = 'critical'
                connector_id = $connectorId
                message = "Connector '$connectorId' has an invisible line pattern."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
        if ($record.line_weight -ne $null -and [double]$record.line_weight -le 0) {
            $issue = [ordered]@{
                code = 'connector-invisible-line'
                severity = 'critical'
                connector_id = $connectorId
                message = "Connector '$connectorId' has zero line weight."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
        $expectedEndArrow = Get-PropertyValue $connectorDefinition 'end_arrow'
        if ($null -ne $expectedEndArrow -and [int]$expectedEndArrow -ne 0 -and ($record.end_arrow -eq $null -or [int]$record.end_arrow -eq 0)) {
            $issue = [ordered]@{
                code = 'connector-missing-arrow'
                severity = 'critical'
                connector_id = $connectorId
                message = "Connector '$connectorId' is missing its expected end arrow."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
        $audit.connectors = @($audit.connectors + $record)
        $index++
    }

    foreach ($shapeDefinition in @($Validated.shapes)) {
        if (-not [bool](Get-PropertyValue $shapeDefinition 'junction' $false) -and
            [string](Get-PropertyValue $shapeDefinition 'semantic_type' '') -ne 'junction') {
            continue
        }
        $junctionId = [string](Get-PropertyValue $shapeDefinition 'id' '')
        $points = @()
        foreach ($record in @($audit.connectors)) {
            if ([string]$record.from -eq $junctionId -and $null -ne $record.begin_x -and $null -ne $record.begin_y) {
                $points += ,@([double]$record.begin_x, [double]$record.begin_y)
            }
            if ([string]$record.to -eq $junctionId -and $null -ne $record.end_x -and $null -ne $record.end_y) {
                $points += ,@([double]$record.end_x, [double]$record.end_y)
            }
        }
        $maximumErrorIn = 0.0
        for ($first = 0; $first -lt $points.Count; $first++) {
            for ($second = $first + 1; $second -lt $points.Count; $second++) {
                $distance = [Math]::Sqrt(
                    [Math]::Pow(([double]$points[$second][0] - [double]$points[$first][0]), 2) +
                    [Math]::Pow(([double]$points[$second][1] - [double]$points[$first][1]), 2)
                )
                $maximumErrorIn = [Math]::Max($maximumErrorIn, $distance)
            }
        }
        $junctionRecord = [ordered]@{
            id = $junctionId
            endpoint_count = $points.Count
            maximum_common_point_error_mm = $maximumErrorIn * 25.4
            tolerance_mm = 0.1
            pass = ($points.Count -ge 2 -and ($maximumErrorIn * 25.4) -le 0.1)
        }
        $audit.junctions = @($audit.junctions + $junctionRecord)
        if (-not $junctionRecord.pass) {
            $issue = [ordered]@{
                code = 'junction-common-point-gap'
                severity = 'critical'
                shape_id = $junctionId
                actual_mm = $junctionRecord.maximum_common_point_error_mm
                tolerance_mm = 0.1
                message = "Connectors on junction '$junctionId' do not share one common point within 0.1 mm."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
    }

    if ($audit.issues.Count -gt 0) {
        $audit.status = 'fail'
    }
    $audit.line_or_connector_count = $audit.connector_count_1d
    $QualityResult.connector_visibility = $audit
    $auditPath = [string](Get-PropertyValue $Validated 'connector_visibility_audit_path' '')
    if (-not [string]::IsNullOrWhiteSpace($auditPath)) {
        $auditDirectory = Split-Path -Parent $auditPath
        if (-not (Test-Path -LiteralPath $auditDirectory)) {
            New-Item -ItemType Directory -Path $auditDirectory -Force | Out-Null
        }
        [IO.File]::WriteAllText(
            $auditPath,
            ($audit | ConvertTo-Json -Depth 10),
            (New-Object System.Text.UTF8Encoding($false))
        )
    }
    return $audit
}
