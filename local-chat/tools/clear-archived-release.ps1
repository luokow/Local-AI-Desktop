# Inactive local build staging only. Never run from a build, installer, or failed update.
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Stage,
    [Parameter(Mandatory)][string]$Plan,
    [Parameter(Mandatory)][string]$Store,
    [Parameter(Mandatory)][string]$Python
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
function Assert-PlainReleasePath([string]$Path) {
    if ([IO.Path]::GetFullPath($Path) -cne $Path -or $Path.Substring(3).Contains(':')) {
        throw "Expected canonical absolute path: $Path"
    }
    while ($Path.Length -gt 3) {
        if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) {
            throw "Redirected path: $Path"
        }
        $Path = [IO.Path]::GetDirectoryName($Path)
    }
}
foreach ($item in @($Stage, $Plan, $Store)) { Assert-PlainReleasePath $item }
$isolated = $Stage -match '^D:\\codex\\artifacts\\local-ai-[^\\]+\\(?:[^\\]+\\)*local-chat\\artifacts\\release\\LocalAI-\d+(?:\.\d+){2,3}-win-x64$'
$project = $Stage -match '^D:\\codex\\experiments\\memos-local-codex\\local-chat\\artifacts\\release\\LocalAI-\d+(?:\.\d+){2,3}-win-x64$'
if ((!$isolated -and !$project) -or
    $Store -ine 'D:\codex\artifacts\local-ai-release-store' -or
    $Plan.StartsWith($Stage + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Only a supported local build with an independent archive and plan is supported.'
}
$report = & $Python -B -X utf8 (Join-Path $PSScriptRoot 'release_retention.py') --ready $Stage --store $Store --plan $Plan
if ($LASTEXITCODE -ne 0) { throw 'Archive or plan did not verify. Nothing removed.' }
$bytes = [IO.File]::ReadAllBytes($Plan)
$hasher = [Security.Cryptography.SHA256]::Create()
try {
    $pin = [BitConverter]::ToString($hasher.ComputeHash($bytes)).Replace('-', '')
    if ($pin -ne (($report -join [Environment]::NewLine) | ConvertFrom-Json).plan) { throw 'Changed plan' }
    $saved = [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
    if ($saved.root -cne $Stage -or $saved.store -cne $Store) { throw 'Mismatched plan' }
    # Check every file for sharing conflicts before removing the first one.
    foreach ($entry in $saved.entries) {
        if (!$entry.path.StartsWith($Stage + '\', [StringComparison]::Ordinal)) { throw 'Outside staging' }
        Assert-PlainReleasePath $entry.path
        $stream = [IO.File]::Open($entry.path, 'Open', 'Read', 'None')
        $stream.Dispose()
    }
    if (!$PSCmdlet.ShouldProcess($Stage, 'Remove only verified archived payload files')) { return }
    foreach ($entry in $saved.entries) {
        Assert-PlainReleasePath $entry.path
        $file = [IO.FileInfo]::new($entry.path)
        if (($file.Attributes -band 1031) -or $file.Length -ne $entry.size -or
            $file.LastWriteTimeUtc.ToFileTimeUtc() -ne $entry.ticks) { throw "Changed file: $file" }
        $blob = Join-Path $Store ($entry.sha + '.gz')
        Assert-PlainReleasePath $blob
        if ($file.Length -gt 1MB) { Start-Sleep -Milliseconds ([int](1000 * $file.Length / 100MB)) }
        $stream = $file.Open('Open', 'Read', 'None')
        try { $sha = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-', '') }
        finally { $stream.Dispose() }
        if ($sha -ne $entry.sha) { throw "Content changed: $file" }
        Remove-Item -LiteralPath $entry.path -ErrorAction Stop
    }
    [pscustomobject]@{ Version=$saved.version; Removed=$saved.entries.Count; Manifest=$saved.manifest }
} finally { $hasher.Dispose() }
