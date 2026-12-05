[CmdletBinding()]
param(
    [string]$AppName = 'QwenLocalChat.WinUI',
    [string]$Aumid = '7D1F07DC-0090-4570-868B-B0D5D40CFB40_1z32rh13vfry6!App',
    [switch]$LaunchIfNeeded,
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'

$EdgeTolerancePx = 4
$MaximumWorkspaceMinimumDip = 1400
$CompactRailDip = 60
$StandardRailDip = 188
$UltraWideRailDip = 220
$CompactRailThresholdDip = 760
$UltraWideRailThresholdDip = 1120
$RailWidthToleranceDip = 4
$LandingPreferredWidthDip = 720
$LandingMaximumWidthDip = 1040
$LandingWideInsetDip = 96

function Test-SharedMetricReference([string]$Reference, [string]$Expected) {
    return $Reference -eq $Expected
}

function Convert-ToDip([double]$Pixels, [int]$Dpi) {
    if ($Dpi -le 0) { throw "DPI must be positive. Actual=$Dpi" }
    return $Pixels * 96.0 / $Dpi
}

function Assert-NearlyEqual([double]$Expected, [double]$Actual, [double]$Tolerance, [string]$Description) {
    $delta = [Math]::Abs($Expected - $Actual)
    if ($delta -gt $Tolerance) {
        throw "$Description. Expected=$Expected Actual=$Actual Delta=$delta Tolerance=$Tolerance"
    }
}

function Get-ExpectedRailWidthDip([double]$WindowWidthDip) {
    if ($WindowWidthDip -lt $CompactRailThresholdDip) { return $CompactRailDip }
    if ($WindowWidthDip -ge $UltraWideRailThresholdDip) { return $UltraWideRailDip }
    return $StandardRailDip
}

function Assert-RailWidthDip([double]$WidthDip, [double]$WindowWidthDip) {
    $expected = Get-ExpectedRailWidthDip -WindowWidthDip $WindowWidthDip
    Assert-NearlyEqual -Expected $expected -Actual $WidthDip -Tolerance $RailWidthToleranceDip -Description "WorkspaceRail width does not match the $([math]::Round($WindowWidthDip, 1))-DIP viewport band"
    return $expected
}

function Get-ExpectedLandingWidthDip([double]$WorkspaceWidthDip) {
    if ($WorkspaceWidthDip -le 0) { throw 'Landing column requires a positive workspace width.' }
    if ($WorkspaceWidthDip -le $LandingPreferredWidthDip) { return $WorkspaceWidthDip }
    return [math]::Min($LandingMaximumWidthDip,
        [math]::Max($LandingPreferredWidthDip, $WorkspaceWidthDip - 2 * $LandingWideInsetDip))
}

function Assert-RecentStripBounds($Strip, $Workspace) {
    if ([double]$Strip.x -lt [double]$Workspace.x -or (Get-Right $Strip) -gt (Get-Right $Workspace)) {
        throw 'RecentChatStrip must remain inside WorkspaceLayoutHost.'
    }
}

function Assert-StatePageEdges([string]$State, [object[]]$Measurements) {
    $pages = @($Measurements | Where-Object { -not $_.IsLanding })
    if ($pages.Count -lt 2) { throw "$State requires at least two page measurements." }
    $reference = $pages[0]
    foreach ($measurement in $pages | Select-Object -Skip 1) {
        Assert-NearlyEqual -Expected ([double]$reference.LeadingPx) -Actual ([double]$measurement.LeadingPx) -Tolerance $EdgeTolerancePx -Description "$State leading edge differs between $($reference.Mode) and $($measurement.Mode)"
        Assert-NearlyEqual -Expected ([double]$reference.TrailingPx) -Actual ([double]$measurement.TrailingPx) -Tolerance $EdgeTolerancePx -Description "$State trailing edge differs between $($reference.Mode) and $($measurement.Mode)"
    }
}

function Assert-RestoredMatchesOrdinary([object[]]$Ordinary, [object[]]$Restored) {
    $ordinaryPages = @($Ordinary)
    $restoredPages = @($Restored)
    if ($ordinaryPages.Count -ne $restoredPages.Count) {
        throw "Restored page count differs from ordinary state. Ordinary=$($ordinaryPages.Count) Restored=$($restoredPages.Count)"
    }
    for ($index = 0; $index -lt $ordinaryPages.Count; $index++) {
        $ordinary = $ordinaryPages[$index]
        $restored = $restoredPages[$index]
        $page = ([string]$ordinary.Mode) -replace '^ordinary-', ''
        if (([string]$restored.Mode) -ne "restored-$page") {
            throw "Restored page order differs from ordinary state. Ordinary=$($ordinary.Mode) Restored=$($restored.Mode)"
        }
        Assert-NearlyEqual -Expected ([double]$ordinary.LeadingPx) -Actual ([double]$restored.LeadingPx) -Tolerance $EdgeTolerancePx -Description "$page restored leading edge differs from ordinary state"
        Assert-NearlyEqual -Expected ([double]$ordinary.TrailingPx) -Actual ([double]$restored.TrailingPx) -Tolerance $EdgeTolerancePx -Description "$page restored trailing edge differs from ordinary state"
        if ([bool]$ordinary.IsLanding -ne [bool]$restored.IsLanding) {
            throw "$page restored chat state differs from ordinary state."
        }
        if ($ordinary.IsLanding) {
            Assert-NearlyEqual -Expected ([double]$ordinary.CenterPx) -Actual ([double]$restored.CenterPx) -Tolerance $EdgeTolerancePx -Description "$page restored empty-chat center differs from ordinary state"
            Assert-NearlyEqual -Expected ([double]$ordinary.WidthDip) -Actual ([double]$restored.WidthDip) -Tolerance 8 -Description "$page restored empty-chat editor width differs from ordinary state"
        }
    }
}

function Assert-WorkspaceSelfTest {
    if (-not (Test-SharedMetricReference '{StaticResource WorkspaceCommandAreaHeight}' '{StaticResource WorkspaceCommandAreaHeight}')) {
        throw 'Shared command-area metric check rejected a shared reference.'
    }
    if (Test-SharedMetricReference '64' '{StaticResource WorkspaceCommandAreaHeight}') {
        throw 'Shared command-area metric check accepted the old per-page literal.'
    }
    if (Test-SharedMetricReference '32' '{StaticResource WindowCaptionHeight}') {
        throw 'Shared caption metric check accepted the old independent literal.'
    }
    $maximumWidth = Convert-ToDip -Pixels 2160 -Dpi 144
    if ($maximumWidth -lt $MaximumWorkspaceMinimumDip) {
        throw "Maximum workspace threshold rejected 1440 DIP. Actual=$maximumWidth"
    }
    $ordinaryWidth = Convert-ToDip -Pixels 1380 -Dpi 144
    if ($ordinaryWidth -ge $MaximumWorkspaceMinimumDip) {
        throw "Ordinary workspace threshold accepted a non-maximum layout. Actual=$ordinaryWidth"
    }
    Assert-NearlyEqual -Expected 133 -Actual 136 -Tolerance $EdgeTolerancePx -Description 'Shared leading edge check rejected an aligned surface'
    Assert-RailWidthDip -WidthDip 60 -WindowWidthDip 720 | Out-Null
    Assert-RailWidthDip -WidthDip 188 -WindowWidthDip 940 | Out-Null
    Assert-RailWidthDip -WidthDip 220 -WindowWidthDip 1440 | Out-Null
    Assert-NearlyEqual -Expected 720 -Actual (Get-ExpectedLandingWidthDip 800) -Tolerance 0.01 -Description 'Ordinary workspace must retain the compact landing column'
    Assert-NearlyEqual -Expected 808 -Actual (Get-ExpectedLandingWidthDip 1000) -Tolerance 0.01 -Description 'Wide workspace must expand the landing column after its side insets'
    Assert-NearlyEqual -Expected 1040 -Actual (Get-ExpectedLandingWidthDip 1440) -Tolerance 0.01 -Description 'Very wide workspace must stop at the readable landing cap'
    try {
        Assert-RailWidthDip -WidthDip 220 -WindowWidthDip 940 | Out-Null
        throw 'Standard-width rail accepted the ultra-wide 220-DIP value.'
    }
    catch [System.Management.Automation.RuntimeException] {
        if ($_.Exception.Message -eq 'Standard-width rail accepted the ultra-wide 220-DIP value.') { throw }
    }
    try {
        Assert-NearlyEqual -Expected 133 -Actual 145 -Tolerance $EdgeTolerancePx -Description 'Shared leading edge check accepted a misaligned surface'
        throw 'Shared leading edge check accepted a 12px mismatch.'
    }
    catch [System.Management.Automation.RuntimeException] {
        if ($_.Exception.Message -eq 'Shared leading edge check accepted a 12px mismatch.') { throw }
    }
    $ordinary = @(
        [pscustomobject]@{ Mode = 'ordinary-chat'; LeadingPx = 120; TrailingPx = 1040 },
        [pscustomobject]@{ Mode = 'ordinary-video'; LeadingPx = 120; TrailingPx = 1040 },
        [pscustomobject]@{ Mode = 'ordinary-hanhua'; LeadingPx = 120; TrailingPx = 1040 }
    )
    $restored = @(
        [pscustomobject]@{ Mode = 'restored-chat'; LeadingPx = 120; TrailingPx = 1040 },
        [pscustomobject]@{ Mode = 'restored-video'; LeadingPx = 120; TrailingPx = 1040 },
        [pscustomobject]@{ Mode = 'restored-hanhua'; LeadingPx = 120; TrailingPx = 1040 }
    )
    Assert-StatePageEdges -State 'ordinary' -Measurements $ordinary
    Assert-RestoredMatchesOrdinary -Ordinary $ordinary -Restored $restored
    $misalignedRestored = @(
        [pscustomobject]@{ Mode = 'restored-chat'; LeadingPx = 120; TrailingPx = 1040 },
        [pscustomobject]@{ Mode = 'restored-video'; LeadingPx = 126; TrailingPx = 1040 },
        [pscustomobject]@{ Mode = 'restored-hanhua'; LeadingPx = 120; TrailingPx = 1040 }
    )
    try {
        Assert-RestoredMatchesOrdinary -Ordinary $ordinary -Restored $misalignedRestored
        throw 'Restored comparison accepted a six-pixel leading-edge mismatch.'
    }
    catch [System.Management.Automation.RuntimeException] {
        if ($_.Exception.Message -eq 'Restored comparison accepted a six-pixel leading-edge mismatch.') { throw }
    }
    Write-Output 'PASS workspace-layout-self-test'
}

if ($SelfTest) {
    Assert-WorkspaceSelfTest
    return
}

Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class WorkspaceLayoutNative {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int command);
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr hWnd, out RECT rect);
}
"@

