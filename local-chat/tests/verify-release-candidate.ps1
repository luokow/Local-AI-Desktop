<#
Exercise the release-candidate verifier without network access.  The negative
case changes the installer and rewrites the candidate checksum, so it proves
the verifier depends on the separately verified Actions artifact.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$verifier = Join-Path $root 'tools\verify-release-candidate.ps1'
if (!(Test-Path -LiteralPath $verifier -PathType Leaf)) { throw 'Release-candidate verifier is missing.' }

$temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) ('local-ai-release-verifier-test-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($temporaryRoot) | Out-Null
$tempParent = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\\')
if (![string]::Equals((Split-Path -Parent ([IO.Path]::GetFullPath($temporaryRoot))), $tempParent, [StringComparison]::OrdinalIgnoreCase) -or
    ((Get-Item -LiteralPath $temporaryRoot).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Test temporary directory is not an ordinary direct child of the temporary root.'
}
try {
    $repository = 'example-owner/example-repository'
    $commit = '0123456789abcdef0123456789abcdef01234567'
    $version = '9.9.9'
    $installerName = "LocalAI-Setup-$version.exe"
    $artifactSource = Join-Path $temporaryRoot 'artifact-source'
    $candidate = Join-Path $temporaryRoot 'candidate'
    [IO.Directory]::CreateDirectory($artifactSource) | Out-Null
    [IO.Directory]::CreateDirectory($candidate) | Out-Null
    $sourceInstaller = Join-Path $artifactSource $installerName
    [IO.File]::WriteAllBytes($sourceInstaller, [byte[]](1, 2, 3, 4, 5, 6))
    $sourceHash = (Get-FileHash -LiteralPath $sourceInstaller -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText((Join-Path $artifactSource 'SHA256SUMS.txt'), "$sourceHash  $installerName`n", [Text.Encoding]::ASCII)
    $archive = Join-Path $temporaryRoot 'verified-artifact.zip'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($artifactSource, $archive, [IO.Compression.CompressionLevel]::Optimal, $false)
    $archiveItem = Get-Item -LiteralPath $archive
    $archiveHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    Copy-Item -LiteralPath $sourceInstaller,(Join-Path $artifactSource 'SHA256SUMS.txt') -Destination $candidate

    $fakeGh = Join-Path $temporaryRoot 'fake-gh.cmd'
    $fakeGhSource = @"
@echo off
if /I "%~1"=="run" (
  if /I "%~2" NEQ "download" exit /b 2
  md "%~9" 2>nul
  copy /y "%FAKE_ARTIFACT_SOURCE%\$installerName" "%~9\$installerName" >nul
  copy /y "%FAKE_ARTIFACT_SOURCE%\SHA256SUMS.txt" "%~9\SHA256SUMS.txt" >nul
  exit /b 0
)
if /I "%~1" NEQ "api" exit /b 2
echo %~2 | findstr /C:"artifacts" >nul
if not errorlevel 1 (
  echo {"artifacts":[{"id":99,"name":"LocalAI-verified-installer","expired":false,"size_in_bytes":$($archiveItem.Length),"digest":"sha256:$archiveHash","workflow_run":{"id":1,"head_sha":"$commit"}}]}
  exit /b 0
)
if /I "%~2"=="repos/$repository" echo {"full_name":"$repository"}
if /I "%~2"=="repos/$repository/commits/$commit" echo {"sha":"$commit"}
if /I "%~2"=="repos/$repository/actions/runs/1" echo {"id":1,"repository":{"full_name":"$repository"},"head_sha":"$commit","status":"completed","conclusion":"success","event":"push","head_repository":{"full_name":"$repository"},"path":".github/workflows/windows-installer.yml"}
exit /b 0
"@
    [IO.File]::WriteAllText($fakeGh, $fakeGhSource, [Text.Encoding]::ASCII)

    $env:FAKE_ARTIFACT_SOURCE = $artifactSource
    & $verifier -Repository $repository -CommitSha $commit -RunId 1 -CandidateDirectory $candidate -ArtifactArchive $archive -Gh $fakeGh | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Known-good candidate was rejected.' }

    & $verifier -Repository $repository -CommitSha $commit -RunId 1 -CandidateDirectory $candidate -Gh $fakeGh | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Known-good candidate was rejected through gh run download.' }

    [IO.File]::WriteAllBytes((Join-Path $candidate $installerName), [byte[]](9, 2, 3, 4, 5, 6))
    $tamperedHash = (Get-FileHash -LiteralPath (Join-Path $candidate $installerName) -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText((Join-Path $candidate 'SHA256SUMS.txt'), "$tamperedHash  $installerName`n", [Text.Encoding]::ASCII)
    $failure = $null
    try {
        & $verifier -Repository $repository -CommitSha $commit -RunId 1 -CandidateDirectory $candidate -ArtifactArchive $archive -Gh $fakeGh | Out-Null
        if ($LASTEXITCODE -eq 0) { throw 'Tampered candidate was accepted.' }
    }
    catch { $failure = $_.Exception.Message }
    if ($failure -notmatch 'Candidate installer SHA-256 does not match the verified artifact') {
        throw "Tampered candidate failed for the wrong reason: $failure"
    }
    Write-Output 'PASS release-candidate verifier rejects a self-consistent but substituted installer.'
}
finally {
    $env:FAKE_ARTIFACT_SOURCE = $null
    if (Test-Path -LiteralPath $temporaryRoot) {
        if (![string]::Equals((Split-Path -Parent ([IO.Path]::GetFullPath($temporaryRoot))), $tempParent, [StringComparison]::OrdinalIgnoreCase) -or
            ((Get-Item -LiteralPath $temporaryRoot).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Refusing to clean an unexpected test temporary directory.'
        }
        Remove-Item -LiteralPath $temporaryRoot -Recurse -Force
    }
}
