<#
Runs the installed, unpackaged Local AI executable on a private desktop.
The test creates only temporary user roots. It never uses the current user's
Local AI data or the installed application directory for mutable state.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$ReleaseDirectory,
    [string]$OutputDirectory,
    [string]$Python
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$probe = Join-Path $PSScriptRoot 'WorkspaceWindowProbe'
$releaseRoot = [IO.Path]::GetFullPath($ReleaseDirectory)
$exe = Join-Path $releaseRoot 'QwenLocalChat.WinUI.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Release executable is missing: $exe" }
if (@(Get-Process 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }).Count -gt 0) {
    throw 'Close Local AI before this private-desktop installation check.'
}
if (!$Python) {
    $candidate = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($candidate) { $Python = & $candidate.Source -3 -c "import sys; print(sys.executable)" }
    if (!$Python) { $Python = (& python.exe -c "import sys; print(sys.executable)") }
}
& $Python -c 'import win32service, win32process, win32gui; from PIL import Image'
if ($LASTEXITCODE -ne 0) { throw 'Use -Python with pywin32 and Pillow installed.' }
if (!$OutputDirectory) { $OutputDirectory = Join-Path ([IO.Path]::GetTempPath()) 'LocalAI-installed-release' }
$evidenceRoot = Join-Path ([IO.Path]::GetFullPath($OutputDirectory)) ('installed-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($evidenceRoot) | Out-Null

# StartupHook is deliberately test-only. The release executable remains unchanged.
dotnet build (Join-Path $probe 'WorkspaceWindowProbe.csproj') -c Release
if ($LASTEXITCODE -ne 0) { throw 'Probe build failed.' }

Push-Location $probe
try {
    $customization = Join-Path $evidenceRoot 'customization'
    $firstStart = Join-Path $evidenceRoot 'first-start'
    & $Python (Join-Path $probe 'customization.py') --exe $exe --out $customization
    if ($LASTEXITCODE -ne 0) { throw "Installed customization probe failed: $customization\receipt.json" }
    & $Python (Join-Path $probe 'installed_release.py') --exe $exe --out $firstStart
    if ($LASTEXITCODE -ne 0) { throw "Installed first-start probe failed: $firstStart\receipt.json" }
}
finally { Pop-Location }

$customizationReceipt = Get-Content -LiteralPath (Join-Path $evidenceRoot 'customization\receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$firstStartReceipt = Get-Content -LiteralPath (Join-Path $evidenceRoot 'first-start\receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($customizationReceipt.status -ne 'PASS' -or $firstStartReceipt.status -ne 'PASS') {
    throw "Installed release receipt is not PASS: $evidenceRoot"
}
$report = [ordered]@{
    Status = 'PASS'
    Executable = $exe
    ExecutableSha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    CustomizationReceipt = (Join-Path $evidenceRoot 'customization\receipt.json')
    FirstStartReceipt = (Join-Path $evidenceRoot 'first-start\receipt.json')
    Isolation = 'All app state used temporary QWEN_LOCAL_CHAT_ROOT or LOCAL_AI_USER_ROOT directories.'
}
$report | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $evidenceRoot 'receipt.json') -Encoding UTF8
Write-Output "PASS installed-release $evidenceRoot\receipt.json"
