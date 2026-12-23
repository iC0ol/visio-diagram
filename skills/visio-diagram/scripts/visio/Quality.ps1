function Get-RelativeLuminance {
    param([Parameter(Mandatory = $true)][string]$Color)

    $components = @(
        ([Convert]::ToInt32($Color.Substring(1, 2), 16) / 255.0),
        ([Convert]::ToInt32($Color.Substring(3, 2), 16) / 255.0),
        ([Convert]::ToInt32($Color.Substring(5, 2), 16) / 255.0)
    )
    $linear = foreach ($component in $components) {
        if ($component -le 0.03928) {
            $component / 12.92
        }
        else {
            [Math]::Pow((($component + 0.055) / 1.055), 2.4)
        }
    }
    return (0.2126 * $linear[0]) + (0.7152 * $linear[1]) + (0.0722 * $linear[2])
}

function Get-ContrastRatio {
    param(
        [Parameter(Mandatory = $true)][string]$ColorA,
        [Parameter(Mandatory = $true)][string]$ColorB
    )

    $luminanceA = Get-RelativeLuminance $ColorA
    $luminanceB = Get-RelativeLuminance $ColorB
    $lighter = [Math]::Max($luminanceA, $luminanceB)
    $darker = [Math]::Min($luminanceA, $luminanceB)
    return ($lighter + 0.05) / ($darker + 0.05)
}

function Add-QualityCheck {
    param(
        [AllowNull()][object]$QualityResult,
        [Parameter(Mandatory = $true)][string]$Check
    )

    if ($null -eq $QualityResult) {
        return
    }
    $checks = @($QualityResult.checks)
    if ($checks -notcontains $Check) {
        $QualityResult.checks = @($checks + $Check)
    }
}

function Add-QualityIssue {
    param(
        [AllowNull()][object]$QualityResult,
        [Parameter(Mandatory = $true)][object]$Issue
    )

    if ($null -eq $QualityResult) {
        return
    }
    $QualityResult.issues = @(@($QualityResult.issues) + $Issue)
    $QualityResult.issue_count = @($QualityResult.issues).Count
    $QualityResult.status = if ($QualityResult.issue_count -eq 0) { 'pass' } else { 'warning' }
}

function Test-BoxContains {
    param(
        [Parameter(Mandatory = $true)][object]$Outer,
        [Parameter(Mandatory = $true)][object]$Inner
    )

    return ($Outer.left -le $Inner.left -and $Outer.right -ge $Inner.right -and
        $Outer.bottom -le $Inner.bottom -and $Outer.top -ge $Inner.top)
}

function Test-AllowedShapeOverlap {
    param(
        [Parameter(Mandatory = $true)][object]$FirstShape,
        [Parameter(Mandatory = $true)][object]$SecondShape,
        [Parameter(Mandatory = $true)][object]$FirstBox,
        [Parameter(Mandatory = $true)][object]$SecondBox
    )

    $firstId = [string](Get-PropertyValue $FirstShape 'id' '')
    $secondId = [string](Get-PropertyValue $SecondShape 'id' '')
    foreach ($pair in @(
        [ordered]@{ source = $FirstShape; target_id = $secondId },
        [ordered]@{ source = $SecondShape; target_id = $firstId }
    )) {
        foreach ($exception in @(Get-PropertyValue $pair.source 'overlap_exceptions' @())) {
            if ([string](Get-PropertyValue $exception 'target_id' '') -eq $pair.target_id -and
                -not [string]::IsNullOrWhiteSpace([string](Get-PropertyValue $exception 'reason' ''))) {
                return $true
            }
        }
    }
    if ([bool](Get-PropertyValue $FirstShape 'intentional_overlap' $false) -or
        [bool](Get-PropertyValue $SecondShape 'intentional_overlap' $false)) {
        return $true
    }
    if ([bool](Get-PropertyValue $FirstShape 'allows_children' $false) -and
        (Test-BoxContains $FirstBox $SecondBox)) {
        return $true
    }
    if ([bool](Get-PropertyValue $SecondShape 'allows_children' $false) -and
        (Test-BoxContains $SecondBox $FirstBox)) {
        return $true
    }
    return $false
}

