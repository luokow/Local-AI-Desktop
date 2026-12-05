[CmdletBinding()]
param(
    [string]$OutputPath
)

# Compatibility entry point retained for existing docs/automation. The artwork
# lives in generate-brand-assets.ps1; no retired three-dot icon code remains.
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $OutputPath = Join-Path $PSScriptRoot '..\src\QwenLocalChat.WinUI\Assets\AppIcon.ico'
}

$resolvedOutput = [System.IO.Path]::GetFullPath($OutputPath)
$outputDirectory = Split-Path -Parent $resolvedOutput
& (Join-Path $PSScriptRoot 'generate-brand-assets.ps1') -OutputDirectory $outputDirectory
if (-not $?) { throw 'Local AI icon asset generation failed.' }

$canonical = Join-Path $outputDirectory 'AppIcon.ico'
if ($resolvedOutput -ne $canonical) {
    Copy-Item -LiteralPath $canonical -Destination $resolvedOutput -Force
}
Write-Host "Generated $resolvedOutput from the current Local AI bubble-and-L artwork."
