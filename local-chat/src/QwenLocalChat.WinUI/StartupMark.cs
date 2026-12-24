using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

// A small per-pixel-alpha window can paint the existing brand PNG while WinUI
// starts. Its owner thread never waits on the XAML dispatcher, or vice versa.
internal static class StartupMark
{
    private const string ClassName = "LocalAI.StartupMark";
    private const uint NoActivate = 0x08000000, Layered = 0x80000, ToolWindow = 0x80, Transparent = 0x20;
    private const uint Popup = 0x80000000, Close = 0x10, Timer = 0x113, GetClientAreaAnimation = 0x1042;
    private static readonly object Gate = new();
    private static bool _done;
    private static nint _window;

    internal static void Begin(WorkspaceStartup? startup)
    {
        if (startup is null) return; // No saved workspace to take the mark from.
        new Thread(() =>
        {
            try { Run(startup); }
            catch (Exception error) { Trace.WriteLine($"Startup mark unavailable: {error}"); }
        }) { IsBackground = true, Name = "Local AI startup mark" }.Start();
    }

    internal static void Dismiss()
    {
        lock (Gate)
        {
            _done = true;
            if (_window != 0) PostMessageW(_window, Close, 0, 0);
        }
    }

    private static void Run(WorkspaceStartup startup)
    {
        var appearance = startup.Appearance.GetAwaiter().GetResult();
        var prefs = appearance.Preferences;
        var iconId = prefs.IconId == "auto" ? prefs.DefaultIconId : prefs.IconId;
        var asset = AppearanceCatalog.BrandIcons.FirstOrDefault(icon => icon.Id == iconId);
        var path = asset is not null ? Path.Combine(AppContext.BaseDirectory, "Assets", asset.AssetFile)
            : prefs.IconLibrary.FirstOrDefault(icon => icon.Id == iconId) is { } imported
                ? appearance.Store.IconPath(imported) : null;
        if (path is null || !File.Exists(path)) return;
        var bytes = File.ReadAllBytes(path);
        if (bytes.Length < 24 || !bytes.AsSpan(0, 8).SequenceEqual(new byte[] {137, 80, 78, 71, 13, 10, 26, 10})) return;

        var saved = new WindowPlacementStore(Path.Combine(startup.Paths.LocalChatRoot, "data", "window-placement.json")).Load();
        var center = saved is { HasUsableNormalBounds: true }
            ? new Point(saved.X + saved.Width / 2, saved.Y + saved.Height / 2) : Point.Empty;
        var monitor = new MonitorInfo { Size = (uint)Marshal.SizeOf<MonitorInfo>() };
        if (!GetMonitorInfoW(MonitorFromPoint(center, 1), ref monitor)) return;
        var work = monitor.Work;
        if (saved is not { HasUsableNormalBounds: true, IsMaximized: false }
            || center.X < work.Left || center.X >= work.Right || center.Y < work.Top || center.Y >= work.Bottom)
            center = new((work.Left + work.Right) / 2, (work.Top + work.Bottom) / 2);

        var instance = GetModuleHandleW(null);
        var cls = new WindowClass
        {
            Instance = instance, Name = ClassName,
            Procedure = NativeLibrary.GetExport(GetModuleHandleW("user32.dll"), "DefWindowProcW")
        };
        if (RegisterClassW(in cls) == 0) return;
        nint hwnd = 0, icon = 0, dc = 0, bitmap = 0, previous = 0;
        try
        {
            hwnd = CreateWindowExW(NoActivate | ToolWindow | Layered | Transparent, ClassName, "", Popup,
                center.X, center.Y, 1, 1, 0, 0, instance, 0);
            if (hwnd == 0) return;
            var scale = Math.Max(1, GetDpiForWindow(hwnd) / 96.0);
            var edge = (int)Math.Round(88 * scale);
            var size = new Size(edge, edge);
            var origin = Point.Empty;
            // Imported icons retain their aspect ratio, just like the sidebar's Uniform stretch.
            var width = System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(16));
            var height = System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(20));
            if (width == 0 || height == 0) return;
            var ratio = (double)edge / Math.Max(width, height);
            var w = Math.Max(1, (int)Math.Round(width * ratio));
            var h = Math.Max(1, (int)Math.Round(height * ratio));
            icon = CreateIconFromResourceEx(bytes, (uint)bytes.Length, true, 0x30000, w, h, 0);
            if (icon == 0) return;
            dc = CreateCompatibleDC(0);
            if (dc == 0) return;
            var header = new BitmapHeader { Size = 40, Width = edge, Height = -edge, Planes = 1, Bits = 32 };
            bitmap = CreateDIBSection(dc, in header, 0, out _, 0, 0);
            if (bitmap == 0) return;
            previous = SelectObject(dc, bitmap);
            if (!DrawIconEx(dc, (edge - w) / 2, (edge - h) / 2, icon, w, h, 0, 0, 3)) return;

