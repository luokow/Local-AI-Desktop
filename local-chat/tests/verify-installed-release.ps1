<#
Runs the installed, unpackaged Local AI executable on a private desktop.
The test creates only temporary user roots. It never uses the current user's
Local AI data or the installed application directory for mutable state.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$ReleaseDirectory,
    [string]$OutputDirectory,
    [string]$Python,
    # With a local GGUF, exercise model import and a real first reply using the bundled backend.
    [string]$FirstChatModel,
    # Formal installed-release validation checks Shell registration by default.
    # Use this only for a staged directory before an installer has been run.
    [switch]$SkipShellRegistration,
    # CI uses the installer default and therefore requires this entry. For an
    # existing user install, omit it to preserve a deliberately removed shortcut.
    [switch]$RequireDesktopShortcut,
    # Reusable negative-test entry. It checks only StartApps and shortcuts and
    # returns non-zero for duplicate or stale Local AI registrations.
    [switch]$ShellOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$probe = Join-Path $PSScriptRoot 'WorkspaceWindowProbe'
$releaseRoot = [IO.Path]::GetFullPath($ReleaseDirectory)
$exe = Join-Path $releaseRoot 'QwenLocalChat.WinUI.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Release executable is missing: $exe" }
if (!$OutputDirectory) { $OutputDirectory = Join-Path ([IO.Path]::GetTempPath()) 'LocalAI-installed-release' }
$evidenceRoot = Join-Path ([IO.Path]::GetFullPath($OutputDirectory)) ('installed-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($evidenceRoot) | Out-Null

function Get-InstalledShortcut([string]$Path) {
    $fullPath = [IO.Path]::GetFullPath($Path)
    if (!(Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Shortcut is missing: $fullPath"
    }
    # WScript.Shell.CreateShortcut reads a target through the system ANSI code
    # page, which corrupts otherwise valid Unicode install paths. Shell Folder
    # items expose the link through the Unicode shell namespace instead.
    $directory = Split-Path -Parent $fullPath
    $name = Split-Path -Leaf $fullPath
    $shell = New-Object -ComObject Shell.Application
    $folder = $shell.NameSpace($directory)
    if ($null -eq $folder) { throw "Cannot open the shortcut directory: $directory" }
    $item = $folder.ParseName($name)
    if ($null -eq $item) { throw "Cannot resolve the shortcut in its directory: $fullPath" }
    $link = $item.GetLink
    if ($null -eq $link) { throw "The shell did not expose a link target: $fullPath" }
    [pscustomobject]@{
        Path = [string]$link.Path
        Arguments = [string]$link.Arguments
    }
}

$shellRegistration = $null
if (!$SkipShellRegistration) {
    $expectedExe = (Get-Item -LiteralPath $exe).FullName
    # StartApps is fed by the shell cache. A newly finished installer can take
    # a short bounded interval to appear here, especially on a clean runner.
    $entries = @()
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        $entries = @(Get-StartApps | Where-Object { $_.Name -eq 'Local AI' })
        if ($entries.Count -eq 1 -and $entries[0].AppID -ieq $expectedExe) { break }
        Start-Sleep -Milliseconds 500
    }
    if ($entries.Count -ne 1) {
        throw "Expected exactly one Start-menu Local AI entry, found $($entries.Count)."
    }
    if ($entries[0].AppID -ine $expectedExe) {
        throw "Start-menu Local AI points to '$($entries[0].AppID)', expected '$expectedExe'."
    }
    $startShortcutPath = Join-Path ([Environment]::GetFolderPath('Programs')) 'Local AI.lnk'
    $startShortcut = Get-InstalledShortcut $startShortcutPath
    if ($startShortcut.Path -ine $expectedExe -or -not [string]::IsNullOrEmpty($startShortcut.Arguments)) {
        throw 'Installed Local AI Start-menu shortcut does not directly target the expected executable.'
    }
    $desktopShortcutPath = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Local AI.lnk'
    $desktopShortcut = $null
    if ($RequireDesktopShortcut -and !(Test-Path -LiteralPath $desktopShortcutPath -PathType Leaf)) {
        throw "Installed Local AI desktop shortcut is missing: $desktopShortcutPath"
    }
    if (Test-Path -LiteralPath $desktopShortcutPath -PathType Leaf) {
        $desktopShortcut = Get-InstalledShortcut $desktopShortcutPath
        if ($desktopShortcut.Path -ine $expectedExe -or -not [string]::IsNullOrEmpty($desktopShortcut.Arguments)) {
            throw 'Local AI desktop shortcut does not directly target the expected executable.'
        }
    }
    $shellRegistration = [ordered]@{
        StartMenuEntry = $entries[0].AppID
        StartMenuShortcut = $startShortcutPath
        DesktopShortcut = if ($desktopShortcut) { $desktopShortcutPath } else { $null }
    }
}

if ($ShellOnly) {
    if ($SkipShellRegistration) { throw 'ShellOnly cannot skip Shell registration.' }
    $report = [ordered]@{
        Status = 'PASS'
        Executable = $exe
        ShellRegistration = $shellRegistration
    }
    $report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $evidenceRoot 'receipt.json') -Encoding UTF8
    Write-Output "PASS installed-release-shell $evidenceRoot\receipt.json"
    return
}

if (!$Python) {
    $candidate = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($candidate) { $Python = & $candidate.Source -3 -c "import sys; print(sys.executable)" }
    if (!$Python) { $Python = (& python.exe -c "import sys; print(sys.executable)") }
}
& $Python -c 'import win32service, win32process, win32gui; from PIL import Image'
if ($LASTEXITCODE -ne 0) { throw 'Use -Python with pywin32 and Pillow installed.' }
& $Python -B (Join-Path $probe 'test_interface_resources.py')
if ($LASTEXITCODE -ne 0) { throw 'WinUI language resource coverage failed.' }
& $Python -B (Join-Path $probe 'test_reply.py')
if ($LASTEXITCODE -ne 0) { throw 'Window probe reply-file regression failed.' }

