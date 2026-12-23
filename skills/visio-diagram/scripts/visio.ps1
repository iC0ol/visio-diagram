[CmdletBinding()]
param(
    [string]$SpecPath,
    [switch]$ValidateOnly,
    [switch]$HealthCheck,
    [switch]$RegistrationCheck,
    [switch]$PublicationPdf,
    [switch]$Summary
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$script:SkillRoot = Split-Path -Parent $PSScriptRoot
$script:OperationContext = [ordered]@{
    stage = 'startup'
    item_type = $null
    item_id = $null
}
$script:Warnings = @()
$script:WarnedFonts = @{}
$script:FontResolutions = [ordered]@{}
$script:FormulaRenderRecords = @()
$script:TransformRenderRecords = @()
$script:Rotation3DRecords = @()
$script:SpecialShapeRenderRecords = @()
$script:MathTypeCapability = $null
$script:V2Compilation = $null
$script:RuntimeManifest = $null
$script:RuntimeManifestPath = $null
$script:PublicationPdfOutputs = @()
$script:RuntimeStartedAt = (Get-Date).ToUniversalTime().ToString('o')

$script:VisioEntryPoint = $PSCommandPath
$script:ScriptsDirectory = $PSScriptRoot

# Load a fixed set of function definitions. Only this file owns COM lifetime.
. (Join-Path $PSScriptRoot 'visio/Runtime.ps1')
. (Join-Path $PSScriptRoot 'visio/Common.ps1')
. (Join-Path $PSScriptRoot 'visio/Styles.ps1')
. (Join-Path $PSScriptRoot 'visio/Typography.ps1')
. (Join-Path $PSScriptRoot 'visio/Shapes.ps1')
. (Join-Path $PSScriptRoot 'visio/Quality.ps1')
. (Join-Path $PSScriptRoot 'visio/Specification.ps1')
. (Join-Path $PSScriptRoot 'visio/Assets.ps1')
. (Join-Path $PSScriptRoot 'visio/Connectors.ps1')
. (Join-Path $PSScriptRoot 'visio/ConnectorAudit.ps1')
. (Join-Path $PSScriptRoot 'visio/Export.ps1')

if ($MyInvocation.InvocationName -eq '.' -and -not $PSBoundParameters.Count) { return }

if ($RegistrationCheck) {
    $registration = Test-VisioRegistration
    $registration | ConvertTo-Json -Depth 8
    if ($registration.status -eq 'available') {
        exit 0
    }
    exit 1
}

if ($HealthCheck) {
    $health = Invoke-VisioHealthCheck
    $health | ConvertTo-Json -Depth 8
    if ($health.status -eq 'available') {
        exit 0
    }
    exit 1
}

if ([string]::IsNullOrWhiteSpace($SpecPath)) {
    try {
        Set-OperationContext 'arguments'
        throw 'Specify -SpecPath, -HealthCheck, or -RegistrationCheck.'
    }
    catch {
        Write-StructuredError $_
        exit 1
    }
}

$validated = $null
$qualityResult = $null
try {
    Set-OperationContext 'validation'
    $SpecPath = Resolve-InputSpecification $SpecPath
    $validated = Read-AndValidateSpecification $SpecPath
    if ($PublicationPdf) {
        Set-OperationContext 'validation.publication-pdf'
        $extensions = @($validated.export_paths | ForEach-Object { [IO.Path]::GetExtension($_) })
        if (@($extensions -eq '.svg').Count -ne 1 -or @($extensions -eq '.pdf').Count -ne 1) {
            throw 'PublicationPdf requires exactly one SVG and one native PDF export.'
        }
        $check = & (Get-PythonExecutable) -X utf8 -c "import sys; sys.path.insert(0, sys.argv[1]); import pypdf, PIL; from publication_pdf import dependency; dependency('edge'); dependency('poppler')" $PSScriptRoot 2>&1
        if ($LASTEXITCODE -ne 0) { throw "Check PYTHON, pypdf, Pillow, VISIO_EDGE and VISIO_POPPLER. $check" }
    }
    Set-OperationContext 'quality.static'
    $qualityResult = Invoke-StaticQualityCheck $validated
    Initialize-RuntimeManifest $validated
}
catch {
    Write-StructuredError $_
    exit 1
}

if ($ValidateOnly) {
    # The compiler also checks assets, groups, reference evidence and formulas.
    # Render mode merges these during finalization, never count them twice.
    $invalid = $false
    if ($null -ne $script:V2Compilation) {
        $audit = Get-Content -LiteralPath $validated.asset_audit_path -Raw -Encoding UTF8 | ConvertFrom-Json
        $invalid = $audit.status -eq 'fail'
        if ($null -eq $qualityResult) {
            $qualityResult = [ordered]@{ status = 'pass'; issues = @(); checks = @() }
        }
        $qualityResult.issues = @($qualityResult.issues) + @($audit.issues)
        $qualityResult.issue_count = $qualityResult.issues.Count
        $qualityResult.checks += 'compilation'
        if ($invalid) { $qualityResult.status = 'fail' }
        elseif (@($audit.issues | Where-Object { $_.severity -eq 'warning' }).Count) { $qualityResult.status = 'warning' }
    }
    $runStatus = if ($invalid) { 'failed' } else { 'validated' }
    Complete-RuntimeManifest -Status $runStatus -VisioApplication $null -Outputs @()
    $validationResult = [ordered]@{
        status = if ($invalid) { 'fail' } else { 'valid' }
        runtime_manifest = $script:RuntimeManifestPath
        specification = $validated.spec_path
        output = $validated.output_path
        exports = $validated.export_paths
        shape_count = $validated.shapes.Count
        connector_count = $validated.connectors.Count
        theme = [string](Get-PropertyValue $validated.specification 'theme' '')
        page_width = $validated.page_width
        page_height = $validated.page_height
        target_width_mm = $validated.target_width_mm
        raster_extent = $validated.raster_extent
        mode = $validated.mode
        asset_manifest = $validated.asset_manifest_path
        asset_audit = $validated.asset_audit_path
        quality = $qualityResult
        quality_report = $validated.quality_report_path
    }
    Write-DiagramResult $validationResult
    if ($invalid) { exit 2 }
    exit 0
}

$app = $null
$document = $null
$page = $null
$shapeMap = @{}
$connectorObjects = @()
$exportExpectations = @{}
$exportAudit = @()
$completed = $false
$failure = $null
$failureData = $null
$result = $null
$specification = $validated.specification
$keepOpen = [bool](Get-PropertyValue $specification 'keep_open' $false)

try {
    Set-OperationContext 'com.registration'
    $registration = Test-VisioRegistration
    if ($registration.status -ne 'available') {
        throw $registration.message
    }

    Set-OperationContext 'com.activation'
    $app = New-Object -ComObject Visio.Application
    $app.Visible = [bool](Get-PropertyValue $specification 'visible' $false)
    $app.AlertResponse = 7
    if ($null -ne $script:RuntimeManifest) {
        $script:RuntimeManifest.runtime.visio_version = [string]$app.Version
        Save-RuntimeManifest
    }

    Set-OperationContext 'document.open'
    if ($null -ne $validated.input_path) {
        $document = $app.Documents.Open($validated.input_path)
    }
    elseif ($null -ne $validated.template_path) {
        $document = $app.Documents.Add($validated.template_path)
    }
    else {
        $document = $app.Documents.Add('')
    }

    Set-OperationContext 'page.configure'
    $page = $app.ActivePage
    $pageDefinition = Get-PropertyValue $specification 'page'
    if ($null -ne $pageDefinition) {
        $pageName = [string](Get-PropertyValue $pageDefinition 'name' '')
        if (-not [string]::IsNullOrWhiteSpace($pageName)) {
            $page.Name = $pageName
        }
    }
    if ($null -ne $validated.page_width) {
        Set-CellFormula $page.PageSheet 'PageWidth' "$(Convert-ToInvariantNumber ([double]$validated.page_width)) in"
    }
    if ($null -ne $validated.page_height) {
        Set-CellFormula $page.PageSheet 'PageHeight' "$(Convert-ToInvariantNumber ([double]$validated.page_height)) in"
    }
    Set-OperationContext 'document.settings'
    [void](Apply-DocumentSettings -Document $document -Page $page -Definition (Get-PropertyValue $specification 'document_settings') -QualityResult $qualityResult)

    $clearDefault = $null -eq $validated.input_path
    $clearPage = [bool](Get-PropertyValue $specification 'clear_page' $clearDefault)
    if ($clearPage) {
        Set-OperationContext 'page.clear'
        for ($index = $page.Shapes.Count; $index -ge 1; $index--) {
            [void]($page.Shapes.Item($index).Delete())
        }
    }

    foreach ($shapeDefinition in $validated.shapes) {
        $shapeId = [string](Get-PropertyValue $shapeDefinition 'id')
        Set-OperationContext 'shape.draw' 'shape' $shapeId
        $shape = New-VisioShape `
            -Page $page `
            -Document $document `
            -Definition $shapeDefinition `
            -Theme $validated.theme `
            -Publication $validated.publication `
            -QualityResult $qualityResult
        if ($null -eq $shape) {
            throw "Shape '$shapeId' was not rendered. See formula_render for the fail-closed renderer evidence."
        }
        Apply-NamedConnectionPorts -Shape $shape -Definition $shapeDefinition
        $shapeMap[$shapeId] = $shape
    }

    $connectorIndex = 0
    foreach ($connectorDefinition in $validated.connectors) {
        $connectorIndex++
        $fromId = [string](Get-PropertyValue $connectorDefinition 'from')
        $toId = [string](Get-PropertyValue $connectorDefinition 'to')
        $connectorId = [string](Get-PropertyValue $connectorDefinition 'id' "$fromId->$toId#$connectorIndex")
        Set-OperationContext 'connector.draw' 'connector' $connectorId

        $connectorStyle = Get-EffectiveConnectorStyle $connectorDefinition $validated.theme
        $waypoints = @(Get-PropertyValue $connectorDefinition 'waypoints' @())
        $editBehavior = [string](Get-PropertyValue $connectorDefinition 'edit_behavior' '')
        $useEditStableOrthogonal = ($editBehavior -eq 'preserve_orthogonal_channel')
        $useExplicitOrthogonalChannel = ($editBehavior -eq 'preserve_explicit_orthogonal_channel')
        if ($waypoints.Count -gt 0 -and (-not $useEditStableOrthogonal -or $useExplicitOrthogonalChannel)) {
            $connector = New-WaypointConnector $page $validated $connectorDefinition
            $connectorObjects += $connector
        }
        else {
            $connector = $page.Drop($app.ConnectorToolDataObject, 0, 0)
            try { $connector.NameU = 'connector_' + ($connectorId -replace '[^A-Za-z0-9_]', '_') } catch {}
            $connectorObjects += $connector
            $routeValue = switch ($connectorStyle.route.ToLowerInvariant()) {
                'orthogonal' { 1 }
                'straight' { 2 }
                default { 0 }
            }
            Set-CellFormula $connector 'ShapeRouteStyle' ([string]$routeValue)
        }
        $explicitRouteStyle = Get-PropertyValue $connectorDefinition 'shape_route_style'
        if ($null -ne $explicitRouteStyle) {
            Set-CellFormula $connector 'ShapeRouteStyle' ([string][int]$explicitRouteStyle)
        }
        $conFixedCode = Get-PropertyValue $connectorDefinition 'con_fixed_code'
        if ($null -ne $conFixedCode) {
            Set-CellFormula $connector 'ConFixedCode' ([string][int]$conFixedCode)
        }

        $fromPort = [string](Get-PropertyValue $connectorDefinition 'from_port' '')
        $fromAnchor = Get-PropertyValue $connectorDefinition 'from_anchor'
        $fromSide = [string](Get-PropertyValue $connectorDefinition 'from_side' 'auto')
        $fromPortCell = if ([string]::IsNullOrWhiteSpace($fromPort)) { '' } else { "Connections.$fromPort.X" }
        if (-not [string]::IsNullOrWhiteSpace($fromPortCell) -and $shapeMap[$fromId].CellExistsU($fromPortCell, 0) -ne 0) {
            [void]($connector.CellsU('BeginX').GlueTo($shapeMap[$fromId].CellsU($fromPortCell)))
        }
        elseif ($null -ne $fromAnchor) {
            $fromPosition = Resolve-CustomAnchorPosition $fromAnchor "connector[$connectorId].from_anchor"
            [void]($connector.CellsU('BeginX').GlueToPos(
                $shapeMap[$fromId],
                $fromPosition[0],
                $fromPosition[1]
            ))
        }
        elseif ($fromSide -ne 'auto') {
            $fromPosition = Resolve-AnchorPosition $fromSide
            [void]($connector.CellsU('BeginX').GlueToPos(
                $shapeMap[$fromId],
                $fromPosition[0],
                $fromPosition[1]
            ))
        }
        else {
            $fromCellName = [string](Get-PropertyValue $connectorDefinition 'from_cell' 'PinX')
            [void]($connector.CellsU('BeginX').GlueTo($shapeMap[$fromId].CellsU($fromCellName)))
        }

        $toPort = [string](Get-PropertyValue $connectorDefinition 'to_port' '')
        $toAnchor = Get-PropertyValue $connectorDefinition 'to_anchor'
        $toSide = [string](Get-PropertyValue $connectorDefinition 'to_side' 'auto')
        $toPortCell = if ([string]::IsNullOrWhiteSpace($toPort)) { '' } else { "Connections.$toPort.X" }
        if (-not [string]::IsNullOrWhiteSpace($toPortCell) -and $shapeMap[$toId].CellExistsU($toPortCell, 0) -ne 0) {
            [void]($connector.CellsU('EndX').GlueTo($shapeMap[$toId].CellsU($toPortCell)))
        }
        elseif ($null -ne $toAnchor) {
            $toPosition = Resolve-CustomAnchorPosition $toAnchor "connector[$connectorId].to_anchor"
            [void]($connector.CellsU('EndX').GlueToPos(
                $shapeMap[$toId],
                $toPosition[0],
                $toPosition[1]
            ))
        }
        elseif ($toSide -ne 'auto') {
            $toPosition = Resolve-AnchorPosition $toSide
            [void]($connector.CellsU('EndX').GlueToPos(
                $shapeMap[$toId],
                $toPosition[0],
                $toPosition[1]
            ))
        }
        else {
            $toCellName = [string](Get-PropertyValue $connectorDefinition 'to_cell' 'PinX')
            [void]($connector.CellsU('EndX').GlueTo($shapeMap[$toId].CellsU($toCellName)))
        }
        if ($useEditStableOrthogonal) {
            Set-CellFormula $connector 'ShapeRouteStyle' '1'
            try { [void]$connector.Reroute() } catch { }
        }
        elseif ($useExplicitOrthogonalChannel) {
            Apply-ExplicitOrthogonalChannelFormula -Shape $connector -Definition $connectorDefinition
        }

        $connector.Text = [string](Get-PropertyValue $connectorDefinition 'text' '')
        Set-CellFormula $connector 'LineColor' (Convert-HexColorToFormula $connectorStyle.line)
        Set-CellFormula $connector 'LineWeight' "$(Convert-ToInvariantNumber $connectorStyle.line_width) pt"
        Set-CellFormula $connector 'LinePattern' ([string](Resolve-LinePatternValue $connectorStyle.line_pattern))
        Set-CellFormula $connector 'BeginArrow' ([string]$connectorStyle.begin_arrow)
        Set-CellFormula $connector 'EndArrow' ([string]$connectorStyle.end_arrow)
        $arrowSize = Resolve-ArrowSizeValue $connectorStyle.arrow_size
        Set-CellFormula $connector 'BeginArrowSize' ([string]$arrowSize)
        Set-CellFormula $connector 'EndArrowSize' ([string]$arrowSize)
        Set-CellFormula $connector 'Char.Color' (Convert-HexColorToFormula $connectorStyle.font_color)
        Set-CellFormula $connector 'Char.Size' "$(Convert-ToInvariantNumber $connectorStyle.font_size) pt"
        $connectorFontId = Resolve-VisioFontId $document $connectorStyle.font_family
        $connectorAsianFontId = Resolve-VisioFontId $document $connectorStyle.asian_font_family
        $connectorComplexFontId = Resolve-VisioFontId $document $connectorStyle.complex_font_family
        $connectorFontStyle = $connectorStyle.font_style.ToLowerInvariant().Replace('-', '_')
        $connectorFontStyleValue = switch ($connectorFontStyle) {
            'bold' { 1 }
            'italic' { 2 }
            'bold_italic' { 3 }
            default { 0 }
        }
        Set-CellFormula $connector 'Char.Style' ([string]$connectorFontStyleValue)
        if ($null -ne $connectorFontId) {
            Set-CellFormula $connector 'Char.Font' ([string]$connectorFontId)
        }
        if ($null -ne $connectorAsianFontId) {
            Set-CellFormula $connector 'Char.AsianFont' ([string]$connectorAsianFontId)
        }
        if ($null -ne $connectorComplexFontId) {
            Set-CellFormula $connector 'Char.ComplexScriptFont' ([string]$connectorComplexFontId)
        }
    }

    if ([bool](Get-PropertyValue $specification 'auto_layout' $false)) {
        Set-OperationContext 'page.layout'
        try {
            [void]($page.Layout())
        }
        catch {
            $script:Warnings += "Visio automatic layout failed: $($_.Exception.Message)"
        }
    }

    # Assets are imported before grouping so embedded pictures can join their
    # semantic module as first-class members.  Import order also decides paint
    # order, so the z-order pass below runs before the groups are formed.
    Set-OperationContext 'assets.import'
    [void](Import-DiagramAssets $page $shapeMap $validated $qualityResult)

    Set-OperationContext 'group.create'
    [void](New-VisioGroups $page $shapeMap $validated $qualityResult)

    Set-OperationContext 'connector.visibility'
    [void](Invoke-ConnectorVisibilityAudit $page $validated $connectorObjects $qualityResult)

    Set-OperationContext 'quality.rendered'
    Invoke-RenderedQualityCheck $validated $shapeMap $document $qualityResult

    Set-OperationContext 'document.save'
    $outputDirectory = Split-Path -Parent $validated.output_path
    if (-not (Test-Path -LiteralPath $outputDirectory)) {
        New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
    }

    $sameAsInput = $false
    if ($null -ne $validated.input_path) {
        $sameAsInput = [string]::Equals(
            $validated.input_path,
            $validated.output_path,
            [StringComparison]::OrdinalIgnoreCase
        )
    }
    if ($sameAsInput) {
        [void]($document.Save())
    }
    else {
        if ($validated.overwrite -and (Test-Path -LiteralPath $validated.output_path)) {
            Remove-Item -LiteralPath $validated.output_path -Force
        }
        [void]($document.SaveAs($validated.output_path))
    }

    $exportDpi = 300
    if ($null -ne $validated.theme) {
        $themePublication = Get-PropertyValue $validated.theme 'publication'
        $exportDpi = [int](Get-PropertyValue $themePublication 'export_dpi' $exportDpi)
    }
    if ($null -ne $validated.publication) {
        $exportDpi = [int](Get-PropertyValue $validated.publication 'export_dpi' $exportDpi)
    }
    $rasterExtensions = @('.png', '.jpg', '.jpeg', '.tif', '.tiff')
    foreach ($exportPath in $validated.export_paths) {
        Set-OperationContext 'export.file' 'export' $exportPath
        $exportDirectory = Split-Path -Parent $exportPath
        if (-not (Test-Path -LiteralPath $exportDirectory)) {
            New-Item -ItemType Directory -Path $exportDirectory -Force | Out-Null
        }
        if ($validated.overwrite -and (Test-Path -LiteralPath $exportPath)) {
            Remove-Item -LiteralPath $exportPath -Force
        }
        $extension = [IO.Path]::GetExtension($exportPath).ToLowerInvariant()
        if ($extension -eq '.pdf') {
            [void]($document.ExportAsFixedFormat(1, $exportPath, 1, 2))
        }
        elseif ($rasterExtensions -contains $extension) {
            $temporaryFrame = $null
            try {
                Set-OperationContext 'export.raster-settings' 'export' $exportPath
                $frameDefinition = Get-RasterExportFrame $page $validated
                if ($frameDefinition.use_frame) {
                    $temporaryFrame = New-TemporaryRasterFrame $page $frameDefinition.bounds
                }
                if ($frameDefinition.use_custom_size) {
                    $expectedWidth = [Math]::Max(1, [Math]::Round($frameDefinition.bounds.width * $exportDpi))
                    $expectedHeight = [Math]::Max(1, [Math]::Round($frameDefinition.bounds.height * $exportDpi))
                    if ($expectedWidth -gt 30000 -or $expectedHeight -gt 30000 -or
                        ($expectedWidth * $expectedHeight) -gt 200000000) {
                        throw "Requested raster export is too large: ${expectedWidth}x${expectedHeight}px."
                    }
                    [void]($app.Settings.SetRasterExportSize(3, $expectedWidth, $expectedHeight, 0))
                    $exportExpectations[$exportPath] = [ordered]@{
                        width_px = $expectedWidth
                        height_px = $expectedHeight
                    }
                }
                else {
                    [void]($app.Settings.SetRasterExportSize(2, 0, 0, 0))
                }
                [void]($app.Settings.SetRasterExportResolution(3, $exportDpi, $exportDpi, 0))
                Set-OperationContext 'export.file' 'export' $exportPath
                [void]($page.Export($exportPath))
            }
            finally {
                if ($null -ne $temporaryFrame) {
                    try { [void]$temporaryFrame.Delete() } catch {}
                }
            }
        }
        else {
            [void]($page.Export($exportPath))
        }
    }

    Set-OperationContext 'export.native-3d-svg'
    [void](Invoke-Native3DSvgAdapter -Validated $validated -ShapeMap $shapeMap -QualityResult $qualityResult)

    Set-OperationContext 'quality.exports'
    $exportAudit = @(Invoke-ExportQualityAudit $validated $exportExpectations $qualityResult)

    if ($PublicationPdf) {
        Set-OperationContext 'export.publication-pdf'
        $svgInput = @($validated.export_paths | Where-Object { [IO.Path]::GetExtension($_) -eq '.svg' })
        $pdfInput = @($validated.export_paths | Where-Object { [IO.Path]::GetExtension($_) -eq '.pdf' })
        $publicationOutput = [IO.Path]::ChangeExtension($validated.output_path, $null).TrimEnd('.') + '-publication.pdf'
        $pdfWidth = [double]$validated.target_width_mm
        if ($pdfWidth -le 0) { $pdfWidth = [double]$page.PageSheet.CellsU('PageWidth').ResultIU * 25.4 }
        $pdfHeight = [double](Get-PropertyValue $validated.publication 'height_mm' 0)
        if ($pdfHeight -le 0) { $pdfHeight = [double]$page.PageSheet.CellsU('PageHeight').ResultIU * 25.4 }
        $pdfArgs = @((Join-Path $PSScriptRoot 'publication_pdf.py'), '--svg', $svgInput[0], '--vsdx', $validated.output_path,
            '--native-pdf', $pdfInput[0], '--output', $publicationOutput, '--width-mm', (Convert-ToInvariantNumber $pdfWidth),
            '--height-mm', (Convert-ToInvariantNumber $pdfHeight))
        if ([bool](Get-PropertyValue $validated.specification 'overwrite' $false)) { $pdfArgs += '--overwrite' }
        $pdfReport = [IO.Path]::ChangeExtension($publicationOutput, '.export.json')
        $pdfLog = & (Get-PythonExecutable) -X utf8 @pdfArgs 2>&1
        if ($LASTEXITCODE -ne 0) { throw "Publication PDF export failed; see $pdfReport. $pdfLog" }
        $script:PublicationPdfOutputs = @($publicationOutput, $pdfReport, ([IO.Path]::ChangeExtension($publicationOutput, $null).TrimEnd('.') + '-poppler-600dpi.png'))
        $script:RuntimeManifest['pdf_roles'] = Get-Content -LiteralPath $pdfReport -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($null -ne $qualityResult) { $qualityResult['publication_pdf'] = $script:RuntimeManifest['pdf_roles'] }
    }

    Set-OperationContext 'quality.final'
    $qualityResult = Invoke-FinalQualityAudit $validated $qualityResult

    if ($null -ne $validated.quality_report_path -and $null -ne $qualityResult) {
        Set-OperationContext 'quality.report' 'quality-report' $validated.quality_report_path
        $qualityDirectory = Split-Path -Parent $validated.quality_report_path
        if (-not (Test-Path -LiteralPath $qualityDirectory)) {
            New-Item -ItemType Directory -Path $qualityDirectory -Force | Out-Null
        }
        $qualityJson = $qualityResult | ConvertTo-Json -Depth 40
        [IO.File]::WriteAllText(
            $validated.quality_report_path,
            $qualityJson,
            (New-Object System.Text.UTF8Encoding($false))
        )
    }

    $result = [ordered]@{
        status = 'ok'
        output = $validated.output_path
        exports = $validated.export_paths
        shape_count = $validated.shapes.Count
        connector_count = $validated.connectors.Count
        mode = $validated.mode
        theme = [string](Get-PropertyValue $specification 'theme' '')
        export_dpi = $exportDpi
        raster_extent = $validated.raster_extent
        target_width_mm = $validated.target_width_mm
        font_resolutions = @($script:FontResolutions.Values)
        export_audit = $exportAudit
        quality = $qualityResult
        quality_report = $validated.quality_report_path
        warnings = $script:Warnings
        kept_open = $keepOpen
        runtime_manifest = $script:RuntimeManifestPath
    }
    $completed = $true
}
catch {
    $failure = $_
    $failureData = Convert-ErrorRecordToData $_ $script:OperationContext
}
finally {
    if ($null -ne $app -and (-not $completed -or -not $keepOpen)) {
        try {
            [void]($app.Quit())
        }
        catch {
            if ($null -eq $failure) {
                Set-OperationContext 'cleanup.quit'
                $failure = $_
                $failureData = Convert-ErrorRecordToData $_ $script:OperationContext
            }
        }
    }

    $releaseObjects = @($connectorObjects) + @($shapeMap.Values) + @($page, $document, $app)
    foreach ($comObject in $releaseObjects) {
        if ($null -ne $comObject -and [Runtime.InteropServices.Marshal]::IsComObject($comObject)) {
            try {
                [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($comObject)
            }
            catch {
            }
        }
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}

if ($null -ne $failure) {
    Complete-RuntimeManifest -Status 'failed' -VisioApplication $null -Outputs @()
}
elseif ($completed) {
    $runtimeOutputs = @($validated.output_path) + @($validated.export_paths) + @($validated.quality_report_path) + $script:PublicationPdfOutputs
    $runStatus = if ((Get-PropertyValue $result.quality 'status') -eq 'fail') { 'failed' } else { 'ok' }
    if ($runStatus -eq 'failed') { $result.status = 'fail' }
    Complete-RuntimeManifest -Status $runStatus -VisioApplication $null -Outputs $runtimeOutputs
}

if ($null -ne $failure) {
    [Console]::Error.WriteLine(($failureData | ConvertTo-Json -Depth 8 -Compress))
    exit 1
}

Write-DiagramResult $result
if ($null -ne $result -and $null -ne $result.quality -and
    [string](Get-PropertyValue $result.quality 'status' '') -eq 'fail') {
    exit 2
}
