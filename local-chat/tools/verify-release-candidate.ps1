<#
.SYNOPSIS
Proves a proposed Local AI release directory is byte-for-byte backed by a
successful Windows installer workflow artifact.

.DESCRIPTION
This command performs read-only GitHub API and artifact-download operations.
It does not create, edit, upload, publish, install, or delete a GitHub
release.  A candidate's local SHA256SUMS.txt is deliberately not trusted as
the source of the expected digest: both it and the installer must match the
artifact retained by the specified successful workflow run.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')]
    [string]$Repository,

    [Parameter(Mandatory)]
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string]$CommitSha,

    [Parameter(Mandatory)]
    [ValidateRange(1, [long]::MaxValue)]
    [long]$RunId,

    [Parameter(Mandatory)]
    [string]$CandidateDirectory,

    # A locally retained, raw GitHub Actions artifact ZIP.  Its bytes are
    # verified against the selected run's artifact metadata before use.
    [string]$ArtifactArchive,

    [string]$Gh = 'gh'
)

$ErrorActionPreference = 'Stop'
$workflowPath = '.github/workflows/windows-installer.yml'
$artifactName = 'LocalAI-verified-installer'
$CommitSha = $CommitSha.ToLowerInvariant()

function Invoke-GhJson([string[]]$Arguments) {
    $output = & $Gh @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "GitHub query failed: gh $($Arguments -join ' ')"
    }
    try { return $output | ConvertFrom-Json }
    catch { throw 'GitHub returned malformed JSON.' }
}

function Get-InstallerRecord([string]$Directory, [string]$Description) {
    $directoryFull = [IO.Path]::GetFullPath($Directory)
    if (!(Test-Path -LiteralPath $directoryFull -PathType Container)) {
        throw "$Description directory is missing: $directoryFull"
    }
    $installers = @(Get-ChildItem -LiteralPath $directoryFull -File -Filter 'LocalAI-Setup-*.exe')
    if ($installers.Count -ne 1) {
        throw "$Description must contain exactly one LocalAI-Setup-<version>.exe. Found $($installers.Count)."
    }
    $installer = $installers[0]
    $match = [regex]::Match($installer.Name, '^LocalAI-Setup-(\d+\.\d+\.\d+(?:\.\d+)?)\.exe$')
    if (!$match.Success) {
        throw "$Description installer name does not contain a supported version: $($installer.Name)"
    }
    $sumPath = Join-Path $directoryFull 'SHA256SUMS.txt'
    if (!(Test-Path -LiteralPath $sumPath -PathType Leaf)) {
        throw "$Description checksum file is missing: $sumPath"
    }
    $sumBytes = [IO.File]::ReadAllBytes($sumPath)
    $sumText = [Text.Encoding]::ASCII.GetString($sumBytes).TrimEnd("`r", "`n")
    $sumMatch = [regex]::Match($sumText, '^(?<sha>[0-9a-fA-F]{64})  (?<name>LocalAI-Setup-\d+\.\d+\.\d+(?:\.\d+)?\.exe)$')
    if (!$sumMatch.Success -or $sumMatch.Value.Length -ne $sumText.Length) {
        throw "$Description SHA256SUMS.txt must contain exactly one canonical checksum line."
    }
    if ($sumMatch.Groups['name'].Value -cne $installer.Name) {
        throw "$Description checksum names '$($sumMatch.Groups['name'].Value)', not '$($installer.Name)'."
    }
    $actualHash = (Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($sumMatch.Groups['sha'].Value.ToLowerInvariant() -cne $actualHash) {
        throw "$Description checksum does not match its installer."
    }
    return [pscustomobject]@{
        Directory = $directoryFull
        Installer = $installer
        Version = $match.Groups[1].Value
        Sha256 = $actualHash
        ChecksumBytes = $sumBytes
    }
}

function Assert-ArtifactArchive([string]$Path, $Artifact) {
    $archive = Get-Item -LiteralPath ([IO.Path]::GetFullPath($Path)) -ErrorAction Stop
    if ($archive.PSIsContainer) { throw "Artifact archive is not a file: $($archive.FullName)" }
    if ($archive.Length -ne [long]$Artifact.size_in_bytes) {
        throw "Artifact archive length $($archive.Length) does not match GitHub metadata $($Artifact.size_in_bytes)."
    }
    $expectedDigest = [string]$Artifact.digest
    if ($expectedDigest -notmatch '^sha256:([0-9a-f]{64})$') {
        throw 'GitHub artifact has no valid SHA-256 digest.'
    }
    $expectedHash = $Matches[1]
    $actualDigest = (Get-FileHash -LiteralPath $archive.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualDigest -cne $expectedHash) {
        throw 'Artifact archive SHA-256 does not match GitHub metadata.'
    }
    return $archive
}

function Expand-VerifiedArtifact([string]$ArchivePath, [string]$Destination, [string]$InstallerName) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead($ArchivePath)
    try {
        $expected = @($InstallerName, 'SHA256SUMS.txt')
        $names = @($zip.Entries | ForEach-Object FullName)
        if ($names.Count -ne $expected.Count -or @($names | Where-Object { $_ -notin $expected }).Count -ne 0) {
            throw 'Verified artifact has unexpected members.'
        }
        [IO.Directory]::CreateDirectory($Destination) | Out-Null
        foreach ($name in $expected) {
            $entry = $zip.GetEntry($name)
            if ($null -eq $entry -or [string]::IsNullOrEmpty($entry.Name)) {
                throw "Verified artifact is missing fixed member '$name'."
            }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $Destination $name), $false)
        }
    }
    finally {
        $zip.Dispose()
    }
}