function Invoke-StaticQualityCheck {
    param([Parameter(Mandatory = $true)][object]$Validated)

    $quality = Get-PropertyValue $Validated.specification 'quality'
    if ($null -eq $quality -or -not [bool](Get-PropertyValue $quality 'enabled' $false)) {
        return $null
    }

    $issues = @()
    $publication = Get-PropertyValue $Validated.specification 'publication'
    $themePublication = if ($null -ne $Validated.theme) {
        Get-PropertyValue $Validated.theme 'publication'
    }
    else {
        $null
    }
    $qualitySources = @($quality)
    foreach ($optionalSource in @($publication, $themePublication)) {
        if ($null -ne $optionalSource) {
            $qualitySources += $optionalSource
        }
    }
    $minimumFontSize = [double](Get-FirstDefinedValue `
        -Sources $qualitySources `
        -Name 'min_font_size_pt' `
        -Default 8)
    $minimumLineWidth = [double](Get-FirstDefinedValue `
        -Sources $qualitySources `
        -Name 'min_line_width_pt' `
        -Default 0.5)
    $marginMillimeters = [double](Get-FirstDefinedValue `
        -Sources $qualitySources `
        -Name 'margin_mm' `
        -Default 5)
    $margin = Convert-MillimetersToInches $marginMillimeters
    $bounds = @{}
    $shapeDefinitionsById = @{}
    $targetWidthMillimeters = $Validated.target_width_mm
    $effectiveScale = 1.0
    if ($null -ne $targetWidthMillimeters -and $null -ne $Validated.page_width) {
        $pageWidthMillimeters = [double]$Validated.page_width * 25.4
        $effectiveScale = [double]$targetWidthMillimeters / $pageWidthMillimeters
    }

    foreach ($shape in $Validated.shapes) {
        $id = [string](Get-PropertyValue $shape 'id')
        $x = [double](Get-PropertyValue $shape 'x')
        $y = [double](Get-PropertyValue $shape 'y')
        $width = [double](Get-PropertyValue $shape 'width')
        $height = [double](Get-PropertyValue $shape 'height')
        [double]$transformAngle = Get-PropertyValue $shape 'angle' (Get-PropertyValue $shape 'rotation' 0)
        $angleRadians = $transformAngle * [Math]::PI / 180.0
        $cosine = [Math]::Abs([Math]::Cos($angleRadians))
        $sine = [Math]::Abs([Math]::Sin($angleRadians))
        $boxWidth = ($width * $cosine) + ($height * $sine)
        $boxHeight = ($width * $sine) + ($height * $cosine)
        $box = [ordered]@{
            left = $x - ($boxWidth / 2.0)
            right = $x + ($boxWidth / 2.0)
            bottom = $y - ($boxHeight / 2.0)
            top = $y + ($boxHeight / 2.0)
        }
        $bounds[$id] = $box
        $shapeDefinitionsById[$id] = $shape

        if ($null -ne $Validated.page_width -and $null -ne $Validated.page_height) {
            if ($box.left -lt $margin -or $box.bottom -lt $margin -or
                $box.right -gt ($Validated.page_width - $margin) -or
                $box.top -gt ($Validated.page_height - $margin)) {
                $issues += [ordered]@{
                    code = 'page-margin'
                    severity = 'warning'
                    shape_id = $id
                    message = "Shape '$id' enters the ${marginMillimeters}mm page margin."
                }
            }
        }

        $style = Get-EffectiveShapeStyle $shape $Validated.theme $publication
        $effectiveFontSize = $style.font_size * $effectiveScale
        if ($effectiveFontSize -lt $minimumFontSize) {
            $issues += [ordered]@{
                code = if ($effectiveScale -eq 1.0) { 'minimum-font-size' } else { 'effective-font-size' }
                severity = 'warning'
                shape_id = $id
                value = [Math]::Round($effectiveFontSize, 2)
                message = "Shape '$id' is $([Math]::Round($effectiveFontSize, 2))pt at final width, below ${minimumFontSize}pt."
            }
        }
        if ($style.line_width -lt $minimumLineWidth) {
            $issues += [ordered]@{
                code = 'minimum-line-width'
                severity = 'warning'
                shape_id = $id
                value = $style.line_width
                message = "Shape '$id' uses a $($style.line_width)pt line, below ${minimumLineWidth}pt."
            }
        }
        if ($style.fill -ne 'none' -and
            -not [string]::IsNullOrWhiteSpace([string](Get-PropertyValue $shape 'text' ''))) {
            $contrast = Get-ContrastRatio $style.font_color $style.fill
            if ($contrast -lt 4.5) {
                $issues += [ordered]@{
                    code = 'text-contrast'
                    severity = 'warning'
                    shape_id = $id
                    value = [Math]::Round($contrast, 2)
                    message = "Shape '$id' text contrast is below 4.5:1."
                }
            }
        }
    }

    foreach ($connector in $Validated.connectors) {
        $connectorId = [string](Get-PropertyValue $connector 'id' '')
        if ([string]::IsNullOrWhiteSpace($connectorId)) {
            $connectorId = "$(Get-PropertyValue $connector 'from')->$(Get-PropertyValue $connector 'to')"
        }
        $connectorStyle = Get-EffectiveConnectorStyle $connector $Validated.theme
        $effectiveConnectorFontSize = $connectorStyle.font_size * $effectiveScale
        if (-not [string]::IsNullOrWhiteSpace([string](Get-PropertyValue $connector 'text' '')) -and
            $effectiveConnectorFontSize -lt $minimumFontSize) {
            $issues += [ordered]@{
                code = if ($effectiveScale -eq 1.0) { 'minimum-font-size' } else { 'effective-font-size' }
                severity = 'warning'
                connector_id = $connectorId
                value = [Math]::Round($effectiveConnectorFontSize, 2)
                message = "Connector '$connectorId' text is $([Math]::Round($effectiveConnectorFontSize, 2))pt at final width, below ${minimumFontSize}pt."
            }
        }
        if ($connectorStyle.line_width -lt $minimumLineWidth) {
            $issues += [ordered]@{
                code = 'minimum-line-width'
                severity = 'warning'
                connector_id = $connectorId
                value = $connectorStyle.line_width
                message = "Connector '$connectorId' uses a $($connectorStyle.line_width)pt line, below ${minimumLineWidth}pt."
            }
        }
    }

    if ([bool](Get-PropertyValue $quality 'check_overlap' $true)) {
        $shapeIds = @($bounds.Keys)
        for ($first = 0; $first -lt $shapeIds.Count; $first++) {
            for ($second = $first + 1; $second -lt $shapeIds.Count; $second++) {
                $firstId = $shapeIds[$first]
                $secondId = $shapeIds[$second]
                $firstBox = $bounds[$firstId]
                $secondBox = $bounds[$secondId]
                $overlapWidth = [Math]::Min($firstBox.right, $secondBox.right) -
                    [Math]::Max($firstBox.left, $secondBox.left)
                $overlapHeight = [Math]::Min($firstBox.top, $secondBox.top) -
                    [Math]::Max($firstBox.bottom, $secondBox.bottom)
                if ($overlapWidth -gt 0.01 -and $overlapHeight -gt 0.01) {
                    if (Test-AllowedShapeOverlap `
                            -FirstShape $shapeDefinitionsById[$firstId] `
                            -SecondShape $shapeDefinitionsById[$secondId] `
                            -FirstBox $firstBox `
                            -SecondBox $secondBox) {
                        continue
                    }
                    $issues += [ordered]@{
                        code = 'shape-overlap'
                        severity = 'warning'
                        shape_ids = @($firstId, $secondId)
                        message = "Shapes '$firstId' and '$secondId' overlap."
                    }
                }
            }
        }
    }

    $minimumContentWidthRatio = Get-PropertyValue $quality 'min_content_width_ratio'
    $minimumContentHeightRatio = Get-PropertyValue $quality 'min_content_height_ratio'
    if ($bounds.Count -gt 0 -and $null -ne $Validated.page_width -and $null -ne $Validated.page_height -and
        ($null -ne $minimumContentWidthRatio -or $null -ne $minimumContentHeightRatio)) {
        $contentLeft = ($bounds.Values | ForEach-Object { $_.left } | Measure-Object -Minimum).Minimum
        $contentRight = ($bounds.Values | ForEach-Object { $_.right } | Measure-Object -Maximum).Maximum
        $contentBottom = ($bounds.Values | ForEach-Object { $_.bottom } | Measure-Object -Minimum).Minimum
        $contentTop = ($bounds.Values | ForEach-Object { $_.top } | Measure-Object -Maximum).Maximum
        $widthRatio = ($contentRight - $contentLeft) / [double]$Validated.page_width
        $heightRatio = ($contentTop - $contentBottom) / [double]$Validated.page_height
        if ($null -ne $minimumContentWidthRatio -and $widthRatio -lt [double]$minimumContentWidthRatio) {
            $issues += [ordered]@{
                code = 'content-coverage'
                severity = 'warning'
                axis = 'width'
                value = [Math]::Round($widthRatio, 3)
                message = "Drawing uses only $([Math]::Round($widthRatio * 100, 1))% of page width."
            }
        }
        if ($null -ne $minimumContentHeightRatio -and $heightRatio -lt [double]$minimumContentHeightRatio) {
            $issues += [ordered]@{
                code = 'content-coverage'
                severity = 'warning'
                axis = 'height'
                value = [Math]::Round($heightRatio, 3)
                message = "Drawing uses only $([Math]::Round($heightRatio * 100, 1))% of page height."
            }
        }
    }

    return [ordered]@{
        status = if ($issues.Count -eq 0) { 'pass' } else { 'warning' }
        issue_count = $issues.Count
        issues = $issues
        checks = @(
            'page-margin',
            'shape-overlap',
            'minimum-font-size',
            'effective-font-size',
            'minimum-line-width',
            'content-coverage',
            'text-contrast'
        )
    }
}

function Get-VisioBoundingBox {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][int]$Flags
    )

    [double]$left = 0
    [double]$bottom = 0
    [double]$right = 0
    [double]$top = 0
    [void]$Shape.BoundingBox($Flags, [ref]$left, [ref]$bottom, [ref]$right, [ref]$top)
    return [ordered]@{
        left = $left
        bottom = $bottom
        right = $right
        top = $top
        width = $right - $left
        height = $top - $bottom
    }
}

function Get-PageVisualBoundingBox {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Validated
    )

    try {
        [double]$left = 0
        [double]$bottom = 0
        [double]$right = 0
        [double]$top = 0
        [void]$Page.VisualBoundingBox(6, [ref]$left, [ref]$bottom, [ref]$right, [ref]$top)
        if ($right -gt $left -and $top -gt $bottom) {
            return [ordered]@{
                left = $left
                bottom = $bottom
                right = $right
                top = $top
                width = $right - $left
                height = $top - $bottom
            }
        }
    }
    catch {
        $script:Warnings += "Visual bounding box fallback used: $($_.Exception.Message)"
    }

    $leftValues = @()
    $rightValues = @()
    $bottomValues = @()
    $topValues = @()
    foreach ($shape in $Validated.shapes) {
        $x = [double](Get-PropertyValue $shape 'x')
        $y = [double](Get-PropertyValue $shape 'y')
        $width = [double](Get-PropertyValue $shape 'width')
        $height = [double](Get-PropertyValue $shape 'height')
        $leftValues += $x - ($width / 2)
        $rightValues += $x + ($width / 2)
        $bottomValues += $y - ($height / 2)
        $topValues += $y + ($height / 2)
    }
    if ($leftValues.Count -eq 0) {
        return $null
    }
    $left = ($leftValues | Measure-Object -Minimum).Minimum
    $right = ($rightValues | Measure-Object -Maximum).Maximum
    $bottom = ($bottomValues | Measure-Object -Minimum).Minimum
    $top = ($topValues | Measure-Object -Maximum).Maximum
    return [ordered]@{
        left = $left
        bottom = $bottom
        right = $right
        top = $top
        width = $right - $left
        height = $top - $bottom
    }
}

function Invoke-RenderedQualityCheck {
    param(
        [Parameter(Mandatory = $true)][object]$Validated,
        [Parameter(Mandatory = $true)][hashtable]$ShapeMap,
        [Parameter(Mandatory = $true)][object]$Document,
        [AllowNull()][object]$QualityResult
    )

    if ($null -eq $QualityResult) {
        return
    }
    $quality = Get-PropertyValue $Validated.specification 'quality'
    if ([bool](Get-PropertyValue $quality 'check_text_overflow' $true)) {
        Add-QualityCheck $QualityResult 'text-overflow'
        foreach ($definition in $Validated.shapes) {
            $id = [string](Get-PropertyValue $definition 'id')
            $text = [string](Get-PropertyValue $definition 'text' '')
            if ([string]::IsNullOrWhiteSpace($text)) {
                continue
            }
            # These special kinds render their visual glyph as native child
            # geometry and deliberately clear Shape.Text.  Auditing the
            # declaration text against the composite/group bounds would flag
            # a non-existent text box as overflow (notably legacy switch
            # fixtures that use a Unicode glyph as source notation).
            $kind = ([string](Get-PropertyValue $definition 'kind' 'rectangle')).ToLowerInvariant()
            if ($kind -in @('brace', 'switch', 'concat', 'skip_connection', 'denoise_icon', 'snowflake')) {
                continue
            }
            try {
                $shapeBounds = Get-VisioBoundingBox $ShapeMap[$id] 1
                $textBounds = Get-VisioBoundingBox $ShapeMap[$id] 2
                $tolerance = 0.015
                if ($textBounds.left -lt ($shapeBounds.left - $tolerance) -or
                    $textBounds.right -gt ($shapeBounds.right + $tolerance) -or
                    $textBounds.bottom -lt ($shapeBounds.bottom - $tolerance) -or
                    $textBounds.top -gt ($shapeBounds.top + $tolerance)) {
                    Add-QualityIssue $QualityResult ([ordered]@{
                        code = 'text-overflow'
                        severity = 'warning'
                        shape_id = $id
                        message = "Shape '$id' text extends outside its upright bounds."
                    })
                }
            }
            catch {
                $script:Warnings += "Text overflow check failed for '$id': $($_.Exception.Message)"
            }
        }
    }

    if ($script:FormulaRenderRecords.Count -gt 0) {
        Add-QualityCheck $QualityResult 'formula-rich-text'
        $formulaIssues = @($script:FormulaRenderRecords | ForEach-Object { @($_.issues) })
        $QualityResult.formula_render = [ordered]@{
            status = if ($formulaIssues.Count -eq 0 -and (@($script:FormulaRenderRecords | Where-Object { -not $_.applied }).Count -eq 0)) { 'pass' } else { 'fail' }
            formula_count = $script:FormulaRenderRecords.Count
            formulas = $script:FormulaRenderRecords
            issues = $formulaIssues
            issue_count = $formulaIssues.Count
        }
    }

    $hardConstraints = Get-PropertyValue $Validated.specification 'hard_constraints'
    $requiredCjkFont = [string](Get-PropertyValue $hardConstraints 'cjk_font_family' '')
    $requiredCjkSize = Get-PropertyValue $hardConstraints 'cjk_font_size_pt'
    if (-not [string]::IsNullOrWhiteSpace($requiredCjkFont) -or $null -ne $requiredCjkSize) {
        Add-QualityCheck $QualityResult 'hard-constraint-cjk-rendered-font'
        foreach ($definition in @($Validated.shapes)) {
            $shapeId = [string](Get-PropertyValue $definition 'id' '')
            $text = [string](Get-PropertyValue $definition 'text' '')
            if ([string]::IsNullOrWhiteSpace($text) -or $text -notmatch '[\u3400-\u4DBF\u4E00-\u9FFF]') {
                continue
            }
            $renderedShape = $ShapeMap[$shapeId]
            if ($null -eq $renderedShape) {
                Add-QualityIssue $QualityResult ([ordered]@{
                    code = 'hard-constraint-cjk-rendered-missing'
                    severity = 'critical'
                    shape_id = $shapeId
                    message = 'CJK font hard constraint could not inspect the rendered shape.'
                })
                continue
            }
            try {
                $actualFontId = [int]$renderedShape.CellsU('Char.AsianFont').ResultIU
                $actualFont = [string]$Document.Fonts.Item($actualFontId).Name
                $actualSize = [double]$renderedShape.CellsU('Char.Size').Result('pt')
                if (-not [string]::IsNullOrWhiteSpace($requiredCjkFont) -and
                    (Get-FontCanonicalName $actualFont) -ne (Get-FontCanonicalName $requiredCjkFont)) {
                    Add-QualityIssue $QualityResult ([ordered]@{
                        code = 'hard-constraint-cjk-rendered-font'
                        severity = 'critical'
                        shape_id = $shapeId
                        expected = $requiredCjkFont
                        actual = $actualFont
                        message = 'Rendered CJK font does not match the hard constraint.'
                    })
                }
                if ($null -ne $requiredCjkSize -and $actualSize -lt ([double]$requiredCjkSize - 0.01)) {
                    Add-QualityIssue $QualityResult ([ordered]@{
                        code = 'hard-constraint-cjk-rendered-size'
                        severity = 'critical'
                        shape_id = $shapeId
                        expected = [double]$requiredCjkSize
                        actual = [Math]::Round($actualSize, 3)
                        message = 'Rendered CJK text is below the hard font-size constraint.'
                    })
                }
            }
            catch {
                Add-QualityIssue $QualityResult ([ordered]@{
                    code = 'hard-constraint-cjk-rendered-audit-failed'
                    severity = 'critical'
                    shape_id = $shapeId
                    message = "Rendered CJK font audit failed: $($_.Exception.Message)"
                })
            }
        }
    }
    if ($script:TransformRenderRecords.Count -gt 0) {
        Add-QualityCheck $QualityResult 'shape-transform'
        $QualityResult.transform_audit = [ordered]@{
            status = if (@($script:TransformRenderRecords | Where-Object { -not $_.applied }).Count -eq 0) { 'pass' } else { 'fail' }
            shape_count = $script:TransformRenderRecords.Count
            shapes = $script:TransformRenderRecords
        }
    }
    if ($script:Rotation3DRecords.Count -gt 0) {
        Add-QualityCheck $QualityResult 'rotation-3d-readback'
        $rotationIssues = @($script:Rotation3DRecords | ForEach-Object { @($_.issues) })
        $QualityResult.rotation_3d_audit = [ordered]@{
            status = if ($rotationIssues.Count -eq 0) { 'pass' } else { 'fail' }
            shape_count = $script:Rotation3DRecords.Count
            shapes = $script:Rotation3DRecords
            issues = $rotationIssues
        }
    }

    if ($script:SpecialShapeRenderRecords.Count -gt 0) {
        Add-QualityCheck $QualityResult 'special-shape-geometry'
        $specialIssues = @()
        foreach ($record in @($script:SpecialShapeRenderRecords)) {
            $minimumChildren = switch ([string]$record.representation) {
                'native_multiface_group' { 3 }
                'native_cylinder_group' { 3 }
                'native_switch_group' { 4 }
                'native_concat_group' {
                    # A normal concat glyph has upper/lower/output primitives.
                    # The reference's left-facing variant instead has one main
                    # leftward arrow plus one native lower orthogonal feeder.
                    if ([string]$record.legend_direction -eq 'left') { 2 } else { 3 }
                }
                default { 0 }
            }
            if ([int]$record.subshape_count -lt $minimumChildren) {
                $issue = [ordered]@{
                    code = 'special-shape-geometry-missing'
                    severity = 'critical'
                    shape_id = $record.id
                    expected_min_subshapes = $minimumChildren
                    actual_subshapes = [int]$record.subshape_count
                    message = 'Special shape did not retain the required native geometry or grouped child shapes.'
                }
                $specialIssues += $issue
                Add-QualityIssue $QualityResult $issue
            }
        }
        $QualityResult.special_shape_audit = [ordered]@{
            status = if ($specialIssues.Count -eq 0) { 'pass' } else { 'fail' }
            shapes = $script:SpecialShapeRenderRecords
            issues = $specialIssues
            issue_count = $specialIssues.Count
        }
    }

    Add-QualityCheck $QualityResult 'font-resolution'
    $QualityResult.font_resolutions = @($script:FontResolutions.Values)
    if ([bool](Get-PropertyValue $quality 'check_fonts' $true)) {
        foreach ($resolution in @($script:FontResolutions.Values)) {
            if ([string]::IsNullOrWhiteSpace([string](Get-PropertyValue $resolution 'resolved' ''))) {
                Add-QualityIssue $QualityResult ([ordered]@{
                    code = 'font-resolution'
                    severity = 'warning'
                    requested = @(Get-PropertyValue $resolution 'requested' @())
                    message = "None of the requested fonts could be applied."
                })
            }
        }
    }
}

function Invoke-FinalQualityAudit {
    param(
        [Parameter(Mandatory = $true)][object]$Validated,
        [AllowNull()][object]$QualityResult
    )

    if ($null -eq $QualityResult) {
        return $null
    }
    if ([string]::IsNullOrWhiteSpace([string](Get-PropertyValue $Validated 'render_audit_path' ''))) {
        return $QualityResult
    }

    $interimPath = [IO.Path]::ChangeExtension([string]$Validated.render_audit_path, '.interim.json')
    [IO.File]::WriteAllText(
        $interimPath,
        ($QualityResult | ConvertTo-Json -Depth 12),
        (New-Object System.Text.UTF8Encoding($false))
    )
    $arguments = @(
        '--quality-in', $interimPath,
        '--quality-out', [string]$Validated.render_audit_path,
        '--compiled-spec', [string]$Validated.spec_path
    )
    if (-not [string]::IsNullOrWhiteSpace([string](Get-PropertyValue $Validated 'asset_audit_path' ''))) {
        $arguments += @('--asset-audit', [string]$Validated.asset_audit_path)
    }
    foreach ($exportPath in $Validated.export_paths) {
        $arguments += @('--export', [string]$exportPath)
    }
    $auditor = Join-Path $script:ScriptsDirectory 'audit-render.py'
    [void](Invoke-PythonJsonTool -ScriptPath $auditor -Arguments $arguments -AllowFailure)
    return Get-Content -Raw -Encoding UTF8 -LiteralPath ([string]$Validated.render_audit_path) | ConvertFrom-Json
}
