[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$ComfyUiRoot,

    [switch]$Check
)

$ErrorActionPreference = 'Stop'
$baseCommit = 'fe4195f7f4275f2626cbafc703acc3ddde1e5490'
$patch = Join-Path $PSScriptRoot 'fe4195f7-local-ai.patch'
$h3Source = Join-Path $PSScriptRoot 'local_ai_h3_checkpoint\__init__.py'
$root = (Get-Item -LiteralPath $ComfyUiRoot).FullName
$gitRoot = git -C $root rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0 -or [IO.Path]::GetFullPath($gitRoot) -ne $root) {
    throw 'Specify the root of the ComfyUI Git checkout.'
}
$commit = git -C $root rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $commit -ne $baseCommit) {
    throw "The Local AI patch requires ComfyUI commit $baseCommit. Found $commit."
}

function Test-PatchApplied {
    git -C $root apply --reverse --check -- $patch
    return ($LASTEXITCODE -eq 0)
}

function Test-H3NodeInstalled {
    $target = Join-Path $root 'custom_nodes\local_ai_h3_checkpoint\__init__.py'
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { return $false }
    return (Get-FileHash -LiteralPath $h3Source -Algorithm SHA256).Hash -eq
        (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
}

function Install-H3Node {
    if (-not (Test-Path -LiteralPath $h3Source -PathType Leaf)) {
        throw "The H3 checkpoint node source is missing: $h3Source"
    }
    $targetDirectory = Join-Path $root 'custom_nodes\local_ai_h3_checkpoint'
    $target = Join-Path $targetDirectory '__init__.py'
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        if (-not (Test-H3NodeInstalled)) {
            throw "Refusing to overwrite a different local_ai_h3_checkpoint node: $target"
        }
        Write-Output 'The Local AI H3 checkpoint node is already installed.'
        return
    }
    if ((Test-Path -LiteralPath $targetDirectory) -and
        (Get-ChildItem -LiteralPath $targetDirectory -Force | Where-Object { $_.Name -ne '__pycache__' })) {
        throw "Refusing to install into a non-empty third-party node directory: $targetDirectory"
    }
    New-Item -ItemType Directory -Path $targetDirectory -Force | Out-Null
    Copy-Item -LiteralPath $h3Source -Destination $target -ErrorAction Stop
    if (-not (Test-H3NodeInstalled)) { throw 'The H3 checkpoint node copy could not be verified.' }
    Write-Output 'Installed the Local AI H3 checkpoint node.'
}

if ($Check) {
    if (-not (Test-PatchApplied)) { throw 'The expected Local AI patch could not be verified.' }
    if (-not (Test-H3NodeInstalled)) { throw 'The expected Local AI H3 checkpoint node could not be verified.' }
    Write-Output 'The Local AI ComfyUI patch and H3 checkpoint node are installed.'
    return
}

if (Test-PatchApplied) {
    Write-Output 'The Local AI ComfyUI patch is already applied.'
} else {
    git -C $root apply --check --whitespace=error -- $patch
    if ($LASTEXITCODE -ne 0) { throw 'The patch cannot be applied. Inspect local changes or use -Check to verify an existing patch.' }
    git -C $root apply --whitespace=error -- $patch
    if ($LASTEXITCODE -ne 0) { throw 'ComfyUI patch application failed.' }
    Write-Output 'Applied the Local AI ComfyUI patch.'
}
Install-H3Node