function Invoke-WinAppJson {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    $output = & winapp @Arguments
    if ($LASTEXITCODE -ne 0) { throw "winapp $($Arguments -join ' ') failed ($LASTEXITCODE): $output" }
    return ($output | ConvertFrom-Json)
}

function Get-MainWindow {
    $windows = Invoke-WinAppJson -Arguments @('ui', 'list-windows', '-a', $AppName, '--json')
    return @($windows | Where-Object {
        $_.title -eq 'Local AI' -and $_.className -eq 'WinUIDesktopWin32WindowClass'
    }) | Select-Object -First 1
}

if (-not (Get-Process -Name $AppName -ErrorAction SilentlyContinue)) {
    if (-not $LaunchIfNeeded) {
        throw 'Local AI is not running. Launch the registered AppX or pass -LaunchIfNeeded.'
    }
    Start-Process explorer.exe -ArgumentList "shell:AppsFolder\$Aumid"
    $deadline = [DateTime]::UtcNow.AddSeconds(12)
    do {
        Start-Sleep -Milliseconds 50
        $main = Get-MainWindow
    } while ($null -eq $main -and [DateTime]::UtcNow -lt $deadline)
    if ($null -eq $main) { throw 'Registered Local AI AppX did not expose its main window.' }
}

$main = Get-MainWindow
if ($null -eq $main) { throw 'Main Local AI window was not found.' }
$hwnd = [string]$main.hwnd
$hwndPtr = [IntPtr]::new([int64]$main.hwnd)
$process = Get-Process -Id ([int]$main.processId) -ErrorAction Stop
$wasMinimized = [WorkspaceLayoutNative]::IsIconic($hwndPtr)
$wasMaximized = [WorkspaceLayoutNative]::IsZoomed($hwndPtr)

