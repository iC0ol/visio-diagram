function Get-ShapeDefinitionById {
    param(
        [Parameter(Mandatory = $true)][object]$Validated,
        [Parameter(Mandatory = $true)][string]$Id
    )

    foreach ($shape in $Validated.shapes) {
        if ([string](Get-PropertyValue $shape 'id') -eq $Id) {
            return $shape
        }
    }
    throw "Unknown shape id for connector endpoint: $Id"
}

function Convert-LocalAnchorToPagePoint {
    param(
        [Parameter(Mandatory = $true)][object]$ShapeDefinition,
        [Parameter(Mandatory = $true)][double]$AnchorX,
        [Parameter(Mandatory = $true)][double]$AnchorY
    )

    $x = [double](Get-PropertyValue $ShapeDefinition 'x')
    $y = [double](Get-PropertyValue $ShapeDefinition 'y')
    $width = [double](Get-PropertyValue $ShapeDefinition 'width')
    $height = [double](Get-PropertyValue $ShapeDefinition 'height')
    $localX = ($AnchorX - 0.5) * $width
    $localY = ($AnchorY - 0.5) * $height
    if ([bool](Get-PropertyValue $ShapeDefinition 'flip_x' $false)) {
        $localX *= -1.0
    }
    if ([bool](Get-PropertyValue $ShapeDefinition 'flip_y' $false)) {
        $localY *= -1.0
    }
    [double]$angle = Get-PropertyValue $ShapeDefinition 'angle' (Get-PropertyValue $ShapeDefinition 'rotation' 0)
    $radians = $angle * [Math]::PI / 180.0
    $cosine = [Math]::Cos($radians)
    $sine = [Math]::Sin($radians)
    return [double[]]@(
        ($x + ($localX * $cosine) - ($localY * $sine)),
        ($y + ($localX * $sine) + ($localY * $cosine))
    )
}

function Get-ConnectorEndpointPoint {
    param(
        [Parameter(Mandatory = $true)][object]$ShapeDefinition,
        [AllowNull()][object]$Anchor,
        [AllowNull()][string]$Side
    )

    if ($null -ne $Anchor) {
        $position = Resolve-CustomAnchorPosition $Anchor 'connector.waypoint_anchor'
        return Convert-LocalAnchorToPagePoint $ShapeDefinition ([double]$position[0]) ([double]$position[1])
    }
    $sideValue = ([string]$Side).ToLowerInvariant()
    $position = if ([string]::IsNullOrWhiteSpace($sideValue) -or $sideValue -eq 'auto') {
        [double[]]@(0.5, 0.5)
    }
    else {
        Resolve-AnchorPosition $sideValue
    }
    return Convert-LocalAnchorToPagePoint $ShapeDefinition ([double]$position[0]) ([double]$position[1])
}

function New-WaypointConnector {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Validated,
        [Parameter(Mandatory = $true)][object]$Definition
    )

    $fromId = [string](Get-PropertyValue $Definition 'from')
    $toId = [string](Get-PropertyValue $Definition 'to')
    $fromDefinition = Get-ShapeDefinitionById $Validated $fromId
    $toDefinition = Get-ShapeDefinitionById $Validated $toId
    $fromPoint = Get-ConnectorEndpointPoint `
        -ShapeDefinition $fromDefinition `
        -Anchor (Get-PropertyValue $Definition 'from_anchor') `
        -Side ([string](Get-PropertyValue $Definition 'from_side' 'auto'))
    $toPoint = Get-ConnectorEndpointPoint `
        -ShapeDefinition $toDefinition `
        -Anchor (Get-PropertyValue $Definition 'to_anchor') `
        -Side ([string](Get-PropertyValue $Definition 'to_side' 'auto'))
    $points = @($fromPoint[0], $fromPoint[1])
    foreach ($point in @(Get-PropertyValue $Definition 'waypoints' @())) {
        Assert-Number (Get-PropertyValue $point 'x') 'connector.waypoints.x'
        Assert-Number (Get-PropertyValue $point 'y') 'connector.waypoints.y'
        $points += [double](Get-PropertyValue $point 'x')
        $points += [double](Get-PropertyValue $point 'y')
    }
    $points += $toPoint[0]
    $points += $toPoint[1]
    [double[]]$polylinePoints = $points
    # visPolyline1D (8) preserves the authored polyline while exposing 1-D
    # Begin/End cells that can be glued and survive grouping/reopening.
    $shape = $Page.DrawPolyline($polylinePoints, 8)
    try {
        $connectorId = [string](Get-PropertyValue $Definition 'id' "$fromId->$toId")
        $shape.NameU = 'connector_' + ($connectorId -replace '[^A-Za-z0-9_]', '_')
    }
    catch {
    }
    return $shape
}

