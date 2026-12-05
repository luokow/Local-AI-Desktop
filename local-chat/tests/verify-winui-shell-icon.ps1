[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Target,
    # 0 means 70% of the actual HICON dimensions. This avoids applying a
    # 24px floor to a legitimate 16px taskbar icon.
    [int]$MinimumOpaquePixels = 0,
    [int]$ProcessId,
    [long]$WindowHandle,
    [string]$ShortcutPath,
    [string]$CanonicalIconPath
)

$ErrorActionPreference = 'Stop'
$Target = [IO.Path]::GetFullPath($Target)
if (!(Test-Path -LiteralPath $Target -PathType Leaf)) { throw "Icon target is missing: $Target" }
if (!$CanonicalIconPath) { $CanonicalIconPath = Join-Path (Split-Path -Parent $Target) 'Assets\AppIcon.ico' }
$CanonicalIconPath = [IO.Path]::GetFullPath($CanonicalIconPath)
if (!(Test-Path -LiteralPath $CanonicalIconPath -PathType Leaf)) { throw "Canonical Local AI icon is missing: $CanonicalIconPath" }

Add-Type -AssemblyName System.Drawing
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class LocalAiShellIcon {
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Auto)] public struct SHFILEINFO {
    public IntPtr hIcon; public IntPtr iIcon; public uint dwAttributes;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=260)] public string szDisplayName;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst=80)] public string szTypeName;
  }
  [DllImport("shell32.dll", CharSet=CharSet.Auto)] public static extern IntPtr SHGetFileInfo(
    string path, uint attributes, out SHFILEINFO info, uint cbFileInfo, uint flags);
  [DllImport("user32.dll", CharSet=CharSet.Auto)] public static extern IntPtr SendMessage(
    IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
  [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern int GetSystemMetricsForDpi(int index, uint dpi);
  [DllImport("user32.dll", CharSet=CharSet.Unicode, SetLastError=true)] public static extern IntPtr LoadImageW(
    IntPtr instance, string name, uint type, int width, int height, uint flags);
  [DllImport("user32.dll")] [return: MarshalAs(UnmanagedType.Bool)] public static extern bool DestroyIcon(IntPtr hIcon);
}
'@

$SHGFI_ICON = 0x100
$SHGFI_LARGEICON = 0x0
$WM_GETICON = 0x7F
$ICON_SMALL = 0
$ICON_BIG = 1
$IMAGE_ICON = 1
$LR_LOADFROMFILE = 0x0010

function Get-IconBounds([IntPtr]$Handle, [bool]$DestroyHandle) {
    if ($Handle -eq [IntPtr]::Zero) { throw 'Expected a non-empty HICON.' }
    $icon = $null
    $bitmap = $null
    try {
        $icon = [Drawing.Icon]::FromHandle($Handle)
        $bitmap = $icon.ToBitmap()
    $left = $bitmap.Width; $top = $bitmap.Height; $right = -1; $bottom = -1
        $pixelBytes = New-Object Collections.Generic.List[byte]
        for ($y = 0; $y -lt $bitmap.Height; $y++) { for ($x = 0; $x -lt $bitmap.Width; $x++) {
            $pixel = $bitmap.GetPixel($x, $y)
            $pixelBytes.Add($pixel.A); $pixelBytes.Add($pixel.R); $pixelBytes.Add($pixel.G); $pixelBytes.Add($pixel.B)
            if ($pixel.A -gt 0) { $left = [Math]::Min($left, $x); $top = [Math]::Min($top, $y); $right = [Math]::Max($right, $x); $bottom = [Math]::Max($bottom, $y) }
        }}
        if ($right -lt $left) { throw 'The HICON has no opaque pixels.' }
    $width = $right - $left + 1; $height = $bottom - $top + 1
        $minimum = if ($MinimumOpaquePixels -gt 0) { $MinimumOpaquePixels } else { [Math]::Ceiling([Math]::Min($bitmap.Width, $bitmap.Height) * 0.70) }
        if ($width -lt $minimum -or $height -lt $minimum) { throw "HICON is too small: ${width}x${height}, expected at least $minimum pixels per side." }
        $sha256 = [Security.Cryptography.SHA256]::Create()
        try { $pixelHash = ([BitConverter]::ToString($sha256.ComputeHash($pixelBytes.ToArray())) -replace '-', '').ToLowerInvariant() }
        finally { $sha256.Dispose() }
        return [pscustomobject]@{ NativeWidth = $bitmap.Width; NativeHeight = $bitmap.Height; OpaqueBounds = "$left,$top,$width,$height"; MinimumOpaquePixels = $minimum; PixelArgbSha256 = $pixelHash }
    }
    finally {
        if ($bitmap) { $bitmap.Dispose() }
        if ($icon) { $icon.Dispose() }
        if ($DestroyHandle) { [LocalAiShellIcon]::DestroyIcon($Handle) | Out-Null }
    }
}

function Get-ShellIcon([string]$Path) {
    $info = New-Object LocalAiShellIcon+SHFILEINFO
    $result = [LocalAiShellIcon]::SHGetFileInfo($Path, 0, [ref]$info, [Runtime.InteropServices.Marshal]::SizeOf($info), $SHGFI_ICON -bor $SHGFI_LARGEICON)
    if ($result -eq [IntPtr]::Zero -or $info.hIcon -eq [IntPtr]::Zero) { throw "Shell could not resolve an HICON for $Path." }
    Get-IconBounds $info.hIcon $true
}

function Get-CanonicalIcon([int]$Width, [int]$Height) {
    $handle = [LocalAiShellIcon]::LoadImageW([IntPtr]::Zero, $CanonicalIconPath, $IMAGE_ICON, $Width, $Height, $LR_LOADFROMFILE)
    if ($handle -eq [IntPtr]::Zero) { throw "Windows could not load canonical icon at ${Width}x${Height}: $CanonicalIconPath" }
    Get-IconBounds $handle $true
}

function Assert-SameIcon($Actual, $Canonical, [string]$Description) {
    if ($Actual.NativeWidth -ne $Canonical.NativeWidth -or $Actual.NativeHeight -ne $Canonical.NativeHeight -or
        $Actual.PixelArgbSha256 -ne $Canonical.PixelArgbSha256) {
        throw "$Description does not match the canonical ICO pixels at its native size."
    }
}

$shellExecutable = Get-ShellIcon $Target
$shellCanonical = Get-ShellIcon $CanonicalIconPath
Assert-SameIcon $shellExecutable $shellCanonical 'Shell executable icon'
$result = [ordered]@{
    Target = $Target
    CanonicalIconPath = $CanonicalIconPath
    ShellExecutable = $shellExecutable
    ShellCanonical = $shellCanonical
    MinimumOpaquePixels = $MinimumOpaquePixels
}
if ($ShortcutPath) {
    $ShortcutPath = [IO.Path]::GetFullPath($ShortcutPath)
    if (!(Test-Path -LiteralPath $ShortcutPath -PathType Leaf)) { throw "Shortcut is missing: $ShortcutPath" }
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($ShortcutPath)
    $result.Shortcut = [ordered]@{
        Path = $ShortcutPath
        TargetPath = $shortcut.TargetPath
        IconLocation = $shortcut.IconLocation
        Shell = Get-ShellIcon $ShortcutPath
    }
}
if ($ProcessId -or $WindowHandle) {
    $handle = [IntPtr]::Zero
    if ($WindowHandle) {
        $handle = [IntPtr]$WindowHandle
    }
    else {
        $process = Get-Process -Id $ProcessId -ErrorAction Stop
        if ($process.MainWindowHandle -eq 0) { throw "Process $ProcessId has no visible main window; pass -WindowHandle when it belongs to another desktop." }
        $handle = [IntPtr]$process.MainWindowHandle
    }
    $small = [LocalAiShellIcon]::SendMessage($handle, $WM_GETICON, [IntPtr]$ICON_SMALL, [IntPtr]::Zero)
    $large = [LocalAiShellIcon]::SendMessage($handle, $WM_GETICON, [IntPtr]$ICON_BIG, [IntPtr]::Zero)
    $smallResult = Get-IconBounds $small $false
    $largeResult = Get-IconBounds $large $false
    $dpi = [LocalAiShellIcon]::GetDpiForWindow($handle)
    $expectedSmall = [LocalAiShellIcon]::GetSystemMetricsForDpi(49, $dpi)
    $expectedLarge = [LocalAiShellIcon]::GetSystemMetricsForDpi(11, $dpi)
    if ($smallResult.NativeWidth -ne $expectedSmall -or $smallResult.NativeHeight -ne $expectedSmall) {
        throw "WM_GETICON SMALL returned $($smallResult.NativeWidth)x$($smallResult.NativeHeight), expected ${expectedSmall}x${expectedSmall} for $dpi DPI."
    }
    if ($largeResult.NativeWidth -ne $expectedLarge -or $largeResult.NativeHeight -ne $expectedLarge) {
        throw "WM_GETICON BIG returned $($largeResult.NativeWidth)x$($largeResult.NativeHeight), expected ${expectedLarge}x${expectedLarge} for $dpi DPI."
    }
    $canonicalSmall = Get-CanonicalIcon $expectedSmall $expectedSmall
    $canonicalLarge = Get-CanonicalIcon $expectedLarge $expectedLarge
    Assert-SameIcon $smallResult $canonicalSmall 'Window small icon'
    Assert-SameIcon $largeResult $canonicalLarge 'Window large icon'
    $result.Window = [ordered]@{
        ProcessId = $ProcessId
        WindowHandle = $handle.ToInt64()
        Dpi = $dpi
        ExpectedSmallPixels = $expectedSmall
        ExpectedLargePixels = $expectedLarge
        Small = $smallResult
        Large = $largeResult
        CanonicalSmall = $canonicalSmall
        CanonicalLarge = $canonicalLarge
    }
}
[pscustomobject]$result | ConvertTo-Json -Depth 5
