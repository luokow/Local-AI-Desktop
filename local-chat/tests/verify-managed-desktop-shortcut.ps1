$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$sync = Join-Path $root 'tools\sync-managed-desktop-shortcut.ps1'
$temp = Join-Path ([IO.Path]::GetTempPath()) ('local-ai-shortcut-contract-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($temp) | Out-Null
try {
    $package = Join-Path $temp 'package'
    $assets = Join-Path $package 'Assets'
    [IO.Directory]::CreateDirectory($assets) | Out-Null
    $source = Join-Path $assets 'AppIcon.ico'
    [IO.File]::WriteAllBytes($source, [byte[]](1,2,3,4))
    $shortcut = Join-Path $temp 'Local AI.lnk'
    $managed = Join-Path $temp 'managed-icons'
    $aumid = '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App'

    $none = & $sync -ShortcutPath $shortcut -PackageInstallLocation $package -ManagedIconDirectory $managed -Aumid $aumid
    if ($none.Status -ne 'NotApplicable') { throw 'Missing shortcut must be skipped.' }

    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($shortcut)
    $link.TargetPath = (Join-Path $env:SystemRoot 'explorer.exe')
    $link.Arguments = 'shell:AppsFolder\other!App'
    $link.IconLocation = (Join-Path $temp 'user.ico') + ',0'
    $link.Description = 'keep this text'
    $link.Save()
    $wrongApp = & $sync -ShortcutPath $shortcut -PackageInstallLocation $package -ManagedIconDirectory $managed -Aumid $aumid
    if ($wrongApp.Status -ne 'NotApplicable') { throw 'Other app shortcut must be skipped.' }

    $link = $shell.CreateShortcut($shortcut)
    $link.Arguments = "shell:AppsFolder\$aumid"
    $link.IconLocation = (Join-Path $temp 'user.ico') + ',0'
    $link.Save()
    $custom = & $sync -ShortcutPath $shortcut -PackageInstallLocation $package -ManagedIconDirectory $managed -Aumid $aumid
    if ($custom.Status -ne 'NotApplicable') { throw 'User icon must be skipped.' }

    $installed = Join-Path $temp 'installed\QwenLocalChat.WinUI.exe'
    [IO.Directory]::CreateDirectory((Split-Path -Parent $installed)) | Out-Null
    [IO.File]::WriteAllBytes($installed, [byte[]](5,6,7,8))
    $link = $shell.CreateShortcut($shortcut)
    $link.TargetPath = $installed
    $link.Arguments = ''
    $link.IconLocation = (Join-Path $temp 'installed.ico') + ',0'
    $link.Description = 'installed release'
    $link.Save()
    $installedRelease = & $sync -ShortcutPath $shortcut -PackageInstallLocation $package -ManagedIconDirectory $managed -Aumid $aumid
    $installedAfter = $shell.CreateShortcut($shortcut)
    if ($installedRelease.Status -ne 'NotApplicable' -or $installedAfter.TargetPath -ne $installed -or
        $installedAfter.Arguments -ne '' -or $installedAfter.Description -ne 'installed release') {
        throw 'Development icon sync must preserve an installed-release desktop shortcut.'
    }

    [IO.Directory]::CreateDirectory($managed) | Out-Null
    $old = Join-Path $managed 'LocalAI-0000000000000000.ico'
    [IO.File]::WriteAllBytes($old, [byte[]](9,8,7,6))
    $link = $shell.CreateShortcut($shortcut)
    $link.TargetPath = (Join-Path $env:SystemRoot 'explorer.exe')
    $link.Arguments = "shell:AppsFolder\$aumid"
    $link.IconLocation = "$old,0"
    $link.Description = 'keep this text'
    $link.Save()
    $updated = & $sync -ShortcutPath $shortcut -PackageInstallLocation $package -ManagedIconDirectory $managed -Aumid $aumid
    if ($updated.Status -ne 'Updated') { throw 'Managed stale icon must update.' }
    $after = $shell.CreateShortcut($shortcut)
    if ($after.Description -ne 'keep this text' -or $after.Arguments -ne "shell:AppsFolder\$aumid") {
        throw 'Managed sync must preserve unrelated shortcut properties.'
    }
    $again = & $sync -ShortcutPath $shortcut -PackageInstallLocation $package -ManagedIconDirectory $managed -Aumid $aumid
    if ($again.Status -ne 'Unchanged') { throw 'Matching managed icon must not be rewritten.' }
    'PASS managed-desktop-shortcut-contract'
}
finally {
    if (Test-Path -LiteralPath $temp) { [IO.Directory]::Delete($temp, $true) }
}