if (@(Get-Process 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }).Count -gt 0) {
    throw 'Shell registration passed. Close Local AI before the private-desktop application check.'
}

# StartupHook is deliberately test-only. The release executable remains unchanged.
dotnet build (Join-Path $probe 'WorkspaceWindowProbe.csproj') -c Release
if ($LASTEXITCODE -ne 0) { throw 'Probe build failed.' }

Push-Location $probe
try {
    $customization = Join-Path $evidenceRoot 'customization'
    $firstStart = Join-Path $evidenceRoot 'first-start'
    $geometry = Join-Path $evidenceRoot 'window-layout'
    $settingsLayout = Join-Path $evidenceRoot 'settings-layout'
    $themeIcons = Join-Path $evidenceRoot 'theme-icons'
    $closePrompt = Join-Path $evidenceRoot 'close-prompt'
    & $Python (Join-Path $probe 'customization.py') --exe $exe --out $customization
    if ($LASTEXITCODE -ne 0) { throw "Installed customization probe failed: $customization\receipt.json" }
    & $Python (Join-Path $probe 'installed_release.py') --exe $exe --out $firstStart --icon-script (Join-Path $PSScriptRoot 'verify-winui-shell-icon.ps1')
    if ($LASTEXITCODE -ne 0) { throw "Installed first-start probe failed: $firstStart\receipt.json" }
    & $Python (Join-Path $probe 'icons.py') --exe $exe --out $themeIcons
    if ($LASTEXITCODE -ne 0) { throw "Installed theme/icon probe failed: $themeIcons\receipt.json" }
    & $Python (Join-Path $probe 'window_layout.py') --exe $exe --out $geometry
    if ($LASTEXITCODE -ne 0) { throw "Installed window layout or reopen failed: $geometry\receipt.json" }
    & $Python (Join-Path $probe 'settings_layout.py') --exe $exe --out $settingsLayout
    if ($LASTEXITCODE -ne 0) { throw "Installed settings layout probe failed: $settingsLayout\receipt.json" }
    & $Python (Join-Path $probe 'close_prompt.py') --exe $exe --out $closePrompt
    if ($LASTEXITCODE -ne 0) { throw "Installed close-prompt native caption probe failed: $closePrompt\receipt.json" }
    $taskReceipts = [ordered]@{}
    foreach ($task in 'theme_caption', 'task_recovery', 'hanhua_queue', 'hanhua_submission', 'video_relocation', 'video_versions', 'first_question', 'workspace_reconnect', 'video_first_setup', 'edit_regeneration', 'chat_continuity', 'chat_reference', 'chat_sources', 'chat_progress', 'chat_revision', 'chat_manuscript', 'chat_automatic', 'export_roundtrip', 'chat_message_copy', 'chat_stream_reading') {
        $taskFolder = Join-Path $evidenceRoot $task
        $extraArgs = @()
        if ($task -eq 'first_question' -and $FirstChatModel) { $extraArgs = @('--model', $FirstChatModel) }
        & $Python -B (Join-Path $probe "$task.py") --exe $exe --out $taskFolder @extraArgs
        if ($LASTEXITCODE -ne 0) { throw "Installed task check failed: $taskFolder" }
        $receiptPath = Join-Path $taskFolder 'receipt.json'
        $receipt = Get-Content -LiteralPath $receiptPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($receipt.status -ne 'PASS') { throw "Task receipt is not PASS: $receiptPath" }
        $taskReceipts[$task] = $receiptPath
    }
}
finally { Pop-Location }

$customizationReceipt = Get-Content -LiteralPath (Join-Path $evidenceRoot 'customization\receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$firstStartReceipt = Get-Content -LiteralPath (Join-Path $evidenceRoot 'first-start\receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$themeIconsReceipt = Get-Content -LiteralPath (Join-Path $themeIcons 'receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$geometryReceipt = Get-Content -LiteralPath (Join-Path $geometry 'receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$settingsLayoutReceipt = Get-Content -LiteralPath (Join-Path $settingsLayout 'receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$closePromptReceipt = Get-Content -LiteralPath (Join-Path $closePrompt 'receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($customizationReceipt.status -ne 'PASS' -or $firstStartReceipt.status -ne 'PASS' -or $themeIconsReceipt.status -ne 'PASS' -or $geometryReceipt.status -ne 'PASS' -or $settingsLayoutReceipt.status -ne 'PASS' -or $closePromptReceipt.status -ne 'PASS') {
    throw "Installed release receipt is not PASS: $evidenceRoot"
}
$report = [ordered]@{
    Status = 'PASS'
    Executable = $exe
    ExecutableSha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    CustomizationReceipt = (Join-Path $evidenceRoot 'customization\receipt.json')
    FirstStartReceipt = (Join-Path $evidenceRoot 'first-start\receipt.json')
    ThemeIconsReceipt = (Join-Path $themeIcons 'receipt.json')
    WindowLayoutReceipt = (Join-Path $geometry 'receipt.json')
    SettingsLayoutReceipt = (Join-Path $settingsLayout 'receipt.json')
    ClosePromptReceipt = (Join-Path $closePrompt 'receipt.json')
    TaskReceipts = $taskReceipts
    ShellRegistration = $shellRegistration
    Isolation = 'All app state used temporary QWEN_LOCAL_CHAT_ROOT or LOCAL_AI_USER_ROOT directories.'
}
$report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $evidenceRoot 'receipt.json') -Encoding UTF8
Write-Output "PASS installed-release $evidenceRoot\receipt.json"