function Assert-OwnedTemporaryDirectory([string]$Path) {
    $tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\\')
    $fullPath = [IO.Path]::GetFullPath($Path)
    if (![string]::Equals((Split-Path -Parent $fullPath), $tempRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Temporary directory is outside the temporary root: $fullPath"
    }
    $item = Get-Item -LiteralPath $fullPath -ErrorAction Stop
    if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Temporary directory is not an owned ordinary directory: $fullPath"
    }
    return $item
}

if (!(Get-Command $Gh -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI '$Gh' was not found."
}

$candidate = Get-InstallerRecord $CandidateDirectory 'Candidate'
$run = Invoke-GhJson @('api', "repos/$Repository/actions/runs/$RunId")
if ([long]$run.id -ne $RunId -or $run.repository.full_name -cne $Repository) {
    throw "Workflow run $RunId does not belong to $Repository."
}
if ($run.head_sha.ToLowerInvariant() -cne $CommitSha) {
    throw "Workflow run head $($run.head_sha) does not equal trusted commit $CommitSha."
}
if ($run.conclusion -cne 'success' -or $run.status -cne 'completed') {
    throw "Workflow run must be completed successfully. Actual status=$($run.status), conclusion=$($run.conclusion)."
}
if ($run.event -cnotin @('push', 'workflow_dispatch')) {
    throw "Workflow event '$($run.event)' is not a trusted release event."
}
if ($null -eq $run.head_repository -or $run.head_repository.full_name -cne $Repository) {
    throw 'Workflow did not originate from this repository.'
}
if ($run.path -cne $workflowPath) {
    throw "Run does not use $workflowPath."
}
$artifactResponse = Invoke-GhJson @('api', "repos/$Repository/actions/runs/$RunId/artifacts?per_page=100")
$artifacts = @($artifactResponse.artifacts | Where-Object { $_.name -ceq $artifactName })
if ($artifacts.Count -ne 1) {
    throw "Run must retain exactly one $artifactName artifact. Found $($artifacts.Count)."
}
$artifact = $artifacts[0]
if ($artifact.expired) { throw "$artifactName has expired." }
if ($artifact.workflow_run.id -ne $RunId -or $artifact.workflow_run.head_sha.ToLowerInvariant() -cne $CommitSha) {
    throw "$artifactName metadata is not tied to the requested run and commit."
}

$temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) ('local-ai-release-candidate-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($temporaryRoot) | Out-Null
$temporaryDirectory = Assert-OwnedTemporaryDirectory $temporaryRoot
try {
    if ($ArtifactArchive) {
        $archive = Assert-ArtifactArchive $ArtifactArchive $artifact
        $artifactContent = Join-Path $temporaryRoot 'artifact-content'
        Expand-VerifiedArtifact $archive.FullName $artifactContent $candidate.Installer.Name
    }
    else {
        $artifactContent = Join-Path $temporaryRoot 'artifact-content'
        & $Gh run download $RunId --repo $Repository --name $artifactName --dir $artifactContent
        if ($LASTEXITCODE -ne 0) { throw "Could not download $artifactName from run $RunId." }
    }
    $verified = Get-InstallerRecord $artifactContent "Verified artifact $($artifact.id)"
    if ($candidate.Installer.Name -cne $verified.Installer.Name -or $candidate.Version -cne $verified.Version) {
        throw "Candidate installer $($candidate.Installer.Name) does not match verified artifact $($verified.Installer.Name)."
    }
    if ($candidate.Installer.Length -ne $verified.Installer.Length) {
        throw "Candidate installer length $($candidate.Installer.Length) does not match verified artifact $($verified.Installer.Length)."
    }
    if ($candidate.Sha256 -cne $verified.Sha256) {
        throw 'Candidate installer SHA-256 does not match the verified artifact.'
    }
    if ([Convert]::ToBase64String($candidate.ChecksumBytes) -cne [Convert]::ToBase64String($verified.ChecksumBytes)) {
        throw 'Candidate SHA256SUMS.txt bytes do not match the verified artifact.'
    }
    [pscustomobject]@{
        Status = 'PASS'
        Repository = $Repository
        CommitSha = $CommitSha
        WorkflowRunId = $RunId
        WorkflowEvent = $run.event
        Workflow = $run.path
        ArtifactId = $artifact.id
        Artifact = $artifact.name
        Installer = $candidate.Installer.Name
        Version = $candidate.Version
        Length = $candidate.Installer.Length
        Sha256 = $candidate.Sha256
    } | ConvertTo-Json -Depth 4
}
finally {
    if (Test-Path -LiteralPath $temporaryRoot) {
        $ownedDirectory = Assert-OwnedTemporaryDirectory $temporaryRoot
        Remove-Item -LiteralPath $ownedDirectory.FullName -Recurse -Force
    }
}
