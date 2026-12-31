[CmdletBinding()]
param(
    [ValidatePattern('^\d+\.\d+\.\d+(\.\d+)?$')]
    [string]$Version = '1.0.14.121',
    [string]$BackendDirectory,
    [string]$Dotnet = 'dotnet',
    [string]$Iscc,
    [switch]$SkipPublish,
    [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
$expectedAssemblyVersion = [Version]$Version
if ($expectedAssemblyVersion.Revision -lt 0) { $expectedAssemblyVersion = [Version]"$Version.0" }
$root = Split-Path -Parent $PSScriptRoot
$project = Join-Path $root 'src\QwenLocalChat.WinUI\QwenLocalChat.WinUI.csproj'
$projectDirectory = Split-Path -Parent $project
$sourceAssets = Join-Path $root 'src\QwenLocalChat.WinUI\Assets'
$stage = Join-Path $PSScriptRoot 'stage-release-content.ps1'
$stageNotices = Join-Path $PSScriptRoot 'stage-third-party-notices.ps1'
$iss = Join-Path $root 'installer\LocalAI.iss'
$publishRoot = Join-Path $root ('artifacts\release\LocalAI-' + $Version + '-win-x64')
$artifactRoot = Join-Path (Split-Path -Parent $root) 'artifacts\releases'

# Windows PowerShell can silently decode a UTF-8 dictionary path using the
# system code page. Detect that before spending time on a full publish.
foreach ($sourceScript in @($stage, $stageNotices, (Join-Path $PSScriptRoot 'get-release-backend.ps1'))) {
    if ((Get-Content -LiteralPath $sourceScript -Raw) -cne [IO.File]::ReadAllText($sourceScript)) {
        throw "Script decoding mismatch. Save the script as UTF-8 with BOM: $sourceScript"
    }
}

# Run the same baseline before staging, including for -SkipPublish packaging.
# Keep the installer command's JSON output independent of the verifier's report.
$uiBaseline = Join-Path $root 'tests\verify-winui-ui-baseline.ps1'
& $uiBaseline | Out-Null

if (!(Test-Path -LiteralPath $project)) { throw "WinUI project is missing: $project" }
if (!(Test-Path -LiteralPath $sourceAssets)) { throw "WinUI assets are missing: $sourceAssets" }
if (!(Test-Path -LiteralPath $stage)) { throw "Release staging script is missing: $stage" }
if (!(Test-Path -LiteralPath $stageNotices)) { throw "Third-party notice staging script is missing: $stageNotices" }
if (!(Test-Path -LiteralPath $iss)) { throw "Installer definition is missing: $iss" }
if (!$SkipInstaller) {
    if ([string]::IsNullOrWhiteSpace($Iscc)) {
        $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
        $candidates = @(
            $command.Source,
            (Join-Path ${env:LOCALAPPDATA} 'Programs\Inno Setup 6\ISCC.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
            (Join-Path ${env:ProgramFiles} 'Inno Setup 6\ISCC.exe')
        ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
        $Iscc = $candidates | Select-Object -First 1
    }
    if ([string]::IsNullOrWhiteSpace($Iscc) -or !(Test-Path -LiteralPath $Iscc)) {
        throw 'Inno Setup compiler was not found. Pass -Iscc with the path to ISCC.exe.'
    }
}

$publishRoot = [IO.Path]::GetFullPath($publishRoot)
$artifactRoot = [IO.Path]::GetFullPath($artifactRoot)
if ($publishRoot -notlike ([IO.Path]::GetFullPath((Join-Path $root 'artifacts')) + '\*')) {
    throw "Refusing to use a release directory outside local-chat artifacts: $publishRoot"
}

# The notice inventory includes the window probe's SDK dependencies. A binary
# probe copied from another checkout does not bring its NuGet assets with it.
$probeProject = Join-Path $root 'tests\WorkspaceWindowProbe\WorkspaceWindowProbe.csproj'
& $Dotnet restore $probeProject -p:Configuration=Release --nologo
if ($LASTEXITCODE -ne 0) { throw "Window probe dependency restore failed with exit code $LASTEXITCODE" }

if (!$SkipPublish) {
    if (Test-Path -LiteralPath $publishRoot) {
        Remove-Item -LiteralPath $publishRoot -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $publishRoot | Out-Null
    # Keep EnableMsixTooling on: Windows App SDK uses its PRI/XBF publish
    # targets even when WindowsPackageType=None. Turning it off creates a
    # superficially complete folder that crashes before the first page.
    & $Dotnet publish $project -c Release -r win-x64 --self-contained true `
        -p:WindowsPackageType=None `
        -p:WindowsAppSDKSelfContained=true -p:PublishTrimmed=false -p:PublishReadyToRun=true `
        -p:Version=$Version -p:AssemblyVersion=$expectedAssemblyVersion -p:FileVersion=$expectedAssemblyVersion -p:InformationalVersion=$Version -p:IncludeSourceRevisionInInformationalVersion=false `
        -o $publishRoot --nologo
    if ($LASTEXITCODE -ne 0) { throw "Self-contained publish failed with exit code $LASTEXITCODE" }

    # The Windows App SDK unpackaged publish target does not forward the app's
    # PRI/XBF payload.  Take it from the Release/win-x64 output built by this
    # exact publish invocation, never from a Debug or MSIX package directory.
    $xamlBuildRoot = Join-Path $projectDirectory 'bin\Release\net10.0-windows10.0.26100.0\win-x64'
    $productPri = Join-Path $xamlBuildRoot 'QwenLocalChat.WinUI.pri'
    $xbfFiles = @(Get-ChildItem -LiteralPath $xamlBuildRoot -Filter '*.xbf' -File)
    if (!(Test-Path -LiteralPath $productPri) -or $xbfFiles.Count -eq 0) {
        throw "Release XAML output is incomplete. Expected PRI/XBF under: $xamlBuildRoot"
    }
    Copy-Item -LiteralPath $productPri -Destination (Join-Path $publishRoot 'resources.pri') -Force
    Copy-Item -LiteralPath $xbfFiles.FullName -Destination $publishRoot -Force

    # Windows App SDK's resource loader also needs the WinUI asset tree and
    # its localized MUI files. Publish can omit these directories for an
    # unpackaged app, so carry only the runtime directories produced beside
    # this same Release executable (not bin/publish, source Assets, or PDBs).
    $runtimeContentDirectories = Get-ChildItem -LiteralPath $xamlBuildRoot -Directory |
        Where-Object { $_.Name -notin @('publish', 'Assets') }
    foreach ($runtimeContentDirectory in $runtimeContentDirectories) {
        $runtimeDestination = Join-Path $publishRoot $runtimeContentDirectory.Name
        New-Item -ItemType Directory -Force -Path $runtimeDestination | Out-Null
        Get-ChildItem -LiteralPath $runtimeContentDirectory.FullName -Force |
            ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $runtimeDestination -Recurse -Force }
    }
}

if (!(Test-Path -LiteralPath $publishRoot)) { throw "Release directory is missing: $publishRoot" }
New-Item -ItemType Directory -Force -Path $artifactRoot | Out-Null

$exe = Join-Path $publishRoot 'QwenLocalChat.WinUI.exe'
if (!(Test-Path -LiteralPath $exe)) { throw "Release executable is missing: $exe" }
foreach ($productAssembly in 'QwenLocalChat.WinUI.dll', 'QwenLocalChat.Core.dll') {
    $assemblyPath = Join-Path $publishRoot $productAssembly
    $actual = [Reflection.AssemblyName]::GetAssemblyName($assemblyPath).Version
    if ($actual -ne $expectedAssemblyVersion) {
        throw "$productAssembly has version $actual. Rebuild $expectedAssemblyVersion before packaging."
    }
}
foreach ($xamlPayload in @('resources.pri', 'App.xbf', 'MainWindow.xbf')) {
    if (!(Test-Path -LiteralPath (Join-Path $publishRoot $xamlPayload))) {
        throw "Release payload is missing its own XAML resource: $xamlPayload"
    }
}
foreach ($runtimePayload in @('Microsoft.UI.Xaml\assets', 'zh-CN\Microsoft.ui.xaml.dll.mui')) {
    if (!(Test-Path -LiteralPath (Join-Path $publishRoot $runtimePayload))) {
        throw "Release payload is missing its WinUI runtime content: $runtimePayload"
    }
}

# Unpackaged publish retains the executable icon but omits these explicitly
# declared WinUI content assets. Do not copy the whole directory: it may hold
# untracked design material which is not part of the product payload.
$publishedAssets = Join-Path $publishRoot 'Assets'
New-Item -ItemType Directory -Force -Path $publishedAssets | Out-Null
$assetPatterns = @(
    'SplashScreen.scale-200.png', 'LockScreenLogo.scale-200.png',
    'Square150x150Logo.scale-200.png', 'Square44x44Logo.scale-200.png',
    'Square44x44Logo.targetsize-24_altform-unplated.png',
    'Square44x44Logo.targetsize-48_altform-lightunplated.png',
    'StoreLogo.png', 'AppIcon.ico', 'Conversation*.png', 'AppIconMark.png',
    'Brand*.png', 'Wide310x150Logo.scale-200.png', 'LocalAiSignature.png', 'GlassGrain.png'
)
foreach ($assetPattern in $assetPatterns) {
    Get-ChildItem -LiteralPath $sourceAssets -Filter $assetPattern -File |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $publishedAssets -Force }
}

$stageArguments = @{ Destination = $publishRoot }
if ($BackendDirectory) { $stageArguments.BackendDirectory = $BackendDirectory }
& $stage @stageArguments
$dotnetCommand = Get-Command $Dotnet -ErrorAction Stop
if ([string]::IsNullOrWhiteSpace($dotnetCommand.Source) -or !(Test-Path -LiteralPath $dotnetCommand.Source)) {
    throw "Dotnet command does not resolve to an executable file: $Dotnet"
}
& $stageNotices -Destination $publishRoot -Dotnet $dotnetCommand.Source

Get-ChildItem -LiteralPath $publishRoot -Filter '*.pdb' -File -Recurse | Remove-Item -Force

if (!(Test-Path -LiteralPath (Join-Path $publishRoot 'Resources\runtime'))) {
    throw 'Release staging did not provide Resources\runtime.'
}
if (!(Test-Path -LiteralPath (Join-Path $publishRoot 'Assets\AppIcon.ico'))) {
    throw 'Release staging did not provide the application icon.'
}
if (!(Test-Path -LiteralPath (Join-Path $publishRoot 'ThirdPartyNotices'))) {
    throw 'Release staging did not provide third-party notices.'
}
foreach ($unexpected in @(
    'Resources\runtime\model-service.json',
    'Resources\runtime\model-profiles.json',
    'Resources\runtime\video-model-profiles.json',
    'Resources\runtime\video-service.json',
    'Resources\runtime\config.yaml'
)) {
    if (Test-Path -LiteralPath (Join-Path $publishRoot $unexpected)) {
        throw "Release payload includes a machine-specific runtime configuration: $unexpected"
    }
}

$manifestPath = Join-Path $publishRoot 'release-manifest.json'
# With -SkipPublish, omit the previous manifest before calculating hashes so a
# manifest never contains a stale hash of itself.
Remove-Item -LiteralPath $manifestPath -Force -ErrorAction SilentlyContinue
$manifest = [ordered]@{
    Version = $Version
    PublishedAtUtc = [DateTime]::UtcNow.ToString('o')
    Executable = 'QwenLocalChat.WinUI.exe'
    ExecutableSha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    Files = @(Get-ChildItem -LiteralPath $publishRoot -Recurse -File | ForEach-Object {
        [ordered]@{
            Path = $_.FullName.Substring($publishRoot.Length).TrimStart('\')
            Length = $_.Length
            Sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    })
}
[IO.File]::WriteAllText($manifestPath, ($manifest | ConvertTo-Json -Depth 5) + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))

if (!$SkipInstaller) {
    & $Iscc ('/DSourceDir=' + $publishRoot) ('/DOutputDir=' + $artifactRoot) ('/DAppVersion=' + $Version) $iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed with exit code $LASTEXITCODE" }
}

$installer = if (!$SkipInstaller) { Join-Path $artifactRoot ('LocalAI-Setup-' + $Version + '.exe') }
if ($installer -and !(Test-Path -LiteralPath $installer)) { throw "Installer is missing: $installer" }

[pscustomobject]@{
    Version = $Version
    PublishDirectory = $publishRoot
    Installer = $installer
    InstallerSha256 = if ($installer) { (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant() } else { $null }
} | ConvertTo-Json -Depth 3
