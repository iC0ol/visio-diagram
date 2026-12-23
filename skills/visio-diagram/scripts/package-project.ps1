[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$Destination,
    [switch]$Overwrite
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$project = Get-Item -LiteralPath $ProjectRoot
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
if (-not $project.PSIsContainer -or [IO.Path]::GetExtension($target) -ne '.zip') {
    throw 'Choose a project folder and a .zip destination.'
}
if ($target.StartsWith($project.FullName.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Keep the archive outside the project folder.'
}
if ((Test-Path -LiteralPath $target) -and -not $Overwrite) {
    throw 'Archive exists. Choose a new path or specify -Overwrite.'
}

if (Test-Path -LiteralPath (Join-Path $project.FullName '.git')) {
    throw 'Select a delivery folder without repository history.'
}
$parent = [IO.Path]::GetDirectoryName($target)
[void][IO.Directory]::CreateDirectory($parent)
$temp = Join-Path $parent ([guid]::NewGuid().ToString() + '.zip')
try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($project.FullName, $temp)
    if ($Overwrite -and [IO.File]::Exists($target)) {
        [IO.File]::Replace($temp, $target, [NullString]::Value)
    } else {
        [IO.File]::Move($temp, $target)
    }
} finally {
    if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
}
[ordered]@{ status = 'ok'; project_root = $project.FullName; package = $target } | ConvertTo-Json
