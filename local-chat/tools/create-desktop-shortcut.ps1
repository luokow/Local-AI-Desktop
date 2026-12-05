[CmdletBinding()]
param(
    [string]$Aumid = '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App',
    [string]$ShortcutName = 'Local AI'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'get-installed-release.ps1')
$installedRelease = Get-LocalAiInstalledRelease
if ($installedRelease) {
    throw "A normal Local AI installation is present at '$($installedRelease.Executable)'. Its installer owns the desktop shortcut, so this development-AppX shortcut command is blocked."
}

$root = Split-Path -Parent $PSScriptRoot
$pkg = Get-AppxPackage -Name (($Aumid -split '_')[0]) | Where-Object { $_.PackageFamilyName -eq ($Aumid -split '!')[0] }
if (-not $pkg) { throw "Package not registered: $Aumid" }
$iconPath = Join-Path $pkg.InstallLocation 'Assets\AppIcon.ico'
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop ($ShortcutName + '.lnk')
$explorerPath = Join-Path $env:SystemRoot 'explorer.exe'

if (-not (Test-Path -LiteralPath $iconPath -PathType Leaf)) {
    throw "Canonical icon was not found: $iconPath"
}
if (-not (Test-Path -LiteralPath $explorerPath -PathType Leaf)) {
    throw "Explorer launcher was not found: $explorerPath"
}

$startApp = @(Get-StartApps | Where-Object { $_.AppID -eq $Aumid })
if ($startApp.Count -ne 1) {
    throw "Registered packaged app was not found for AUMID '$Aumid'. Build and register the WinUI package first."
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
if ((Test-Path -LiteralPath $shortcutPath) -and $shortcut.Arguments -ne "shell:AppsFolder\$Aumid") {
    throw "Shortcut points to a different app: $shortcutPath"
}
# Changing only image bytes at a fixed path leaves Explorer's icon cache stale.
# Keep the image used by this shortcut independent of transient build output.
$hash = (Get-FileHash -LiteralPath $iconPath).Hash
$folder = Join-Path $root 'data\shortcut'
[IO.Directory]::CreateDirectory($folder) | Out-Null
$desktopIcon = Join-Path $folder ('LocalAI-' + $hash.Substring(0,16) + '.ico')
if (!(Test-Path -LiteralPath $desktopIcon) -or (Get-FileHash -LiteralPath $desktopIcon).Hash -ne $hash) {
    Copy-Item -LiteralPath $iconPath -Destination $desktopIcon -Force
}
$shortcut.TargetPath = $explorerPath
$shortcut.Arguments = "shell:AppsFolder\$Aumid"
$shortcut.WorkingDirectory = $root
$shortcut.IconLocation = "$desktopIcon,0"
$shortcut.Description = 'Local AI'
$shortcut.Save()

$check = $shell.CreateShortcut($shortcutPath)
if ($check.TargetPath -ne $explorerPath -or $check.Arguments -ne "shell:AppsFolder\$Aumid" -or $check.IconLocation -ne "$desktopIcon,0") {
    throw "Desktop shortcut verification failed: $shortcutPath"
}

[ordered]@{
    shortcut = $shortcutPath
    target = $check.TargetPath
    arguments = $check.Arguments
    icon = $check.IconLocation
    aumid = $Aumid
} | ConvertTo-Json -Compress
