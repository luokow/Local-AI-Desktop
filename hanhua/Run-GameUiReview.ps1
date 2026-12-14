[CmdletBinding()]
param(
    [Parameter(Mandatory, Position=0)] [string]$Source,
    [Parameter(Position=1)] [string]$Output,
    [ValidateSet('events','all','ui')] [string]$Scope='all',
    [string]$PythonExe='D:/grok/tools/manga-image-translator/.venv/Scripts/python.exe',
    [string]$Library=(Join-Path $env:LOCALAPPDATA 'LocalAI-UIReview/rapidocr-3.10.1'),
    [string]$Server=(Join-Path $env:LOCALAPPDATA 'Programs/Local AI/Resources/llama/llama-server.exe'),
    [string]$Model='D:/codex/experiments/memos-local-codex/models/sakura-galtransl-7b-v3.7/Sakura-Galtransl-7B-v3.7.gguf',
    [int]$Port=0,
    [string]$Glossary,
    [string]$Actors,
    [string]$TargetActors,
    [switch]$DetectOnly
)
$ErrorActionPreference='Stop'
if (-not $Output) {
    $Output=Join-Path $env:LOCALAPPDATA ("LocalAI-UIReview/results/" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
}
if (-not (Test-Path -LiteralPath (Join-Path $Library 'rapidocr/__init__.py'))) {
    throw 'RapidOCR runtime not found. See the game UI review section in README.md.'
}
$arguments=@('-B','-X','utf8',(Join-Path $PSScriptRoot 'tools/game_ui_review.py'),$Source,$Output,'--scope',$Scope)
if ($DetectOnly){ $arguments+='--detect-only' }
elseif ($Port){ $arguments+=@('--port',$Port) }
else { $arguments+=@('--server',$Server,'--model',$Model) }
if ($Glossary){ $arguments+=@('--glossary',$Glossary) }
if ($Actors){ $arguments+=@('--actors',$Actors) }
if ($TargetActors){ $arguments+=@('--target-actors',$TargetActors) }
$oldPath=$env:PYTHONPATH
try {
    $env:PYTHONPATH=$Library
    & $PythonExe @arguments
    $code=$LASTEXITCODE
} finally {
    $env:PYTHONPATH=$oldPath
}
if ($code -ne 0){ throw "Review returned $code. Inspect $Output for diagnostics." }
Write-Output (Join-Path $Output 'index.html')