function Apply-ExplicitOrthogonalChannelFormula {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][object]$Definition
    )

    $connectorId = [string](Get-PropertyValue $Definition 'id' '<unnamed>')
    $waypoints = @(Get-PropertyValue $Definition 'waypoints' @())
    if ($waypoints.Count -notin @(2,4)) {
        throw "Connector '$connectorId' explicit channel requires two or four orthogonal waypoints."
    }
    $firstX = [double](Get-PropertyValue $waypoints[0] 'x')
    $firstY = [double](Get-PropertyValue $waypoints[0] 'y')
    $secondX = [double](Get-PropertyValue $waypoints[1] 'x')
    $secondY = [double](Get-PropertyValue $waypoints[1] 'y')
    if ([Math]::Abs($firstY - $secondY) -gt 0.000001) {
        throw "Connector '$connectorId' explicit orthogonal channel waypoints must share one Y coordinate."
    }
    if ($Shape.CellExistsU('Geometry1.A2', 0) -eq 0) {
        throw "Connector '$connectorId' has no Geometry1.A2 POLYLINE cell for an explicit orthogonal channel."
    }

    if ($waypoints.Count -eq 4) {
        if ([Math]::Abs($secondX - [double]$waypoints[2].x) -gt 0.000001 -or
            [Math]::Abs([double]$waypoints[2].y - [double]$waypoints[3].y) -gt 0.000001) {
            throw "Connector '$connectorId' four-waypoint channel must be horizontal/vertical/horizontal."
        }
    }
    $terms = @()
    for ($i=0; $i -lt $waypoints.Count; $i++) {
        $qx = if ($i -eq 0) { 'BeginX' } elseif ($i -eq $waypoints.Count-1) { 'EndX' } else { "$(Convert-ToInvariantNumber ([double]$waypoints[$i].x)) in" }
        $qy = "$(Convert-ToInvariantNumber ([double]$waypoints[$i].y)) in"
        $terms += "(((($qx)-BeginX)*(EndX-BeginX))+(($qy)-BeginY)*(EndY-BeginY))/(Width^2)"
        $terms += "1+(-(($qx)-BeginX)*(EndY-BeginY)+(($qy)-BeginY)*(EndX-BeginX))/(Height*Width)"
    }
    $formula = 'POLYLINE(0,0,' + ($terms -join ',') + ')'
    if ($waypoints.Count -eq 2) {
        # Preserve the certified three-leg expression exactly for existing files.
        $channelY = "$(Convert-ToInvariantNumber $firstY) in"
        $formula = 'POLYLINE(0,0,' +
            "((($channelY)-BeginY)*(EndY-BeginY))/(Width^2)," +
            "1+((($channelY)-BeginY)*(EndX-BeginX))/(Height*Width)," +
            "(((EndX-BeginX)^2)+((($channelY)-BeginY)*(EndY-BeginY)))/(Width^2)," +
            "1+((EndX-BeginX)*(($channelY)-EndY))/(Height*Width))"
    }
    Set-CellFormula $Shape 'Geometry1.A2' $formula
    Set-CellFormula $Shape 'ShapeRouteStyle' '1'
    Set-CellFormula $Shape 'ConFixedCode' '2'
}

