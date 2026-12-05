[CmdletBinding()]
param(
    # Kept for existing callers. Desktop acceptance is now always required.
    [switch]$VerifyLayout,
    [string]$LayoutOutputDirectory,
    [string]$Python,

    # The loose-layout debug package deliberately has the same identity as the
    # installed product. Registering it changes the Start-menu AppX entry and
    # can make an installed Local AI appear as a second, stale-looking version.
    # Require an explicit acknowledgement when a normal per-user installation
    # is present.
    [switch]$RegisterDevelopmentPackage
)

$ErrorActionPreference = 'Stop'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$diagnostics = Join-Path $root 'diagnostics'
$reportPath = Join-Path $diagnostics 'winui-deploy.json'
$shortcutSyncScript = Join-Path $root 'tools\sync-managed-desktop-shortcut.ps1'
$startedAt = [DateTime]::UtcNow.ToString('o')
$completed = $false
$candidateRegistrationMayHaveChanged = $false
$previousInstallLocation = $null
$previousManifest = $null
$previousDllHash = $null
. (Join-Path $PSScriptRoot 'tools\get-installed-release.ps1')
$installedRelease = Get-LocalAiInstalledRelease
$deploymentMutex = [Threading.Mutex]::new($false, 'LocalAI.WinUIDeployment')
if (-not $deploymentMutex.WaitOne(0)) { throw 'Another Local AI deployment is already running.' }
if ($installedRelease -and -not $RegisterDevelopmentPackage) {
    $deploymentMutex.ReleaseMutex() | Out-Null
    $deploymentMutex.Dispose()
    [Console]::Error.WriteLine("A normal Local AI installation is present at '$($installedRelease.Executable)'. This deployment registers a development AppX with the same Start-menu identity. Use the installed release for normal use, or pass -RegisterDevelopmentPackage only for an intentional isolated development verification.")
    exit 1
}

