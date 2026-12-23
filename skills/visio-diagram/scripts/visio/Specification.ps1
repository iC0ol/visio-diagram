function Read-AndValidateSpecification {
    param([Parameter(Mandatory = $true)][string]$Path)

    $resolvedSpecPath = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $Path).Path)
    $baseDirectory = Split-Path -Parent $resolvedSpecPath
    try {
        $specification = Get-Content -Raw -Encoding UTF8 -LiteralPath $resolvedSpecPath |
            ConvertFrom-Json
    }
    catch {
        throw "Cannot parse JSON specification '$resolvedSpecPath': $($_.Exception.Message)"
    }

    $version = Get-PropertyValue $specification 'version'
    if ([int]$version -ne 1) {
        throw 'version must be 1.'
    }

    $theme = Get-ThemeDefinition $specification
    $publication = Get-PropertyValue $specification 'publication'
    $hardConstraints = Get-PropertyValue $specification 'hard_constraints'
    if ($null -ne $hardConstraints) {
        $formulaMode = ([string](Get-PropertyValue $hardConstraints 'formula_mode' 'none')).ToLowerInvariant()
        if (@('none', 'native_rich_text', 'mathtype', 'svg_asset') -notcontains $formulaMode) {
            throw "hard_constraints.formula_mode has unsupported value '$formulaMode'."
        }
        $cjkSize = Get-PropertyValue $hardConstraints 'cjk_font_size_pt'
        if ($null -ne $cjkSize) {
            Assert-PositiveNumber $cjkSize 'hard_constraints.cjk_font_size_pt'
        }
        foreach ($booleanField in @('allow_font_shrink', 'require_native_shapes', 'require_glued_connectors')) {
            $booleanValue = Get-PropertyValue $hardConstraints $booleanField
            if ($null -ne $booleanValue -and $booleanValue -isnot [bool]) {
                throw "hard_constraints.$booleanField must be boolean."
            }
        }
    }
    if ($null -ne $publication) {
        foreach ($field in @(
            'width_mm',
            'height_mm',
            'target_width_mm',
            'font_size_pt',
            'min_font_size_pt',
            'min_line_width_pt',
            'margin_mm'
        )) {
            $value = Get-PropertyValue $publication $field
            if ($null -ne $value) {
                Assert-PositiveNumber $value "publication.$field"
            }
        }
        $rasterPadding = Get-PropertyValue $publication 'raster_padding_mm'
        if ($null -ne $rasterPadding) {
            Assert-NonNegativeNumber $rasterPadding 'publication.raster_padding_mm'
        }
        $column = [string](Get-PropertyValue $publication 'column' '')
        if (-not [string]::IsNullOrWhiteSpace($column) -and
            @('single', 'double') -notcontains $column.ToLowerInvariant()) {
            throw "publication.column must be 'single' or 'double'."
        }
        $rasterExtent = [string](Get-PropertyValue $publication 'raster_extent' '')
        if (-not [string]::IsNullOrWhiteSpace($rasterExtent) -and
            @('page', 'drawing', 'drawing_with_padding') -notcontains $rasterExtent.ToLowerInvariant()) {
            throw "publication.raster_extent must be page, drawing, or drawing_with_padding."
        }
        $exportDpi = Get-PropertyValue $publication 'export_dpi'
        if ($null -ne $exportDpi) {
            Assert-PositiveNumber $exportDpi 'publication.export_dpi'
            if ([double]$exportDpi -lt 72 -or [double]$exportDpi -gt 2400) {
                throw 'publication.export_dpi must be between 72 and 2400.'
            }
        }
    }

    $outputValue = [string](Get-PropertyValue $specification 'output')
    if ([string]::IsNullOrWhiteSpace($outputValue)) {
        throw 'output is required.'
    }
    $outputPath = Resolve-DiagramPath $outputValue $baseDirectory
    if ([IO.Path]::GetExtension($outputPath).ToLowerInvariant() -ne '.vsdx') {
        throw 'output must have a .vsdx extension.'
    }

    $inputPath = $null
    $inputValue = [string](Get-PropertyValue $specification 'input' '')
    if (-not [string]::IsNullOrWhiteSpace($inputValue)) {
        $inputPath = Resolve-DiagramPath $inputValue $baseDirectory
        if (-not (Test-Path -LiteralPath $inputPath -PathType Leaf)) {
            throw "input does not exist: $inputPath"
        }
        if (@('.vsdx', '.vsd') -notcontains [IO.Path]::GetExtension($inputPath).ToLowerInvariant()) {
            throw 'input must have a .vsdx or .vsd extension.'
        }
    }

    $templatePath = $null
    $templateValue = [string](Get-PropertyValue $specification 'template' '')
    if (-not [string]::IsNullOrWhiteSpace($templateValue)) {
        if ($null -ne $inputPath) {
            throw 'input and template cannot be used together.'
        }
        $templatePath = Resolve-DiagramPath $templateValue $baseDirectory
        if (-not (Test-Path -LiteralPath $templatePath -PathType Leaf)) {
            throw "template does not exist: $templatePath"
        }
        if (@('.vstx', '.vst') -notcontains [IO.Path]::GetExtension($templatePath).ToLowerInvariant()) {
            throw 'template must have a .vstx or .vst extension.'
        }
    }

    $shapeList = @(Get-PropertyValue $specification 'shapes' @())
    $allowedKinds = @(
        'rectangle',
        'rounded_rectangle',
        'ellipse',
        'diamond',
        'parallelogram',
        'polygon',
        'hexagon',
        'triangle',
        'bow_tie',
        'denoise_icon',
        'snowflake',
        'switch',
        'trapezoid',
        'brace',
        'cube',
        'cylinder',
        'token',
        'concat',
        'skip_connection',
        'u_net',
        'process',
        'terminator',
        'decision',
        'input_output'
    )
    $shapeIds = @{}
    $shapeIndex = 0

    foreach ($shape in $shapeList) {
        $shapeIndex++
        Set-OperationContext 'validation.shape' 'shape' "shape#$shapeIndex"
        $id = [string](Get-PropertyValue $shape 'id')
        if ([string]::IsNullOrWhiteSpace($id)) {
            throw 'Every shape requires a non-empty id.'
        }
        Set-OperationContext 'validation.shape' 'shape' $id
        if ($shapeIds.ContainsKey($id)) {
            throw "Duplicate shape id: $id"
        }
        $shapeIds[$id] = $true

        $kind = ([string](Get-PropertyValue $shape 'kind')).ToLowerInvariant().Replace('-', '_')
        if ($allowedKinds -notcontains $kind) {
            throw "Unsupported kind '$kind' for shape '$id'."
        }
        if ($kind -eq 'triangle') {
            $triangleDirection = ([string](Get-PropertyValue $shape 'triangle_direction' 'right')).ToLowerInvariant()
            if (@('left', 'right', 'up', 'down') -notcontains $triangleDirection) {
                throw "Unsupported triangle_direction '$triangleDirection' for shape '$id'."
            }
        }
        if ($kind -eq 'trapezoid') {
            $trapezoidDirection = ([string](Get-PropertyValue $shape 'trapezoid_direction' 'up')).ToLowerInvariant()
            if (@('left', 'right', 'up', 'down') -notcontains $trapezoidDirection) {
                throw "Unsupported trapezoid_direction '$trapezoidDirection' for shape '$id'."
            }
        }
        if ($kind -eq 'polygon') {
            $points = @(Get-PropertyValue $shape 'points' @())
            if ($points.Count -lt 3) {
                throw "Polygon shape '$id' requires at least three points."
            }
            foreach ($point in $points) {
                Assert-Number (Get-PropertyValue $point 'x') "shapes[$id].points.x"
                Assert-Number (Get-PropertyValue $point 'y') "shapes[$id].points.y"
            }
        }

        Assert-Number (Get-PropertyValue $shape 'x') "shapes[$id].x"
        Assert-Number (Get-PropertyValue $shape 'y') "shapes[$id].y"
        Assert-PositiveNumber (Get-PropertyValue $shape 'width') "shapes[$id].width"
        Assert-PositiveNumber (Get-PropertyValue $shape 'height') "shapes[$id].height"
        Assert-Color (Get-PropertyValue $shape 'fill') "shapes[$id].fill" -AllowNone
        Assert-Color (Get-PropertyValue $shape 'line') "shapes[$id].line"
        Assert-Color (Get-PropertyValue $shape 'font_color') "shapes[$id].font_color"

        $fontSize = Get-PropertyValue $shape 'font_size'
        if ($null -ne $fontSize) {
            Assert-PositiveNumber $fontSize "shapes[$id].font_size"
        }
        $lineWidth = Get-PropertyValue $shape 'line_width'
        if ($null -ne $lineWidth) {
            Assert-PositiveNumber $lineWidth "shapes[$id].line_width"
        }
        $textMargin = Get-PropertyValue $shape 'text_margin'
        if ($null -ne $textMargin) {
            Assert-NonNegativeNumber $textMargin "shapes[$id].text_margin"
        }
        $rounding = Get-PropertyValue $shape 'rounding'
        if ($null -ne $rounding) {
            Assert-NonNegativeNumber $rounding "shapes[$id].rounding"
        }

        $fontStyle = [string](Get-PropertyValue $shape 'font_style' '')
        if (-not [string]::IsNullOrWhiteSpace($fontStyle) -and
            @('regular', 'bold', 'italic', 'bold_italic', 'bold-italic') -notcontains $fontStyle.ToLowerInvariant()) {
            throw "Unsupported font_style '$fontStyle' for shape '$id'."
        }
        $align = [string](Get-PropertyValue $shape 'align' '')
        if (-not [string]::IsNullOrWhiteSpace($align) -and
            @('left', 'center', 'right') -notcontains $align.ToLowerInvariant()) {
            throw "Unsupported align '$align' for shape '$id'."
        }
        $verticalAlign = [string](Get-PropertyValue $shape 'vertical_align' '')
        if (-not [string]::IsNullOrWhiteSpace($verticalAlign) -and
            @('top', 'middle', 'bottom') -notcontains $verticalAlign.ToLowerInvariant()) {
            throw "Unsupported vertical_align '$verticalAlign' for shape '$id'."
        }
        $linePattern = Get-PropertyValue $shape 'line_pattern'
        if ($null -ne $linePattern) {
            [void](Resolve-LinePatternValue $linePattern)
        }
        foreach ($transformField in @('angle', 'rotation')) {
            $transformValue = Get-PropertyValue $shape $transformField
            if ($null -ne $transformValue) {
                Assert-Number $transformValue "shapes[$id].$transformField"
            }
        }
        $rotation3d = Get-PropertyValue $shape 'rotation_3d'
        if ($null -ne $rotation3d) {
            foreach ($angleField in @('x_deg', 'y_deg', 'z_deg', 'perspective_deg')) {
                $rotationValue = Get-PropertyValue $rotation3d $angleField
                if ($null -ne $rotationValue) {
                    Assert-Number $rotationValue "shapes[$id].rotation_3d.$angleField"
                }
            }
            $rotationType = Get-PropertyValue $rotation3d 'type' 1
            Assert-Number $rotationType "shapes[$id].rotation_3d.type"
            if ([int]$rotationType -lt 0 -or [int]$rotationType -gt 6) {
                throw "shapes[$id].rotation_3d.type must be between 0 and 6."
            }
            $keepTextFlat = Get-PropertyValue $rotation3d 'keep_text_flat'
            if ($null -ne $keepTextFlat -and $keepTextFlat -isnot [bool]) {
                throw "shapes[$id].rotation_3d.keep_text_flat must be boolean."
            }
        }
        $ports = Get-PropertyValue $shape 'ports'
        if ($null -ne $ports) {
            foreach ($portProperty in @($ports.PSObject.Properties)) {
                $port = $portProperty.Value
                $portX = Get-PropertyValue $port 'x'
                $portY = Get-PropertyValue $port 'y'
                Assert-Number $portX "shapes[$id].ports.$($portProperty.Name).x"
                Assert-Number $portY "shapes[$id].ports.$($portProperty.Name).y"
                if ([double]$portX -lt 0 -or [double]$portX -gt 1 -or
                    [double]$portY -lt 0 -or [double]$portY -gt 1) {
                    throw "shapes[$id].ports.$($portProperty.Name) must use normalized coordinates in [0,1]."
                }
            }
        }
        $formula = Get-PropertyValue $shape 'formula'
        if ($null -ne $formula) {
            $formulaMode = ([string](Get-PropertyValue $formula 'mode' 'native_rich_text')).ToLowerInvariant()
            if (@('native_rich_text', 'mathtype', 'svg_asset') -notcontains $formulaMode) {
                throw "shapes[$id].formula.mode must be native_rich_text, mathtype, or svg_asset."
            }
            if ($formulaMode -eq 'native_rich_text') {
                $formulaText = [string](Get-PropertyValue $formula 'display_text' (Get-PropertyValue $formula 'text' (Get-PropertyValue $shape 'text' '')))
                $runText = ((@(Get-PropertyValue $formula 'runs' @()) | ForEach-Object { [string](Get-PropertyValue $_ 'text' '') }) -join '')
                if ($runText -ne $formulaText) {
                    throw "shapes[$id].formula.runs must concatenate exactly to formula.display_text."
                }
                if (Test-FormulaDisplaySyntax $formulaText) {
                    throw "shapes[$id].formula.display_text must not contain visible '_' or '^' syntax markers."
                }
            }
            if ($formulaMode -eq 'mathtype') {
                $mathml = [string](Get-PropertyValue $formula 'mathml' '')
                if ($mathml -notmatch '<math') {
                    throw "shapes[$id].formula.mathml must contain MathML for mathtype mode."
                }
            }
        }
    }

    foreach ($shape in $shapeList) {
        $shapeId = [string](Get-PropertyValue $shape 'id')
        foreach ($exception in @(Get-PropertyValue $shape 'overlap_exceptions' @())) {
            $targetId = [string](Get-PropertyValue $exception 'target_id' '')
            $reason = [string](Get-PropertyValue $exception 'reason' '')
            if ([string]::IsNullOrWhiteSpace($targetId) -or
                $targetId -eq $shapeId -or
                -not $shapeIds.ContainsKey($targetId) -or
                [string]::IsNullOrWhiteSpace($reason)) {
                throw "shapes[$shapeId].overlap_exceptions requires an exact different target_id and non-empty reason."
            }
        }
    }

    $connectorList = @(Get-PropertyValue $specification 'connectors' @())
    $connectorIds = @{}
    $connectorIndex = 0
    foreach ($connector in $connectorList) {
        $connectorIndex++
        $fromId = [string](Get-PropertyValue $connector 'from')
        $toId = [string](Get-PropertyValue $connector 'to')
        $connectorId = [string](Get-PropertyValue $connector 'id' "$fromId->$toId#$connectorIndex")
        Set-OperationContext 'validation.connector' 'connector' $connectorId
        if ($connectorIds.ContainsKey($connectorId)) {
            throw "Duplicate connector id: $connectorId"
        }
        $connectorIds[$connectorId] = $true
        if (-not $shapeIds.ContainsKey($fromId)) {
            throw "Connector references unknown from id: $fromId"
        }
        if (-not $shapeIds.ContainsKey($toId)) {
            throw "Connector references unknown to id: $toId"
        }
        Assert-Color (Get-PropertyValue $connector 'line') "connector[$fromId->$toId].line"

        $lineWidth = Get-PropertyValue $connector 'line_width'
        if ($null -ne $lineWidth) {
            Assert-PositiveNumber $lineWidth "connector[$fromId->$toId].line_width"
        }

        foreach ($cellField in @('from_cell', 'to_cell')) {
            $cellValue = [string](Get-PropertyValue $connector $cellField '')
            if (-not [string]::IsNullOrWhiteSpace($cellValue) -and
                $cellValue -notmatch '^[A-Za-z0-9_.]+$') {
                throw "connector[$fromId->$toId].$cellField contains an invalid cell name."
            }
        }

        foreach ($sideField in @('from_side', 'to_side')) {
            $sideValue = [string](Get-PropertyValue $connector $sideField '')
            if (-not [string]::IsNullOrWhiteSpace($sideValue) -and
                @('auto', 'left', 'right', 'top', 'bottom') -notcontains $sideValue.ToLowerInvariant()) {
                throw "connector[$connectorId].$sideField has unsupported value '$sideValue'."
            }
        }
        foreach ($anchorField in @('from_anchor', 'to_anchor')) {
            $anchorValue = Get-PropertyValue $connector $anchorField
            if ($null -ne $anchorValue) {
                [void](Resolve-CustomAnchorPosition $anchorValue "connector[$connectorId].$anchorField")
            }
        }
        $route = [string](Get-PropertyValue $connector 'route' '')
        if (-not [string]::IsNullOrWhiteSpace($route) -and
            @('auto', 'orthogonal', 'straight') -notcontains $route.ToLowerInvariant()) {
            throw "connector[$connectorId].route has unsupported value '$route'."
        }
        $conFixedCode = Get-PropertyValue $connector 'con_fixed_code'
        if ($null -ne $conFixedCode) {
            Assert-Number $conFixedCode "connector[$connectorId].con_fixed_code"
            if ([int]$conFixedCode -lt 0 -or [int]$conFixedCode -gt 3) {
                throw "connector[$connectorId].con_fixed_code must be between 0 and 3."
            }
        }
        $linePattern = Get-PropertyValue $connector 'line_pattern'
        if ($null -ne $linePattern) {
            [void](Resolve-LinePatternValue $linePattern)
        }
        $arrowSize = Get-PropertyValue $connector 'arrow_size'
        if ($null -ne $arrowSize) {
            [void](Resolve-ArrowSizeValue $arrowSize)
        }
        $connectorFontStyle = [string](Get-PropertyValue $connector 'font_style' '')
        if (-not [string]::IsNullOrWhiteSpace($connectorFontStyle) -and
            @('regular', 'bold', 'italic', 'bold_italic', 'bold-italic') -notcontains $connectorFontStyle.ToLowerInvariant()) {
            throw "Unsupported font_style '$connectorFontStyle' for connector '$connectorId'."
        }
        $connectorRole = [string](Get-PropertyValue $connector 'role' '')
        if (-not [string]::IsNullOrWhiteSpace($connectorRole) -and
            @('flow', 'dependency', 'reject', 'config', 'feedback') -notcontains $connectorRole.ToLowerInvariant()) {
            throw "Unsupported role '$connectorRole' for connector '$connectorId'."
        }
    }

    $page = Get-PropertyValue $specification 'page'
    $pageWidth = $null
    $pageHeight = $null
    if ($null -ne $page) {
        $pageWidthValue = Get-PropertyValue $page 'width'
        $pageHeightValue = Get-PropertyValue $page 'height'
        if ($null -ne $pageWidthValue) {
            Assert-PositiveNumber $pageWidthValue 'page.width'
            $pageWidth = [double]$pageWidthValue
        }
        if ($null -ne $pageHeightValue) {
            Assert-PositiveNumber $pageHeightValue 'page.height'
            $pageHeight = [double]$pageHeightValue
        }
    }
    if ($null -eq $pageWidth -and $null -ne $publication) {
        $widthMillimeters = Get-PropertyValue $publication 'width_mm'
        if ($null -eq $widthMillimeters) {
            $column = [string](Get-PropertyValue $publication 'column' '')
            if ($column.ToLowerInvariant() -eq 'single') {
                $widthMillimeters = 85
            }
            elseif ($column.ToLowerInvariant() -eq 'double') {
                $widthMillimeters = 180
            }
        }
        if ($null -ne $widthMillimeters) {
            $pageWidth = Convert-MillimetersToInches ([double]$widthMillimeters)
        }
    }
    if ($null -eq $pageHeight -and $null -ne $publication) {
        $heightMillimeters = Get-PropertyValue $publication 'height_mm'
        if ($null -ne $heightMillimeters) {
            $pageHeight = Convert-MillimetersToInches ([double]$heightMillimeters)
        }
    }

    $themePublication = if ($null -ne $theme) { Get-PropertyValue $theme 'publication' } else { $null }
    $publicationSources = @()
    foreach ($source in @($publication, $themePublication)) {
        if ($null -ne $source) {
            $publicationSources += $source
        }
    }
    if ($publicationSources.Count -eq 0) {
        $publicationSources = @([pscustomobject]@{})
    }
    $rasterExtent = [string](Get-FirstDefinedValue `
        -Sources $publicationSources `
        -Name 'raster_extent' `
        -Default 'drawing')
    $rasterPaddingMillimeters = [double](Get-FirstDefinedValue `
        -Sources $publicationSources `
        -Name 'raster_padding_mm' `
        -Default 3)
    $targetWidthMillimeters = Get-FirstDefinedValue `
        -Sources $publicationSources `
        -Name 'target_width_mm'
    if ($null -eq $targetWidthMillimeters -and $null -ne $pageWidth) {
        $targetWidthMillimeters = [double]$pageWidth * 25.4
    }

    $quality = Get-PropertyValue $specification 'quality'
    if ($null -ne $quality) {
        foreach ($ratioField in @('min_content_width_ratio', 'min_content_height_ratio')) {
            $ratioValue = Get-PropertyValue $quality $ratioField
            if ($null -ne $ratioValue) {
                Assert-PositiveNumber $ratioValue "quality.$ratioField"
                if ([double]$ratioValue -gt 1) {
                    throw "quality.$ratioField must be greater than 0 and at most 1."
                }
            }
        }
    }

    $exportPaths = @()
    foreach ($exportValue in @(Get-PropertyValue $specification 'exports' @())) {
        $exportPath = Resolve-DiagramPath ([string]$exportValue) $baseDirectory
        $extension = [IO.Path]::GetExtension($exportPath).ToLowerInvariant()
        if (@('.png', '.svg', '.emf', '.jpg', '.jpeg', '.tif', '.tiff', '.pdf') -notcontains $extension) {
            throw "Unsupported export extension '$extension'."
        }
        $exportPaths += $exportPath
    }

    $qualityReportPath = $null
    if ($null -ne $quality -and [bool](Get-PropertyValue $quality 'enabled' $false)) {
        $qualityReportValue = [string](Get-PropertyValue $quality 'report' '')
        if ([string]::IsNullOrWhiteSpace($qualityReportValue)) {
            $qualityReportPath = [IO.Path]::ChangeExtension($outputPath, '.quality.json')
        }
        else {
            $qualityReportPath = Resolve-DiagramPath $qualityReportValue $baseDirectory
        }
    }

    $overwrite = Get-PropertyValue $specification 'overwrite' $false
    if ($overwrite -isnot [bool]) { throw 'overwrite must be a JSON boolean.' }
    $allOutputs = @($outputPath) + $exportPaths
    if ($null -ne $qualityReportPath) {
        $allOutputs += $qualityReportPath
    }
    if (@($allOutputs | Sort-Object -Unique).Count -ne $allOutputs.Count -or
        $allOutputs -contains $resolvedSpecPath -or
        ($null -ne $inputPath -and $qualityReportPath -eq $inputPath)) {
        throw 'Output paths must be distinct from each other and the source specification.'
    }
    if (-not $overwrite) {
        foreach ($pathToCheck in $allOutputs) {
            if (Test-Path -LiteralPath $pathToCheck) {
                throw "Output already exists; choose another path or set overwrite to true: $pathToCheck"
            }
        }
    }

    return [ordered]@{
        spec_path = $resolvedSpecPath
        base_directory = $baseDirectory
        specification = $specification
        output_path = $outputPath
        input_path = $inputPath
        template_path = $templatePath
        export_paths = $exportPaths
        shapes = $shapeList
        connectors = $connectorList
        overwrite = $overwrite
        theme = $theme
        publication = $publication
        page_width = $pageWidth
        page_height = $pageHeight
        target_width_mm = $targetWidthMillimeters
        hard_constraints = $hardConstraints
        raster_extent = $rasterExtent.ToLowerInvariant()
        raster_padding_mm = $rasterPaddingMillimeters
        quality_report_path = $qualityReportPath
        mode = [string](Get-PropertyValue $specification '_mode' 'native')
        asset_manifest_path = [string](Get-PropertyValue $specification '_asset_manifest' '')
        asset_audit_path = [string](Get-PropertyValue $specification '_asset_audit' '')
        render_audit_path = [string](Get-PropertyValue $specification '_render_audit' '')
        connector_visibility_audit_path = [string](Get-PropertyValue $specification '_connector_visibility_audit' '')
        connector_routing_audit_path = [string](Get-PropertyValue $specification '_connector_routing_audit' '')
    }
}