function Wait-ForWindowState([bool]$Maximized) {
    $deadline = [DateTime]::UtcNow.AddSeconds(6)
    do {
        if ([WorkspaceLayoutNative]::IsZoomed($hwndPtr) -eq $Maximized) { return }
        Start-Sleep -Milliseconds 50
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Window maximized state did not become $Maximized."
}

function Get-Element([string]$AutomationId, [switch]$AllowOffscreen) {
    $found = Invoke-WinAppJson -Arguments @('ui', 'search', $AutomationId, '-w', $hwnd, '--json')
    $match = @($found.matches | Where-Object {
        $_.automationId -eq $AutomationId -and $_.width -gt 0 -and $_.height -gt 0 -and
        ($AllowOffscreen -or -not $_.isOffscreen)
    }) | Select-Object -First 1
    if ($null -eq $match) { throw "Visible UIA element was not found: $AutomationId" }
    return $match
}

function Find-VisibleElement([string]$AutomationId) {
    $found = Invoke-WinAppJson -Arguments @('ui', 'search', $AutomationId, '-w', $hwnd, '--json')
    return @($found.matches | Where-Object {
        $_.automationId -eq $AutomationId -and $_.width -gt 0 -and $_.height -gt 0 -and -not $_.isOffscreen
    }) | Select-Object -First 1
}

function Wait-ForElement([string]$AutomationId) {
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        try { return Get-Element $AutomationId } catch { Start-Sleep -Milliseconds 50 }
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Timed out waiting for visible UIA element: $AutomationId"
}

function Get-Right($Element) { return [double]$Element.x + [double]$Element.width }

function Wait-ForLayoutSettled([string[]]$AutomationIds) {
    $deadline = [DateTime]::UtcNow.AddSeconds(3)
    $previous = $null
    do {
        try {
            $elements = @($AutomationIds | ForEach-Object { Get-Element $_ })
            $snapshot = ($elements | ForEach-Object {
                "$($_.automationId):$([int]$_.x),$([int]$_.y),$([int]$_.width),$([int]$_.height)"
            }) -join ';'
            if ($snapshot -eq $previous) { return }
            $previous = $snapshot
        }
        catch {
            $previous = $null
        }
        Start-Sleep -Milliseconds 50
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Timed out waiting for layout to settle: $($AutomationIds -join ', ')"
}

function Assert-WorkspaceRail([int]$Dpi) {
    $rail = Get-Element 'WorkspaceRail'
    $modeSelector = Get-Element 'ModeSelector'
    $modeSelectorType = Invoke-WinAppJson -Arguments @('ui', 'get-property', 'ModeSelector', '-w', $hwnd, '--property', 'ControlType', '--json')
    $controlType = [string]$modeSelectorType.properties.ControlType
    if ($controlType -notmatch 'List|50008') {
        throw "ModeSelector must expose the List UIA control type. Actual=$controlType"
    }
    $railWidthDip = Convert-ToDip -Pixels ([double]$rail.width) -Dpi $Dpi
    $clientWidthDip = Get-ClientWidthDip -Dpi $Dpi
    $expectedRailWidthDip = Assert-RailWidthDip -WidthDip $railWidthDip -WindowWidthDip $clientWidthDip
    $compact = $expectedRailWidthDip -eq $CompactRailDip

    foreach ($id in @('ChatModeItem', 'VideoModeItem', 'HanhuaModeItem')) {
        Get-Element $id | Out-Null
    }

    $recentStrip = Find-VisibleElement 'RecentChatStrip'
    if ($compact) {
        if ($null -ne $recentStrip) {
            Assert-RecentStripBounds -Strip $recentStrip -Workspace (Get-Element 'WorkspaceLayoutHost')
            Get-Element 'ResumeRecentChat' | Out-Null
        }
    }
    elseif ($null -ne $recentStrip) {
        throw 'RecentChatStrip must be hidden while WorkspaceRail is in its wide layout.'
    }

    return [pscustomobject]@{
        RailWidthDip = [math]::Round($railWidthDip, 1)
        ClientWidthDip = [math]::Round($clientWidthDip, 1)
        ExpectedRailWidthDip = $expectedRailWidthDip
        IsCompact = $compact
        ModeSelector = $modeSelector.automationId
        ModeSelectorControlType = $controlType
        RecentChatStripVisible = $null -ne $recentStrip
    }
}

function Get-SelectedMode($Modes) {
    foreach ($mode in $Modes) {
        $selection = Invoke-WinAppJson -Arguments @('ui', 'get-property', $mode.Item, '-w', $hwnd, '--property', 'IsSelected', '--json')
        if ([string]$selection.properties.IsSelected -eq 'True') { return $mode }
    }
    throw 'No selected Local AI workspace mode was reported by UI Automation.'
}

function Assert-WorkspaceIsUnobscured {
    $close = Invoke-WinAppJson -Arguments @('ui', 'get-property', 'CloseSettingsButton', '-w', $hwnd, '--property', 'IsEnabled', '--json')
    if ([string]$close.properties.IsEnabled -eq 'True') {
        throw 'The settings overlay is open. Close it before measuring workspace geometry so hidden background content is not mistaken for the active page.'
    }
}

function Get-MaximumWorkspaceWidthDip([int]$Dpi) {
    $client = [WorkspaceLayoutNative+RECT]::new()
    if (-not [WorkspaceLayoutNative]::GetClientRect($hwndPtr, [ref]$client)) {
        throw 'GetClientRect failed for the Local AI window.'
    }
    $clientWidthDip = Convert-ToDip -Pixels ($client.Right - $client.Left) -Dpi $Dpi
    return [math]::Min(1440.0, $clientWidthDip - 48.0)
}

function Get-ClientWidthDip([int]$Dpi) {
    $client = [WorkspaceLayoutNative+RECT]::new()
    if (-not [WorkspaceLayoutNative]::GetClientRect($hwndPtr, [ref]$client)) {
        throw 'GetClientRect failed for the Local AI window.'
    }
    return Convert-ToDip -Pixels ($client.Right - $client.Left) -Dpi $Dpi
}

function Assert-SharedEdges([string]$Mode, [string[]]$SurfaceIds, [int]$Dpi) {
    $surfaces = @($SurfaceIds | ForEach-Object { Get-Element $_ })
    $reference = $surfaces[0]
    foreach ($surface in $surfaces | Select-Object -Skip 1) {
        Assert-NearlyEqual -Expected ([double]$reference.x) -Actual ([double]$surface.x) -Tolerance $EdgeTolerancePx -Description "$Mode surface $($surface.automationId) leading edge differs from $($reference.automationId)"
        Assert-NearlyEqual -Expected (Get-Right $reference) -Actual (Get-Right $surface) -Tolerance $EdgeTolerancePx -Description "$Mode surface $($surface.automationId) trailing edge differs from $($reference.automationId)"
    }
    $widthDip = Convert-ToDip -Pixels ([double]$reference.width) -Dpi $Dpi
    return [pscustomobject]@{
        Mode = $Mode
        IsLanding = $false
        LeadingPx = [int]$reference.x
        TrailingPx = [int](Get-Right $reference)
        CenterPx = $null
        WidthDip = [math]::Round($widthDip, 1)
    }
}

function Assert-EmptyChatLanding([string]$Mode, [int]$Dpi) {
    $landingTitle = Get-Element 'ChatEmptyState'
    $composer = Get-Element 'ChatComposerSurface'
    $input = Get-Element 'MessageInput'
    $workspace = Get-Element 'WorkspaceLayoutHost'
    if ($null -ne (Find-VisibleElement 'ChatInputResizeBar')) {
        throw 'Automatic empty-chat layout must hide the chat resize bar.'
    }
    $composerWidthDip = Convert-ToDip -Pixels ([double]$composer.width) -Dpi $Dpi
    $workspaceWidthDip = Convert-ToDip -Pixels ([double]$workspace.width) -Dpi $Dpi
    $expectedLandingWidth = Get-ExpectedLandingWidthDip $workspaceWidthDip
    Assert-NearlyEqual -Expected $expectedLandingWidth -Actual $composerWidthDip -Tolerance 8 -Description 'Empty-chat editor must use the responsive shared landing column'
    $composerCenter = [double]$composer.x + [double]$composer.width / 2
    $workspaceCenter = [double]$workspace.x + [double]$workspace.width / 2
    $inputCenter = [double]$input.x + [double]$input.width / 2
    Assert-NearlyEqual -Expected $workspaceCenter -Actual $composerCenter -Tolerance $EdgeTolerancePx -Description 'Empty-chat editor must remain centered in the shared workspace'
    Assert-NearlyEqual -Expected $composerCenter -Actual $inputCenter -Tolerance $EdgeTolerancePx -Description 'Real MessageInput must share the empty-chat editor column'
    if ([double]$landingTitle.x -lt [double]$composer.x -or (Get-Right $landingTitle) -gt (Get-Right $composer)) {
        throw 'The empty-chat title must remain inside the centered editor column.'
    }
    $recent = Find-VisibleElement 'ResumeRecentChat'
    if ($null -ne $recent -and ([double]$recent.x -lt [double]$composer.x -or (Get-Right $recent) -gt (Get-Right $composer))) {
        throw 'Recent-chat continuation must remain inside the centered empty-chat editor column.'
    }
    return [pscustomobject]@{
        Mode = $Mode
        IsLanding = $true
        LeadingPx = [int]$composer.x
        TrailingPx = [int](Get-Right $composer)
        CenterPx = [math]::Round($composerCenter, 1)
        WidthDip = [math]::Round($composerWidthDip, 1)
    }
}

function Assert-EmptyTaskLanding([string]$Mode, [string]$TitleId, [string]$ComposerId, [string]$InputId, [int]$Dpi) {
    $title = Get-Element $TitleId
    $composer = Get-Element $ComposerId
    $input = Get-Element $InputId
    $workspace = Get-Element 'WorkspaceLayoutHost'
    $composerWidthDip = Convert-ToDip -Pixels ([double]$composer.width) -Dpi $Dpi
    $workspaceWidthDip = Convert-ToDip -Pixels ([double]$workspace.width) -Dpi $Dpi
    $expectedLandingWidth = Get-ExpectedLandingWidthDip $workspaceWidthDip
    Assert-NearlyEqual -Expected $expectedLandingWidth -Actual $composerWidthDip -Tolerance 8 -Description "$Mode empty-task editor must use the responsive shared landing column"
    $composerCenter = [double]$composer.x + [double]$composer.width / 2
    $workspaceCenter = [double]$workspace.x + [double]$workspace.width / 2
    Assert-NearlyEqual -Expected $workspaceCenter -Actual $composerCenter -Tolerance $EdgeTolerancePx -Description "$Mode empty-task editor must remain centered in the workspace"
    if ([double]$title.x -lt [double]$composer.x -or (Get-Right $title) -gt (Get-Right $composer)) {
        throw "$Mode empty-task title must remain inside the responsive shared landing column."
    }
    return [pscustomobject]@{
        Mode = $Mode; IsLanding = $true; LeadingPx = [int]$composer.x; TrailingPx = [int](Get-Right $composer)
        CenterPx = [math]::Round($composerCenter, 1); WidthDip = [math]::Round($composerWidthDip, 1)
    }
}

function Assert-ChatGeometry([string]$Mode, [string[]]$SurfaceIds, [int]$Dpi) {
    if ($null -ne (Find-VisibleElement 'ChatEmptyState')) {
        return Assert-EmptyChatLanding -Mode $Mode -Dpi $Dpi
    }
    return Assert-SharedEdges -Mode $Mode -SurfaceIds $SurfaceIds -Dpi $Dpi
}

$modes = @(
    [pscustomobject]@{
        Item = 'ChatModeItem'
        Ready = 'ChatTaskStatusSurface'
        Surfaces = @('WorkspaceModeToolbar', 'ChatTaskStatusSurface', 'TranscriptShell', 'ChatComposerSurface', 'ChatCommandSurface')
        Name = 'chat'
    },
    [pscustomobject]@{
        Item = 'VideoModeItem'
        Ready = 'VideoTaskStatusSurface'
        Surfaces = @('WorkspaceModeToolbar', 'VideoTaskStatusSurface', 'VideoPreviewSurface', 'VideoComposerSurface', 'VideoCommandSurface')
        Name = 'video'
        LandingTitle = 'VideoEmptyStateHost'
        LandingComposer = 'VideoComposerSurface'
        LandingInput = 'VideoPromptInput'
    },
    [pscustomobject]@{
        Item = 'HanhuaModeItem'
        Ready = 'HanhuaTaskStatusSurface'
        Surfaces = @('WorkspaceModeToolbar', 'HanhuaTaskStatusSurface', 'HanhuaPrimarySurface', 'HanhuaComposerSurface', 'HanhuaCommandSurface')
        Name = 'hanhua'
        LandingTitle = 'HanhuaEmptyState'
        LandingComposer = 'HanhuaComposerSurface'
        LandingInput = 'HanhuaPickFolderSurface'
    }
)

function Select-Mode($Mode) {
    Invoke-WinAppJson -Arguments @('ui', 'invoke', $Mode.Item, '-w', $hwnd, '--json') | Out-Null
    Wait-ForElement $Mode.Ready | Out-Null
    Wait-ForLayoutSettled -AutomationIds @('WorkspaceRail', 'WorkspaceLayoutHost', $Mode.Ready)
}

$dpi = [int][WorkspaceLayoutNative]::GetDpiForWindow($hwndPtr)
if ($dpi -le 0) { throw "GetDpiForWindow returned $dpi." }
Assert-WorkspaceIsUnobscured
$initialMode = Get-SelectedMode $modes

try {
    if ($wasMinimized) { [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null }
    if ($wasMaximized) { [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null }
    Wait-ForWindowState $false
    Wait-ForLayoutSettled -AutomationIds @('WorkspaceRail', 'WorkspaceLayoutHost')

    $ordinary = @()
    foreach ($mode in $modes) {
        Select-Mode $mode
        $ordinary += if ($mode.Name -eq 'chat') { Assert-ChatGeometry -Mode "ordinary-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi } elseif ($mode.LandingTitle -and $null -ne (Find-VisibleElement $mode.LandingTitle)) { Assert-EmptyTaskLanding -Mode "ordinary-$($mode.Name)" -TitleId $mode.LandingTitle -ComposerId $mode.LandingComposer -InputId $mode.LandingInput -Dpi $dpi } else { Assert-SharedEdges -Mode "ordinary-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi }
    }
    Assert-StatePageEdges -State 'ordinary' -Measurements $ordinary
    $ordinaryRail = Assert-WorkspaceRail -Dpi $dpi

    [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 3) | Out-Null
    Wait-ForWindowState $true
    Wait-ForLayoutSettled -AutomationIds @('WorkspaceRail', 'WorkspaceLayoutHost')
    $expectedMaximumDip = Get-MaximumWorkspaceWidthDip -Dpi $dpi
    if ($expectedMaximumDip -le 0) { throw "The maximized client width leaves no workspace. ExpectedDip=$expectedMaximumDip" }
    $maximum = @()
    foreach ($mode in $modes) {
        Select-Mode $mode
        $state = if ($mode.Name -eq 'chat') { Assert-ChatGeometry -Mode "maximum-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi } elseif ($mode.LandingTitle -and $null -ne (Find-VisibleElement $mode.LandingTitle)) { Assert-EmptyTaskLanding -Mode "maximum-$($mode.Name)" -TitleId $mode.LandingTitle -ComposerId $mode.LandingComposer -InputId $mode.LandingInput -Dpi $dpi } else { Assert-SharedEdges -Mode "maximum-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi }
        if (-not $state.IsLanding) {
            Assert-NearlyEqual -Expected $expectedMaximumDip -Actual $state.WidthDip -Tolerance 8 -Description "Maximum $($mode.Name) workspace width differs from the client-width budget"
        }
        $maximum += $state
    }
    Assert-StatePageEdges -State 'maximum' -Measurements $maximum
    $maximumRail = Assert-WorkspaceRail -Dpi $dpi

    [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null
    Wait-ForWindowState $false
    Wait-ForLayoutSettled -AutomationIds @('WorkspaceRail', 'WorkspaceLayoutHost')
    $restored = @()
    foreach ($mode in $modes) {
        Select-Mode $mode
        $restored += if ($mode.Name -eq 'chat') { Assert-ChatGeometry -Mode "restored-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi } elseif ($mode.LandingTitle -and $null -ne (Find-VisibleElement $mode.LandingTitle)) { Assert-EmptyTaskLanding -Mode "restored-$($mode.Name)" -TitleId $mode.LandingTitle -ComposerId $mode.LandingComposer -InputId $mode.LandingInput -Dpi $dpi } else { Assert-SharedEdges -Mode "restored-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi }
    }
    Assert-StatePageEdges -State 'restored' -Measurements $restored
    Assert-RestoredMatchesOrdinary -Ordinary $ordinary -Restored $restored
    $restoredRail = Assert-WorkspaceRail -Dpi $dpi

    [pscustomobject]@{
        Result = 'PASS'
        ProcessId = $process.Id
        ExecutablePath = $process.Path
        Hwnd = $hwnd
        Dpi = $dpi
        ExpectedMaximumWorkspaceDip = [math]::Round($expectedMaximumDip, 1)
        WidthCapCoverage = if ($expectedMaximumDip -gt 1040) { 'covered' } else { 'not-covered: maximized client width does not cross 1040 DIP' }
        Rails = [pscustomobject]@{
            Ordinary = $ordinaryRail
            Maximum = $maximumRail
            Restored = $restoredRail
        }
        Ordinary = $ordinary
        Maximum = $maximum
        Restored = $restored
    } | ConvertTo-Json -Depth 5
}
finally {
    try { Select-Mode $initialMode } catch { Write-Warning "Could not restore the initial workspace mode: $($_.Exception.Message)" }
    if ($wasMinimized) {
        [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 6) | Out-Null
    }
    elseif ($wasMaximized) {
        [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 3) | Out-Null
    }
    else {
        [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null
    }
}