function Write-DeployReport([string]$Status, [hashtable]$Values = @{}) {
    [IO.Directory]::CreateDirectory($diagnostics) | Out-Null
    $report = [ordered]@{ Status = $Status; StartedAtUtc = $startedAt }
    foreach ($key in $Values.Keys) { $report[$key] = $Values[$key] }
    $temporary = "$reportPath.$([guid]::NewGuid().ToString('N')).tmp"
    [IO.File]::WriteAllText($temporary, ($report | ConvertTo-Json -Depth 6) + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $temporary -Destination $reportPath -Force
}

function Restore-PreviousRegistration {
    if (-not $previousManifest -or -not (Test-Path -LiteralPath $previousManifest) -or -not $winAppCli) {
        return [ordered]@{ Attempted = $false; Restored = $false; Reason = 'No previous loose package was registered.' }
    }
    $rollbackInput = Join-Path (Split-Path -Parent $previousInstallLocation) ('.local-ai-rollback-' + [guid]::NewGuid().ToString('N'))
    try {
        Copy-Item -LiteralPath $previousInstallLocation -Destination $rollbackInput -Recurse -Force -ErrorAction Stop
        $rollbackManifest = Join-Path $rollbackInput 'AppxManifest.xml'
        & $winAppCli run $rollbackInput --manifest $rollbackManifest --output-appx-directory $previousInstallLocation --no-launch | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "winapp rollback failed with exit code $LASTEXITCODE" }
        $restored = Get-AppxPackage -Name $packageName | Where-Object { $_.PackageFamilyName -eq $packageFamily } | Select-Object -First 1
        if (-not $restored) { throw 'The prior package family is no longer registered.' }
        if ([IO.Path]::GetFullPath($restored.InstallLocation) -ne [IO.Path]::GetFullPath($previousInstallLocation)) { throw "Recovery registered an unexpected path: $($restored.InstallLocation)" }
        $restoredDll = Join-Path $restored.InstallLocation 'QwenLocalChat.WinUI.dll'
        $restoredHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $restoredDll).Hash
        if ($restoredHash -ne $previousDllHash) { throw 'Recovered package DLL does not match the preserved prior package.' }
        & $shortcutSyncScript -Aumid $uiBaseline.acceptanceTarget.aumid -PackageInstallLocation $restored.InstallLocation | Out-Host
        return [ordered]@{ Attempted = $true; Restored = $true; InstallLocation = $restored.InstallLocation; Sha256 = $restoredHash }
    }
    catch { return [ordered]@{ Attempted = $true; Restored = $false; Error = $_.Exception.Message; PreviousManifest = $previousManifest } }
    finally {
        if (Test-Path -LiteralPath $rollbackInput) { Remove-Item -LiteralPath $rollbackInput -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

function Remove-ManagedCandidateSlot([string]$Slot, [string]$VerifiedRoot, [string]$ExpectedPackageName) {
    if (!(Test-Path -LiteralPath $Slot)) { return }
    $slotItem = Get-Item -LiteralPath $Slot -Force
    if ([IO.Path]::GetFullPath($slotItem.Parent.FullName) -ne [IO.Path]::GetFullPath($VerifiedRoot)) { throw "Candidate slot escaped its managed root: $Slot" }
    if (($slotItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -or ((Get-Item -LiteralPath $VerifiedRoot -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Refusing to recycle a reparse-point candidate slot: $Slot" }
    if (Get-ChildItem -LiteralPath $Slot -Force -Recurse | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) { throw "Refusing to recycle candidate content containing a reparse point: $Slot" }
    $manifest = Join-Path $Slot 'AppxManifest.xml'
    if (!(Test-Path -LiteralPath $manifest)) { throw "Refusing to recycle a slot without an AppX manifest: $Slot" }
    [xml]$candidateXml = Get-Content -Raw -LiteralPath $manifest
    if ($candidateXml.Package.Identity.Name -ne $ExpectedPackageName) { throw "Refusing to recycle a slot belonging to another package: $Slot" }
    $marker = Join-Path $Slot 'local-ai-release-marker.json'
    if (Test-Path -LiteralPath $marker) {
        $metadata = Get-Content -Raw -LiteralPath $marker | ConvertFrom-Json
        if ($metadata.PackageName -ne $ExpectedPackageName -or $metadata.Slot -notin @('A', 'B')) { throw "Refusing to recycle an unrecognized candidate marker: $Slot" }
    }
    # Candidate slots contain regenerated build output only. A permanent delete
    # prevents 139 MB recycle-bin growth. The active slot is never passed here.
    [IO.Directory]::Delete($Slot, $true)
}

trap {
    $recovery = $null
    if ($candidateRegistrationMayHaveChanged) { $recovery = Restore-PreviousRegistration }
    if (-not $completed) {
        Write-DeployReport 'FAILED' @{ FailedAtUtc = [DateTime]::UtcNow.ToString('o'); Error = $_.Exception.Message; Recovery = $recovery }
    }
    $deploymentMutex.ReleaseMutex() | Out-Null
    $deploymentMutex.Dispose()
    throw
}

# A prior report cannot prove a new package. An interruption remains RUNNING,
# which deliberately is not a successful deployment state.
Write-DeployReport 'RUNNING'

$project = Join-Path $root 'src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj'
$tests = Join-Path $root 'tests\QwenLocalChat.Tests\QwenLocalChat.Tests.csproj'
$uiBaselineTest = Join-Path $root 'tests\verify-winui-ui-baseline.ps1'
$uiBaselinePath = Join-Path $root 'docs\winui-ui-baseline.json'
[xml]$projectDefinition = Get-Content -Raw -LiteralPath $project
$winAppReference = @($projectDefinition.Project.ItemGroup.PackageReference | Where-Object { $_.Include -eq 'Microsoft.Windows.SDK.BuildTools.WinApp' } | Select-Object -First 1)
$winAppVersion = $winAppReference.Version
if (-not $winAppVersion) { throw 'Microsoft.Windows.SDK.BuildTools.WinApp is not declared by the project.' }
$nugetRoot = if ($env:NUGET_PACKAGES) { $env:NUGET_PACKAGES } else { Join-Path $env:USERPROFILE '.nuget\packages' }
$winAppCli = Join-Path $nugetRoot "microsoft.windows.sdk.buildtools.winapp\\$winAppVersion\\tools\\win-x64\\winapp.exe"
if (!(Test-Path -LiteralPath $winAppCli)) { throw "The project-pinned winapp CLI is missing: $winAppCli" }
$targetFramework = $projectDefinition.SelectSingleNode('/Project/PropertyGroup/TargetFramework').InnerText
$winuiBin = Join-Path (Split-Path -Parent $project) 'bin\'
$output = Join-Path $winuiBin "x64\Debug\$targetFramework\win-x64"
$buildDll = Join-Path $output 'QwenLocalChat.WinUI.dll'
$appxDll = Join-Path $output 'AppX\QwenLocalChat.WinUI.dll'

$sdkVersion = dotnet --version
if ($LASTEXITCODE -ne 0) { throw 'Unable to resolve the .NET SDK version' }
if (Get-Process 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue) {
    throw 'Local AI is open. Close it before deployment; this script never terminates an active client.'
}
if (-not $Python) {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { $Python = & $py.Source -3 -c "import sys; print(sys.executable)" }
    if (-not $Python) { $Python = (& python.exe -c "import sys; print(sys.executable)") }
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Python 3 executable was not found. Supply -Python.' }
& $Python -c 'import win32service, win32process, win32gui; from PIL import Image'
if ($LASTEXITCODE -ne 0) { throw 'Use -Python with pywin32 and Pillow installed.' }

$uiBaseline = Get-Content -Raw -Encoding UTF8 -LiteralPath $uiBaselinePath | ConvertFrom-Json
$packageFamily = ($uiBaseline.acceptanceTarget.aumid -split '!')[0]
$packageName = ($packageFamily -split '_')[0]
$previous = Get-AppxPackage -Name $packageName | Where-Object { $_.PackageFamilyName -eq $packageFamily } | Select-Object -First 1
if ($previous) {
    $previousInstallLocation = [IO.Path]::GetFullPath($previous.InstallLocation)
    $previousManifest = Join-Path $previousInstallLocation 'AppxManifest.xml'
    $previousDll = Join-Path $previousInstallLocation 'QwenLocalChat.WinUI.dll'
    if (!(Test-Path -LiteralPath $previousManifest) -or !(Test-Path -LiteralPath $previousDll)) { throw 'The currently registered Local AI package is incomplete.' }
    [xml]$previousXml = Get-Content -Raw -LiteralPath $previousManifest
    if ($previousXml.Package.Identity.Name -ne $packageName) { throw 'The current manifest identity does not match Local AI.' }
    $previousDllHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $previousDll).Hash
}

# These checks happen before the package is changed.
powershell -NoProfile -ExecutionPolicy Bypass -File $uiBaselineTest
if ($LASTEXITCODE -ne 0) { throw "WinUI UI baseline validation failed with exit code $LASTEXITCODE" }
dotnet run --project $tests -c Release
if ($LASTEXITCODE -ne 0) { throw "QwenLocalChat core tests failed with exit code $LASTEXITCODE" }

# Register a candidate loose layout in one of two managed slots. The active slot
# is never overwritten, and the other slot is recycled only after reparse checks.
$verifiedRoot = Join-Path $winuiBin 'Verified'
$candidateName = if ($previousInstallLocation -and $previousInstallLocation.EndsWith(([IO.Path]::DirectorySeparatorChar.ToString() + 'A'), [StringComparison]::OrdinalIgnoreCase)) { 'B' } else { 'A' }
$candidateLayout = Join-Path $verifiedRoot $candidateName
if (Test-Path -LiteralPath $candidateLayout) {
    Remove-ManagedCandidateSlot $candidateLayout $verifiedRoot $packageName
}
$candidateRegistrationMayHaveChanged = $true
# Keep the final separator. WinApp's copy target concatenates this property with
# child names before its CLI target trims the separator for registration.
dotnet run --project $project -c Debug -p:Platform=x64 -p:LocalAiAllowDevelopmentAppxRegistration=true -p:WinAppRunNoLaunch=true -p:WinAppLooseLayoutPath="$candidateLayout\\"
if ($LASTEXITCODE -ne 0) { throw "WinUI loose-package deployment failed with exit code $LASTEXITCODE" }

$candidateDll = Join-Path $candidateLayout 'QwenLocalChat.WinUI.dll'
if (-not (Test-Path -LiteralPath $buildDll)) { throw "Build output is missing: $buildDll" }
if (-not (Test-Path -LiteralPath $candidateDll)) { throw "Candidate loose package DLL is missing: $candidateDll" }
[IO.File]::WriteAllText((Join-Path $candidateLayout 'local-ai-release-marker.json'), (@{ PackageName = $packageName; Slot = $candidateName; CreatedAtUtc = [DateTime]::UtcNow.ToString('o') } | ConvertTo-Json), [Text.UTF8Encoding]::new($false))

$registered = Get-AppxPackage -Name $packageName | Where-Object { $_.PackageFamilyName -eq $packageFamily } | Select-Object -First 1
if (-not $registered) { throw "Expected package family was not registered: $packageFamily" }
$registeredDll = Join-Path $registered.InstallLocation 'QwenLocalChat.WinUI.dll'
if (-not (Test-Path -LiteralPath $registeredDll)) { throw "Registered package DLL is missing: $registeredDll" }
$buildHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $buildDll).Hash
$appxHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $candidateDll).Hash
$registeredHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $registeredDll).Hash
if ($buildHash -ne $appxHash -or $buildHash -ne $registeredHash) { throw 'Build, AppX and registered package DLL hashes do not match.' }
if ([IO.Path]::GetFullPath($registered.InstallLocation) -ne [IO.Path]::GetFullPath($candidateLayout)) { throw 'The registered package is not the candidate loose layout.' }

$acceptanceRoot = if ($LayoutOutputDirectory) { [IO.Path]::GetFullPath($LayoutOutputDirectory) } else { Join-Path $diagnostics 'workspace-frames' }
$deploymentAcceptance = Join-Path $acceptanceRoot ('deployment-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($deploymentAcceptance) | Out-Null

$acceptanceArgs = @{ OutputDirectory = $deploymentAcceptance; Python = $Python }
& (Join-Path $root 'tests\verify-workspace-frame.ps1') @acceptanceArgs -IconsOnly
& (Join-Path $root 'tests\verify-workspace-frame.ps1') @acceptanceArgs
$receipts = @(Get-ChildItem -LiteralPath $deploymentAcceptance -Filter receipt.json -Recurse -File)
if ($receipts.Count -ne 2) { throw "Expected two fresh acceptance receipts, found $($receipts.Count)." }
foreach ($receipt in $receipts) {
    $result = Get-Content -LiteralPath $receipt.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($result.status -ne 'PASS') { throw "Acceptance receipt is not PASS: $($receipt.FullName)" }
    $hashes = $result.PSObject.Properties['sha256']
    if ($null -eq $hashes -or $null -eq $hashes.Value -or @($hashes.Value.PSObject.Properties).Count -eq 0) { throw "Acceptance receipt has no package hashes: $($receipt.FullName)" }
    foreach ($item in $hashes.Value.PSObject.Properties) {
        if ([string]::IsNullOrWhiteSpace($item.Name) -or $item.Value -notmatch '^[0-9a-fA-F]{64}$') { throw "Acceptance receipt has an invalid package hash: $($receipt.FullName) ($($item.Name))" }
        $installedFile = Join-Path $registered.InstallLocation $item.Name
        if (!(Test-Path -LiteralPath $installedFile)) { throw "Acceptance package file is missing: $($item.Name)" }
        $installedHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $installedFile).Hash.ToLowerInvariant()
        if ($item.Value -ne $installedHash) { throw "Acceptance receipt does not match the registered package: $($receipt.FullName) ($($item.Name))" }
    }
}

$frameReceipt = @($receipts | Where-Object { $_.Directory.Name -like 'frames-*' })
if ($frameReceipt.Count -ne 1) { throw 'Expected exactly one full workspace frame receipt.' }
$iconReceipt = @($receipts | Where-Object { $_.Directory.Name -like 'icons-*' })
if ($iconReceipt.Count -ne 1) { throw 'Expected exactly one icon acceptance receipt.' }
$frameEvidence = Get-Content -LiteralPath $frameReceipt[0].FullName -Raw -Encoding UTF8 | ConvertFrom-Json
if ($null -eq $frameEvidence.PSObject.Properties['states'] -or $null -eq $frameEvidence.PSObject.Properties['heightSync']) { throw 'The full workspace receipt is missing workspace-state evidence.' }
$iconEvidence = Get-Content -LiteralPath $iconReceipt[0].FullName -Raw -Encoding UTF8 | ConvertFrom-Json
if ($null -eq $iconEvidence.PSObject.Properties['steps'] -or @($iconEvidence.steps).Count -eq 0) { throw 'The icon receipt is missing icon-operation evidence.' }
& (Join-Path $root 'tests\verify-workspace-receipt.ps1') -Receipt $frameReceipt[0].FullName -Python $Python
if ($LASTEXITCODE -ne 0) { throw 'Workspace frame receipt omitted required interaction or synchronization evidence.' }

$repoRoot = Split-Path -Parent $root
$gitCommit = $null; $gitDirty = $null
if ((Test-Path -LiteralPath (Join-Path $repoRoot '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $gitCommit = git -C $repoRoot rev-parse HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Unable to resolve the source commit' }
    $gitDirty = @(git --no-optional-locks -C $repoRoot status --porcelain).Count -gt 0
}

$shortcutSync = & $shortcutSyncScript -Aumid $uiBaseline.acceptanceTarget.aumid -PackageInstallLocation $registered.InstallLocation
if ($shortcutSync.Status -notin @('Updated', 'Unchanged', 'NotApplicable')) { throw 'Managed desktop shortcut synchronization returned an unknown result.' }

Write-DeployReport 'PASS' @{
    CompletedAtUtc = [DateTime]::UtcNow.ToString('o'); BuildDll = $buildDll; AppxDll = $candidateDll
    RegisteredDll = $registeredDll; Sha256 = $registeredHash; RegisteredPackage = $uiBaseline.acceptanceTarget.aumid
    AcceptanceDirectory = $deploymentAcceptance; AcceptanceReceipts = @($receipts.FullName)
    GitCommit = $gitCommit; GitDirty = $gitDirty; DotnetSdk = $sdkVersion; DesktopShortcut = $shortcutSync
}
$completed = $true
$deploymentMutex.ReleaseMutex() | Out-Null
$deploymentMutex.Dispose()
Get-Content -LiteralPath $reportPath -Raw -Encoding UTF8
