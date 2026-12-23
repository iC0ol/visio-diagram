function Normalize-FontName {
    param([AllowNull()][string]$Name)

    if ([string]::IsNullOrWhiteSpace($Name)) {
        return ''
    }
    return (($Name.Trim().ToLowerInvariant()) -replace '[\s_-]+', '')
}

function Get-FontCanonicalName {
    param([AllowNull()][string]$Name)

    $normalized = Normalize-FontName $Name
    # Windows PowerShell 5.1 may decode an UTF-8 no-BOM script as ANSI. Keep
    # CJK aliases out of source literals by composing their Unicode code points.
    $songTi = [string]([char]0x5B8B) + [char]0x4F53
    $microsoftYaHei = [string]([char]0x5FAE) + [char]0x8F6F + [char]0x96C5 + [char]0x9ED1
    $sourceHanSans = [string]([char]0x601D) + [char]0x6E90 + [char]0x9ED1 + [char]0x4F53
    $simHei = [string]([char]0x9ED1) + [char]0x4F53
    if ($normalized -in @('microsoftyahei', 'microsoftyaheiui', (Normalize-FontName $microsoftYaHei), (Normalize-FontName ($microsoftYaHei + ' UI')))) { return 'microsoftyahei' }
    if ($normalized -in @('sourcehansanssc', (Normalize-FontName $sourceHanSans), 'notosanscjksc')) { return 'sourcehansanssc' }
    if ($normalized -in @('simsun', (Normalize-FontName $songTi))) { return 'simsun' }
    if ($normalized -in @('simhei', (Normalize-FontName $simHei))) { return 'simhei' }
    return $normalized
}

function Get-FontAliasNames {
    param([Parameter(Mandatory = $true)][string]$Name)

    $normalized = Normalize-FontName $Name
    $songTi = [string]([char]0x5B8B) + [char]0x4F53
    $microsoftYaHei = [string]([char]0x5FAE) + [char]0x8F6F + [char]0x96C5 + [char]0x9ED1
    $sourceHanSans = [string]([char]0x601D) + [char]0x6E90 + [char]0x9ED1 + [char]0x4F53
    $simHei = [string]([char]0x9ED1) + [char]0x4F53
    if ($normalized -in @('microsoftyahei', 'microsoftyaheiui', (Normalize-FontName $microsoftYaHei), (Normalize-FontName ($microsoftYaHei + ' UI')))) { return @('Microsoft YaHei', 'Microsoft YaHei UI', $microsoftYaHei, ($microsoftYaHei + ' UI')) }
    if ($normalized -in @('sourcehansanssc', (Normalize-FontName $sourceHanSans), 'notosanscjksc')) { return @('Source Han Sans SC', $sourceHanSans, 'Noto Sans CJK SC') }
    if ($normalized -in @('simsun', (Normalize-FontName $songTi))) { return @('SimSun', $songTi) }
    if ($normalized -in @('simhei', (Normalize-FontName $simHei))) { return @('SimHei', $simHei) }
    return @($Name)
}

function Resolve-VisioFontId {
    param(
        [Parameter(Mandatory = $true)][object]$Document,
        [AllowNull()][object]$FontFamily
    )

    if ($null -eq $FontFamily) {
        return $null
    }
    $fontNames = if ($FontFamily -is [string]) { @([string]$FontFamily) } else { @($FontFamily) }
    $candidateNames = @()
    foreach ($fontNameValue in $fontNames) {
        $fontName = [string]$fontNameValue
        if (-not [string]::IsNullOrWhiteSpace($fontName)) {
            $candidateNames += @(Get-FontAliasNames $fontName)
        }
    }
    $candidateNames = @($candidateNames | Select-Object -Unique)
    $fontKey = ($fontNames -join '|')

    foreach ($candidateName in $candidateNames) {
        try {
            $font = $Document.Fonts.Item([string]$candidateName)
            $actualName = [string]$font.Name
            $script:FontResolutions[$fontKey] = [ordered]@{
                requested = $fontNames
                resolved = $actualName
                font_id = [int]$font.ID
            }
            return [int]$font.ID
        }
        catch {
        }
    }

    $candidateLookup = @{}
    foreach ($candidateName in $candidateNames) {
        $candidateLookup[(Normalize-FontName ([string]$candidateName))] = $true
    }
    for ($index = 1; $index -le $Document.Fonts.Count; $index++) {
        try {
            $font = $Document.Fonts.Item($index)
            $actualName = [string]$font.Name
            if ($candidateLookup.ContainsKey((Normalize-FontName $actualName))) {
                $script:FontResolutions[$fontKey] = [ordered]@{
                    requested = $fontNames
                    resolved = $actualName
                    font_id = [int]$font.ID
                }
                return [int]$font.ID
            }
        }
        catch {
        }
    }

    $warningKey = $fontKey
    if (-not $script:WarnedFonts.ContainsKey($warningKey)) {
        $script:Warnings += "None of the requested fonts are available in Visio: $($fontNames -join ', ')"
        $script:WarnedFonts[$warningKey] = $true
    }
    $script:FontResolutions[$fontKey] = [ordered]@{
        requested = $fontNames
        resolved = $null
        font_id = $null
    }
    return $null
}