function Get-CellResultSafe {
    param(
        [AllowNull()][object]$Shape,
        [Parameter(Mandatory = $true)][string]$CellName
    )

    try {
        if ($null -ne $Shape -and $Shape.CellExistsU($CellName, 0) -ne 0) {
            return [double]$Shape.CellsU($CellName).ResultIU
        }
    }
    catch {
    }
    return $null
}

function Apply-NamedConnectionPorts {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][object]$Definition
    )

    $ports = Get-PropertyValue $Definition 'ports'
    if ($null -eq $ports) { return }
    foreach ($portProperty in @($ports.PSObject.Properties)) {
        $name = [string]$portProperty.Name
        if ($name -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
            throw "Shape '$([string](Get-PropertyValue $Definition 'id' ''))' port '$name' is not a safe ShapeSheet row name."
        }
        $port = $portProperty.Value
        $rowName = "Connections.$name"
        if ($Shape.CellExistsU("$rowName.X", 0) -eq 0) {
            [void]$Shape.AddNamedRow(7, $name, 0)
        }
        $x = [double](Get-PropertyValue $port 'x')
        $y = [double](Get-PropertyValue $port 'y')
        $xFormula = [string](Get-PropertyValue $port 'x_formula' "Width*$(Convert-ToInvariantNumber $x)")
        $yFormula = [string](Get-PropertyValue $port 'y_formula' "Height*$(Convert-ToInvariantNumber $y)")
        Set-CellFormula $Shape "$rowName.X" $xFormula
        Set-CellFormula $Shape "$rowName.Y" $yFormula
        if ($Shape.CellExistsU("$rowName.D", 0) -ne 0) {
            Set-CellFormula $Shape "$rowName.D" '2'
        }
    }
}

function Apply-DocumentSettings {
    param(
        [Parameter(Mandatory = $true)][object]$Document,
        [Parameter(Mandatory = $true)][object]$Page,
        [AllowNull()][object]$Definition,
        [AllowNull()][object]$QualityResult
    )

    if ($null -ne $Definition) {
        foreach ($entry in @(
                @('snap_enabled', 'SnapEnabled'),
                @('glue_enabled', 'GlueEnabled'),
                @('dynamic_grid_enabled', 'DynamicGridEnabled')
            )) {
            $propertyName = [string]$entry[1]
            $value = Get-PropertyValue $Definition ([string]$entry[0])
            if ($null -ne $value) {
                $Document.$propertyName = [bool]$value
            }
        }
        foreach ($entry in @(
                @('snap_settings', 'SnapSettings'),
                @('glue_settings', 'GlueSettings')
            )) {
            $propertyName = [string]$entry[1]
            $value = Get-PropertyValue $Definition ([string]$entry[0])
            if ($null -ne $value) {
                $Document.$propertyName = [int]$value
            }
        }
        $routeStyle = Get-PropertyValue $Definition 'page_route_style'
        if ($null -ne $routeStyle) {
            Set-CellFormula $Page.PageSheet 'RouteStyle' ([string][int]$routeStyle)
        }
        $lineJumpCode = Get-PropertyValue $Definition 'line_jump_code'
        if ($null -ne $lineJumpCode) {
            Set-CellFormula $Page.PageSheet 'LineJumpCode' ([string][int]$lineJumpCode)
        }
    }
    $record = [ordered]@{
        snap_enabled = [bool]$Document.SnapEnabled
        snap_settings = [int]$Document.SnapSettings
        glue_enabled = [bool]$Document.GlueEnabled
        glue_settings = [int]$Document.GlueSettings
        dynamic_grid_enabled = [bool]$Document.DynamicGridEnabled
        page_route_style = Get-CellResultSafe $Page.PageSheet 'RouteStyle'
        line_jump_code = Get-CellResultSafe $Page.PageSheet 'LineJumpCode'
    }
    if ($null -ne $QualityResult) {
        Add-QualityCheck $QualityResult 'document-settings'
        $QualityResult.document_settings = $record
    }
    return $record
}
