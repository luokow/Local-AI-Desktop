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
Require ((PositionOf "Write-DeployReport 'RUNNING'") -lt (PositionOf 'dotnet run --project $project')) 'RUNNING must replace an older report before registration.'
Require ((PositionOf 'dotnet run --project $project') -lt (PositionOf "& (Join-Path `$root 'tests\verify-workspace-frame.ps1') @acceptanceArgs")) 'Desktop acceptance must follow registration.'
Require ((PositionOf 'Expected two fresh acceptance receipts') -lt (PositionOf "Write-DeployReport 'PASS'")) 'PASS must follow fresh receipt validation.'
Require ((PositionOf "Write-DeployReport 'FAILED'") -lt (PositionOf "Write-DeployReport 'PASS'")) 'The failure trap must be installed before PASS is reachable.'

# Positive contract for package and visual-asset binding.
Require ($source.Contains("foreach (`$item in `$result.sha256.PSObject.Properties)")) 'Every recorded package artifact must be checked.'
Require ($source.Contains('from PIL import Image')) 'Release preflight must require Pillow for pixel acceptance.'
Require ($source.Contains('WinAppLooseLayoutPath="$candidateLayout\\"')) 'Candidate registration must use an isolated loose layout.'
Require ($source.Contains('& $winAppCli run $rollbackInput')) 'Failure recovery must re-register the prior package through winapp.'
Require ($source.Contains('LocalAI.WinUIDeployment')) 'Concurrent deployments must be mutually exclusive.'
Require ($source.Contains('Remove-ManagedCandidateSlot')) 'Only a validated inactive candidate slot may be recycled.'
Require ($source.Contains('local-ai-release-marker.json')) 'Candidate ownership must be recorded before later cleanup.'
Require ($source.Contains('[IO.Directory]::Delete($Slot, $true)')) 'Managed generated output must not accumulate in the recycle bin.'
Require ($source.Contains('WinAppLooseLayoutPath="$candidateLayout\\"')) 'Loose-layout copy must receive a trailing separator.'
Require ($source.Contains('sync-managed-desktop-shortcut.ps1')) 'Desktop shortcut synchronization must be part of deployment.'
$probe = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'WorkspaceWindowProbe\run.py') -Raw -Encoding UTF8
Require ($probe.Contains("('Brand*.png','Conversation*.png')")) 'Package receipt must bind all brand and conversation image assets.'

Write-Output 'PASS winui-deploy-contract'
