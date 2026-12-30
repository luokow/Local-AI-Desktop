# An extra installer made in a task's isolated work/publish tree. Never removes a release or rollback package.
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Copy,
    [Parameter(Mandatory)][string]$Delivered,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$RecordedSha256
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
foreach ($path in @($Copy, $Delivered)) {
    if ([IO.Path]::GetFullPath($path) -cne $path -or $path.Substring(3).Contains(':')) { throw 'Expected canonical local path' }
    $file = Get-Item -LiteralPath $path -ErrorAction Stop
    if ($file.PSIsContainer -or $file.LinkType -or !$file.Length) { throw 'Expected independent installer file' }
    while ($path.Length -gt 3) {
        if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected file or parent' }
        $path = [IO.Path]::GetDirectoryName($path)
    }
}
if ($Copy -notmatch '^(D:\\codex\\artifacts\\local-ai-[^\\]+(?:\\final)?)\\(?:work|publish)\\artifacts\\releases\\(LocalAI-Setup-\d+(?:\.\d+){2,3}\.exe)$') {
    throw 'Expected an isolated staging copy'
}
if ($Delivered -ine ($Matches[1] + '\output\' + $Matches[2])) { throw 'Expected the matching stable deliverable in the same task' }
$hasher = [Security.Cryptography.SHA256]::Create()
$stable = [IO.File]::Open($Delivered, 'Open', 'Read', 'Read')
try {
    $digest = [BitConverter]::ToString($hasher.ComputeHash($stable)).Replace('-', '')
    if ($digest -ine $RecordedSha256) { throw 'Delivery does not match record' }
    if (!$PSCmdlet.ShouldProcess($Copy, 'Remove only the duplicate staging copy')) { return }
    $candidate = [IO.File]::Open($Copy, 'Open', 'Read', 'None')
    try {
        $actual = [BitConverter]::ToString($hasher.ComputeHash($candidate)).Replace('-', '')
        if ($candidate.Length -ne $stable.Length -or $actual -ine $digest) { throw 'Different installer. Keep both.' }
    } finally { $candidate.Dispose() }
    Remove-Item -LiteralPath $Copy -ErrorAction Stop
    [pscustomobject]@{ Removed=$Copy; Kept=$Delivered; Sha256=$digest; Bytes=$stable.Length }
} finally { $stable.Dispose(); $hasher.Dispose() }
