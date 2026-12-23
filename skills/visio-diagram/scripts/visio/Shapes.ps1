function Apply-ShapeTransform {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][object]$Definition,
        [AllowNull()][object]$QualityResult
    )

    $transform = Get-PropertyValue $Definition 'transform'
    if ($null -eq $transform) {
        return $null
    }
    $angle = [double](Get-PropertyValue $transform 'angle' 0)
    $flipX = [bool](Get-PropertyValue $transform 'flip_x' $false)
    $flipY = [bool](Get-PropertyValue $transform 'flip_y' $false)
    $textUpright = [bool](Get-PropertyValue $transform 'text_upright' $true)
    Set-CellFormula $Shape 'Angle' "$(Convert-ToInvariantNumber $angle) deg"
    Set-CellFormula $Shape 'FlipX' $(if ($flipX) { '1' } else { '0' })
    Set-CellFormula $Shape 'FlipY' $(if ($flipY) { '1' } else { '0' })
    $singleAxisFlip = ($flipX -and -not $flipY) -or ($flipY -and -not $flipX)
    # A single-axis reflection reverses the shape coordinate system. The
    # ShapeSheet equivalent is IF(BITXOR(FlipX,FlipY), Angle, -Angle).
    $relativeTextAngle = if ($singleAxisFlip) { $angle } else { $angle * -1.0 }
    if ($textUpright) {
        # Drawn Visio instances inherit the Text Transform row from their
        # master, so CellExistsU(..., 0) can be false even though the cells
        # are valid. Add a local row before overriding the inherited angle.
        if ($Shape.CellExistsU('TxtAngle', 0) -eq 0) {
            try { [void]$Shape.AddRow(1, 12, 0) } catch { }
        }
        if ($Shape.CellExistsU('TxtAngle', 0) -eq 0) {
            throw "Unable to create a local Text Transform row for upright text on shape '$($Shape.NameU)'."
        }
        # TxtAngle is relative to the shape's x-axis. Counter-rotate it so the
        # text block remains horizontal in page coordinates after Shape.Angle.
        Set-CellFormula $Shape 'TxtAngle' "$(Convert-ToInvariantNumber $relativeTextAngle) deg"
        Set-CellFormula $Shape 'TxtFlipX' '0'
        Set-CellFormula $Shape 'TxtFlipY' '0'
    }
    $rotation3d = Get-PropertyValue $Definition 'rotation_3d'
    $rotation3dRecord = $null
    if ($null -ne $rotation3d) {
        $rotation3dRecord = [ordered]@{
            shape_id = [string](Get-PropertyValue $Definition 'id' '')
            requested = [ordered]@{}
            readback = [ordered]@{}
            status = 'pass'
            issues = @()
        }
        foreach ($entry in @(
                @('x_deg', 'RotationXAngle'),
                @('y_deg', 'RotationYAngle'),
                @('z_deg', 'RotationZAngle'),
                @('perspective_deg', 'Perspective')
            )) {
            $field = [string]$entry[0]
            $cellName = [string]$entry[1]
            $value = Get-PropertyValue $rotation3d $field
            if ($null -eq $value) { continue }
            if ($Shape.CellExistsU($cellName, 0) -eq 0) {
                throw "Shape '$($Shape.NameU)' does not expose required 3-D rotation cell '$cellName'."
            }
            $degrees = [double]$value
            $Shape.CellsU($cellName).FormulaU = "$(Convert-ToInvariantNumber $degrees) deg"
            $actualRadians = [double]$Shape.CellsU($cellName).ResultIU
            $actualDegrees = (($actualRadians * 180.0 / [Math]::PI) % 360.0 + 360.0) % 360.0
            $rotation3dRecord.requested[$field] = $degrees
            $rotation3dRecord.readback[$field] = $actualDegrees
            $delta = [Math]::Abs($actualDegrees - (($degrees % 360.0 + 360.0) % 360.0))
            $delta = [Math]::Min($delta, 360.0 - $delta)
            if ($delta -gt 0.01) {
                $issue = [ordered]@{
                    code = 'rotation-3d-readback-mismatch'
                    severity = 'critical'
                    shape_id = $rotation3dRecord.shape_id
                    cell = $cellName
                    expected_deg = $degrees
                    actual_deg = $actualDegrees
                    message = "3-D rotation cell '$cellName' did not read back the requested angle."
                }
                $rotation3dRecord.issues = @($rotation3dRecord.issues + $issue)
                Add-QualityIssue $QualityResult $issue
            }
        }
        foreach ($entry in @(
                @('type', 'RotationType'),
                @('keep_text_flat', 'KeepTextFlat')
            )) {
            $field = [string]$entry[0]
            $cellName = [string]$entry[1]
            $value = Get-PropertyValue $rotation3d $field
            if ($null -eq $value) { continue }
            if ($Shape.CellExistsU($cellName, 0) -eq 0) {
                throw "Shape '$($Shape.NameU)' does not expose required 3-D rotation cell '$cellName'."
            }
            $numeric = if ($field -eq 'keep_text_flat') { if ([bool]$value) { 1 } else { 0 } } else { [int]$value }
            $Shape.CellsU($cellName).FormulaU = [string]$numeric
            $actual = [int][Math]::Round([double]$Shape.CellsU($cellName).ResultIU)
            $rotation3dRecord.requested[$field] = $numeric
            $rotation3dRecord.readback[$field] = $actual
            if ($actual -ne $numeric) {
                $issue = [ordered]@{
                    code = 'rotation-3d-readback-mismatch'
                    severity = 'critical'
                    shape_id = $rotation3dRecord.shape_id
                    cell = $cellName
                    expected = $numeric
                    actual = $actual
                    message = "3-D rotation cell '$cellName' did not read back the requested value."
                }
                $rotation3dRecord.issues = @($rotation3dRecord.issues + $issue)
                Add-QualityIssue $QualityResult $issue
            }
        }
        if ($rotation3dRecord.issues.Count -gt 0) { $rotation3dRecord.status = 'fail' }
        $script:Rotation3DRecords = @($script:Rotation3DRecords + $rotation3dRecord)
    }
    $record = [ordered]@{
        shape_id = [string](Get-PropertyValue $Definition 'id' '')
        geometry = [ordered]@{ angle = $angle; flip_x = $flipX; flip_y = $flipY }
        text = [ordered]@{ upright = $textUpright; angle = if ($textUpright) { 0 } else { $angle }; relative_angle = if ($textUpright) { $relativeTextAngle } else { $angle }; flip_x = if ($textUpright) { $false } else { $flipX }; flip_y = if ($textUpright) { $false } else { $flipY } }
        rotation_3d = $rotation3dRecord
        applied = $true
    }
    $script:TransformRenderRecords = @($script:TransformRenderRecords + $record)
    return $record
}

