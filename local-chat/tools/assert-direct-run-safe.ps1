[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'get-installed-release.ps1')

$installedRelease = Get-LocalAiInstalledRelease
if ($installedRelease) {
    [Console]::Error.WriteLine(
        "A normal Local AI installation is present at '$($installedRelease.Executable)'. " +
        'Direct dotnet run is blocked before it can register a development AppX identity. ' +
        'For an intentional development registration, run deploy-winui.ps1 -RegisterDevelopmentPackage. ' +
        'Afterwards, close the development window and rerun the 1.0.1+ installer to restore the normal entry.')
    exit 1
}
