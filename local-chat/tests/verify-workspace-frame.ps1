# Run with Windows PowerShell to use the Appx module in the same process.
[CmdletBinding()]
param(
    [string]$OutputDirectory,
    [string]$Python,
    [switch]$IconsOnly,
    [switch]$ComposerOnly,
    [switch]$HeightOnly,
    [switch]$ThemeOnly,
    [switch]$OperationsOnly,
    [switch]$FooterOnly,
    [switch]$CustomizationOnly,
    [switch]$Baseline
)
$ErrorActionPreference = 'Stop'
if ($CustomizationOnly -and ($FooterOnly -or $OperationsOnly -or $ThemeOnly -or $HeightOnly -or $ComposerOnly -or $IconsOnly -or $Baseline)) { throw 'Use CustomizationOnly by itself.' }
if ($FooterOnly -and ($Baseline -or $HeightOnly -or $ComposerOnly -or $ThemeOnly -or $IconsOnly -or $OperationsOnly)) { throw 'Use FooterOnly by itself.' }
if ($OperationsOnly -and ($Baseline -or $HeightOnly -or $ComposerOnly -or $ThemeOnly -or $IconsOnly)) { throw 'Use OperationsOnly by itself.' }
if ($ComposerOnly -and ($Baseline -or $IconsOnly -or $ThemeOnly)) { throw 'Use ComposerOnly by itself.' }
if ($HeightOnly -and ($Baseline -or $IconsOnly -or $ComposerOnly -or $ThemeOnly)) { throw 'Use HeightOnly by itself.' }
if ($ThemeOnly -and ($Baseline -or $IconsOnly -or $ComposerOnly -or $HeightOnly)) { throw 'Use ThemeOnly by itself.' }
$root = Split-Path -Parent $PSScriptRoot
$probe = Join-Path $PSScriptRoot 'WorkspaceWindowProbe'
$manifest = [xml](Get-Content -Raw (Join-Path $root 'src\QwenLocalChat.WinUI\Package.appxmanifest'))
$name = $manifest.Package.Identity.Name
$pkg = Get-AppxPackage -Name $name
if (-not $pkg) { throw "Register the Local AI package before running the frame test." }
$exe = Join-Path $pkg.InstallLocation 'QwenLocalChat.WinUI.exe'
if (Get-Process 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue) {
    throw 'Local AI is open. The isolated test requires the single instance to be free.'
}
if (-not $Python) {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { $Python = & $py.Source -3 -c "import sys; print(sys.executable)" }
    if (-not $Python) { $Python = (& python.exe -c "import sys; print(sys.executable)") }
}
& $Python -c 'import win32service, win32process, win32gui; from PIL import Image'
if ($LASTEXITCODE -ne 0) { throw 'Use -Python with pywin32 and Pillow installed.' }
$pythonw = Join-Path (Split-Path $Python -Parent) 'pythonw.exe'
if (!(Test-Path -LiteralPath $pythonw)) { throw 'pythonw.exe missing from selected Python environment' }
if (!$OutputDirectory) { $OutputDirectory = Join-Path $root 'diagnostics\workspace-frames' }
$kind = if ($CustomizationOnly) { 'customization' } elseif ($IconsOnly) { 'icons' } elseif ($ThemeOnly) { 'themes' } elseif ($OperationsOnly) { 'operations' } elseif ($FooterOnly) { 'footer' } else { 'frames' }
$runner = if ($CustomizationOnly) { 'customization.py' } elseif ($IconsOnly) { 'icons.py' } elseif ($ThemeOnly) { 'theme_sweep.py' } elseif ($OperationsOnly) { 'operations.py' } elseif ($FooterOnly) { 'footer_actions.py' } else { 'run.py' }
$dir = Join-Path ([IO.Path]::GetFullPath($OutputDirectory)) ($kind + '-' + [guid]::NewGuid().ToString('N').Substring(0,8))
[IO.Directory]::CreateDirectory($dir) | Out-Null
dotnet build (Join-Path $probe 'WorkspaceWindowProbe.csproj') -c Release
if ($LASTEXITCODE -ne 0) {throw 'Probe build failed'}
$command = '"{0}" --exe "{1}" --out "{2}"' -f (Join-Path $probe $runner), $exe, $dir
if ($Baseline -and !$IconsOnly) { $command += ' --baseline' }
if ($ComposerOnly) { $command += ' --composer-only' }
if ($HeightOnly) { $command += ' --height-only' }
Invoke-CommandInDesktopPackage -AppId App -PackageFamilyName $pkg.PackageFamilyName -Command $pythonw -Args $command -PreventBreakaway
$json = Join-Path $dir 'receipt.json'
$completedSections = 0
$limit = [DateTime]::UtcNow.AddMinutes(4)
do {
    Start-Sleep -Milliseconds 350
    if (Test-Path -LiteralPath $json) {
        try { $result = Get-Content -LiteralPath $json -Raw -Encoding UTF8 | ConvertFrom-Json } catch { continue }
        # The customization runner publishes one result per independent workspace fixture.
        # A new completed section advances the deadline. Re-reading the same receipt never does.
        if ($CustomizationOnly -and $result.status -eq 'RUNNING') {
            $count = @($result.checks.PSObject.Properties).Count
            if ($count -gt $completedSections) {
                $completedSections = $count
                $limit = [DateTime]::UtcNow.AddMinutes(4)
            }
        }
        if ($result.status -eq 'FAIL') { throw "Layout test failed ($json): $($result.errors) $($result.exception)" }
        if ($result.status -eq 'PASS') {
            foreach ($item in $result.sha256.PSObject.Properties) {
                $installedFile = Join-Path $pkg.InstallLocation $item.Name
                if (!(Test-Path -LiteralPath $installedFile)) { throw "Package file is missing after capture: $($item.Name)" }
                $hash = (Get-FileHash -LiteralPath $installedFile -Algorithm SHA256).Hash.ToLowerInvariant()
                if ($item.Value -ne $hash) { throw "Package changed after capture: $($item.Name)" }
            }
            Write-Output "PASS workspace-$kind $json"
            return
        }
    }
} until ([DateTime]::UtcNow -gt $limit)
throw "Frame test timed out ($json)"
