<# Exercise the original two Start entries in a disposable Windows profile. #>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Installer)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:GITHUB_ACTIONS -ne 'true') {
    throw 'Run this registration and installation replay on the disposable GitHub Windows runner.'
}
$root = Split-Path -Parent $PSScriptRoot
$fixture = Join-Path $env:RUNNER_TEMP 'LocalAI-upgrade'
$legacy = Join-Path $fixture 'local-chat'
$layout = Join-Path $legacy 'src\QwenLocalChat.WinUI\bin\Verified\A'
$identity = '7D1F07DC-0090-4570-868B-B0D5D40CFB40'
$oldId = $identity + '_1z32rh13vfry6!App'
$userRoot = Join-Path $env:LOCALAPPDATA 'Local AI'
$installed = Join-Path $env:LOCALAPPDATA 'Programs\Local AI\QwenLocalChat.WinUI.exe'
if ((Get-AppxPackage -Name $identity) -or (Test-Path $fixture) -or (Test-Path $userRoot) -or (Test-Path $installed)) {
    throw 'The upgrade replay requires an unused Local AI profile.'
}
function Install-LocalAI([string]$Path, [string]$LogName, [string]$Tasks = '/TASKS=desktopicon', [string]$Destination) {
    $log = Join-Path $env:RUNNER_TEMP $LogName
    $arguments = @('/CURRENTUSER','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',$Tasks,('/LOG="' + $log + '"'))
    if ($Destination) { $arguments += '/DIR="' + $Destination + '"' }
    $p = Start-Process -FilePath $Path -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    if ($p.ExitCode -ne 0) {
        Get-Content -LiteralPath $log -Tail 30
        throw "Installer returned $($p.ExitCode)."
    }
}

