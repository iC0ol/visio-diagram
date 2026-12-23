function Set-OperationContext {
    param(
        [Parameter(Mandatory = $true)][string]$Stage,
        [AllowNull()][string]$ItemType = $null,
        [AllowNull()][string]$ItemId = $null
    )

    $script:OperationContext.stage = $Stage
    $script:OperationContext.item_type = $ItemType
    $script:OperationContext.item_id = $ItemId
}

function Convert-ErrorRecordToData {
    param(
        [Parameter(Mandatory = $true)]
        [System.Management.Automation.ErrorRecord]$ErrorRecord,
        [AllowNull()][object]$Context = $script:OperationContext
    )

    $exception = $ErrorRecord.Exception
    $hresult = $null
    if ($null -ne $exception) {
        $unsignedHresult = [BitConverter]::ToUInt32(
            [BitConverter]::GetBytes([int]$exception.HResult),
            0
        )
        $hresult = '0x{0:X8}' -f $unsignedHresult
    }

    $position = $null
    if ($null -ne $ErrorRecord.InvocationInfo -and
        -not [string]::IsNullOrWhiteSpace($ErrorRecord.InvocationInfo.PositionMessage)) {
        $position = $ErrorRecord.InvocationInfo.PositionMessage.Trim()
    }

    return [ordered]@{
        status = 'error'
        stage = Get-PropertyValue $Context 'stage' 'unknown'
        item_type = Get-PropertyValue $Context 'item_type'
        item_id = Get-PropertyValue $Context 'item_id'
        exception_type = if ($null -ne $exception) { $exception.GetType().FullName } else { $null }
        hresult = $hresult
        message = if ($null -ne $exception) { $exception.Message } else { [string]$ErrorRecord }
        script_stack_trace = $ErrorRecord.ScriptStackTrace
        position = $position
    }
}

function Write-StructuredError {
    param(
        [Parameter(Mandatory = $true)]
        [System.Management.Automation.ErrorRecord]$ErrorRecord,
        [AllowNull()][object]$Context = $script:OperationContext
    )

    $payload = Convert-ErrorRecordToData $ErrorRecord $Context
    [Console]::Error.WriteLine(($payload | ConvertTo-Json -Depth 8 -Compress))
}

function Get-PythonExecutable {
    foreach ($candidate in @($env:PYTHON, 'python')) {
        if ([string]::IsNullOrWhiteSpace($candidate)) {
            continue
        }
        $command = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $command) {
            return $command.Source
        }
    }
    throw 'Python is required for specification v2 layout and publication audits.'
}

function Invoke-PythonJsonTool {
    param(
        [Parameter(Mandatory = $true)][string]$ScriptPath,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [switch]$AllowFailure
    )

    $python = Get-PythonExecutable
    $output = & $python -X utf8 $ScriptPath @Arguments 2>&1
    $exitCode = $LASTEXITCODE
    $text = (($output | Out-String).Trim())
    if ($exitCode -ne 0 -and -not ($AllowFailure -and $exitCode -eq 2)) {
        throw "Python tool failed ($ScriptPath): $text"
    }
    if ([string]::IsNullOrWhiteSpace($text)) {
        return $null
    }
    $lastLine = @($text -split "(`r`n|`n|`r)") | Where-Object {
        -not [string]::IsNullOrWhiteSpace($_)
    } | Select-Object -Last 1
    return $lastLine | ConvertFrom-Json
}

function Resolve-InputSpecification {
    param([Parameter(Mandatory = $true)][string]$Path)

    $resolvedSpecPath = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $Path).Path)
    $specification = Get-Content -Raw -Encoding UTF8 -LiteralPath $resolvedSpecPath | ConvertFrom-Json
    $version = [int](Get-PropertyValue $specification 'version' 1)
    if ($version -eq 1) {
        $script:V2Compilation = $null
        return $resolvedSpecPath
    }
    if ($version -ne 2) {
        throw 'version must be 1 or 2.'
    }

    $compiler = Join-Path $script:ScriptsDirectory 'compile-layout.py'
    $compileArgs = @('--spec', $resolvedSpecPath)
    if ($PublicationPdf) { $compileArgs += '--publication-pdf' }
    $compilation = Invoke-PythonJsonTool -ScriptPath $compiler -Arguments $compileArgs
    $script:V2Compilation = $compilation
    return [string](Get-PropertyValue $compilation 'compiled_spec')
}

function Test-VisioRegistration {
    $type = [type]::GetTypeFromProgID('Visio.Application')
    if ($null -eq $type) {
        return [ordered]@{
            status = 'unavailable'
            prog_id = 'Visio.Application'
            message = 'Desktop Microsoft Visio COM registration was not found.'
        }
    }

    return [ordered]@{
        status = 'available'
        prog_id = 'Visio.Application'
        com_type = $type.FullName
    }
}

