# Explicit release-system exercise. Temporarily registers a faulty Local AI build.
# Run only with the client closed, when testing changes to the deployment script.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Python, [Parameter(Mandatory)][string]$OutputDirectory)
$ErrorActionPreference='Stop'
$root = Split-Path $PSScriptRoot -Parent
$project = Join-Path $root 'src\QwenLocalChat.WinUI'
[xml]$manifest = Get-Content -LiteralPath (Join-Path $project 'Package.appxmanifest') -Raw
$name = $manifest.Package.Identity.Name
$old = Get-AppxPackage -Name $name
if (!$old -or !$old.IsDevelopmentMode) { throw 'A known-good registered Local AI development build is required.' }
if (Get-Process QwenLocalChat.WinUI -ErrorAction SilentlyContinue) { throw 'Close Local AI first.' }
if ($env:CustomAfterMicrosoftCommonTargets) { throw 'Existing MSBuild customization is active.' }
$case = Join-Path ([IO.Path]::GetFullPath($OutputDirectory)) ('recovery-' + [guid]::NewGuid().ToString('N').Substring(0,8))
[IO.Directory]::CreateDirectory($case) | Out-Null
$source = Join-Path $project 'MainPage.Artwork.cs'
$before = [IO.File]::ReadAllText($source)
$defect = $before.Replace('BrandIconImage.Source = icon;', 'BrandIconImage.Source = AppearanceController.IconBitmap("pine", 96);')
if ($defect -eq $before) { throw 'Update the faulty example to match the product binding.' }
$brokenFile = Join-Path $case 'MainPage.Artwork.cs'
$targets = Join-Path $case 'fault.targets'
function Inventory($dir) {
    $files = @{}
    foreach ($f in (Get-ChildItem -LiteralPath $dir -File -Force -Recurse)) {
        $files[$f.FullName.Substring($dir.Length)] = (Get-FileHash -LiteralPath $f.FullName).Hash
    }
    return $files
}
$files = Inventory $old.InstallLocation
try {
    [IO.File]::WriteAllText($brokenFile, $defect)
    # Only the child build sees this source substitution. No product source edit.
    [IO.File]::WriteAllText($targets, @'
<Project>
  <ItemGroup Condition="'$(MSBuildProjectName)' == 'QwenLocalChat.WinUI'">
    <Compile Remove="MainPage.Artwork.cs" />
    <Compile Include="$(MSBuildThisFileDirectory)MainPage.Artwork.cs" />
  </ItemGroup>
</Project>
'@)
    $env:CustomAfterMicrosoftCommonTargets=$targets
    $runner=Join-Path $root 'deploy-winui.ps1'
    $ErrorActionPreference='Continue'
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $runner -RegisterDevelopmentPackage -Python $Python -LayoutOutputDirectory $case *> (Join-Path $case 'deployment.log')
    $code = $LASTEXITCODE
    $ErrorActionPreference='Stop'
    $reportFile = Join-Path $root 'diagnostics\winui-deploy.json'
    Copy-Item $reportFile (Join-Path $case 'rejected.json')
    $report = Get-Content $reportFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($code -eq 0 -or $report.Status -ne 'FAILED' -or !$report.Recovery.Restored) {
        throw "Deployment did not reject the candidate and restore the previous build. Inspect $case"
    }
    if ($report.Error -notlike '*rendered icon does not match selected image*') {
        throw "Release failed for an unrelated reason. Inspect $case"
    }
    $now=Get-AppxPackage -Name $name
    if ($old.InstallLocation -ne $now.InstallLocation -or $old.PackageFamilyName -ne $now.PackageFamilyName) {
        throw 'Prior package registration did not return'
    }
    $restored=Inventory $now.InstallLocation
    if ($files.Count -ne $restored.Count) { throw 'File count mismatch after rollback' }
    foreach ($k in $files.Keys) {
        if ($files[$k] -ne $restored[$k]) { throw "File changed after rollback: $k" }
    }
    $result=[ordered]@{Status='PASS';ExpectedDefect='fixed mountain after theme switch';Rejected=$true
        RestoredPath=$now.InstallLocation;VerifiedFiles=$files.Count;AllHashesMatch=$true}
    $result|ConvertTo-Json|Set-Content (Join-Path $case 'recovery.json') -Encoding UTF8
    Write-Host "PASS rejected-release $case"
} finally {
    $env:CustomAfterMicrosoftCommonTargets=$null
    foreach ($f in $brokenFile,$targets) { if (Test-Path $f) { Remove-Item -LiteralPath $f } }
    # Invalidate incremental compilation of the rejected input for the next normal build.
    (Get-Item -LiteralPath $source).LastWriteTimeUtc=[DateTime]::UtcNow
}
