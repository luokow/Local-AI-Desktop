[CmdletBinding()]
param(
    [string]$Aumid = '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App',
    [string]$ShortcutPath = (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Local AI.lnk'),
    [string]$PackageInstallLocation,
    [string]$ManagedIconDirectory
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$managedFolder = if ($ManagedIconDirectory) { [IO.Path]::GetFullPath($ManagedIconDirectory) } else { Join-Path $root 'data\shortcut' }

function Result([string]$status, [string]$reason, [string]$oldIcon = '', [string]$newIcon = '') {
    [pscustomobject]@{
        Status = $status
        Reason = $reason
        Shortcut = $ShortcutPath
        OldIcon = $oldIcon
        NewIcon = $newIcon
    }
}

if (!(Test-Path -LiteralPath $ShortcutPath -PathType Leaf)) {
    Result 'NotApplicable' '快捷方式不存在，因此没有可安全同步的对象。'
    return
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($ShortcutPath)
$expectedArguments = "shell:AppsFolder\$Aumid"
if ($shortcut.Arguments -ne $expectedArguments) {
    Result 'NotApplicable' '快捷方式没有指向 Local AI 的应用标识。' $shortcut.IconLocation
    return
}

$oldIcon = $shortcut.IconLocation
$oldPath = ($oldIcon -split ',')[0].Trim('"')
$managedPattern = '^LocalAI-[0-9A-Fa-f]{16}\.ico$'
if (!(Test-Path -LiteralPath $oldPath -PathType Leaf) -or
    (Split-Path -Parent $oldPath) -ne $managedFolder -or
    (Split-Path -Leaf $oldPath) -notmatch $managedPattern) {
    Result 'NotApplicable' '快捷方式使用用户图标或未受管理的图标，未作修改。' $oldIcon
    return
}

if (!$PackageInstallLocation) {
    $package = Get-AppxPackage -Name (($Aumid -split '_')[0]) |
        Where-Object { $_.PackageFamilyName -eq ($Aumid -split '!')[0] } |
        Select-Object -First 1
    if (!$package) {
        Result 'NotApplicable' '注册包不存在，无法取得新的应用图标。' $oldIcon
        return
    }
    $PackageInstallLocation = $package.InstallLocation
}

$sourceIcon = Join-Path $PackageInstallLocation 'Assets\AppIcon.ico'
if (!(Test-Path -LiteralPath $sourceIcon -PathType Leaf)) {
    Result 'NotApplicable' '注册包中没有应用图标，未作修改。' $oldIcon
    return
}

$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $sourceIcon).Hash
$desiredPath = Join-Path $managedFolder ('LocalAI-' + $hash.Substring(0, 16) + '.ico')
if ($oldPath -eq $desiredPath -and (Get-FileHash -Algorithm SHA256 -LiteralPath $oldPath).Hash -eq $hash) {
    Result 'Unchanged' '快捷方式已指向当前受管理的应用图标。' $oldIcon $oldIcon
    return
}

[IO.Directory]::CreateDirectory($managedFolder) | Out-Null
if (!(Test-Path -LiteralPath $desiredPath) -or
    (Get-FileHash -Algorithm SHA256 -LiteralPath $desiredPath).Hash -ne $hash) {
    Copy-Item -LiteralPath $sourceIcon -Destination $desiredPath -Force
}

# Preserve target, arguments, working directory, hotkey, description and window style.
$shortcut.IconLocation = "$desiredPath,0"
$shortcut.Save()
$reloaded = $shell.CreateShortcut($ShortcutPath)
if ($reloaded.IconLocation -ne "$desiredPath,0") {
    throw "受管理的桌面图标同步后未能读回预期路径。"
}
Result 'Updated' '已只更新受管理的图标引用。' $oldIcon $reloaded.IconLocation