function Set-CharactersProperty {
    param(
        [Parameter(Mandatory = $true)][object]$Characters,
        [Parameter(Mandatory = $true)][int]$Index,
        [Parameter(Mandatory = $true)][object]$Value
    )

    try {
        $Characters.CharProps($Index) = $Value
        return $true
    }
    catch {
        return $false
    }
}

function Test-MathTypeCapability {
    if ($null -ne $script:MathTypeCapability) {
        return $script:MathTypeCapability
    }
    $progId = 'Equation.DSMT4'
    $registryPath = "Registry::HKEY_CLASSES_ROOT\\$progId"
    $clsidPath = "$registryPath\\CLSID"
    $result = [ordered]@{
        status = 'unavailable'
        prog_id = $progId
        clsid = $null
        local_server = $null
        server_exists = $false
        insertable = $false
        mathml_formats = @()
        conversion_verb = $null
        reason = $null
    }
    if (-not (Test-Path -LiteralPath $registryPath)) {
        $result.reason = "MathType OLE ProgID '$progId' is not registered."
        $script:MathTypeCapability = $result
        return $result
    }
    try { $result.insertable = Test-Path -LiteralPath "$registryPath\\Insertable" } catch {}
    try { $result.clsid = [string](Get-ItemPropertyValue -LiteralPath $clsidPath -Name '(default)') } catch {}
    if (-not [string]::IsNullOrWhiteSpace([string]$result.clsid)) {
        $serverPath = "Registry::HKEY_CLASSES_ROOT\\CLSID\\$($result.clsid)\\LocalServer32"
        try { $result.local_server = [string](Get-ItemPropertyValue -LiteralPath $serverPath -Name '(default)') } catch {}
        if (-not [string]::IsNullOrWhiteSpace([string]$result.local_server)) {
            $serverExecutable = ([string]$result.local_server).Trim().Trim('"')
            $result.server_exists = Test-Path -LiteralPath $serverExecutable -PathType Leaf
        }
        $formatsPath = "Registry::HKEY_CLASSES_ROOT\\CLSID\\$($result.clsid)\\DataFormats\\GetSet"
        if (Test-Path -LiteralPath $formatsPath) {
            foreach ($key in @(Get-ChildItem -LiteralPath $formatsPath -ErrorAction SilentlyContinue)) {
                try {
                    $value = [string](Get-ItemPropertyValue -LiteralPath $key.PSPath -Name '(default)')
                    if ($value -match '^(MathML|MathML Presentation|application/mathml\\+xml),') {
                        $result.mathml_formats = @($result.mathml_formats + ($value -split ',')[0])
                    }
                }
                catch {}
            }
        }
        $verbPath = "Registry::HKEY_CLASSES_ROOT\\CLSID\\$($result.clsid)\\Verb"
        if (Test-Path -LiteralPath $verbPath) {
            foreach ($key in @(Get-ChildItem -LiteralPath $verbPath -ErrorAction SilentlyContinue)) {
                try {
                    $value = [string](Get-ItemPropertyValue -LiteralPath $key.PSPath -Name '(default)')
                    if ($value -match 'RunForConversion') { $result.conversion_verb = [int]$key.PSChildName }
                }
                catch {}
            }
        }
    }
    if ($result.insertable -and $result.server_exists -and $result.mathml_formats.Count -gt 0 -and $null -ne $result.conversion_verb) {
        $result.status = 'registered'
    }
    else {
        $result.reason = 'MathType OLE registration is incomplete: insertable server, MathML format, or RunForConversion verb is unavailable.'
    }
    $script:MathTypeCapability = $result
    return $result
}