            var x = Math.Clamp(center.X - edge / 2, work.Left, work.Right - edge);
            var y = Math.Clamp(center.Y - edge / 2, work.Top, work.Bottom - edge);
            bool Paint(double phase)
            {
                var destination = new Point(x, y - (int)Math.Round(3 * scale * phase));
                // AC_SRC_OVER, constant opacity, AC_SRC_ALPHA. The image stays at native resolution.
                var blend = 0x01000000u | ((uint)Math.Round(255 - 48 * phase) << 16);
                return UpdateLayeredWindow(hwnd, 0, in destination, in size, dc, in origin, 0, in blend, 2);
            }
            if (!Paint(0)) return;
            lock (Gate)
            {
                if (_done) return;
                _window = hwnd;
            }
            ShowWindow(hwnd, 4); // SW_SHOWNOACTIVATE
            var start = Stopwatch.GetTimestamp();
            if (SystemParametersInfoW(GetClientAreaAnimation, 0, out var enabled, 0) && enabled != 0)
                SetTimer(hwnd, 1, 24, 0);
            while (GetMessageW(out var message, 0, 0, 0) > 0)
            {
                if (message.Window == hwnd && message.Id == Close) break;
                if (message.Window == hwnd && message.Id == Timer)
                {
                    var t = Stopwatch.GetElapsedTime(start).TotalSeconds;
                    Paint((1 - Math.Cos(t * Math.Tau / 1.35)) / 2);
                }
                else DispatchMessageW(in message);
            }
        }
        finally
        {
            lock (Gate) _window = 0;
            if (hwnd != 0) DestroyWindow(hwnd);
            if (previous != 0) SelectObject(dc, previous);
            if (bitmap != 0) DeleteObject(bitmap);
            if (dc != 0) DeleteDC(dc);
            if (icon != 0) DestroyIcon(icon);
            UnregisterClassW(ClassName, instance);
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WindowClass
    {
        public uint Style;
        public nint Procedure;
        public int ClassExtra, WindowExtra;
        public nint Instance, Icon, Cursor, Background, Menu;
        public string Name;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct MonitorInfo { public uint Size; public Rect Monitor, Work; public uint Flags; }
    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapHeader
    {
        public uint Size;
        public int Width, Height;
        public ushort Planes, Bits;
        public uint Compression, ImageSize, XResolution, YResolution, Used, Important;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Message
    {
        public nint Window;
        public uint Id;
        public nuint WParam;
        public nint LParam;
        public uint Time;
        public Point Position;
        public uint Private;
    }

    [DllImport("kernel32", CharSet = CharSet.Unicode)] private static extern nint GetModuleHandleW(string? name);
    [DllImport("user32")] private static extern nint MonitorFromPoint(Point point, uint flags);
    [DllImport("user32")] private static extern bool GetMonitorInfoW(nint monitor, ref MonitorInfo info);
    [DllImport("user32")] private static extern uint GetDpiForWindow(nint window);
    [DllImport("user32")] private static extern ushort RegisterClassW(in WindowClass cls);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern bool UnregisterClassW(string name, nint instance);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern nint CreateWindowExW(uint exStyle, string cls, string title, uint style, int x, int y, int w, int h, nint parent, nint menu, nint instance, nint data);
    [DllImport("user32")] private static extern bool UpdateLayeredWindow(nint window, nint dst, in Point position, in Size size, nint dc, in Point origin, uint key, in uint blend, uint flags);
    [DllImport("user32")] private static extern bool ShowWindow(nint window, int command);
    [DllImport("user32")] private static extern bool DestroyWindow(nint window);
    [DllImport("user32")] private static extern bool SystemParametersInfoW(uint action, uint param, out int value, uint flags);
    [DllImport("user32")] private static extern nuint SetTimer(nint window, nuint id, uint interval, nint callback);
    [DllImport("user32")] private static extern int GetMessageW(out Message message, nint window, uint min, uint max);
    [DllImport("user32")] private static extern nint DispatchMessageW(in Message message);
    [DllImport("user32")] private static extern bool PostMessageW(nint window, uint id, nuint w, nint l);
    [DllImport("user32")] private static extern nint CreateIconFromResourceEx(byte[] bytes, uint length, bool icon, uint version, int w, int h, uint flags);
    [DllImport("user32")] private static extern bool DestroyIcon(nint icon);
    [DllImport("user32")] private static extern bool DrawIconEx(nint dc, int x, int y, nint icon, int w, int h, uint step, nint brush, uint flags);
    [DllImport("gdi32")] private static extern nint CreateCompatibleDC(nint dc);
    [DllImport("gdi32")] private static extern bool DeleteDC(nint dc);
    [DllImport("gdi32")] private static extern nint CreateDIBSection(nint dc, in BitmapHeader info, uint usage, out nint data, nint file, uint offset);
    [DllImport("gdi32")] private static extern nint SelectObject(nint dc, nint obj);
    [DllImport("gdi32")] private static extern bool DeleteObject(nint obj);
}
