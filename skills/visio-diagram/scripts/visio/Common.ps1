function Get-PropertyValue {
    param(
        [AllowNull()][object]$Object,
        [Parameter(Mandatory = $true)][string]$Name,
        [AllowNull()][object]$Default = $null
    )

    if ($null -eq $Object) {
        return $Default
    }

    if ($Object -is [Collections.IDictionary]) {
        if ($Object.Contains($Name) -and $null -ne $Object[$Name]) {
            return $Object[$Name]
        }
        return $Default
    }

    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property -or $null -eq $property.Value) {
        return $Default
    }

    return $property.Value
}

function Resolve-DiagramPath {
    param(
        [Parameter(Mandatory = $true)][string]$Value,
        [Parameter(Mandatory = $true)][string]$BaseDirectory
    )

    $expanded = [Environment]::ExpandEnvironmentVariables($Value.Trim())
    if ($expanded -eq '~') {
        $expanded = [Environment]::GetFolderPath('UserProfile')
    }
    elseif ($expanded.StartsWith('~\') -or $expanded.StartsWith('~/')) {
        $expanded = Join-Path ([Environment]::GetFolderPath('UserProfile')) $expanded.Substring(2)
    }

    if (-not [IO.Path]::IsPathRooted($expanded)) {
        $expanded = Join-Path $BaseDirectory $expanded
    }

    return [IO.Path]::GetFullPath($expanded)
}

function Convert-ToInvariantNumber {
    param([Parameter(Mandatory = $true)][double]$Value)
    return $Value.ToString('0.###', [Globalization.CultureInfo]::InvariantCulture)
}

function Assert-PositiveNumber {
    param(
        [AllowNull()][object]$Value,
        [Parameter(Mandatory = $true)][string]$Field
    )

    $number = 0.0
    if ($null -eq $Value -or -not [double]::TryParse(
        [string]$Value,
        [Globalization.NumberStyles]::Float,
        [Globalization.CultureInfo]::InvariantCulture,
        [ref]$number
    ) -or $number -le 0) {
        throw "$Field must be a positive number."
    }
}

function Assert-Number {
    param(
        [AllowNull()][object]$Value,
        [Parameter(Mandatory = $true)][string]$Field
    )

    $number = 0.0
    if ($null -eq $Value -or -not [double]::TryParse(
        [string]$Value,
        [Globalization.NumberStyles]::Float,
        [Globalization.CultureInfo]::InvariantCulture,
        [ref]$number
    )) {
        throw "$Field must be a number."
    }
}

function Assert-NonNegativeNumber {
    param(
        [AllowNull()][object]$Value,
        [Parameter(Mandatory = $true)][string]$Field
    )

    Assert-Number $Value $Field
    if ([double]$Value -lt 0) {
        throw "$Field must be zero or greater."
    }
}

function Assert-Color {
    param(
        [AllowNull()][object]$Value,
        [Parameter(Mandatory = $true)][string]$Field,
        [switch]$AllowNone
    )

    if ($null -eq $Value -or [string]::IsNullOrWhiteSpace([string]$Value)) {
        return
    }

    $color = [string]$Value
    if ($AllowNone -and $color -eq 'none') {
        return
    }
    if ($color -notmatch '^#[0-9A-Fa-f]{6}$') {
        throw "$Field must use #RRGGBB$(if ($AllowNone) { ' or none' } else { '' })."
    }
}

function Convert-HexColorToFormula {
    param([Parameter(Mandatory = $true)][string]$Color)

    $red = [Convert]::ToInt32($Color.Substring(1, 2), 16)
    $green = [Convert]::ToInt32($Color.Substring(3, 2), 16)
    $blue = [Convert]::ToInt32($Color.Substring(5, 2), 16)
    return "RGB($red,$green,$blue)"
}

function Set-CellFormula {
    param(
        [Parameter(Mandatory = $true)][object]$Shape,
        [Parameter(Mandatory = $true)][string]$CellName,
        [Parameter(Mandatory = $true)][string]$Formula
    )

    if ($Shape.CellExistsU($CellName, 0) -ne 0) {
        $Shape.CellsU($CellName).FormulaU = $Formula
    }
}

function Convert-MillimetersToInches {
    param([Parameter(Mandatory = $true)][double]$Value)
    return $Value / 25.4
}