function Test-FormulaDisplaySyntax {
    param([AllowNull()][string]$Text)
    if ($null -eq $Text) { return $false }
    return [regex]::IsMatch($Text, '(?<!\\)[_^]')
}

function Invoke-MathTypeFormula {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Formula,
        [AllowNull()][object]$QualityResult
    )
    # This renderer is deliberately fail-closed. The host object is created only
    # after registration is proven, and success requires MathML readback after
    # IDataObject.SetData + MathType's non-interactive RunForConversion verb.
    # No visible-text fallback is permitted under formula_mode=mathtype.
    $shapeId = [string](Get-PropertyValue $Definition 'id' '')
    $capability = Test-MathTypeCapability
    $record = [ordered]@{
        shape_id = $shapeId
        mode = 'mathtype'
        status = 'fail'
        applied = $false
        object_type = $null
        prog_id = $capability.prog_id
        clsid = $capability.clsid
        foreign_type = $null
        embedded = $false
        ole2 = $false
        mathml_format = $null
        mathml_sha256 = $null
        mathml_verified = $false
        conversion_verb = $capability.conversion_verb
        shape_id_visio = $null
        issues = @()
    }
    $mathml = [string](Get-PropertyValue $Formula 'mathml' '')
    if ($capability.status -ne 'registered' -or [string]::IsNullOrWhiteSpace($mathml)) {
        $issue = [ordered]@{
            code = if ([string]::IsNullOrWhiteSpace($mathml)) { 'formula-mathtype-mathml-missing' } else { 'formula-mathtype-unavailable' }
            severity = 'critical'
            shape_id = $shapeId
            message = if ([string]::IsNullOrWhiteSpace($mathml)) { 'MathType formula requires formula.mathml.' } else { [string]$capability.reason }
        }
        $record.issues = @($record.issues + $issue)
        Add-QualityIssue $QualityResult $issue
        $script:FormulaRenderRecords = @($script:FormulaRenderRecords + $record)
        return $null
    }
    # The actual SetData implementation intentionally stops here until a
    # non-blocking host path is proven. On this machine QueryGetData succeeds,
    # but SetData on the Visio-hosted MathType IDataObject does not return.
    # Creating an empty OLE object would be misleading, so the formula fails
    # before insertion instead of creating an unverified placeholder.
    $issue = [ordered]@{
        code = 'formula-mathtype-host-setdata-unverified'
        severity = 'critical'
        shape_id = $shapeId
        message = 'MathType OLE is registered and exposes MathML, but this host has not completed verified IDataObject.SetData/readback. The renderer refuses to insert an empty or unverified equation.'
    }
    $record.issues = @($record.issues + $issue)
    Add-QualityIssue $QualityResult $issue
    $script:FormulaRenderRecords = @($script:FormulaRenderRecords + $record)
    return $null
}

