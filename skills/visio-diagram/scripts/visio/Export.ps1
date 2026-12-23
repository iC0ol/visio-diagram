function Get-RasterExportFrame {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Validated
    )

    $extent = [string]$Validated.raster_extent
    if ($extent -eq 'drawing') {
        return [ordered]@{
            extent = 'drawing'
            bounds = $null
            use_frame = $false
            use_custom_size = $false
        }
    }

    if ($extent -eq 'page') {
        $pageWidth = if ($null -ne $Validated.page_width) {
            [double]$Validated.page_width
        }
        else {
            [double]$Page.PageSheet.CellsU('PageWidth').ResultIU
        }
        $pageHeight = if ($null -ne $Validated.page_height) {
            [double]$Validated.page_height
        }
        else {
            [double]$Page.PageSheet.CellsU('PageHeight').ResultIU
        }
        return [ordered]@{
            extent = 'page'
            bounds = [ordered]@{
                left = 0.0
                bottom = 0.0
                right = $pageWidth
                top = $pageHeight
                width = $pageWidth
                height = $pageHeight
            }
            use_frame = $true
            use_custom_size = $true
        }
    }

    $bounds = Get-PageVisualBoundingBox $Page $Validated
    if ($null -eq $bounds) {
        throw 'Cannot determine drawing bounds for raster export.'
    }
    $padding = Convert-MillimetersToInches ([double]$Validated.raster_padding_mm)
    $bounds.left -= $padding
    $bounds.bottom -= $padding
    $bounds.right += $padding
    $bounds.top += $padding
    $bounds.width = $bounds.right - $bounds.left
    $bounds.height = $bounds.top - $bounds.bottom
    return [ordered]@{
        extent = 'drawing_with_padding'
        bounds = $bounds
        use_frame = $true
        use_custom_size = $true
    }
}

function New-TemporaryRasterFrame {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Bounds
    )

    $frame = $Page.DrawRectangle($Bounds.left, $Bounds.bottom, $Bounds.right, $Bounds.top)
    try { $frame.NameU = '__codex_export_frame' } catch {}
    Set-CellFormula $frame 'LinePattern' '0'
    Set-CellFormula $frame 'FillPattern' '1'
    Set-CellFormula $frame 'FillForegnd' 'RGB(255,255,255)'
    Set-CellFormula $frame 'FillBkgnd' 'RGB(255,255,255)'
    Set-CellFormula $frame 'ShdwPattern' '0'
    [void]$frame.SendToBack()
    return $frame
}

function Get-RasterArtifactInfo {
    param([Parameter(Mandatory = $true)][string]$Path)

    Add-Type -AssemblyName System.Drawing
    $image = [Drawing.Image]::FromFile($Path)
    try {
        return [ordered]@{
            path = $Path
            type = 'raster'
            width_px = [int]$image.Width
            height_px = [int]$image.Height
            dpi_x = [Math]::Round([double]$image.HorizontalResolution, 3)
            dpi_y = [Math]::Round([double]$image.VerticalResolution, 3)
        }
    }
    finally {
        $image.Dispose()
    }
}

function Invoke-ExportQualityAudit {
    param(
        [Parameter(Mandatory = $true)][object]$Validated,
        [Parameter(Mandatory = $true)][hashtable]$ExportExpectations,
        [AllowNull()][object]$QualityResult
    )

    $artifacts = @()
    $rasterExtensions = @('.png', '.jpg', '.jpeg', '.tif', '.tiff')
    foreach ($exportPath in $Validated.export_paths) {
        $extension = [IO.Path]::GetExtension($exportPath).ToLowerInvariant()
        if ($rasterExtensions -contains $extension) {
            $artifact = Get-RasterArtifactInfo $exportPath
            $expected = if ($ExportExpectations.ContainsKey($exportPath)) {
                $ExportExpectations[$exportPath]
            }
            else {
                $null
            }
            if ($null -ne $expected) {
                $artifact.expected_width_px = $expected.width_px
                $artifact.expected_height_px = $expected.height_px
                if ([Math]::Abs($artifact.width_px - $expected.width_px) -gt 2 -or
                    [Math]::Abs($artifact.height_px - $expected.height_px) -gt 2) {
                    Add-QualityIssue $QualityResult ([ordered]@{
                        code = 'export-dimensions'
                        severity = 'warning'
                        path = $exportPath
                        actual = "$($artifact.width_px)x$($artifact.height_px)"
                        expected = "$($expected.width_px)x$($expected.height_px)"
                        message = "Raster export dimensions differ from the requested physical page and DPI."
                    })
                }
            }
            $artifacts += $artifact
        }
        elseif ($extension -eq '.svg') {
            $svg = Get-Content -Raw -Encoding UTF8 -LiteralPath $exportPath
            $fontFamilies = @([regex]::Matches($svg, 'font-family\s*:\s*([^;}]+)') | ForEach-Object {
                $_.Groups[1].Value.Trim().Trim("'").Trim('"')
            } | Sort-Object -Unique)
            $artifacts += [ordered]@{
                path = $exportPath
                type = 'svg'
                font_families = $fontFamilies
            }

            $quality = Get-PropertyValue $Validated.specification 'quality'
            if ($null -ne $QualityResult -and [bool](Get-PropertyValue $quality 'check_fonts' $true)) {
                $expectedFonts = @($script:FontResolutions.Values | ForEach-Object {
                    [string](Get-PropertyValue $_ 'resolved' '')
                } | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object {
                    Get-FontCanonicalName $_
                } | Sort-Object -Unique)
                foreach ($fontFamily in $fontFamilies) {
                    if ($expectedFonts.Count -gt 0 -and $expectedFonts -notcontains (Get-FontCanonicalName $fontFamily)) {
                        Add-QualityIssue $QualityResult ([ordered]@{
                            code = 'font-substitution'
                            severity = 'warning'
                            path = $exportPath
                            actual_font = $fontFamily
                            expected_fonts = $expectedFonts
                            message = "SVG export substituted font '$fontFamily'."
                        })
                    }
                }
            }
        }
    }

    if ($null -ne $QualityResult) {
        Add-QualityCheck $QualityResult 'export-dimensions'
        $QualityResult.export_audit = $artifacts
    }
    return $artifacts
}

