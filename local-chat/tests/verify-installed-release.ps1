<#
Checks the unpackaged Local AI installation. App probes use private desktops by default.
Only the disposable GitHub runner opts in to using its system Shell for chat exports.
The test creates only temporary user roots. It never uses the current user's
Local AI data or the installed application directory for mutable state.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$ReleaseDirectory,
    [string]$OutputDirectory,
    [string]$Python,
    # Pin the GGUF for candidate comparison. With -LocalUpdate, running it also requires -Recheck first_question.
    [string]$FirstChatModel,
    # Formal installed-release validation checks Shell registration by default.
    # Use this only for a staged directory before an installer has been run.
    [switch]$SkipShellRegistration,
    # CI uses the installer default and therefore requires this entry. For an
    # existing user install, omit it to preserve a deliberately removed shortcut.
    [switch]$RequireDesktopShortcut,
    # Reusable negative-test entry. It checks only StartApps and shortcuts and
    # returns non-zero for duplicate or stale Local AI registrations.
    [switch]$ShellOnly,
    # Check the dependencies and build the probe without opening an app window.
    [switch]$PreflightOnly,
    # One group, specialist or group.section, e.g. window-layout.landing.
    # A focused check never produces the full release receipt.
    [ValidateNotNullOrEmpty()]
    [string]$Group,
    # Frozen local candidate only. Read groups, sections and their impact
    # from candidate.json. This produces scoped.json, never a release PASS.
    [switch]$Scoped,
    # Force a fresh ordered run, including when a candidate has resumable results.
    [switch]$Continuous,
    # Local installation only. Validate the completed staged suite in the same
    # output root. No app launch unless -Recheck explicitly selects probes.
    [switch]$LocalUpdate,
    # Comma-separated risk-based groups, e.g. first-start for initialization
    # or workspace_reconnect for relocation. Neither is added automatically.
    [string]$Recheck
)

$ErrorActionPreference = 'Stop'
if ($Scoped -and (!$SkipShellRegistration -or !$OutputDirectory -or $LocalUpdate -or
        $ShellOnly -or $PreflightOnly -or $Continuous -or $Group)) {
    throw '-Scoped requires a staged -OutputDirectory and -SkipShellRegistration. Use it without other modes.'
}
if ($LocalUpdate -and ($SkipShellRegistration -or !$OutputDirectory -or $ShellOnly -or
        $PreflightOnly -or $Continuous -or $Group)) {
    throw '-LocalUpdate requires installed Shell checks and the candidate -OutputDirectory. Use it on its own with optional -Recheck.'
}
if ($PSBoundParameters.ContainsKey('Recheck') -and (!$LocalUpdate -or [string]::IsNullOrWhiteSpace($Recheck))) {
    throw 'Use -Recheck with -LocalUpdate and nonempty comma-separated group names.'
}
if (($ShellOnly -and ($Group -or $PreflightOnly -or $Continuous)) -or
    ($PreflightOnly -and ($Group -or $Continuous)) -or ($Group -and $Continuous)) {
    throw 'Choose only one of -ShellOnly, -PreflightOnly, -Group or -Continuous.'
}
if ($RequireDesktopShortcut -and ($SkipShellRegistration -or $Group -or $PreflightOnly)) {
    throw 'Do not skip installed acceptance with -RequireDesktopShortcut.'
}
if ($SkipShellRegistration -and !$OutputDirectory -and !$Group -and !$PreflightOnly) {
    throw 'A staged suite needs -OutputDirectory for the candidate.json readiness record and checkpoints.'
}
$releaseRoot = [IO.Path]::GetFullPath($ReleaseDirectory)
$exe = Join-Path $releaseRoot 'QwenLocalChat.WinUI.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Release executable is missing: $exe" }
if ($LocalUpdate) {
    . (Join-Path $PSScriptRoot '..\tools\get-installed-release.ps1')
    $registered = Get-LocalAiInstalledRelease
    if (!$registered -or $registered.Source -ne 'InnoUninstallKey' -or $registered.Executable -ine $exe) {
        throw 'Local update target differs from the registered installation.'
    }
}
if (!$OutputDirectory) { $OutputDirectory = Join-Path ([IO.Path]::GetTempPath()) 'LocalAI-installed-release' }
$evidenceRoot = Join-Path ([IO.Path]::GetFullPath($OutputDirectory)) ('installed-' + [guid]::NewGuid().ToString('N'))
if ($evidenceRoot.StartsWith($releaseRoot.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Use an evidence directory outside the target release.'
}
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
        WorkingDirectory = [string]$link.WorkingDirectory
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
        StartMenuWorkingDirectory = $startShortcut.WorkingDirectory
        DesktopShortcut = if ($desktopShortcut) { $desktopShortcutPath } else { $null }
        DesktopWorkingDirectory = if ($desktopShortcut) { $desktopShortcut.WorkingDirectory } else { $null }
    }
}

if ($ShellOnly) {
    if ($SkipShellRegistration) { throw 'ShellOnly cannot skip Shell registration.' }
    $report = [ordered]@{
        Status = 'PASS'
        ShellOnly = $true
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
if (@(Get-Process 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }).Count -gt 0) {
    throw 'Close the target Local AI before the private-desktop application check.'
}
& $Python -B -c 'import win32service, win32process, win32gui; from PIL import Image'
if ($LASTEXITCODE -ne 0) { throw 'Use -Python with pywin32 and Pillow installed.' }

# One coordinator owns preflight, the exclusive desktop-probe slot, build,
# per-group checkpoints and aggregation. Shell checks above always stay live.
$invocation = [ordered]@{
    Executable = $exe
    ShellRegistration = $shellRegistration
    Staged = [bool]$SkipShellRegistration
    PreflightOnly = [bool]$PreflightOnly
    Continuous = [bool]$Continuous
    Scoped = [bool]$Scoped
    LocalUpdate = [bool]$LocalUpdate
    InstalledVersion = if ($LocalUpdate) { $registered.Version } else { $null }
    Recheck = $Recheck
    Group = $Group
    FirstChatModel = if ($FirstChatModel) { [IO.Path]::GetFullPath($FirstChatModel) } else { $null }
}
$request = Join-Path $evidenceRoot 'invocation.json'
$invocation | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $request -Encoding UTF8
& $Python -B -u (Join-Path $PSScriptRoot 'installed_release_suite.py') $request
if ($LASTEXITCODE -ne 0) { throw "Installed release verification failed. Evidence: $evidenceRoot" }