function Assert-InteractiveInstallDirectory([string]$ExpectedDirectory, [string]$ReceiptName) {
    $python = (Get-Command python.exe -ErrorAction Stop).Source
    $receiptRoot = Join-Path $env:RUNNER_TEMP $ReceiptName
    & $python (Join-Path $PSScriptRoot 'verify-installer-wizard.py') `
        --installer $Installer `
        --expected-dir $ExpectedDirectory `
        --out $receiptRoot
    if ($LASTEXITCODE -ne 0) {
        throw "The interactive installer did not retain '$ExpectedDirectory' as its directory."
    }
    $receipt = Get-Content -LiteralPath (Join-Path $receiptRoot 'receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($receipt.status -ne 'PASS' -or $receipt.suggestedDirectory -ne $ExpectedDirectory) {
        throw "The interactive installer suggested '$($receipt.suggestedDirectory)', expected '$ExpectedDirectory'."
    }
}

# Prove the directory shown for a fresh installation is also the directory that
# receives the payload and owns the uninstall registration. This runner starts
# with no Local AI state, then removes this one-off install before replaying the
# old 1.0.0 upgrade path below.
. (Join-Path $root 'tools\get-installed-release.ps1')
$wizard = Get-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'LocalAI-wizard\receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$defaultDirectory = $wizard.suggestedDirectory
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{D7E1A7C6-424E-498B-A53E-0137CE1C5920}_is1'
$allowedDefaults = @(Split-Path $installed -Parent)
$allowedDefaults += @([IO.DriveInfo]::GetDrives() |
    Where-Object { $_.Name -ne 'C:\' -and $_.DriveType -eq 'Fixed' -and $_.IsReady } |
    ForEach-Object { Join-Path $_.Name 'Local AI' })
if ($wizard.status -ne 'PASS' -or $defaultDirectory -notin $allowedDefaults -or
    (Test-Path -LiteralPath $defaultDirectory) -or (Test-Path -LiteralPath $uninstallKey)) {
    throw 'Expected an unused program directory matching the independently verified wizard destination.'
}
Install-LocalAI $Installer 'LocalAI-default-install.log'
$defaultInstall = Get-LocalAiInstalledRelease
$defaultExecutable = Join-Path $defaultDirectory 'QwenLocalChat.WinUI.exe'
if ($null -eq $defaultInstall -or $defaultInstall.Source -ne 'InnoUninstallKey' -or
    $defaultInstall.InstallLocation -ne $defaultDirectory -or $defaultInstall.Executable -ne $defaultExecutable -or
    !(Test-Path -LiteralPath $defaultExecutable -PathType Leaf)) {
    throw 'A fresh install did not register and write Local AI to the expected default directory.'
}
$defaultUninstaller = (Get-ItemPropertyValue -LiteralPath $uninstallKey -Name UninstallString).Trim('"')
if ((Split-Path $defaultUninstaller) -ne $defaultDirectory -or
    (Split-Path $defaultUninstaller -Leaf) -notmatch '^unins\d{3}\.exe$' -or !(Test-Path -LiteralPath $defaultUninstaller -PathType Leaf)) {
    throw 'A fresh install did not register its uninstaller inside the default directory.'
}
# A different name for the installed directory must never trigger a relocation
# that uninstalls the files just written. Exercise a not-yet-created child too.
$alias = Join-Path $env:RUNNER_TEMP 'LocalAI-program-directory-junction'
$junction = New-Item -ItemType Junction -Path $alias -Target $defaultDirectory -ErrorAction Stop
try {
    foreach ($unsafeDirectory in @($alias, (Join-Path $alias 'Nested'))) {
        $blocked = Start-Process -FilePath $Installer -ArgumentList @('/CURRENTUSER', '/VERYSILENT',
            '/SUPPRESSMSGBOXES', '/NORESTART', ('/DIR="' + $unsafeDirectory + '"')) -Wait -PassThru -WindowStyle Hidden
        if ($blocked.ExitCode -eq 0 -or (Get-LocalAiInstalledRelease).InstallLocation -ne $defaultDirectory -or
            !(Test-Path -LiteralPath $defaultExecutable -PathType Leaf) -or (Test-Path -LiteralPath (Join-Path $alias 'Nested'))) {
            throw 'Relocation through an alias of the installed directory was not safely rejected.'
        }
    }
} finally {
    if ($junction.Attributes -band [IO.FileAttributes]::ReparsePoint) { [IO.Directory]::Delete($junction.FullName) }
}
$removeDefault = Start-Process -FilePath $defaultUninstaller -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', ('/LOG="' + (Join-Path $env:RUNNER_TEMP 'LocalAI-default-uninstall.log') + '"')
) -WindowStyle Hidden -Wait -PassThru
if ($removeDefault.ExitCode -ne 0 -or (Test-Path -LiteralPath $defaultExecutable) -or
    (Test-Path -LiteralPath $uninstallKey) -or
    $null -ne (Get-LocalAiInstalledRelease)) {
    throw 'Uninstalling the fresh default installation left Local AI files or registration behind.'
}

$prior = Join-Path $env:RUNNER_TEMP 'LocalAI-Setup-1.0.0.exe'
Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/luokow/Local-AI-Desktop/releases/download/v1.0.0/LocalAI-Setup-1.0.0.exe' -OutFile $prior
if ((Get-FileHash $prior).Hash -ne '365c57c98f0c94e9cfc7e78e442ca83b060c536404f495bc082c3d2b5bcba7be') {
    throw 'The regression input differs from the published 1.0.0 installer.'
}
Install-LocalAI $prior 'LocalAI-old-install.log'
New-Item -ItemType Directory -Path $layout,(Join-Path $legacy 'data'),(Join-Path $fixture 'llama'),(Join-Path $fixture 'runtime') -Force | Out-Null
$source = Join-Path $root 'src\QwenLocalChat.WinUI'
$manifest = (Get-Content -LiteralPath (Join-Path $source 'Package.appxmanifest') -Raw).Replace('$targetnametoken$.exe','QwenLocalChat.WinUI.exe').Replace('$targetentrypoint$','Windows.FullTrustApplication').Replace('Language="x-generate"','Language="en-us"')
$manifestPath = Join-Path $layout 'AppxManifest.xml'
[IO.File]::WriteAllText($manifestPath, $manifest)
Copy-Item -LiteralPath $installed -Destination $layout
$assets = New-Item -ItemType Directory -Path (Join-Path $layout 'Assets')
foreach ($asset in @('Square150x150Logo','Square44x44Logo','Wide310x150Logo','SplashScreen')) {
    Copy-Item -LiteralPath (Join-Path $source "Assets\$asset.scale-200.png") -Destination (Join-Path $assets.FullName "$asset.png")
}
Copy-Item -LiteralPath (Join-Path $source 'Assets\StoreLogo.png') -Destination $assets.FullName
$sessionFile = Join-Path $legacy 'data\sessions.json'
[IO.File]::WriteAllText($sessionFile, '{"activeId":"old","sessions":[{"id":"old","title":"Upgrade replay","messages":[]}]}')
$sessionHash = (Get-FileHash $sessionFile).Hash
Add-AppxPackage -Register $manifestPath -ErrorAction Stop
$old = Get-AppxPackage -Name $identity
if (($old.PackageFamilyName + '!App') -ne $oldId -or !$old.IsDevelopmentMode) { throw 'The old developer registration was not established.' }
Install-LocalAI $prior 'LocalAI-replay-1.0.0.log'
$legacyDirectory = Split-Path $installed -Parent
Assert-InteractiveInstallDirectory $defaultDirectory 'LocalAI-wizard-after-legacy-c-install'
$deadline = [DateTime]::UtcNow.AddSeconds(30)
do {
    $ids = @(Get-StartApps -Name 'Local AI' | Where-Object Name -eq 'Local AI' | ForEach-Object AppID)
    if (($ids -contains $oldId) -and ($ids -contains $installed)) { break }
    Start-Sleep -Milliseconds 400
} while ([DateTime]::UtcNow -lt $deadline)
if ($ids -notcontains $oldId -or $ids -notcontains $installed) { throw "Expected the original two Start entries; found $($ids -join ', ')." }
$registrationFailure = $null
try {
    & (Join-Path $PSScriptRoot 'verify-installed-release.ps1') -ReleaseDirectory (Split-Path $installed -Parent) -ShellOnly
} catch { $registrationFailure = $_.Exception.Message }
if ($registrationFailure -notmatch 'Expected exactly one Start-menu Local AI entry, found 2') {
    throw "The installed-release check did not identify the duplicate: $registrationFailure"
}

$deskLink = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Local AI.lnk'
$wsh = New-Object -ComObject WScript.Shell
$link = $wsh.CreateShortcut($deskLink)
$link.TargetPath = Join-Path $env:WINDIR 'explorer.exe'
$link.Arguments = "shell:AppsFolder\$oldId"
$link.Description = 'Existing Local AI shortcut'
$customIcon = Join-Path $source 'Assets\AppIcon.ico'
$link.IconLocation = "$customIcon,0"
$link.Save()
Install-LocalAI $Installer 'LocalAI-upgrade.log' '/MERGETASKS=!desktopicon'
$initialUpgrade = Get-LocalAiInstalledRelease
if ($null -eq $initialUpgrade -or $initialUpgrade.InstallLocation -ne $legacyDirectory -or
    $initialUpgrade.Executable -ne $installed) {
    throw 'The default silent upgrade did not retain the legacy program directory.'
}
if (Get-AppxPackage -Name $identity) { throw 'The old developer package is still registered.' }
if (!(Test-Path -LiteralPath $deskLink) -or $wsh.CreateShortcut($deskLink).TargetPath -ne $installed) {
    throw 'The migrated desktop shortcut still opens the retired package.'
}
$pointer = Join-Path $userRoot 'workspace.txt'
if (!(Test-Path $pointer) -or [IO.File]::ReadAllText($pointer).Trim() -ne $legacy -or (Get-FileHash $sessionFile).Hash -ne $sessionHash) {
    throw 'The upgrade did not retain the existing session and select its workspace.'
}
Install-LocalAI $Installer 'LocalAI-explicit-legacy-c-directory.log' '/MERGETASKS=!desktopicon' $legacyDirectory
$explicitLegacyDirectory = Get-LocalAiInstalledRelease
if ($null -eq $explicitLegacyDirectory -or $explicitLegacyDirectory.InstallLocation -ne $legacyDirectory -or
    $explicitLegacyDirectory.Executable -ne $installed) {
    throw 'The explicitly selected legacy program directory was not retained.'
}
Assert-InteractiveInstallDirectory $legacyDirectory 'LocalAI-wizard-after-explicit-legacy-c-directory'
Install-LocalAI $Installer 'LocalAI-repeat-install.log'
if ([IO.File]::ReadAllText($pointer).Trim() -ne $legacy -or (Get-FileHash $sessionFile).Hash -ne $sessionHash) {
    throw 'Repeating setup changed the selected workspace or the prior session.'
}
$savedLink = $wsh.CreateShortcut($deskLink)
if ($savedLink.TargetPath -ne $installed -or $savedLink.IconLocation -ne "$customIcon,0" -or $savedLink.Description -ne 'Existing Local AI shortcut') {
    throw 'Repeating setup with the desktop option checked overwrote the migrated shortcut settings.'
}
Write-Output 'PASS reproduced the two 1.0.0 Start entries, retired the registered development copy and kept the old workspace on both upgrades.'

# Change the program location, retaining an unrelated file in the previous directory.
$original = Get-LocalAiInstalledRelease
if ($original.Source -ne 'InnoUninstallKey' -or $original.Executable -ne $installed) {
    throw 'An in-place upgrade unexpectedly changed the prior installed location.'
}
$userFile = Join-Path $original.InstallLocation 'user-note.txt'
[IO.File]::WriteAllText($userFile, 'Keep this file during relocation.')
$customDirectory = Join-Path $fixture ('Custom Programs ' + [char]0x76ee + [char]0x5f55 + '\Local AI')
Install-LocalAI $Installer 'LocalAI-change-location.log' '/MERGETASKS=!desktopicon' $customDirectory
$relocated = Get-LocalAiInstalledRelease
if ($relocated.Source -ne 'InnoUninstallKey' -or $relocated.InstallLocation -ne $customDirectory) {
    throw 'Directory selection did not update the registered installation.'
}
if ((Test-Path -LiteralPath $installed) -or
    @(Get-ChildItem -LiteralPath $original.InstallLocation -Filter 'unins*.exe' -File).Count -or
    !(Test-Path -LiteralPath $userFile)) {
    throw 'Relocation did not cleanly separate installed files from unrelated user files.'
}
Install-LocalAI $Installer 'LocalAI-repeat-custom-directory.log'
$retained = Get-LocalAiInstalledRelease
Assert-InteractiveInstallDirectory $customDirectory 'LocalAI-wizard-after-custom-directory'
$explorer = New-Object -ComObject Shell.Application
$linkAfterMove = $explorer.NameSpace((Split-Path $deskLink)).ParseName((Split-Path $deskLink -Leaf)).GetLink
$iconAfterMove = ''
$indexAfterMove = $linkAfterMove.GetIconLocation([ref]$iconAfterMove)
if ($retained.InstallLocation -ne $customDirectory -or $linkAfterMove.Path -ne $retained.Executable -or
    $iconAfterMove -ne $customIcon -or $indexAfterMove -ne 0 -or $linkAfterMove.Description -ne 'Existing Local AI shortcut' -or
    [IO.File]::ReadAllText($pointer).Trim() -ne $legacy -or (Get-FileHash $sessionFile).Hash -ne $sessionHash) {
    throw 'Upgrading in the custom directory changed user data, shortcut preferences, or location.'
}
Write-Output 'PASS program relocation and subsequent in-place update.'