function Get-VariantHexColor {
    param(
        [Parameter(Mandatory = $true)][string]$Color,
        [Parameter(Mandatory = $true)][double]$Factor
    )

    if ($Color -notmatch '^#[0-9A-Fa-f]{6}$') {
        return $Color
    }
    $channels = @()
    foreach ($offset in @(1, 3, 5)) {
        $value = [Convert]::ToInt32($Color.Substring($offset, 2), 16)
        $channels += [Math]::Max(0, [Math]::Min(255, [int][Math]::Round($value * $Factor)))
    }
    return ('#{0:X2}{1:X2}{2:X2}' -f $channels[0], $channels[1], $channels[2])
}

function Set-CompositeFaceStyle {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][string]$Fill,
        [Parameter(Mandatory = $true)][string]$Line,
        [Parameter(Mandatory = $true)][double]$LineWidth,
        [AllowNull()][object]$LinePattern = 'solid'
    )

    if ($Fill -eq 'none') {
        Set-CellFormula $Shape 'FillPattern' '0'
    }
    else {
        Set-CellFormula $Shape 'FillPattern' '1'
        Set-CellFormula $Shape 'FillForegnd' (Convert-HexColorToFormula $Fill)
    }
    Set-CellFormula $Shape 'LineColor' (Convert-HexColorToFormula $Line)
    Set-CellFormula $Shape 'LineWeight' "$(Convert-ToInvariantNumber $LineWidth) pt"
    Set-CellFormula $Shape 'LinePattern' ([string](Resolve-LinePatternValue $LinePattern))
}

function New-NativeCompositeGroup {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object[]]$Members,
        [Parameter(Mandatory = $true)][string]$Id
    )

    if ($Members.Count -lt 2) {
        throw "Composite native shape '$Id' needs at least two member shapes."
    }
    $visSelTypeEmpty = 0
    $visSelect = 2
    $selection = $Page.CreateSelection($visSelTypeEmpty)
    foreach ($member in $Members) {
        [void]$selection.Select($member, $visSelect)
    }
    $group = $selection.Group()
    try { $group.NameU = 'node_' + ($Id -replace '[^A-Za-z0-9_]', '_') } catch {}
    return $group
}

