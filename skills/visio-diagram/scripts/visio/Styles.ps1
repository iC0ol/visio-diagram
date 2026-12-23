function Get-ThemeDefinition {
    param([Parameter(Mandatory = $true)][object]$Specification)

    $themeName = [string](Get-PropertyValue $Specification 'theme' '')
    if ([string]::IsNullOrWhiteSpace($themeName)) {
        return $null
    }
    if ($themeName -notmatch '^[a-z0-9-]+$') {
        throw 'theme must contain only lowercase letters, digits, and hyphens.'
    }

    $themePath = Join-Path $script:SkillRoot "assets\themes\$themeName.json"
    if (-not (Test-Path -LiteralPath $themePath -PathType Leaf)) {
        throw "Unknown theme '$themeName'."
    }

    try {
        return Get-Content -Raw -Encoding UTF8 -LiteralPath $themePath | ConvertFrom-Json
    }
    catch {
        throw "Cannot parse theme '$themeName': $($_.Exception.Message)"
    }
}

function Get-FirstDefinedValue {
    param(
        [Parameter(Mandatory = $true)][object[]]$Sources,
        [Parameter(Mandatory = $true)][string]$Name,
        [AllowNull()][object]$Default = $null
    )

    foreach ($source in $Sources) {
        if ($null -eq $source) {
            continue
        }
        $property = $source.PSObject.Properties[$Name]
        if ($null -ne $property -and $null -ne $property.Value) {
            return $property.Value
        }
    }
    return $Default
}

function Get-ThemeRoleDefinition {
    param(
        [AllowNull()][object]$Theme,
        [AllowNull()][string]$Role
    )

    if ($null -eq $Theme -or [string]::IsNullOrWhiteSpace($Role)) {
        return $null
    }
    $roles = Get-PropertyValue $Theme 'roles'
    if ($null -eq $roles) {
        return $null
    }
    $roleProperty = $roles.PSObject.Properties[$Role]
    if ($null -eq $roleProperty) {
        return $null
    }
    return $roleProperty.Value
}

function Get-ThemeConnectorRoleDefinition {
    param(
        [AllowNull()][object]$Theme,
        [AllowNull()][string]$Role
    )

    if ($null -eq $Theme -or [string]::IsNullOrWhiteSpace($Role)) {
        return $null
    }
    $roles = Get-PropertyValue $Theme 'connector_roles'
    if ($null -eq $roles) {
        return $null
    }
    $roleProperty = $roles.PSObject.Properties[$Role]
    if ($null -eq $roleProperty) {
        return $null
    }
    return $roleProperty.Value
}

function Get-EffectiveShapeStyle {
    param(
        [Parameter(Mandatory = $true)][object]$Definition,
        [AllowNull()][object]$Theme,
        [AllowNull()][object]$Publication
    )

    $role = [string](Get-PropertyValue $Definition 'role' '')
    $roleDefaults = Get-ThemeRoleDefinition $Theme $role
    $shapeDefaults = if ($null -ne $Theme) { Get-PropertyValue $Theme 'shape' } else { $null }
    $fontSizeOverride = if ($null -ne $Publication) {
        Get-PropertyValue $Publication 'font_size_pt'
    }
    else {
        $null
    }
    $publicationDefaults = if ($null -ne $fontSizeOverride) {
        [pscustomobject]@{ font_size = $fontSizeOverride }
    }
    else {
        $null
    }
    $sources = @($Definition)
    foreach ($optionalSource in @($roleDefaults, $publicationDefaults, $shapeDefaults)) {
        if ($null -ne $optionalSource) {
            $sources += $optionalSource
        }
    }
    $fontFamily = Get-FirstDefinedValue -Sources $sources -Name 'font_family'
    $asianFontFamily = Get-FirstDefinedValue -Sources $sources -Name 'asian_font_family' -Default $fontFamily
    $complexFontFamily = Get-FirstDefinedValue -Sources $sources -Name 'complex_font_family' -Default $fontFamily

    return [ordered]@{
        fill = [string](Get-FirstDefinedValue -Sources $sources -Name 'fill' -Default '#FFFFFF')
        line = [string](Get-FirstDefinedValue -Sources $sources -Name 'line' -Default '#404040')
        font_color = [string](Get-FirstDefinedValue -Sources $sources -Name 'font_color' -Default '#202020')
        font_size = [double](Get-FirstDefinedValue -Sources $sources -Name 'font_size' -Default 10)
        font_family = $fontFamily
        asian_font_family = $asianFontFamily
        complex_font_family = $complexFontFamily
        font_style = [string](Get-FirstDefinedValue -Sources $sources -Name 'font_style' -Default 'regular')
        line_width = [double](Get-FirstDefinedValue -Sources $sources -Name 'line_width' -Default 1)
        line_pattern = Get-FirstDefinedValue -Sources $sources -Name 'line_pattern' -Default 'solid'
        text_margin = [double](Get-FirstDefinedValue -Sources $sources -Name 'text_margin' -Default 0.06)
        align = [string](Get-FirstDefinedValue -Sources $sources -Name 'align' -Default 'center')
        vertical_align = [string](Get-FirstDefinedValue -Sources $sources -Name 'vertical_align' -Default 'middle')
        rounding = [double](Get-FirstDefinedValue -Sources $sources -Name 'rounding' -Default 0.12)
        shadow = [bool](Get-FirstDefinedValue -Sources $sources -Name 'shadow' -Default $false)
    }
}

