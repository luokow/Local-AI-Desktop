[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$Receipt,
    [string]$Python
)

$ErrorActionPreference = 'Stop'

function Require([bool]$condition, [string]$message) {
    if (-not $condition) { throw $message }
}

function Property($object, [string]$name, [string]$context) {
    $value = $object.PSObject.Properties[$name]
    if ($null -eq $value) { throw "$context is missing $name." }
    return $value.Value
}

function RequireText($value, [string]$context) {
    Require (-not [string]::IsNullOrWhiteSpace([string]$value)) "$context is missing or empty."
}

$path = [IO.Path]::GetFullPath($Receipt)
Require (Test-Path -LiteralPath $path -PathType Leaf) "Workspace frame receipt is missing: $path"
$result = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
Require ($result.status -eq 'PASS') 'Workspace frame receipt is not PASS.'
$errorsProperty = $result.PSObject.Properties['errors']
Require ($null -ne $errorsProperty -and @($errorsProperty.Value).Count -eq 0) 'Workspace frame receipt reports errors.'
$statesProperty = $result.PSObject.Properties['states']
Require ($null -ne $statesProperty -and @($statesProperty.Value).Count -gt 0) 'Workspace frame receipt has no recorded states.'

$expectedStates = @('history', 'ordinary', 'narrow', 'wide', 'maximized', 'restored', 'dense-ordinary', 'dense-narrow', 'manual-ordinary', 'manual-narrow')
$byLabel = @{}
foreach ($state in @($result.states)) {
    $label = Property $state 'label' 'workspace state'
    RequireText $label 'workspace state label'
    Require (-not $byLabel.ContainsKey($label)) "Workspace frame receipt duplicates state $label."
    $byLabel[$label] = $state
}
foreach ($label in $expectedStates) {
    Require ($byLabel.ContainsKey($label)) "The full frame receipt skipped $label."
    if ($label -eq 'history') { continue }
    $statePages = Property $byLabel[$label] 'pages' "$label state"
    foreach ($mode in @('chat', 'video', 'hanhua')) {
        $page = Property $statePages $mode "$label pages"
        foreach ($part in @('composer', 'action', 'inner')) {
            Require ($null -ne (Property $page $part "$label $mode")) "$label $mode did not report $part."
        }
    }
}

$historyPages = Property $byLabel['history'] 'pages' 'history state'
foreach ($mode in @('chat', 'video', 'hanhua')) {
    $historyPage = Property $historyPages $mode 'history pages'
    Require ($null -ne (Property $historyPage 'records' "history $mode") -and @($historyPage.records).Count -gt 0) "History verification omitted records for $mode."
    RequireText (Property $historyPage 'newSelected' "history $mode") "History verification omitted a newly selected record for $mode"
    Require ($null -ne (Property $historyPage 'compactPicker' "history $mode")) "History verification omitted compact-picker evidence for $mode."
}

$ordinaryPages = Property $byLabel['ordinary'] 'pages' 'ordinary state'
$ordinaryHanhua = Property $ordinaryPages 'hanhua' 'ordinary pages'
Require ($null -ne (Property $ordinaryHanhua 'directoryPicker' 'ordinary hanhua')) 'Ordinary Han page omitted directory picker evidence.'

$editors = Property $byLabel['ordinary'] 'editorRoundTrip' 'ordinary state'
Require (-not [string]::IsNullOrWhiteSpace($editors.chat) -and -not [string]::IsNullOrWhiteSpace($editors.video)) 'Editable chat or video text did not survive a workspace round trip.'

$sync = Property $result 'heightSync' 'workspace frame receipt'
RequireText (Property $sync 'mechanism' 'shared-height receipt') 'Shared-height receipt resize mechanism'
$phases = Property $sync 'phases' 'shared-height receipt'

if (-not $Python) {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { $Python = & $py.Source -3 -c "import sys; print(sys.executable)" }
    if (-not $Python) { $Python = (& python.exe -c "import sys; print(sys.executable)") }
}
Require (Test-Path -LiteralPath $Python -PathType Leaf) 'Python 3 executable was not found. Supply -Python.'
& $Python (Join-Path $PSScriptRoot 'WorkspaceWindowProbe\verify_receipt.py') --receipt $path
if ($LASTEXITCODE -ne 0) { throw 'Workspace receipt geometry or directory evidence failed.' }

foreach ($manualPhase in @('chat-manual', 'video-manual', 'hanhua-manual')) {
    $phase = Property $phases $manualPhase 'shared-height phases'
    foreach ($routeName in @('growRoute', 'shrinkRoute')) {
        $route = Property $phase $routeName "shared-height $manualPhase"
        RequireText (Property $route 'route' "shared-height $manualPhase $routeName") "Shared-height $manualPhase $routeName"
    }
}
$largeGrow = Property (Property $phases 'chat-grown-160' 'shared-height phases') 'extraGrowRoute' 'shared-height chat-grown-160'
RequireText (Property $largeGrow 'route' 'shared-height chat-grown-160 extraGrowRoute') 'Shared-height large-grow route'

foreach ($manualPhase in @('chat-manual', 'video-manual', 'hanhua-manual', 'restart-manual')) {
    $saved = Property (Property $phases $manualPhase 'shared-height phases') 'savedLayout' "shared-height $manualPhase"
    Require ($null -ne $saved.ManualInputRatio) "$manualPhase did not persist the shared ratio."
    Require ($null -eq $saved.VideoInputRatio -and $null -eq $saved.HanhuaInputRatio) "$manualPhase wrote legacy per-page ratios."
}
foreach ($automaticPhase in @('restored-automatic', 'restart-automatic')) {
    $saved = Property (Property $phases $automaticPhase 'shared-height phases') 'savedLayout' "shared-height $automaticPhase"
    Require ($null -eq $saved.ManualInputRatio) "$automaticPhase retained a manual ratio."
}

Write-Output "PASS workspace-receipt $path"
