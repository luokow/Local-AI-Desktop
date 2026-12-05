[CmdletBinding()]
param(
    [string]$Dotnet = 'dotnet'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Require([bool]$condition, [string]$message) {
    if (-not $condition) { throw $message }
}

$root = Split-Path -Parent $PSScriptRoot
$project = Join-Path $root 'src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj'
. (Join-Path $root 'tools\get-installed-release.ps1')

$release = Get-LocalAiInstalledRelease
Require ($null -ne $release) 'This regression requires a normal Local AI installation. Run it after installer verification.'
$dotnetCommand = (Get-Command $Dotnet -ErrorAction Stop).Source
$packageName = '7D1F07DC-0090-4570-868B-B0D5D40CFB40'

function Get-DevelopmentPackageSnapshot {
    return @(
        Get-AppxPackage -Name $packageName |
            Sort-Object PackageFullName |
            Select-Object PackageFullName, InstallLocation
    ) | ConvertTo-Json -Compress -Depth 3
}

$before = Get-DevelopmentPackageSnapshot

# This target never reaches the WinApp CLI. It proves the guard itself finds the
# installed release and produces the intended remediation before registration.
$savedErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    $targetOutput = & $dotnetCommand msbuild $project -nologo -t:LocalAiGuardDirectRunRegistration -p:Configuration=Debug -p:Platform=x64 2>&1 | Out-String
    $targetExit = $LASTEXITCODE

# Exercise the normal CLI entry point with a configuration that this test never
# builds. That matches a clean release-only runner: the guard must stop before
# missing Debug output or the NuGet launcher can become the reported failure.
    $runOutput = & $dotnetCommand run --project $project -c DirectRunGuardProbe --no-build -p:Platform=x64 2>&1 | Out-String
    $runExit = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = $savedErrorActionPreference
}
Require ($targetExit -ne 0) 'The direct-run guard target unexpectedly accepted an installed release.'
Require ($targetOutput.Contains('Direct dotnet run is blocked before it can register')) 'The direct-run guard did not report its remediation message.'
Require ($before -eq (Get-DevelopmentPackageSnapshot)) 'The direct-run guard target changed the development AppX registration.'

Require ($runExit -ne 0) "Direct dotnet run unexpectedly continued despite installed release '$($release.Executable)'."
Require ($runOutput.Contains('[LocalAiDirectRunGuard] Direct dotnet run was stopped before WinApp registration')) 'Direct dotnet run failed for a reason other than the registration guard.'
Require ($before -eq (Get-DevelopmentPackageSnapshot)) 'Direct dotnet run changed the development AppX registration before it was blocked.'

Write-Output "PASS direct-run-registration-guard targetExit=$targetExit runExit=$runExit"
# The two rejected native commands are the expected outcome of this test.
# Return its own result to callers that forward the last native exit code.
exit 0
