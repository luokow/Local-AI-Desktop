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

function Assert-StatePageEdges([string]$State, [object[]]$Measurements) {
    $pages = @($Measurements)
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
    }
}

function Assert-WorkspaceSelfTest {
    $maximumWidth = Convert-ToDip -Pixels 2160 -Dpi 144
    if ($maximumWidth -lt $MaximumWorkspaceMinimumDip) {
        throw "Maximum workspace threshold rejected 1440 DIP. Actual=$maximumWidth"
    }
    $ordinaryWidth = Convert-ToDip -Pixels 1380 -Dpi 144
    if ($ordinaryWidth -ge $MaximumWorkspaceMinimumDip) {
        throw "Ordinary workspace threshold accepted a non-maximum layout. Actual=$ordinaryWidth"
    }
    Assert-NearlyEqual -Expected 133 -Actual 136 -Tolerance $EdgeTolerancePx -Description 'Shared leading edge check rejected an aligned surface'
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
        Start-Sleep -Milliseconds 150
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
        Start-Sleep -Milliseconds 100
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

function Wait-ForElement([string]$AutomationId) {
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        try { return Get-Element $AutomationId } catch { Start-Sleep -Milliseconds 100 }
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Timed out waiting for visible UIA element: $AutomationId"
}

function Get-Right($Element) { return [double]$Element.x + [double]$Element.width }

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
        LeadingPx = [int]$reference.x
        TrailingPx = [int](Get-Right $reference)
        WidthDip = [math]::Round($widthDip, 1)
    }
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
    },
    [pscustomobject]@{
        Item = 'HanhuaModeItem'
        Ready = 'HanhuaTaskStatusSurface'
        Surfaces = @('WorkspaceModeToolbar', 'HanhuaTaskStatusSurface', 'HanhuaPrimarySurface', 'HanhuaComposerSurface', 'HanhuaCommandSurface')
        Name = 'hanhua'
    }
)

function Select-Mode($Mode) {
    Invoke-WinAppJson -Arguments @('ui', 'invoke', $Mode.Item, '-w', $hwnd, '--json') | Out-Null
    Wait-ForElement $Mode.Ready | Out-Null
}

$dpi = [int][WorkspaceLayoutNative]::GetDpiForWindow($hwndPtr)
if ($dpi -le 0) { throw "GetDpiForWindow returned $dpi." }
Assert-WorkspaceIsUnobscured
$initialMode = Get-SelectedMode $modes

try {
    if ($wasMinimized) { [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null }
    if ($wasMaximized) { [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null }
    Wait-ForWindowState $false

    $ordinary = @()
    foreach ($mode in $modes) {
        Select-Mode $mode
        $ordinary += Assert-SharedEdges -Mode "ordinary-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi
    }
    Assert-StatePageEdges -State 'ordinary' -Measurements $ordinary

    [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 3) | Out-Null
    Wait-ForWindowState $true
    $expectedMaximumDip = Get-MaximumWorkspaceWidthDip -Dpi $dpi
    if ($expectedMaximumDip -le 0) { throw "The maximized client width leaves no workspace. ExpectedDip=$expectedMaximumDip" }
    $maximum = @()
    foreach ($mode in $modes) {
        Select-Mode $mode
        $state = Assert-SharedEdges -Mode "maximum-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi
        Assert-NearlyEqual -Expected $expectedMaximumDip -Actual $state.WidthDip -Tolerance 8 -Description "Maximum $($mode.Name) workspace width differs from the client-width budget"
        $maximum += $state
    }
    Assert-StatePageEdges -State 'maximum' -Measurements $maximum

    [WorkspaceLayoutNative]::ShowWindow($hwndPtr, 9) | Out-Null
    Wait-ForWindowState $false
    $restored = @()
    foreach ($mode in $modes) {
        Select-Mode $mode
        $restored += Assert-SharedEdges -Mode "restored-$($mode.Name)" -SurfaceIds $mode.Surfaces -Dpi $dpi
    }
    Assert-StatePageEdges -State 'restored' -Measurements $restored
    Assert-RestoredMatchesOrdinary -Ordinary $ordinary -Restored $restored

    [pscustomobject]@{
        Result = 'PASS'
        ProcessId = $process.Id
        ExecutablePath = $process.Path
        Hwnd = $hwnd
        Dpi = $dpi
        ExpectedMaximumWorkspaceDip = [math]::Round($expectedMaximumDip, 1)
        WidthCapCoverage = if ($expectedMaximumDip -gt 1040) { 'covered' } else { 'not-covered: maximized client width does not cross 1040 DIP' }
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
