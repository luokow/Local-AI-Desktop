[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$project = Join-Path $root 'src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj'
$tests = Join-Path $root 'tests\QwenLocalChat.Tests\QwenLocalChat.Tests.csproj'
$uiBaselineTest = Join-Path $root 'tests\verify-winui-ui-baseline.ps1'
$uiBaselinePath = Join-Path $root 'docs\winui-ui-baseline.json'
[xml]$projectDefinition = Get-Content -Raw -LiteralPath $project
$targetFramework = $projectDefinition.SelectSingleNode('/Project/PropertyGroup/TargetFramework').InnerText
$winuiBin = Join-Path (Split-Path -Parent $project) 'bin\'
$output = Join-Path $winuiBin "x64\Debug\$targetFramework\win-x64"
$buildDll = Join-Path $output 'QwenLocalChat.WinUI.dll'
$appxDll = Join-Path $output 'AppX\QwenLocalChat.WinUI.dll'
$appxExe = Join-Path $output 'AppX\QwenLocalChat.WinUI.exe'
$sdkVersion = dotnet --version
if ($LASTEXITCODE -ne 0) { throw 'Unable to resolve the .NET SDK version' }

$repoRoot = Split-Path -Parent $root
$gitCommit = $null
$gitDirty = $null
if ((Test-Path -LiteralPath (Join-Path $repoRoot '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $gitCommit = git -C $repoRoot rev-parse HEAD
    if ($LASTEXITCODE -ne 0) { throw 'Unable to resolve the source commit' }
    $gitStatus = @(git --no-optional-locks -C $repoRoot status --porcelain)
    if ($LASTEXITCODE -ne 0) { throw 'Unable to inspect source changes' }
    $gitDirty = $gitStatus.Count -gt 0
}

powershell -NoProfile -ExecutionPolicy Bypass -File $uiBaselineTest
if ($LASTEXITCODE -ne 0) { throw "WinUI UI baseline validation failed with exit code $LASTEXITCODE" }

$uiBaseline = Get-Content -Raw -Encoding UTF8 -LiteralPath $uiBaselinePath | ConvertFrom-Json

dotnet run --project $tests -c Release
if ($LASTEXITCODE -ne 0) { throw "QwenLocalChat core tests failed with exit code $LASTEXITCODE" }

# The loose-layout executable cannot be replaced while the desktop app is open.
# Stop only the process launched from this exact AppX output; the separate llama
# service is intentionally outside this target and remains running.
$targetExecutables = @([IO.Path]::GetFullPath($appxExe))
$packageFamily = ($uiBaseline.acceptanceTarget.aumid -split '!')[0]
$packageName = ($packageFamily -split '_')[0]
$registeredPackages = Get-AppxPackage -Name $packageName | Where-Object { $_.PackageFamilyName -eq $packageFamily }
foreach ($package in $registeredPackages) {
    if ($package.InstallLocation -and $package.InstallLocation.StartsWith($winuiBin, [StringComparison]::OrdinalIgnoreCase)) {
        $targetExecutables += Join-Path $package.InstallLocation 'QwenLocalChat.WinUI.exe'
    }
}
$runningApp = Get-Process -Name 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $targetExecutables -contains [IO.Path]::GetFullPath($_.Path) }
foreach ($process in $runningApp) {
    Stop-Process -Id $process.Id -Force
}

$stopDeadline = [DateTime]::UtcNow.AddSeconds(10)
do {
    $remainingApp = Get-Process -Name 'QwenLocalChat.WinUI' -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $targetExecutables -contains [IO.Path]::GetFullPath($_.Path) }
    if (-not $remainingApp) { break }
    Start-Sleep -Milliseconds 100
} while ([DateTime]::UtcNow -lt $stopDeadline)

if ($remainingApp) {
    throw "Qwen Local AppX process is still locking the deployment target: $appxExe"
}

dotnet run --project $project -c Debug -p:Platform=x64 -p:WinAppRunNoLaunch=true
if ($LASTEXITCODE -ne 0) { throw "WinUI loose-package deployment failed with exit code $LASTEXITCODE" }

if (-not (Test-Path -LiteralPath $buildDll)) { throw "Build output is missing: $buildDll" }
if (-not (Test-Path -LiteralPath $appxDll)) { throw "Registered AppX output is missing: $appxDll" }

$buildHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $buildDll).Hash
$appxHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $appxDll).Hash
if ($buildHash -ne $appxHash) {
    throw "WinUI build/AppX mismatch: build=$buildHash appx=$appxHash"
}

$report = [pscustomobject]@{
    BuildDll = $buildDll
    AppxDll = $appxDll
    Sha256 = $appxHash
    RegisteredPackage = $uiBaseline.acceptanceTarget.aumid
    GitCommit = $gitCommit
    GitDirty = $gitDirty
    DotnetSdk = $sdkVersion
}
$reportPath = Join-Path $root 'diagnostics\winui-deploy.json'
[IO.Directory]::CreateDirectory((Split-Path -Parent $reportPath)) | Out-Null
$reportJson = $report | ConvertTo-Json
[IO.File]::WriteAllText($reportPath, $reportJson + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
$reportJson