function Invoke-FormulaRichText {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][object]$Document,
        [Parameter(Mandatory = $true)][object]$Definition,
        [Parameter(Mandatory = $true)][object]$Style,
        [AllowNull()][object]$QualityResult
    )

    $formula = Get-PropertyValue $Definition 'formula'
    if ($null -eq $formula) {
        return $null
    }

    $shapeId = [string](Get-PropertyValue $Definition 'id' '')
    $mode = ([string](Get-PropertyValue $formula 'mode' 'native_rich_text')).ToLowerInvariant()
    $record = [ordered]@{
        shape_id = $shapeId
        mode = $mode
        status = 'pending'
        applied = $false
        render_strategy = if ($mode -eq 'native_rich_text') { 'single_shape_rich_text' } elseif ($mode -eq 'mathtype') { 'native_ole_mathtype' } else { 'embedded_vector_asset' }
        runs = @()
        issues = @()
    }
    if ($mode -ne 'native_rich_text') {
        $issue = [ordered]@{
            code = 'formula-render-mode-unsupported'
            severity = 'critical'
            shape_id = $shapeId
            message = "Formula mode '$mode' must be rendered by its dedicated renderer; it cannot be silently substituted with ordinary text."
        }
        $record.issues = @($record.issues + $issue)
        Add-QualityIssue $QualityResult $issue
        $script:FormulaRenderRecords = @($script:FormulaRenderRecords + $record)
        return $record
    }

    $formulaText = [string](Get-PropertyValue $formula 'display_text' (Get-PropertyValue $formula 'text' (Get-PropertyValue $Definition 'text' '')))
    if (Test-FormulaDisplaySyntax $formulaText) {
        $issue = [ordered]@{
            code = 'formula-display-syntax-marker'
            severity = 'critical'
            shape_id = $shapeId
            message = 'Formula display_text contains a visible _ or ^ syntax marker.'
        }
        $record.issues = @($record.issues + $issue)
        Add-QualityIssue $QualityResult $issue
        $script:FormulaRenderRecords = @($script:FormulaRenderRecords + $record)
        return $record
    }
    $Shape.Text = $formulaText
    $runs = @(Get-PropertyValue $formula 'runs' @())
    $cursor = 0
    $visCharacterFont = 0
    $visCharacterStyle = 2
    $visCharacterPos = 4
    $visCharacterSize = 7
    try {
        $characters = $Shape.Characters
        foreach ($run in $runs) {
            $runText = [string](Get-PropertyValue $run 'text' '')
            if (Test-FormulaDisplaySyntax $runText) {
                throw "Formula run contains a visible syntax marker: '$runText'."
            }
            $length = $runText.Length
            $start = $cursor
            $cursor += $length
            if ($length -le 0) {
                continue
            }
            $characters.Begin = $start
            $characters.End = $cursor
            $runFont = Get-PropertyValue $run 'font_family' $Style.font_family
            $runFontId = Resolve-VisioFontId $Document $runFont
            $scriptName = ([string](Get-PropertyValue $run 'script' 'normal')).ToLowerInvariant()
            $position = switch ($scriptName) {
                'sub' { 2 }
                'super' { 1 }
                default { 0 }
            }
            $baselineOffset = Get-PropertyValue $run 'baseline_offset_pt'
            if ($scriptName -eq 'normal' -and $null -ne $baselineOffset) {
                $baselineOffsetValue = [double]$baselineOffset
                if ($baselineOffsetValue -lt 0) { $position = 2 }
                elseif ($baselineOffsetValue -gt 0) { $position = 1 }
            }
            if ($null -ne $runFontId) {
                [void](Set-CharactersProperty $characters $visCharacterFont ([int]$runFontId))
            }
            $runSize = Get-PropertyValue $run 'font_size_pt'
            if ($null -ne $runSize) {
                [void](Set-CharactersProperty $characters $visCharacterSize ([double]$runSize))
            }
            [void](Set-CharactersProperty $characters $visCharacterPos $position)
            $record.runs = @($record.runs + [ordered]@{
                text = $runText
                start = $start
                end = $cursor
                script = $scriptName
                baseline_offset_pt = $baselineOffset
                font_family = $runFont
                font_size_pt = $runSize
                position_value = $position
            })
        }
        $record.applied = ($cursor -eq $formulaText.Length -and $record.runs.Count -gt 0)
    }
    catch {
        $issue = [ordered]@{
            code = 'formula-rich-text-apply-failed'
            severity = 'critical'
            shape_id = $shapeId
            message = "Visio rich-text character formatting failed: $($_.Exception.Message)"
        }
        $record.issues = @($record.issues + $issue)
        Add-QualityIssue $QualityResult $issue
    }
    if (-not $record.applied -and $record.issues.Count -eq 0) {
        $issue = [ordered]@{
            code = 'formula-rich-text-incomplete'
            severity = 'critical'
            shape_id = $shapeId
            message = 'The rendered rich-text character ranges did not cover formula.display_text exactly.'
        }
        $record.issues = @($record.issues + $issue)
        Add-QualityIssue $QualityResult $issue
    }
    $record.status = if ($record.applied -and $record.issues.Count -eq 0) { 'pass' } else { 'fail' }
    $script:FormulaRenderRecords = @($script:FormulaRenderRecords + $record)
    return $record
}