function Invoke-VisioHealthCheck {
    $checks = [ordered]@{
        registration = [ordered]@{ status = 'pending' }
        activation = [ordered]@{ status = 'pending' }
        document = [ordered]@{ status = 'pending' }
        drawing = [ordered]@{ status = 'pending' }
        cleanup = [ordered]@{ status = 'pending' }
    }
    $app = $null
    $document = $null
    $page = $null
    $shape = $null
    $failure = $null
    $failureData = $null

    try {
        Set-OperationContext 'health.registration'
        $registration = Test-VisioRegistration
        if ($registration.status -ne 'available') {
            throw $registration.message
        }
        $checks.registration = [ordered]@{
            status = 'ok'
            prog_id = $registration.prog_id
            com_type = $registration.com_type
        }

        Set-OperationContext 'health.activation'
        $app = New-Object -ComObject Visio.Application
        $app.Visible = $false
        $app.AlertResponse = 7
        $checks.activation = [ordered]@{ status = 'ok' }

        Set-OperationContext 'health.document'
        $document = $app.Documents.Add('')
        $page = $app.ActivePage
        $checks.document = [ordered]@{ status = 'ok' }

        Set-OperationContext 'health.drawing'
        $shape = $page.DrawRectangle(1, 1, 2, 2)
        $shape.Text = 'health-check'
        $checks.drawing = [ordered]@{ status = 'ok' }
    }
    catch {
        $failure = $_
        $failureData = Convert-ErrorRecordToData $_ $script:OperationContext
        $failedStage = $script:OperationContext.stage.Replace('health.', '')
        if ($checks.Contains($failedStage)) {
            $checks[$failedStage] = Convert-ErrorRecordToData $_ $script:OperationContext
        }
    }
    finally {
        Set-OperationContext 'health.cleanup'
        try {
            if ($null -ne $document) {
                [void]($document.Close())
            }
            if ($null -ne $app) {
                [void]($app.Quit())
            }
            $checks.cleanup = [ordered]@{ status = 'ok' }
        }
        catch {
            $checks.cleanup = Convert-ErrorRecordToData $_ $script:OperationContext
            if ($null -eq $failure) {
                $failure = $_
                $failureData = Convert-ErrorRecordToData $_ $script:OperationContext
            }
        }

        foreach ($comObject in @($shape, $page, $document, $app)) {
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

    return [ordered]@{
        status = if ($null -eq $failure) { 'available' } else { 'unavailable' }
        prog_id = 'Visio.Application'
        checks = $checks
        error = $failureData
    }
}

function Get-FileFingerprint {
    param([AllowNull()][string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return [ordered]@{ path = $Path; exists = $false; sha256 = $null }
    }
    $stream = $null
    $algorithm = $null
    try {
        $stream = [IO.File]::OpenRead([IO.Path]::GetFullPath($Path))
        $algorithm = [Security.Cryptography.SHA256]::Create()
        $hash = $algorithm.ComputeHash($stream)
        $sha256 = ([BitConverter]::ToString($hash)).Replace('-', '').ToLowerInvariant()
    }
    finally {
        if ($null -ne $algorithm) { $algorithm.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
    return [ordered]@{
        path = [IO.Path]::GetFullPath($Path)
        exists = $true
        sha256 = $sha256
    }
}

function Save-RuntimeManifest {
    if ($null -eq $script:RuntimeManifest -or [string]::IsNullOrWhiteSpace($script:RuntimeManifestPath)) {
        return
    }
    $directory = Split-Path -Parent $script:RuntimeManifestPath
    if (-not (Test-Path -LiteralPath $directory)) {
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }
    [IO.File]::WriteAllText(
        $script:RuntimeManifestPath,
        ($script:RuntimeManifest | ConvertTo-Json -Depth 10),
        (New-Object System.Text.UTF8Encoding($false))
    )
}

function Initialize-RuntimeManifest {
    param([Parameter(Mandatory = $true)][object]$Validated)

    $outputDirectory = Split-Path -Parent $Validated.output_path
    $stem = [IO.Path]::GetFileNameWithoutExtension($Validated.output_path)
    $script:RuntimeManifestPath = Join-Path $outputDirectory "$stem-runtime-manifest.json"
    $sourceSpec = [string](Get-PropertyValue $Validated.specification '_source_spec' $Validated.spec_path)
    $referencePath = [string](Get-PropertyValue $Validated.specification '_reference_image_path' '')
    $pythonPath = $null
    try { $pythonPath = Get-PythonExecutable } catch {}
    $gitHead = $null
    $gitStatus = @()
    try {
        $gitHead = (& git -C $script:SkillRoot rev-parse HEAD 2>$null | Select-Object -First 1)
        $gitStatus = @(& git -C $script:SkillRoot status --short -- . 2>$null)
    }
    catch {}
    $modules = @(Get-ChildItem -LiteralPath $script:ScriptsDirectory -Recurse -File |
        Where-Object { $_.Extension -in @('.ps1', '.py') } | Sort-Object FullName |
        ForEach-Object { Get-FileFingerprint $_.FullName })
    $script:RuntimeManifest = [ordered]@{
        schema_version = 1
        modules = $modules
        status = 'started'
        started_at = $script:RuntimeStartedAt
        completed_at = $null
        entrypoint = [ordered]@{
            skill = Get-FileFingerprint (Join-Path $script:SkillRoot 'SKILL.md')
            visio_ps1 = Get-FileFingerprint $script:VisioEntryPoint
            visio_publication_py = Get-FileFingerprint (Join-Path $script:ScriptsDirectory 'visio_publication.py')
            adapt_svg_3d_py = Get-FileFingerprint (Join-Path $script:ScriptsDirectory 'adapt-svg-3d.py')
            svg_marker_audit_py = Get-FileFingerprint (Join-Path $script:ScriptsDirectory 'svg_marker_audit.py')
            publication_pdf_py = Get-FileFingerprint (Join-Path $script:ScriptsDirectory 'publication_pdf.py')
        }
        source_repository = [ordered]@{
            git_head = $gitHead
            relevant_status = $gitStatus
            dirty = ($gitStatus.Count -gt 0)
        }
        runtime = [ordered]@{
            powershell_path = (Get-Process -Id $PID).Path
            powershell_version = $PSVersionTable.PSVersion.ToString()
            python_path = $pythonPath
            visio_version = $null
        }
        inputs = [ordered]@{
            requested_spec = Get-FileFingerprint $sourceSpec
            executed_spec = Get-FileFingerprint $Validated.spec_path
            reference = Get-FileFingerprint $referencePath
            reference_structure = Get-FileFingerprint ([string](Get-PropertyValue $Validated.specification '_reference_evidence_path' ''))
        }
        outputs = @()
    }
    Save-RuntimeManifest
    Write-Verbose "Visio runtime manifest: $script:RuntimeManifestPath"
}

function Complete-RuntimeManifest {
    param(
        [Parameter(Mandatory = $true)][string]$Status,
        [AllowNull()][object]$VisioApplication,
        [AllowNull()][string[]]$Outputs
    )
    if ($null -eq $script:RuntimeManifest) { return }
    $script:RuntimeManifest.status = $Status
    $script:RuntimeManifest.completed_at = (Get-Date).ToUniversalTime().ToString('o')
    if ($null -ne $VisioApplication) {
        try { $script:RuntimeManifest.runtime.visio_version = [string]$VisioApplication.Version } catch {}
    }
    $script:RuntimeManifest.outputs = @($Outputs | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object {
            Get-FileFingerprint $_
        })
    Save-RuntimeManifest
}

function Write-DiagramResult {
    param([Parameter(Mandatory = $true)][object]$Result)

    if (-not $Summary) {
        $Result | ConvertTo-Json -Depth 40
        return
    }
    $quality = $Result.quality
    $state = Get-PropertyValue $quality 'status' 'unchecked'
    $issues = @(Get-PropertyValue $quality 'issues' @())
    $action = if ($Result.status -eq 'fail') { 'fix_issues' }
        elseif ($ValidateOnly -and $state -eq 'warning') { 'inspect_issues' }
        elseif ($ValidateOnly) { 'render' }
        elseif ($state -eq 'reference_render_review_required') { 'inspect_reference' }
        elseif ($state -eq 'visual_review_required') { 'independent_review' }
        elseif ($state -in @('warning','draft','publication_warning')) { 'inspect_issues' }
        else { 'inspect_exports' }
    [ordered]@{
        status = $Result.status
        stage = if ($ValidateOnly) { 'validation' } else { 'render' }
        mode = $Result.mode
        shape_count = $Result.shape_count
        connector_count = $Result.connector_count
        quality_status = $state
        issue_count = $issues.Count
        issue_codes = @($issues | ForEach-Object { Get-PropertyValue $_ 'code' } | Sort-Object -Unique)
        next_step = $action
        output = $Result.output
        exports = @($Result.exports)
        publication_pdf = if ($script:PublicationPdfOutputs.Count) { $script:PublicationPdfOutputs[0] } else { $null }
        quality_report = if (-not $ValidateOnly) { $Result.quality_report } else { $null }
        visual_review = Get-PropertyValue (Get-PropertyValue $quality 'visual_review') 'path'
        asset_audit = $validated.asset_audit_path
        runtime_manifest = $Result.runtime_manifest
    } | ConvertTo-Json -Depth 6 -Compress
}
