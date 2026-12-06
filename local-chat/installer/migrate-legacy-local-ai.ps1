[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $ResultPath,
    [string] $UserDataRoot = (Join-Path $env:LOCALAPPDATA 'Local AI'),
    [Parameter(Mandatory)] [string] $NewExecutablePath,
    [Parameter(Mandatory)] [string] $StartShortcutPath,
    [string] $DesktopShortcutPath,
    [string] $PackageJson,
    [switch] $Simulate
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$legacyName = '7D1F07DC-0090-4570-868B-B0D5D40CFB40'
$legacyFamily = '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6'
$legacyExecutable = 'QwenLocalChat.WinUI.exe'

function Write-Result([string] $Status, [string] $Message, [hashtable] $Extra = @{}) {
    $value = [ordered]@{ Status = $Status; Message = $Message }
    foreach ($key in $Extra.Keys) { $value[$key] = $Extra[$key] }
    $directory = Split-Path -Parent $ResultPath
    if ($directory) { [IO.Directory]::CreateDirectory($directory) | Out-Null }
    [IO.File]::WriteAllText($ResultPath, ($value | ConvertTo-Json -Depth 8) + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
}

function Find-LegacyWorkspace([string] $InstallLocation) {
    $current = Get-Item -LiteralPath $InstallLocation -ErrorAction Stop
    for ($depth = 0; $depth -lt 10 -and $null -ne $current; $depth++) {
        $data = Join-Path $current.FullName 'data'
        $projectRoot = $current.Parent
        if ($current.Name -ieq 'local-chat' -and $null -ne $projectRoot -and
            (Test-Path -LiteralPath (Join-Path $projectRoot.FullName 'llama') -PathType Container) -and
            (Test-PersistedWorkspaceData $data)) {
            return $current.FullName
        }
        $current = $current.Parent
    }
    return $null
}

function Test-PersistedWorkspaceData([string] $DataDirectory) {
    # Data files are feature-owned and expand independently.  A top-level JSON file is
    # persisted Local AI state; avoiding a closed list keeps video/hanhua-only users safe.
    return $null -ne (Get-ChildItem -LiteralPath $DataDirectory -File -Filter '*.json' -ErrorAction SilentlyContinue |
        Select-Object -First 1)
}

function Ensure-WorkspacePointer([string] $LegacyWorkspace) {
    $pointer = Join-Path $UserDataRoot 'workspace.txt'
    if (Test-Path -LiteralPath $pointer -PathType Leaf) {
        return [ordered]@{ Action = 'Preserved'; Pointer = $pointer; Workspace = ([IO.File]::ReadAllText($pointer).Trim()) }
    }
    $installedData = Join-Path $UserDataRoot 'local-chat\data'
    if (Test-PersistedWorkspaceData $installedData) {
        return [ordered]@{ Action = 'SkippedExistingUserData'; Pointer = $pointer; Workspace = $null }
    }

    [IO.Directory]::CreateDirectory($UserDataRoot) | Out-Null
    $temporary = "$pointer.$([guid]::NewGuid().ToString('N')).tmp"
    try {
        [IO.File]::WriteAllText($temporary, $LegacyWorkspace + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
        Move-Item -LiteralPath $temporary -Destination $pointer -ErrorAction Stop
    }
    finally {
        if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
    }
    return [ordered]@{ Action = 'Created'; Pointer = $pointer; Workspace = $LegacyWorkspace }
}

function Resolve-ExistingFilePath([string] $Path) {
    if (-not ('LocalAiMigrationPathIdentity' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class LocalAiMigrationPathIdentity
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern uint GetFinalPathNameByHandle(
        SafeFileHandle file, StringBuilder path, uint capacity, uint flags);
}
'@
    }
    $share = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
    $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
    try {
        $buffer = New-Object Text.StringBuilder 32768
        $length = [LocalAiMigrationPathIdentity]::GetFinalPathNameByHandle($stream.SafeFileHandle, $buffer, $buffer.Capacity, 0)
        if ($length -eq 0 -or $length -ge $buffer.Capacity) {
            throw "Cannot resolve the installed executable path: $Path"
        }
        return $buffer.ToString()
    }
    finally {
        $stream.Dispose()
    }
}

function Same-ExistingFile([string] $First, [string] $Second) {
    if (!(Test-Path -LiteralPath $First -PathType Leaf) -or !(Test-Path -LiteralPath $Second -PathType Leaf)) {
        return $false
    }
    if ([string]::Equals([IO.Path]::GetFullPath($First), [IO.Path]::GetFullPath($Second), [StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }
    return [string]::Equals((Resolve-ExistingFilePath $First), (Resolve-ExistingFilePath $Second), [StringComparison]::OrdinalIgnoreCase)
}

function Get-ShellLinkObject([string] $ShortcutPath) {
    $directory = Split-Path -Parent $ShortcutPath
    $name = Split-Path -Leaf $ShortcutPath
    $shell = New-Object -ComObject Shell.Application
    $folder = $shell.NameSpace($directory)
    if ($null -eq $folder) { throw "Cannot open the shortcut directory: $directory" }
    $item = $folder.ParseName($name)
    if ($null -eq $item) { throw "Cannot open the shortcut: $ShortcutPath" }
    $link = $item.GetLink
    if ($null -eq $link) { throw "Cannot read the shortcut target: $ShortcutPath" }
    return $link
}

function Get-ShellLinkIconLocation($Shortcut) {
    $iconPath = ''
    $iconIndex = $Shortcut.GetIconLocation([ref] $iconPath)
    return [ordered]@{ Path = $iconPath; Index = $iconIndex }
}

function Assert-NewApplicationEntry {
    if (!(Test-Path -LiteralPath $NewExecutablePath -PathType Leaf)) {
        throw "The new Local AI executable was not installed: $NewExecutablePath"
    }
    if (!(Test-Path -LiteralPath $StartShortcutPath -PathType Leaf)) {
        throw "The new Local AI Start menu shortcut was not created: $StartShortcutPath"
    }
    $shortcut = Get-ShellLinkObject $StartShortcutPath
    if (!(Same-ExistingFile $shortcut.Path $NewExecutablePath)) {
        throw 'The new Local AI Start menu shortcut does not target the installed executable.'
    }
}

function Assert-LegacyIsNotRunning([string] $InstallLocation) {
    $legacyExecutablePath = [IO.Path]::GetFullPath((Join-Path $InstallLocation $legacyExecutable))
    $running = @(Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($legacyExecutable)) -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and [IO.Path]::GetFullPath($_.Path) -ieq $legacyExecutablePath })
    if ($running.Count -gt 0) {
        throw 'The old Local AI development version is still running. Close it and run this installer again.'
    }
}

function Update-LegacyDesktopShortcut {
    if ([string]::IsNullOrWhiteSpace($DesktopShortcutPath) -or !(Test-Path -LiteralPath $DesktopShortcutPath -PathType Leaf)) {
        return [ordered]@{ Action = 'NotPresent' }
    }

    $shortcut = Get-ShellLinkObject $DesktopShortcutPath
    $expectedArguments = "shell:AppsFolder\$legacyFamily!App"
    $explorer = [IO.Path]::GetFullPath((Join-Path $env:WINDIR 'explorer.exe'))
    if ([IO.Path]::GetFullPath($shortcut.Path) -ine $explorer -or $shortcut.Arguments -ne $expectedArguments) {
        $icon = Get-ShellLinkIconLocation $shortcut
        return [ordered]@{ Action = 'PreservedNonLegacy'; Icon = "$($icon.Path),$($icon.Index)" }
    }

    $oldIcon = Get-ShellLinkIconLocation $shortcut
    $oldIconPath = $oldIcon.Path.Trim('"')
    $managedIcon = $oldIconPath -match '(?i)\\local-chat\\data\\shortcut\\LocalAI-[0-9a-f]{16}\.ico$'
    $shortcut.Path = $NewExecutablePath
    $shortcut.Arguments = ''
    $shortcut.WorkingDirectory = Split-Path -Parent $NewExecutablePath
    if ($managedIcon) { $shortcut.SetIconLocation($NewExecutablePath, 0) }
    $shortcut.Save()

    $updated = Get-ShellLinkObject $DesktopShortcutPath
    if (!(Same-ExistingFile $updated.Path $NewExecutablePath) -or
        ![string]::IsNullOrEmpty($updated.Arguments)) {
        throw 'The legacy desktop shortcut did not update to the installed Local AI executable.'
    }
    $newIcon = Get-ShellLinkIconLocation $updated
    return [ordered]@{ Action = 'Updated'; OldIcon = "$($oldIcon.Path),$($oldIcon.Index)"; NewIcon = "$($newIcon.Path),$($newIcon.Index)" }
}

try {
    Assert-NewApplicationEntry
    $desktopShortcut = Update-LegacyDesktopShortcut
    if ($PackageJson -and !$Simulate) { throw 'Fixture package input is allowed only with -Simulate.' }
    if ($PackageJson) {
        $fixturePackages = Get-Content -LiteralPath $PackageJson -Raw -Encoding utf8 | ConvertFrom-Json
        $packages = @($fixturePackages | Where-Object { $null -ne $_ })
    }
    else { $packages = @(Get-AppxPackage -Name $legacyName -ErrorAction Stop) }

    if ($packages.Count -eq 0) {
        Write-Result 'NotPresent' 'No Local AI legacy development package is registered.' @{ DesktopShortcut = $desktopShortcut }
        exit 0
    }
    if ($packages.Count -ne 1) { throw "Expected one legacy package, found $($packages.Count)." }

    $package = $packages[0]
    if ($package.PackageFamilyName -ne $legacyFamily -or $package.Name -ne $legacyName -or !$package.IsDevelopmentMode) {
        throw 'The registered package is not the expected Local AI development package.'
    }
    if ([string]::IsNullOrWhiteSpace($package.PackageFullName) -or !(Test-Path -LiteralPath $package.InstallLocation -PathType Container)) {
        throw 'The legacy package registration has no usable installation directory.'
    }

    [xml] $manifest = Get-Content -LiteralPath (Join-Path $package.InstallLocation 'AppxManifest.xml') -Raw -Encoding utf8
    $app = @($manifest.Package.Applications.Application | Where-Object { $_.Executable -eq $legacyExecutable })
    if ($app.Count -ne 1) { throw 'The legacy package manifest does not identify the Local AI executable.' }
    Assert-LegacyIsNotRunning $package.InstallLocation

    $workspace = Find-LegacyWorkspace $package.InstallLocation
    $pointer = $null
    if ($workspace) { $pointer = Ensure-WorkspacePointer $workspace }

    if (!$Simulate) { Remove-AppxPackage -Package $package.PackageFullName -PreserveApplicationData -ErrorAction Stop }
    Write-Result $(if ($Simulate) { 'WouldRemove' } else { 'Removed' }) 'The legacy Local AI development package was removed after its workspace was preserved.' @{
        PackageFullName = $package.PackageFullName; Workspace = $workspace; WorkspacePointer = $pointer; DesktopShortcut = $desktopShortcut
    }
    exit 0
}
catch {
    $message = "Local AI could not migrate the old development package after installation. The old entry was kept. $($_.Exception.Message)"
    Write-Result 'Blocked' $message
    [Console]::Error.WriteLine($message)
    exit 1
}
