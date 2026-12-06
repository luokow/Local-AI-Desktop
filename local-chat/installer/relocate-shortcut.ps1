[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ShortcutPath,
    [Parameter(Mandatory)][string]$PreviousDirectory,
    [Parameter(Mandatory)][string]$NewDirectory,
    [Parameter(Mandatory)][string]$ProgramName
)
$ErrorActionPreference = 'Stop'
$folder = (New-Object -ComObject Shell.Application).NameSpace((Split-Path $ShortcutPath))
$link = $folder.ParseName((Split-Path $ShortcutPath -Leaf)).GetLink
$previousProgram = Join-Path $PreviousDirectory $ProgramName
if ([IO.Path]::GetFullPath($link.Path) -ine [IO.Path]::GetFullPath($previousProgram)) { exit 10 }

# Read all original fields before assigning a new target. Preserve a custom
# working directory, icon index, arguments, and description on this same link.
$workingDirectory = $link.WorkingDirectory
$iconPath = ''
$iconIndex = $link.GetIconLocation([ref]$iconPath)
$newProgram = Join-Path $NewDirectory $ProgramName
$link.Path = $newProgram
if ($workingDirectory -ieq $PreviousDirectory) { $link.WorkingDirectory = $NewDirectory }
if ($iconPath -ieq $previousProgram) {
    $link.SetIconLocation($newProgram, $iconIndex)
} elseif ($iconPath -ieq (Join-Path $PreviousDirectory 'Assets\AppIcon.ico')) {
    $link.SetIconLocation((Join-Path $NewDirectory 'Assets\AppIcon.ico'), $iconIndex)
}
$link.Save()