function Invoke-Native3DSvgAdapter {
    param(
        [Parameter(Mandatory = $true)][object]$Validated,
        [Parameter(Mandatory = $true)][hashtable]$ShapeMap,
        [AllowNull()][object]$QualityResult
    )

    $svgPath = @($Validated.export_paths | Where-Object {
            [IO.Path]::GetExtension([string]$_).ToLowerInvariant() -eq '.svg'
        } | Select-Object -First 1)
    if ($svgPath.Count -eq 0) { return $null }
    $records = @()
    foreach ($definition in @($Validated.shapes)) {
        $rotation = Get-PropertyValue $definition 'rotation_3d'
        if ($null -eq $rotation) { continue }
        $id = [string](Get-PropertyValue $definition 'id' '')
        if (-not $ShapeMap.ContainsKey($id)) { continue }
        $shape = $ShapeMap[$id]
        $readAngle = {
            param([string]$CellName)
            if ($shape.CellExistsU($CellName, 0) -eq 0) { return 0.0 }
            $degrees = ([double]$shape.CellsU($CellName).ResultIU) * 180.0 / [Math]::PI
            return (($degrees % 360.0) + 360.0) % 360.0
        }
        $records += [ordered]@{
            id = $id
            kind = [string](Get-PropertyValue $definition 'kind' 'rectangle')
            projection_3d = Get-PropertyValue $definition 'projection_3d'
            pin_x = [double]$shape.CellsU('PinX').ResultIU
            pin_y = [double]$shape.CellsU('PinY').ResultIU
            width = [double]$shape.CellsU('Width').ResultIU
            height = [double]$shape.CellsU('Height').ResultIU
            rotation_3d = [ordered]@{
                x_deg = (& $readAngle 'RotationXAngle')
                y_deg = (& $readAngle 'RotationYAngle')
                z_deg = (& $readAngle 'RotationZAngle')
                perspective_deg = (& $readAngle 'Perspective')
                type = [int][Math]::Round([double]$shape.CellsU('RotationType').ResultIU)
                keep_text_flat = ([int][Math]::Round([double]$shape.CellsU('KeepTextFlat').ResultIU) -ne 0)
            }
        }
    }
    $statePath = [IO.Path]::ChangeExtension([string]$svgPath[0], '.native-3d-state.json')
    $auditPath = [IO.Path]::ChangeExtension([string]$svgPath[0], '.native-3d-svg-audit.json')
    $state = [ordered]@{
        source_vsdx = [string]$Validated.output_path
        source = 'transient-com-before-saved-vsdx-readback'
        shapes = $records
        connectors = @($Validated.connectors | ForEach-Object {
                [ordered]@{
                    id = [string](Get-PropertyValue $_ 'id' '')
                    to_side = [string](Get-PropertyValue $_ 'to_side' '')
                    enforce_port_entry_direction = [bool](Get-PropertyValue $_ 'enforce_port_entry_direction' $false)
                }
            })
    }
    [IO.File]::WriteAllText(
        $statePath,
        ($state | ConvertTo-Json -Depth 10),
        (New-Object System.Text.UTF8Encoding($false))
    )
    $adapter = Join-Path $script:ScriptsDirectory 'adapt-svg-3d.py'
    $result = Invoke-PythonJsonTool -ScriptPath $adapter -Arguments @(
        '--svg', [string]$svgPath[0],
        '--state', $statePath,
        '--audit', $auditPath
    ) -AllowFailure
    if ($null -ne $QualityResult) {
        $QualityResult | Add-Member -NotePropertyName native_3d_svg -NotePropertyValue $result -Force
        if ($null -eq $result -or [string](Get-PropertyValue $result 'status' 'fail') -ne 'pass') {
            Add-QualityIssue $QualityResult ([ordered]@{
                code = 'native-3d-svg-adapter-failed'
                severity = 'critical'
                path = [string]$svgPath[0]
                message = 'The final SVG could not preserve the supported native 3-D projection.'
            })
        }
    }
    return $result
}