function New-CompositeCube {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top
    )

    $id = [string](Get-PropertyValue $Definition 'id')
    $width = $Right - $Left
    $height = $Top - $Bottom
    $depthX = [Math]::Min($width * 0.22, $height * 0.42)
    $depthY = [Math]::Min($height * 0.22, $width * 0.16)
    $topFill = [string](Get-PropertyValue $Definition 'cube_top_fill' (Get-VariantHexColor $Style.fill 1.10))
    $sideFill = [string](Get-PropertyValue $Definition 'cube_side_fill' (Get-VariantHexColor $Style.fill 0.82))

    [double[]]$frontPoints = @(
        $Left, $Bottom,
        ($Right - $depthX), $Bottom,
        ($Right - $depthX), ($Top - $depthY),
        $Left, ($Top - $depthY),
        $Left, $Bottom
    )
    [double[]]$topPoints = @(
        $Left, ($Top - $depthY),
        ($Left + $depthX), $Top,
        $Right, $Top,
        ($Right - $depthX), ($Top - $depthY),
        $Left, ($Top - $depthY)
    )
    [double[]]$sidePoints = @(
        ($Right - $depthX), $Bottom,
        $Right, ($Bottom + $depthY),
        $Right, $Top,
        ($Right - $depthX), ($Top - $depthY),
        ($Right - $depthX), $Bottom
    )
    $front = $Page.DrawPolyline($frontPoints, 0)
    $topFace = $Page.DrawPolyline($topPoints, 0)
    $side = $Page.DrawPolyline($sidePoints, 0)
    try { $front.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_front" } catch {}
    try { $topFace.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_top" } catch {}
    try { $side.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_side" } catch {}
    Set-CompositeFaceStyle $front $Style.fill $Style.line $Style.line_width $Style.line_pattern
    Set-CompositeFaceStyle $topFace $topFill $Style.line $Style.line_width $Style.line_pattern
    Set-CompositeFaceStyle $side $sideFill $Style.line $Style.line_width $Style.line_pattern
    return New-NativeCompositeGroup -Page $Page -Members @($front, $topFace, $side) -Id $id
}

function New-CompositeCylinder {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top
    )

    $id = [string](Get-PropertyValue $Definition 'id')
    $width = $Right - $Left
    $height = $Top - $Bottom
    $ellipseHeight = [Math]::Min($height * 0.28, $width * 0.38)
    $topFill = [string](Get-PropertyValue $Definition 'cylinder_top_fill' (Get-VariantHexColor $Style.fill 1.10))
    $sideFill = [string](Get-PropertyValue $Definition 'cylinder_side_fill' (Get-VariantHexColor $Style.fill 0.92))
    $body = $Page.DrawRectangle($Left, ($Bottom + $ellipseHeight / 2.0), $Right, ($Top - $ellipseHeight / 2.0))
    $topCap = $Page.DrawOval($Left, ($Top - $ellipseHeight), $Right, $Top)
    $bottomCap = $Page.DrawOval($Left, $Bottom, $Right, ($Bottom + $ellipseHeight))
    try { $body.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_body" } catch {}
    try { $topCap.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_top" } catch {}
    try { $bottomCap.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_bottom" } catch {}
    Set-CompositeFaceStyle $body $sideFill $Style.line $Style.line_width $Style.line_pattern
    Set-CompositeFaceStyle $bottomCap $sideFill $Style.line $Style.line_width $Style.line_pattern
    Set-CompositeFaceStyle $topCap $topFill $Style.line $Style.line_width $Style.line_pattern
    return New-NativeCompositeGroup -Page $Page -Members @($body, $bottomCap, $topCap) -Id $id
}

function New-CompositeSwitch {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top
    )

    $id = [string](Get-PropertyValue $Definition 'id')
    $width = $Right - $Left
    $height = $Top - $Bottom
    $shell = $Page.DrawRectangle($Left, $Bottom, $Right, $Top)
    Set-CellFormula $shell 'Rounding' "$(Convert-ToInvariantNumber ([Math]::Min([double]$Style.rounding, [Math]::Min($width, $height) * 0.22))) in"
    $terminalSize = [Math]::Min($height * 0.28, $width * 0.14)
    $leftTerminal = $Page.DrawOval(($Left + $width * 0.20 - $terminalSize / 2.0), ($Bottom + $height * 0.50 - $terminalSize / 2.0), ($Left + $width * 0.20 + $terminalSize / 2.0), ($Bottom + $height * 0.50 + $terminalSize / 2.0))
    $rightTerminal = $Page.DrawOval(($Right - $width * 0.20 - $terminalSize / 2.0), ($Bottom + $height * 0.50 - $terminalSize / 2.0), ($Right - $width * 0.20 + $terminalSize / 2.0), ($Bottom + $height * 0.50 + $terminalSize / 2.0))
    [double[]]$leverPoints = @(
        ($Left + $width * 0.29), ($Bottom + $height * 0.42),
        ($Right - $width * 0.25), ($Bottom + $height * 0.70)
    )
    $lever = $Page.DrawPolyline($leverPoints, 0)
    try { $shell.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_shell" } catch {}
    try { $leftTerminal.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_terminal_left" } catch {}
    try { $rightTerminal.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_terminal_right" } catch {}
    try { $lever.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_lever" } catch {}
    Set-CompositeFaceStyle $shell $Style.fill $Style.line $Style.line_width $Style.line_pattern
    Set-CompositeFaceStyle $leftTerminal $Style.line $Style.line ([Math]::Max(0.5, [double]$Style.line_width * 0.8)) 'solid'
    Set-CompositeFaceStyle $rightTerminal $Style.line $Style.line ([Math]::Max(0.5, [double]$Style.line_width * 0.8)) 'solid'
    Set-CompositeFaceStyle $lever 'none' $Style.line ([Math]::Max(0.5, [double]$Style.line_width)) 'solid'
    return New-NativeCompositeGroup -Page $Page -Members @($shell, $leftTerminal, $rightTerminal, $lever) -Id $id
}

function New-ConnectorLegendGlyph {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top,
        [Parameter(Mandatory = $true)][string]$Kind
    )

    $id = [string](Get-PropertyValue $Definition 'id')
    $y = ($Bottom + $Top) / 2.0
    $width = $Right - $Left
    $height = $Top - $Bottom
    $direction = ([string](Get-PropertyValue $Definition 'legend_direction' 'right')).ToLowerInvariant()
    if (@('left', 'right') -notcontains $direction) {
        throw "Unsupported legend_direction '$direction' for shape '$id'."
    }
    if ($Kind -eq 'skip_connection') {
        [double[]]$points = if ($direction -eq 'left') { @($Right, $y, $Left, $y) } else { @($Left, $y, $Right, $y) }
        $line = $Page.DrawPolyline($points, 0)
        try { $line.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_skip" } catch {}
        Set-CompositeFaceStyle $line 'none' $Style.line ([Math]::Max(0.5, [double]$Style.line_width)) 'dashed'
        Set-CellFormula $line 'EndArrow' '13'
        Set-CellFormula $line 'EndArrowSize' '1'
        return $line
    }

    if ($direction -eq 'left') {
        # The reference concat glyph carries data to the left.  Its lower
        # feeder approaches the main line through a true orthogonal elbow;
        # drawing this as a native pair avoids the old right-facing V symbol.
        $branchX = $Right - $width * 0.38
        [double[]]$mainPoints = @($Right, $y, $Left, $y)
        [double[]]$branchPoints = @($Right, $Bottom, $branchX, $Bottom, $branchX, $y)
        $main = $Page.DrawPolyline($mainPoints, 0)
        $branch = $Page.DrawPolyline($branchPoints, 0)
        try { $main.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_concat_main" } catch {}
        try { $branch.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_concat_lower_branch" } catch {}
        foreach ($line in @($main, $branch)) {
            Set-CompositeFaceStyle $line 'none' $Style.line ([Math]::Max(0.5, [double]$Style.line_width)) 'solid'
        }
        Set-CellFormula $main 'EndArrow' '13'
        Set-CellFormula $main 'EndArrowSize' '1'
        return New-NativeCompositeGroup -Page $Page -Members @($main, $branch) -Id $id
    }

    $joinX = $Left + $width * 0.60
    [double[]]$upperPoints = @($Left, ($y + ($Top - $Bottom) * 0.25), $joinX, $y)
    [double[]]$lowerPoints = @($Left, ($y - ($Top - $Bottom) * 0.25), $joinX, $y)
    [double[]]$outPoints = @($joinX, $y, $Right, $y)
    $upper = $Page.DrawPolyline($upperPoints, 0)
    $lower = $Page.DrawPolyline($lowerPoints, 0)
    $out = $Page.DrawPolyline($outPoints, 0)
    try { $upper.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_concat_upper" } catch {}
    try { $lower.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_concat_lower" } catch {}
    try { $out.NameU = "node_$($id -replace '[^A-Za-z0-9_]', '_')_concat_output" } catch {}
    foreach ($line in @($upper, $lower, $out)) {
        Set-CompositeFaceStyle $line 'none' $Style.line ([Math]::Max(0.5, [double]$Style.line_width)) 'solid'
    }
    Set-CellFormula $out 'EndArrow' '13'
    Set-CellFormula $out 'EndArrowSize' '1'
    return New-NativeCompositeGroup -Page $Page -Members @($upper, $lower, $out) -Id $id
}

function New-CompositeDenoiseGlyph {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top
    )

    # This is deliberately not an hourglass/X.  The source uses a pale-green
    # rounded shell containing two separate, opposing blue outlined pieces.
    $id = [string](Get-PropertyValue $Definition 'id')
    $width = $Right - $Left
    $height = $Top - $Bottom
    $centerX = ($Left + $Right) / 2.0
    $centerY = ($Bottom + $Top) / 2.0
    $paddingX = $width * 0.16
    $paddingY = $height * 0.18
    $gap = $width * 0.08

    $shell = $Page.DrawRectangle($Left, $Bottom, $Right, $Top)
    Set-CellFormula $shell 'Rounding' "$(Convert-ToInvariantNumber ([Math]::Min($width, $height) * 0.22)) in"
    Set-CompositeFaceStyle $shell $Style.fill $Style.line ([Math]::Max(0.5, [double]$Style.line_width)) 'solid'

    [double[]]$leftPiecePoints = @(
        ($Left + $paddingX), ($Top - $paddingY),
        ($centerX - $gap), ($centerY + $height * 0.16),
        ($centerX - $gap), ($centerY - $height * 0.16),
        ($Left + $paddingX), ($Bottom + $paddingY),
        ($Left + $paddingX), ($Top - $paddingY)
    )
    [double[]]$rightPiecePoints = @(
        ($Right - $paddingX), ($Top - $paddingY),
        ($centerX + $gap), ($centerY + $height * 0.16),
        ($centerX + $gap), ($centerY - $height * 0.16),
        ($Right - $paddingX), ($Bottom + $paddingY),
        ($Right - $paddingX), ($Top - $paddingY)
    )
    $leftPiece = $Page.DrawPolyline($leftPiecePoints, 0)
    $rightPiece = $Page.DrawPolyline($rightPiecePoints, 0)
    $accent = [string](Get-PropertyValue $Definition 'accent_line' '#0B6B8A')
    foreach ($piece in @($leftPiece, $rightPiece)) {
        Set-CompositeFaceStyle $piece 'none' $accent ([Math]::Max(0.5, [double]$Style.line_width)) 'solid'
    }
    return New-NativeCompositeGroup -Page $Page -Members @($shell, $leftPiece, $rightPiece) -Id $id
}

function New-CompositeSnowflakeGlyph {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top
    )

    # A compact native asterisk/snowflake made from three editable strokes.
    # It replaces a font-dependent FROZEN glyph while staying legible at the
    # source's small badge size.
    $id = [string](Get-PropertyValue $Definition 'id')
    $centerX = ($Left + $Right) / 2.0
    $centerY = ($Bottom + $Top) / 2.0
    $radiusX = ($Right - $Left) * 0.40
    $radiusY = ($Top - $Bottom) * 0.40
    $diagX = $radiusX * 0.58
    $diagY = $radiusY * 0.82
    [double[]]$horizontal = @(($centerX - $radiusX), $centerY, ($centerX + $radiusX), $centerY)
    [double[]]$diagonalUp = @(($centerX - $diagX), ($centerY - $diagY), ($centerX + $diagX), ($centerY + $diagY))
    [double[]]$diagonalDown = @(($centerX - $diagX), ($centerY + $diagY), ($centerX + $diagX), ($centerY - $diagY))
    $members = @(
        $Page.DrawPolyline($horizontal, 0),
        $Page.DrawPolyline($diagonalUp, 0),
        $Page.DrawPolyline($diagonalDown, 0)
    )
    foreach ($member in $members) {
        Set-CompositeFaceStyle $member 'none' $Style.line ([Math]::Max(0.5, [double]$Style.line_width)) 'solid'
    }
    return New-NativeCompositeGroup -Page $Page -Members $members -Id $id
}

function New-SmoothBrace {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][double]$Left,
        [Parameter(Mandatory = $true)][double]$Bottom,
        [Parameter(Mandatory = $true)][double]$Right,
        [Parameter(Mandatory = $true)][double]$Top
    )

    $direction = ([string](Get-PropertyValue $Definition 'brace_direction' 'right')).ToLowerInvariant()
    $height = $Top - $Bottom
    $width = $Right - $Left
    $middle = ($Top + $Bottom) / 2.0
    $inset = [Math]::Min($width * 0.42, $height * 0.23)
    $neck = $height * 0.12
    [double[]]$points = if ($direction -eq 'left') {
        @(
            $Right, $Top,
            ($Right - $inset), $Top,
            ($Right - $inset), ($middle + $neck),
            $Left, $middle,
            ($Right - $inset), ($middle - $neck),
            ($Right - $inset), $Bottom,
            $Right, $Bottom
        )
    }
    else {
        @(
            $Left, $Top,
            ($Left + $inset), $Top,
            ($Left + $inset), ($middle + $neck),
            $Right, $middle,
            ($Left + $inset), ($middle - $neck),
            ($Left + $inset), $Bottom,
            $Left, $Bottom
        )
    }
    # Seven control points define two cubic segments, retaining an editable
    # native Bezier geometry rather than a faceted polyline approximation.
    # Visio's COM signature is DrawBezier(xyArray, degree, Flags).  Passing
    # an explicit zero flag keeps the native Bezier editable and works across
    # Windows PowerShell's strict overload binding.
    return $Page.DrawBezier($points, [int16]3, [int16]0)
}

function Add-SpecialShapeRenderRecord {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][string]$Representation
    )

    $kind = ([string](Get-PropertyValue $Definition 'kind')).ToLowerInvariant().Replace('-', '_')
    if ($kind -notin @('cube', 'cylinder', 'brace', 'switch', 'concat', 'skip_connection', 'denoise_icon', 'snowflake')) {
        return
    }
    $children = @()
    try {
        for ($index = 1; $index -le $Shape.Shapes.Count; $index++) {
            $child = $Shape.Shapes.Item($index)
            $children += [ordered]@{
                name_u = [string]$child.NameU
                shape_type = [int]$child.Type
                has_geometry = [bool]($child.SectionExists(2, 0) -ne 0)
            }
        }
        if ($kind -eq 'brace') {
            $braceDirection = ([string](Get-PropertyValue $Definition 'brace_direction' 'right')).ToLowerInvariant()
            if (@('left', 'right') -notcontains $braceDirection) {
                throw "Unsupported brace_direction '$braceDirection' for shape '$([string](Get-PropertyValue $Definition 'id'))'."
            }
        }
    }
    catch {}
    $masterName = $null
    try {
        if ($null -ne $Shape.Master) { $masterName = [string]$Shape.Master.NameU }
    }
    catch {}
    $script:SpecialShapeRenderRecords = @($script:SpecialShapeRenderRecords + [ordered]@{
        id = [string](Get-PropertyValue $Definition 'id')
        kind = $kind
        representation = $Representation
        legend_direction = [string](Get-PropertyValue $Definition 'legend_direction' '')
        name_u = [string]$Shape.NameU
        master = $masterName
        subshape_count = $children.Count
        children = $children
        applied = $true
    })
}

function New-VisioShape {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Document,
        [Parameter(Mandatory = $true)][object]$Definition,
        [AllowNull()][object]$Theme,
        [AllowNull()][object]$Publication,
        [AllowNull()][object]$QualityResult
    )

    $formula = Get-PropertyValue $Definition 'formula'
    if ($null -ne $formula -and ([string](Get-PropertyValue $formula 'mode' 'native_rich_text')).ToLowerInvariant() -eq 'mathtype') {
        # Do not draw a visually plausible plain-text stand-in for an equation.
        # Invoke-MathTypeFormula records a critical, machine-readable failure
        # until the OLE SetData/readback host path is genuinely verified.
        return Invoke-MathTypeFormula $Page $Definition $formula $QualityResult
    }

    $kind = ([string](Get-PropertyValue $Definition 'kind')).ToLowerInvariant().Replace('-', '_')
    $sourceKind = $kind
    switch ($kind) {
        'process' { $kind = 'rectangle' }
        'terminator' { $kind = 'rounded_rectangle' }
        'decision' { $kind = 'diamond' }
        'input_output' { $kind = 'parallelogram' }
        'token' { $kind = 'rounded_rectangle' }
    }

    $x = [double](Get-PropertyValue $Definition 'x')
    $y = [double](Get-PropertyValue $Definition 'y')
    $width = [double](Get-PropertyValue $Definition 'width')
    $height = [double](Get-PropertyValue $Definition 'height')
    $left = $x - ($width / 2.0)
    $right = $x + ($width / 2.0)
    $bottom = $y - ($height / 2.0)
    $top = $y + ($height / 2.0)
    $style = Get-EffectiveShapeStyle $Definition $Theme $Publication
    $isComposite = $false
    $specialRepresentation = $null

    switch ($kind) {
        'rectangle' {
            $shape = $Page.DrawRectangle($left, $bottom, $right, $top)
        }
        'rounded_rectangle' {
            $shape = $Page.DrawRectangle($left, $bottom, $right, $top)
            $rounding = $style.rounding
            Set-CellFormula $shape 'Rounding' "$(Convert-ToInvariantNumber $rounding) in"
        }
        'ellipse' {
            $shape = $Page.DrawOval($left, $bottom, $right, $top)
        }
        'diamond' {
            [double[]]$points = @(
                $x, $top,
                $right, $y,
                $x, $bottom,
                $left, $y,
                $x, $top
            )
            $shape = $Page.DrawPolyline($points, 0)
        }
        'parallelogram' {
            $offset = [Math]::Min($width * 0.18, $height * 0.45)
            [double[]]$points = @(
                ($left + $offset), $top,
                $right, $top,
                ($right - $offset), $bottom,
                $left, $bottom,
                ($left + $offset), $top
            )
            $shape = $Page.DrawPolyline($points, 0)
        }
        'polygon' {
            $rawPoints = @(Get-PropertyValue $Definition 'points' @())
            $points = @()
            foreach ($point in $rawPoints) {
                $points += [double](Get-PropertyValue $point 'x')
                $points += [double](Get-PropertyValue $point 'y')
            }
            if ($rawPoints.Count -gt 0) {
                $points += [double](Get-PropertyValue $rawPoints[0] 'x')
                $points += [double](Get-PropertyValue $rawPoints[0] 'y')
            }
            [double[]]$polygonPoints = $points
            $shape = $Page.DrawPolyline($polygonPoints, 0)
        }
        'hexagon' {
            $offset = $width * 0.22
            [double[]]$points = @(
                ($left + $offset), $top,
                ($right - $offset), $top,
                $right, $y,
                ($right - $offset), $bottom,
                ($left + $offset), $bottom,
                $left, $y,
                ($left + $offset), $top
            )
            $shape = $Page.DrawPolyline($points, 0)
        }
        'triangle' {
            $direction = ([string](Get-PropertyValue $Definition 'triangle_direction' 'right')).ToLowerInvariant()
            [double[]]$points = switch ($direction) {
                'left' { @($right, $top, $left, $y, $right, $bottom, $right, $top) }
                'up' { @($left, $bottom, $x, $top, $right, $bottom, $left, $bottom) }
                'down' { @($left, $top, $right, $top, $x, $bottom, $left, $top) }
                default { @($left, $top, $right, $y, $left, $bottom, $left, $top) }
            }
            $shape = $Page.DrawPolyline($points, 0)
        }
        'bow_tie' {
            # Native hourglass/bow-tie glyph used by denoising-step legends.
            # Keep it as one editable Visio geometry instead of a bitmap icon.
            [double[]]$points = @(
                $left, $top,
                $x, $y,
                $right, $top,
                $right, $bottom,
                $x, $y,
                $left, $bottom,
                $left, $top
            )
            $shape = $Page.DrawPolyline($points, 0)
        }
        'denoise_icon' {
            $shape = New-CompositeDenoiseGlyph $Page $Definition $style $left $bottom $right $top
            $isComposite = $true
            $specialRepresentation = 'native_denoise_pair_group'
        }
        'snowflake' {
            $shape = New-CompositeSnowflakeGlyph $Page $Definition $style $left $bottom $right $top
            $isComposite = $true
            $specialRepresentation = 'native_snowflake_group'
        }
        'switch' {
            $shape = New-CompositeSwitch $Page $Definition $style $left $bottom $right $top
            $isComposite = $true
            $specialRepresentation = 'native_switch_group'
        }
        'trapezoid' {
            $direction = ([string](Get-PropertyValue $Definition 'trapezoid_direction' 'up')).ToLowerInvariant()
            $horizontalOffset = [Math]::Min($width * 0.18, $height * 0.55)
            $verticalOffset = [Math]::Min($height * 0.18, $width * 0.55)
            [double[]]$points = switch ($direction) {
                'down' {
                    @(
                        $left, $top,
                        $right, $top,
                        ($right - $horizontalOffset), $bottom,
                        ($left + $horizontalOffset), $bottom,
                        $left, $top
                    )
                }
                'left' {
                    @(
                        $left, ($top - $verticalOffset),
                        $right, $top,
                        $right, $bottom,
                        $left, ($bottom + $verticalOffset),
                        $left, ($top - $verticalOffset)
                    )
                }
                'right' {
                    @(
                        $left, $top,
                        $right, ($top - $verticalOffset),
                        $right, ($bottom + $verticalOffset),
                        $left, $bottom,
                        $left, $top
                    )
                }
                default {
                    @(
                        ($left + $horizontalOffset), $top,
                        ($right - $horizontalOffset), $top,
                        $right, $bottom,
                        $left, $bottom,
                        ($left + $horizontalOffset), $top
                    )
                }
            }
            $shape = $Page.DrawPolyline($points, 0)
        }
        'cube' {
            $shape = New-CompositeCube $Page $Definition $style $left $bottom $right $top
            $isComposite = $true
            $specialRepresentation = 'native_multiface_group'
        }
        'cylinder' {
            $shape = New-CompositeCylinder $Page $Definition $style $left $bottom $right $top
            $isComposite = $true
            $specialRepresentation = 'native_cylinder_group'
        }
        'brace' {
            $shape = New-SmoothBrace $Page $Definition $left $bottom $right $top
            $specialRepresentation = 'native_bezier_geometry'
        }
        'concat' {
            $shape = New-ConnectorLegendGlyph $Page $Definition $style $left $bottom $right $top 'concat'
            $isComposite = $true
            $specialRepresentation = 'native_concat_group'
        }
        'skip_connection' {
            $shape = New-ConnectorLegendGlyph $Page $Definition $style $left $bottom $right $top 'skip_connection'
            $specialRepresentation = 'native_dashed_arrow_geometry'
        }
        'u_net' {
            $notch = [Math]::Min($width * 0.18, $height * 0.25)
            [double[]]$points = @(
                $left, $top,
                $right, $top,
                $right, $bottom,
                ($x + $notch), $bottom,
                $x, ($bottom + $notch),
                ($x - $notch), $bottom,
                $left, $bottom,
                $left, $top
            )
            $shape = $Page.DrawPolyline($points, 0)
        }
        default {
            throw "Unsupported kind during rendering: $kind"
        }
    }

    $id = [string](Get-PropertyValue $Definition 'id')
    $safeName = 'node_' + ($id -replace '[^A-Za-z0-9_]', '_')
    try {
        $shape.NameU = $safeName
    }
    catch {
        # Names are diagnostic only; Visio may reject collisions after sanitizing.
    }

    $shape.Text = if ($sourceKind -in @('brace', 'switch', 'concat', 'skip_connection', 'denoise_icon', 'snowflake')) { '' } else { [string](Get-PropertyValue $Definition 'text' '') }
    $horizontalAlignment = switch ($style.align.ToLowerInvariant()) {
        'left' { 0 }
        'center' { 1 }
        'right' { 2 }
        default { 1 }
    }
    $verticalAlignment = switch ($style.vertical_align.ToLowerInvariant()) {
        'top' { 0 }
        'middle' { 1 }
        'bottom' { 2 }
        default { 1 }
    }
    Set-CellFormula $shape 'Para.HorzAlign' ([string]$horizontalAlignment)
    Set-CellFormula $shape 'VerticalAlign' ([string]$verticalAlignment)

    if ($isComposite) {
        # Faces and limbs have their own style.  The outer group is deliberately
        # transparent so it remains an editable container without a duplicate
        # rectangle around the composite geometry.
        Set-CellFormula $shape 'FillPattern' '0'
        Set-CellFormula $shape 'LinePattern' '0'
    }
    else {
        $fill = $style.fill
        if ($fill -eq 'none') {
            Set-CellFormula $shape 'FillPattern' '0'
        }
        else {
            Set-CellFormula $shape 'FillPattern' '1'
            Set-CellFormula $shape 'FillForegnd' (Convert-HexColorToFormula $fill)
        }

        Set-CellFormula $shape 'LineColor' (Convert-HexColorToFormula $style.line)
        Set-CellFormula $shape 'LineWeight' "$(Convert-ToInvariantNumber $style.line_width) pt"
        Set-CellFormula $shape 'LinePattern' ([string](Resolve-LinePatternValue $style.line_pattern))
    }

    Set-CellFormula $shape 'Char.Color' (Convert-HexColorToFormula $style.font_color)
    Set-CellFormula $shape 'Char.Size' "$(Convert-ToInvariantNumber $style.font_size) pt"
    $fontId = Resolve-VisioFontId $Document $style.font_family
    $asianFontId = Resolve-VisioFontId $Document $style.asian_font_family
    $complexFontId = Resolve-VisioFontId $Document $style.complex_font_family

    $fontStyle = $style.font_style.ToLowerInvariant().Replace('-', '_')
    $fontStyleValue = switch ($fontStyle) {
        'bold' { 1 }
        'italic' { 2 }
        'bold_italic' { 3 }
        default { 0 }
    }
    if ([bool](Get-PropertyValue $Definition 'bold' $false)) {
        $fontStyleValue = $fontStyleValue -bor 1
    }
    Set-CellFormula $shape 'Char.Style' ([string]$fontStyleValue)
    if ($null -ne $fontId) {
        Set-CellFormula $shape 'Char.Font' ([string]$fontId)
    }
    if ($null -ne $asianFontId) {
        Set-CellFormula $shape 'Char.AsianFont' ([string]$asianFontId)
    }
    if ($null -ne $complexFontId) {
        Set-CellFormula $shape 'Char.ComplexScriptFont' ([string]$complexFontId)
    }

    $marginFormula = "$(Convert-ToInvariantNumber $style.text_margin) in"
    foreach ($marginCell in @('LeftMargin', 'RightMargin', 'TopMargin', 'BottomMargin')) {
        Set-CellFormula $shape $marginCell $marginFormula
    }
    if (-not $style.shadow) {
        Set-CellFormula $shape 'ShdwPattern' '0'
        Set-CellFormula $shape 'ShapeShdwShow' '0'
    }

    [void](Invoke-FormulaRichText $shape $Document $Definition $style $QualityResult)
    [void](Apply-ShapeTransform $shape $Definition $QualityResult)
    if ($null -ne $specialRepresentation) {
        Add-SpecialShapeRenderRecord $shape $Definition $specialRepresentation
    }

    return $shape
}
