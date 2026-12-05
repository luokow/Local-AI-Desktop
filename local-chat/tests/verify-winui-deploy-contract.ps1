[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$scriptPath = Join-Path $root 'deploy-winui.ps1'
$source = Get-Content -LiteralPath $scriptPath -Raw -Encoding UTF8
[void][scriptblock]::Create($source)

function Require([bool]$condition, [string]$message) {
    if (-not $condition) { throw $message }
}
function PositionOf([string]$text) {
    $position = $source.IndexOf($text, [StringComparison]::Ordinal)
    Require ($position -ge 0) "Missing release contract: $text"
    return $position
}

# These negative cases correspond to the former release route.
Require (-not $source.Contains('Stop-Process')) 'Release must not terminate an active Local AI client.'
Require (-not $source.Contains('SkipDesktopAcceptance')) 'Release must not have a desktop-acceptance bypass.'
Require (-not $source.Contains('Add-AppxPackage -Register')) 'Release must use the project-pinned winapp recovery path.'
Require ($source.Contains('[switch]$RegisterDevelopmentPackage')) 'Development AppX registration must require an explicit switch.'
Require ($source.Contains("-not `$RegisterDevelopmentPackage")) 'An installed release must block unacknowledged development registration.'
Require ($source.Contains("get-installed-release.ps1")) 'Development deployment must discover an installed release through its installer record.'
Require ((PositionOf 'A normal Local AI installation is present') -lt (PositionOf 'function Write-DeployReport')) 'The installed-release guard must run before deployment reporting or registration.'
Require ((PositionOf 'A normal Local AI installation is present') -lt (PositionOf 'dotnet run --project $project')) 'The installed-release guard must run before development package registration.'
Require ((PositionOf "Write-DeployReport 'RUNNING'") -lt (PositionOf 'dotnet run --project $project')) 'RUNNING must replace an older report before registration.'
Require ((PositionOf 'dotnet run --project $project') -lt (PositionOf "& (Join-Path `$root 'tests\verify-workspace-frame.ps1') @acceptanceArgs")) 'Desktop acceptance must follow registration.'
Require ((PositionOf 'Expected two fresh acceptance receipts') -lt (PositionOf "Write-DeployReport 'PASS'")) 'PASS must follow fresh receipt validation.'
Require ((PositionOf "Write-DeployReport 'FAILED'") -lt (PositionOf "Write-DeployReport 'PASS'")) 'The failure trap must be installed before PASS is reachable.'

# Positive contract for package and visual-asset binding.
Require ($source.Contains('foreach ($item in $hashes.Value.PSObject.Properties)')) 'Every recorded package artifact must be checked.'
Require ($source.Contains('from PIL import Image')) 'Release preflight must require Pillow for pixel acceptance.'
Require ($source.Contains('WinAppLooseLayoutPath="$candidateLayout\\"')) 'Candidate registration must use an isolated loose layout.'
Require ($source.Contains('& $winAppCli run $rollbackInput')) 'Failure recovery must re-register the prior package through winapp.'
Require ($source.Contains('LocalAI.WinUIDeployment')) 'Concurrent deployments must be mutually exclusive.'
Require ($source.Contains('Remove-ManagedCandidateSlot')) 'Only a validated inactive candidate slot may be recycled.'
Require ($source.Contains('local-ai-release-marker.json')) 'Candidate ownership must be recorded before later cleanup.'
Require ($source.Contains('[IO.Directory]::Delete($Slot, $true)')) 'Managed generated output must not accumulate in the recycle bin.'
Require ($source.Contains('WinAppLooseLayoutPath="$candidateLayout\\"')) 'Loose-layout copy must receive a trailing separator.'
Require ($source.Contains('sync-managed-desktop-shortcut.ps1')) 'Desktop shortcut synchronization must be part of deployment.'
Require ($source.Contains('-p:LocalAiAllowDevelopmentAppxRegistration=true')) 'The explicit deployment route must bypass the direct-run guard deliberately.'
$shortcutCreator = Get-Content -LiteralPath (Join-Path $root 'tools\create-desktop-shortcut.ps1') -Raw -Encoding UTF8
Require ($shortcutCreator.Contains('get-installed-release.ps1')) 'Development shortcut creation must not replace an installed-release shortcut.'
$project = Get-Content -LiteralPath (Join-Path $root 'src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj') -Raw -Encoding UTF8
Require ($project.Contains('Name="LocalAiGuardDirectRunRegistration"')) 'The WinUI project must guard direct dotnet run registration.'
Require ($project.Contains('BeforeTargets="_WinAppBuildRunArgs"')) 'The direct-run guard must precede the WinApp registration argument target.'
Require ($project.Contains("'`$(LocalAiAllowDevelopmentAppxRegistration)' != 'true'")) 'Only the explicit deployment route may bypass the direct-run guard.'
$directRunGuard = Get-Content -LiteralPath (Join-Path $root 'tools\assert-direct-run-safe.ps1') -Raw -Encoding UTF8
Require ($directRunGuard.Contains('get-installed-release.ps1')) 'The direct-run guard must use the installed-release discovery helper.'
Require ($directRunGuard.Contains('Direct dotnet run is blocked before it can register')) 'The direct-run guard must explain the safe development route.'
$directRunRegression = Get-Content -LiteralPath (Join-Path $root 'tests\verify-direct-run-registration-guard.ps1') -Raw -Encoding UTF8
Require ($directRunRegression.Contains('dotnetCommand run --project')) 'Installed-release regression must exercise the ordinary dotnet run entry point.'
Require ($directRunRegression.Contains('Get-DevelopmentPackageSnapshot')) 'Installed-release regression must prove that direct run left AppX registration unchanged.'
$probe = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'WorkspaceWindowProbe\run.py') -Raw -Encoding UTF8
Require ($probe.Contains("('Brand*.png','Conversation*.png')")) 'Package receipt must bind all brand and conversation image assets.'

Write-Output 'PASS winui-deploy-contract'