function Get-EffectiveConnectorStyle {
    param(
        [Parameter(Mandatory = $true)][object]$Definition,
        [AllowNull()][object]$Theme
    )

    $role = [string](Get-PropertyValue $Definition 'role' '')
    $roleDefaults = Get-ThemeConnectorRoleDefinition $Theme $role
    $connectorDefaults = if ($null -ne $Theme) {
        Get-PropertyValue $Theme 'connector'
    }
    else {
        $null
    }
    $sources = @($Definition)
    foreach ($optionalSource in @($roleDefaults, $connectorDefaults)) {
        if ($null -ne $optionalSource) {
            $sources += $optionalSource
        }
    }
    $fontFamily = Get-FirstDefinedValue -Sources $sources -Name 'font_family'
    $asianFontFamily = Get-FirstDefinedValue -Sources $sources -Name 'asian_font_family' -Default $fontFamily
    $complexFontFamily = Get-FirstDefinedValue -Sources $sources -Name 'complex_font_family' -Default $fontFamily
    return [ordered]@{
        line = [string](Get-FirstDefinedValue -Sources $sources -Name 'line' -Default '#606060')
        line_width = [double](Get-FirstDefinedValue -Sources $sources -Name 'line_width' -Default 1)
        line_pattern = Get-FirstDefinedValue -Sources $sources -Name 'line_pattern' -Default 'solid'
        route = [string](Get-FirstDefinedValue -Sources $sources -Name 'route' -Default 'orthogonal')
        begin_arrow = [int](Get-FirstDefinedValue -Sources $sources -Name 'begin_arrow' -Default 0)
        end_arrow = [int](Get-FirstDefinedValue -Sources $sources -Name 'end_arrow' -Default 13)
        arrow_size = Get-FirstDefinedValue -Sources $sources -Name 'arrow_size' -Default 'medium'
        font_color = [string](Get-FirstDefinedValue -Sources $sources -Name 'font_color' -Default '#303030')
        font_size = [double](Get-FirstDefinedValue -Sources $sources -Name 'font_size' -Default 8.5)
        font_family = $fontFamily
        asian_font_family = $asianFontFamily
        complex_font_family = $complexFontFamily
        font_style = [string](Get-FirstDefinedValue -Sources $sources -Name 'font_style' -Default 'regular')
    }
}

function Resolve-LinePatternValue {
    param([AllowNull()][object]$Value)

    $numeric = 0
    if ([int]::TryParse([string]$Value, [ref]$numeric)) {
        if ($numeric -lt 0 -or $numeric -gt 23) {
            throw 'line_pattern integer must be between 0 and 23.'
        }
        return $numeric
    }

    switch (([string]$Value).ToLowerInvariant()) {
        'none' { return 0 }
        'solid' { return 1 }
        'dashed' { return 2 }
        'dotted' { return 3 }
        'dash_dot' { return 4 }
        'dashdot' { return 4 }
        'long_dash' { return 4 }
        'double' { return 4 }
        default { throw "Unsupported line_pattern '$Value'." }
    }
}

function Resolve-ArrowSizeValue {
    param([AllowNull()][object]$Value)

    $numeric = 0
    if ([int]::TryParse([string]$Value, [ref]$numeric)) {
        if ($numeric -lt 0 -or $numeric -gt 6) {
            throw 'arrow_size integer must be between 0 and 6.'
        }
        return $numeric
    }

    switch (([string]$Value).ToLowerInvariant().Replace('-', '_')) {
        'very_small' { return 0 }
        'small' { return 1 }
        'medium' { return 2 }
        'large' { return 3 }
        'very_large' { return 4 }
        'jumbo' { return 5 }
        'colossal' { return 6 }
        default { throw "Unsupported arrow_size '$Value'." }
    }
}

function Resolve-AnchorPosition {
    param([Parameter(Mandatory = $true)][string]$Side)

    switch ($Side.ToLowerInvariant()) {
        'left' { return [double[]]@(0.0, 0.5) }
        'right' { return [double[]]@(1.0, 0.5) }
        'top' { return [double[]]@(0.5, 1.0) }
        'bottom' { return [double[]]@(0.5, 0.0) }
        default { throw "Unsupported connector side '$Side'." }
    }
}

function Resolve-CustomAnchorPosition {
    param(
        [Parameter(Mandatory = $true)][object]$Anchor,
        [Parameter(Mandatory = $true)][string]$FieldName
    )

    $x = Get-PropertyValue $Anchor 'x'
    $y = Get-PropertyValue $Anchor 'y'
    Assert-Number $x "$FieldName.x"
    Assert-Number $y "$FieldName.y"
    if ([double]$x -lt 0 -or [double]$x -gt 1 -or [double]$y -lt 0 -or [double]$y -gt 1) {
        throw "$FieldName coordinates must be between 0 and 1."
    }
    return [double[]]@([double]$x, [double]$y)
}
