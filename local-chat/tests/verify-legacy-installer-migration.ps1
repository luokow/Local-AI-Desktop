[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$migration = Join-Path $root 'installer\migrate-legacy-local-ai.ps1'
$temp = Join-Path ([IO.Path]::GetTempPath()) ('local-ai-legacy-migration-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($temp) | Out-Null

function New-TestShortcut([string] $ShortcutPath, [string] $TargetPath, [string] $Arguments = '', [string] $Description = '', [string] $IconPath = '', [int] $IconIndex = 0) {
    $bootstrap = New-Object -ComObject WScript.Shell
    $bootstrapLink = $bootstrap.CreateShortcut($ShortcutPath)
    $bootstrapLink.TargetPath = (Join-Path $env:WINDIR 'explorer.exe')
    $bootstrapLink.Save()
    $link = Get-TestShellLink $ShortcutPath
    $link.Path = $TargetPath
    $link.Arguments = $Arguments
    $link.Description = $Description
    if ($IconPath) { $link.SetIconLocation($IconPath, $IconIndex) }
    $link.Save()
}

function Get-TestShellLink([string] $ShortcutPath) {
    $folder = (New-Object -ComObject Shell.Application).NameSpace((Split-Path -Parent $ShortcutPath))
    return $folder.ParseName((Split-Path -Leaf $ShortcutPath)).GetLink
}

function New-PackageFixture([string] $Case, [switch] $WrongFamily, [switch] $MissingExecutable, [switch] $NoWorkspace,
    [string[]] $WorkspaceFiles = @('settings.json', 'sessions.json')) {
    $install = Join-Path $Case 'source\local-chat\src\QwenLocalChat.WinUI\bin\Verified\A'
    [IO.Directory]::CreateDirectory($install) | Out-Null
    $manifestExecutable = if ($MissingExecutable) { 'other.exe' } else { 'QwenLocalChat.WinUI.exe' }
    [IO.File]::WriteAllText((Join-Path $install 'AppxManifest.xml'), ("<Package><Applications><Application Executable=`"{0}`" /></Applications></Package>" -f $manifestExecutable), [Text.UTF8Encoding]::new($false))
    if (!$NoWorkspace) {
        $data = Join-Path $Case 'source\local-chat\data'
        [IO.Directory]::CreateDirectory($data) | Out-Null
        foreach ($file in $WorkspaceFiles) {
            [IO.File]::WriteAllText((Join-Path $data $file), '{}', [Text.UTF8Encoding]::new($false))
        }
    }
    [IO.Directory]::CreateDirectory((Join-Path $Case 'source\llama')) | Out-Null
    $package = [ordered]@{
        Name = '7D1F07DC-0090-4570-868B-B0D5D40CFB40'
        PackageFamilyName = if ($WrongFamily) { 'another-family' } else { '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6' }
        PackageFullName = '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1.0.0.0_x64__1z32rh13vfry6'
        IsDevelopmentMode = $true
        InstallLocation = $install
    }
    $path = Join-Path $Case 'package.json'
    [IO.File]::WriteAllText($path, (@($package) | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
    return $path
}

function Invoke-Fixture([string] $Name, [scriptblock] $Arrange, [string] $ExpectedStatus, [int] $ExpectedCode = 0) {
    $case = Join-Path $temp $Name
    [IO.Directory]::CreateDirectory($case) | Out-Null
    $fixture = & $Arrange $case
    $result = Join-Path $case 'result.json'
    $new = Join-Path $case 'new\QwenLocalChat.WinUI.exe'
    [IO.Directory]::CreateDirectory((Split-Path $new)) | Out-Null
    [IO.File]::WriteAllBytes($new, [byte[]](1))
    $shortcut = Join-Path $case 'new\Local AI.lnk'
    New-TestShortcut $shortcut $new
    & $migration -ResultPath $result -UserDataRoot (Join-Path $case 'user') -NewExecutablePath $new -StartShortcutPath $shortcut -PackageJson $fixture -Simulate
    if ($LASTEXITCODE -ne $ExpectedCode) { throw "$Name exited $LASTEXITCODE instead of $ExpectedCode." }
    $value = Get-Content -LiteralPath $result -Raw -Encoding utf8 | ConvertFrom-Json
    if ($value.Status -ne $ExpectedStatus) { throw "$Name returned $($value.Status) instead of $ExpectedStatus." }
    return [ordered]@{ Case = $case; Result = $value }
}

try {
    $unicodeCase = Join-Path $temp 'unicode-start-entry'
    [IO.Directory]::CreateDirectory($unicodeCase) | Out-Null
    $unicodeFixture = New-PackageFixture $unicodeCase
    $unicodeSegment = 'Local AI ' + [char]0x76ee + [char]0x5f55 + [char]::ConvertFromUtf32(0x1F600)
    $unicodeNew = Join-Path $unicodeCase ($unicodeSegment + '\QwenLocalChat.WinUI.exe')
    [IO.Directory]::CreateDirectory((Split-Path $unicodeNew)) | Out-Null
    [IO.File]::WriteAllBytes($unicodeNew, [byte[]](1))
    $unicodeShortcut = Join-Path $unicodeCase 'Local AI.lnk'
    New-TestShortcut $unicodeShortcut $unicodeNew
    $unicodeResult = Join-Path $unicodeCase 'result.json'
    & $migration -ResultPath $unicodeResult -UserDataRoot (Join-Path $unicodeCase 'user') -NewExecutablePath $unicodeNew -StartShortcutPath $unicodeShortcut -PackageJson $unicodeFixture -Simulate
    $unicodeStatus = Get-Content -LiteralPath $unicodeResult -Raw -Encoding utf8 | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $unicodeStatus.Status -ne 'WouldRemove' -or
        !(Test-Path -LiteralPath (Join-Path $unicodeCase 'user\workspace.txt'))) {
        throw 'A Unicode Start-menu shortcut target was not accepted for migration.'
    }

    $normal = Invoke-Fixture 'normal' { param($case) New-PackageFixture $case } 'WouldRemove'
    $expectedRoot = Join-Path $normal.Case 'source\local-chat'
    $pointer = Join-Path $normal.Case 'user\workspace.txt'
    if ((Get-Content -LiteralPath $pointer -Raw -Encoding utf8).Trim() -ne $expectedRoot) { throw 'Legacy workspace pointer was not created.' }
    if (!(Test-Path -LiteralPath (Join-Path $expectedRoot 'data\sessions.json'))) { throw 'Legacy sessions were changed.' }

    $programDir = Join-Path $normal.Case 'new'
    $exe = Join-Path $programDir 'QwenLocalChat.WinUI.exe'
    $shortcut = Join-Path $programDir 'Local AI.lnk'
    $alias = Join-Path $normal.Case 'linked-program-directory'
    $shellFileSystem = New-Object -ComObject Scripting.FileSystemObject
    $shortName = $shellFileSystem.GetFile($exe).ShortPath
    $other = Join-Path $programDir 'other.exe'
    [IO.File]::WriteAllBytes($other, [byte[]](2))
    $junction = New-Item -ItemType Junction -Path $alias -Target $programDir -ErrorAction Stop
    try {
        $cases = @(
            @{ Path = (Join-Path $alias 'QwenLocalChat.WinUI.exe'); Status = 'WouldRemove' }
            @{ Path = $other; Status = 'Blocked' }
        )
        if ($shortName -and $shortName -ne $exe) {
            $cases += @{ Path = $shortName; Status = 'WouldRemove' }
        }
        foreach ($sample in $cases) {
            $result = Join-Path $normal.Case 'path-result.json'
            & $migration -ResultPath $result -UserDataRoot (Join-Path $normal.Case 'user') -NewExecutablePath $sample.Path -StartShortcutPath $shortcut -PackageJson (Join-Path $normal.Case 'package.json') -Simulate
            $response = Get-Content -LiteralPath $result -Raw -Encoding utf8 | ConvertFrom-Json
            if ($response.Status -ne $sample.Status) { throw "Unexpected executable identity at $($sample.Path): $($response.Status)" }
        }
    } finally {
        if ($junction.Attributes -band [IO.FileAttributes]::ReparsePoint) { [IO.Directory]::Delete($junction.FullName) }
    }

    $videoOnly = Invoke-Fixture 'video-only' { param($case) New-PackageFixture $case -WorkspaceFiles @('video-sessions.json') } 'WouldRemove'
    if (!(Test-Path -LiteralPath (Join-Path $videoOnly.Case 'user\workspace.txt'))) {
        throw 'Video-only legacy data did not create a workspace pointer.'
    }
    if ((Get-Content -LiteralPath (Join-Path $videoOnly.Case 'user\workspace.txt') -Raw -Encoding utf8).Trim() -ne (Join-Path $videoOnly.Case 'source\local-chat')) {
        throw 'Video-only legacy data pointed at the wrong workspace.'
    }
    $hanhuaOnly = Invoke-Fixture 'hanhua-only' { param($case) New-PackageFixture $case -WorkspaceFiles @('hanhua-jobs.json', 'hanhua-sessions.json') } 'WouldRemove'
    if (!(Test-Path -LiteralPath (Join-Path $hanhuaOnly.Case 'user\workspace.txt'))) {
        throw 'Hanhua-only legacy data did not create a workspace pointer.'
    }
    if ((Get-Content -LiteralPath (Join-Path $hanhuaOnly.Case 'user\workspace.txt') -Raw -Encoding utf8).Trim() -ne (Join-Path $hanhuaOnly.Case 'source\local-chat')) {
        throw 'Hanhua-only legacy data pointed at the wrong workspace.'
    }

    $normalNew = Join-Path $normal.Case 'new\QwenLocalChat.WinUI.exe'
    $normalShortcut = Join-Path $normal.Case 'new\Local AI.lnk'
    & $migration -ResultPath (Join-Path $normal.Case 'repeat.json') -UserDataRoot (Join-Path $normal.Case 'user') -NewExecutablePath $normalNew -StartShortcutPath $normalShortcut -PackageJson (Join-Path $normal.Case 'package.json') -Simulate
    $repeat = Get-Content -LiteralPath (Join-Path $normal.Case 'repeat.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($repeat.WorkspacePointer.Action -ne 'Preserved') { throw 'Repeated migration rewrote the workspace pointer.' }

    $custom = Invoke-Fixture 'custom-pointer' { param($case) New-PackageFixture $case } 'WouldRemove'
    $customPointer = Join-Path $custom.Case 'user\workspace.txt'
    [IO.Directory]::CreateDirectory((Split-Path $customPointer)) | Out-Null
    [IO.File]::WriteAllText($customPointer, 'C:\custom-workspace' + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    $customNew = Join-Path $custom.Case 'new\QwenLocalChat.WinUI.exe'
    $customShortcut = Join-Path $custom.Case 'new\Local AI.lnk'
    & $migration -ResultPath (Join-Path $custom.Case 'preserved.json') -UserDataRoot (Join-Path $custom.Case 'user') -NewExecutablePath $customNew -StartShortcutPath $customShortcut -PackageJson (Join-Path $custom.Case 'package.json') -Simulate
    if ((Get-Content -LiteralPath $customPointer -Raw -Encoding utf8).Trim() -ne 'C:\custom-workspace') { throw 'A user workspace pointer was overwritten.' }

    $existingCase = Join-Path $temp 'existing-user-data'
    [IO.Directory]::CreateDirectory($existingCase) | Out-Null
    $existingFixture = New-PackageFixture $existingCase
    $installedData = Join-Path $existingCase 'user\local-chat\data'
    [IO.Directory]::CreateDirectory($installedData) | Out-Null
    [IO.File]::WriteAllText((Join-Path $installedData 'video-sessions.json'), '{}', [Text.UTF8Encoding]::new($false))
    $existingNew = Join-Path $existingCase 'new\QwenLocalChat.WinUI.exe'
    [IO.Directory]::CreateDirectory((Split-Path $existingNew)) | Out-Null
    [IO.File]::WriteAllBytes($existingNew, [byte[]](1))
    $existingShortcut = Join-Path $existingCase 'new\Local AI.lnk'
    New-TestShortcut $existingShortcut $existingNew
    & $migration -ResultPath (Join-Path $existingCase 'existing.json') -UserDataRoot (Join-Path $existingCase 'user') -NewExecutablePath $existingNew -StartShortcutPath $existingShortcut -PackageJson $existingFixture -Simulate
    $existing = Get-Content -LiteralPath (Join-Path $existingCase 'existing.json') -Raw -Encoding utf8 | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $existing.Status -ne 'WouldRemove' -or $existing.WorkspacePointer.Action -ne 'SkippedExistingUserData' -or (Test-Path -LiteralPath (Join-Path $existingCase 'user\workspace.txt'))) {
        throw 'Existing installed user data was not preserved.'
    }

    [void](Invoke-Fixture 'wrong-family' { param($case) New-PackageFixture $case -WrongFamily } 'Blocked' 1)
    [void](Invoke-Fixture 'wrong-executable' { param($case) New-PackageFixture $case -MissingExecutable } 'Blocked' 1)
    [void](Invoke-Fixture 'no-workspace' { param($case) New-PackageFixture $case -NoWorkspace } 'WouldRemove')

    $missingCase = Join-Path $temp 'missing-new-entry'
    [IO.Directory]::CreateDirectory($missingCase) | Out-Null
    $missingFixture = New-PackageFixture $missingCase
    $missingResult = Join-Path $missingCase 'result.json'
    & $migration -ResultPath $missingResult -UserDataRoot (Join-Path $missingCase 'user') -NewExecutablePath (Join-Path $missingCase 'missing.exe') -StartShortcutPath (Join-Path $missingCase 'missing.lnk') -PackageJson $missingFixture -Simulate
    if ($LASTEXITCODE -ne 1 -or (Get-Content -LiteralPath $missingResult -Raw -Encoding utf8 | ConvertFrom-Json).Status -ne 'Blocked' -or (Test-Path -LiteralPath (Join-Path $missingCase 'user\workspace.txt'))) {
        throw 'Missing new entry did not block migration before changing user data.'
    }

    $desktopCase = Join-Path $temp 'managed-desktop-shortcut'
    [IO.Directory]::CreateDirectory($desktopCase) | Out-Null
    $desktopFixture = New-PackageFixture $desktopCase
    $desktopNew = Join-Path $desktopCase 'new\QwenLocalChat.WinUI.exe'
    [IO.Directory]::CreateDirectory((Split-Path $desktopNew)) | Out-Null
    [IO.File]::WriteAllBytes($desktopNew, [byte[]](1))
    $desktopStart = Join-Path $desktopCase 'new\Local AI.lnk'
    New-TestShortcut $desktopStart $desktopNew
    $managedIcon = Join-Path $desktopCase 'source\local-chat\data\shortcut\LocalAI-0000000000000000.ico'
    [IO.Directory]::CreateDirectory((Split-Path $managedIcon)) | Out-Null
    [IO.File]::WriteAllBytes($managedIcon, [byte[]](1, 2, 3))
    $desktopLinkPath = Join-Path $desktopCase 'Desktop\Local AI.lnk'
    [IO.Directory]::CreateDirectory((Split-Path $desktopLinkPath)) | Out-Null
    New-TestShortcut $desktopLinkPath (Join-Path $env:WINDIR 'explorer.exe') 'shell:AppsFolder\7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App' 'keep this desktop description' $managedIcon
    & $migration -ResultPath (Join-Path $desktopCase 'desktop.json') -UserDataRoot (Join-Path $desktopCase 'user') -NewExecutablePath $desktopNew -StartShortcutPath $desktopStart -DesktopShortcutPath $desktopLinkPath -PackageJson $desktopFixture -Simulate
    $desktopResult = Get-Content -LiteralPath (Join-Path $desktopCase 'desktop.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $desktopAfter = Get-TestShellLink $desktopLinkPath
    $desktopIcon = ''
    $desktopIconIndex = $desktopAfter.GetIconLocation([ref] $desktopIcon)
    if ($LASTEXITCODE -ne 0 -or $desktopResult.DesktopShortcut.Action -ne 'Updated' -or
        $desktopAfter.Path -ne $desktopNew -or $desktopAfter.Arguments -ne '' -or
        $desktopIcon -ne $desktopNew -or $desktopIconIndex -ne 0 -or $desktopAfter.Description -ne 'keep this desktop description') {
        throw 'Managed legacy desktop shortcut was not migrated safely.'
    }

    $customDesktop = Join-Path $desktopCase 'Desktop\Custom Local AI.lnk'
    $customIcon = Join-Path $desktopCase 'user.ico'
    New-TestShortcut $customDesktop (Join-Path $env:WINDIR 'explorer.exe') 'shell:AppsFolder\7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App' 'preserve custom icon' $customIcon
    & $migration -ResultPath (Join-Path $desktopCase 'custom-desktop.json') -UserDataRoot (Join-Path $desktopCase 'user') -NewExecutablePath $desktopNew -StartShortcutPath $desktopStart -DesktopShortcutPath $customDesktop -PackageJson $desktopFixture -Simulate
    $customDesktopAfter = Get-TestShellLink $customDesktop
    $customIconAfter = ''
    $customIconIndex = $customDesktopAfter.GetIconLocation([ref] $customIconAfter)
    if ($LASTEXITCODE -ne 0 -or $customDesktopAfter.Path -ne $desktopNew -or
        $customIconAfter -ne $customIcon -or $customIconIndex -ne 0 -or
        $customDesktopAfter.Description -ne 'preserve custom icon') {
        throw 'A custom legacy desktop icon was not preserved.'
    }

    $orphanDesktop = Join-Path $desktopCase 'Desktop\Orphaned Local AI.lnk'
    New-TestShortcut $orphanDesktop (Join-Path $env:WINDIR 'explorer.exe') 'shell:AppsFolder\7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App' '' $managedIcon
    $noPackage = Join-Path $desktopCase 'no-package.json'
    [IO.File]::WriteAllText($noPackage, '[]', [Text.UTF8Encoding]::new($false))
    & $migration -ResultPath (Join-Path $desktopCase 'orphan.json') -UserDataRoot (Join-Path $desktopCase 'user') -NewExecutablePath $desktopNew -StartShortcutPath $desktopStart -DesktopShortcutPath $orphanDesktop -PackageJson $noPackage -Simulate
    $orphanResult = Get-Content -LiteralPath (Join-Path $desktopCase 'orphan.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $orphanAfter = Get-TestShellLink $orphanDesktop
    if ($LASTEXITCODE -ne 0 -or $orphanResult.Status -ne 'NotPresent' -or $orphanResult.DesktopShortcut.Action -ne 'Updated' -or
        $orphanAfter.Path -ne $desktopNew -or $orphanAfter.Arguments -ne '') {
        throw 'An orphaned legacy desktop shortcut was not repaired.'
    }
    'PASS legacy-installer-migration'
}
finally {
    if (Test-Path -LiteralPath $temp) { [IO.Directory]::Delete($temp, $true) }
}
