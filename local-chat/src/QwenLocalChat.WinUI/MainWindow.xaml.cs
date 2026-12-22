using Microsoft.UI;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media.Animation;
using System.Runtime.InteropServices;
using QwenLocalChat.Core;
using Windows.Graphics;

// To learn more about WinUI, the WinUI project structure,
// and more about our project templates, see: http://aka.ms/winui-project-info.

namespace QwenLocalChat_WinUI;

/// <summary>
/// The application window. This hosts a Frame that displays pages. Add your
/// UI and logic to MainPage.xaml / MainPage.xaml.cs instead of here so you
/// can use Page features such as navigation events and the Loaded lifecycle.
/// </summary>
public sealed partial class MainWindow : Window
{
    private const int ImageIcon = 1;
    private const uint LrLoadFromFile = 0x0010;
    private const int SmCxIcon = 11;
    private const int SmCyIcon = 12;
    private const int SmCxSmallIcon = 49;
    private const int SmCySmallIcon = 50;
    private const uint WmSetIcon = 0x0080;
    private const int IconSmall = 0;
    private const int IconBig = 1;
    private const uint MonitorDefaultToPrimary = 1;

    private readonly AppCloseCoordinator _closeCoordinator = new();
    private readonly AppWindow _appWindow;
    private WindowPlacementStore? _windowPlacementStore;
    private WindowPlacementPreferences? _lastNormalPlacement;
    private nint _smallIcon;
    private nint _largeIcon;
    private uint _iconDpi;
    private Windows.UI.Color _titleBarForeground = Windows.UI.Color.FromArgb(255, 0, 0, 0);
    private Windows.UI.Color _titleBarAccent = Windows.UI.Color.FromArgb(255, 0, 0, 0);
    private int _nativeCaptionOverlayLayerCount;

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeRect
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct MonitorInfo
    {
        public uint Size;
        public NativeRect Monitor;
        public NativeRect Work;
        public uint Flags;
    }

    private delegate bool MonitorEnumProc(nint monitor, nint deviceContext, nint rectangle, nint data);

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(nint hWnd);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetForegroundWindow(nint hWnd);

    [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern nint LoadImageW(nint hInst, string name, uint type, int cx, int cy, uint fuLoad);

    [DllImport("user32.dll")]
    private static extern nint SendMessageW(nint hWnd, uint msg, nint wParam, nint lParam);

    [DllImport("user32.dll")]
    private static extern int GetSystemMetricsForDpi(int nIndex, uint dpi);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DestroyIcon(nint hIcon);

    [DllImport("user32.dll")]
    private static extern nint MonitorFromWindow(nint hwnd, uint flags);

    [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetMonitorInfoW(nint monitor, ref MonitorInfo info);

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool EnumDisplayMonitors(nint deviceContext, nint clippingRectangle, MonitorEnumProc callback, nint data);

    public MainWindow()
    {
        InitializeComponent();

        // WinUI uses the caption insets as grid widths when it first applies the
        // title bar template. A window minimized during startup can report a negative inset.
        AppTitleBar.Visibility = Visibility.Collapsed;
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);

        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        var windowId = Win32Interop.GetWindowIdFromWindow(hwnd);
        _appWindow = Microsoft.UI.Windowing.AppWindow.GetFromWindowId(windowId);
    }

    internal MainPage? Page => RootFrame.Content as MainPage;
    internal bool HiddenForOtherWindows { get; private set; }

    internal void PrepareForActivation(MainPage? owner = null)
    {
        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        // MainPage retains the authoritative path-error surface. Window placement
        // is optional and must not make an invalid legacy workspace prevent that UI.
        try
        {
            var paths = App.Startup?.Paths ?? AppPaths.Discover();
            _windowPlacementStore = new WindowPlacementStore(Path.Combine(paths.LocalChatRoot, "data", "window-placement.json"));
            if (owner is null) AppearanceController.Initialize(paths.LocalChatRoot, App.Startup?.Appearance);
        }
        catch (Exception)
        {
            // The recovery page remains reachable even without a saved theme.
            AppearanceTheme.Apply(AppearanceController.Current.Colors);
        }
        _appWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", "AppIcon.ico"));
        ApplyDpiIcons(hwnd);
        _appWindow.Closing += AppWindow_Closing;
        _appWindow.Changed += AppWindow_Changed;
        RestoreWindowPlacement(hwnd);

        RootFrame.LayoutUpdated += InitializeTitleBarAfterLayout;
        RootFrame.Loaded += RootFrame_Loaded;
        if (owner is null) RootFrame.Navigate(typeof(MainPage), null, new SuppressNavigationTransitionInfo());
        else
        {
            _windowPlacementStore = null;
            if (_appWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Restored })
            {
                var area = GetPrimaryWorkArea(hwnd);
                var offset = 28 * (1 + (App.WorkspaceWindows.Count - 1) % 6);
                var point = _appWindow.Position;
                var size = _appWindow.Size;
                if (point.X + size.Width + offset < area.X + area.Width && point.Y + size.Height + offset < area.Y + area.Height)
                    _appWindow.Move(new Windows.Graphics.PointInt32(point.X + offset, point.Y + offset));
            }
            RootFrame.Content = new MainPage(owner);
        }
        Page!.HostWindow = this;
        RootFrame.UpdateLayout();
    }

    private const int DwmwaCloak = 13;

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(nint hwnd, int attribute, in int value, int size);

    // WinUI can expose a blank native client area between Activate and the
    // compositor's first commit. Only defer presentation of our own window.
    internal async Task ShowWorkspaceAsync()
    {
        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        if (DwmSetWindowAttribute(hwnd, DwmwaCloak, 1, sizeof(int)) < 0)
        {
            Activate();
            return;
        }
        try
        {
            Activate();
            var visual = Microsoft.UI.Xaml.Hosting.ElementCompositionPreview.GetElementVisual(RootFrame);
            await visual.Compositor.RequestCommitAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(1));
        }
        catch (Exception error) when (error is TimeoutException or OperationCanceledException or COMException)
        {
            System.Diagnostics.Trace.WriteLine(error);
        }
        finally
        {
            if (DwmSetWindowAttribute(hwnd, DwmwaCloak, 0, sizeof(int)) < 0)
            {
                // Retry through the normal window presentation path if the
                // compositor changed during activation.
                _appWindow.Hide();
                DwmSetWindowAttribute(hwnd, DwmwaCloak, 0, sizeof(int));
                Activate();
            }
        }
    }

    public WindowId AppWindowId => _appWindow.Id;

    internal void AttachRecoveredPlacementStore(AppPaths paths)
    {
        if (_windowPlacementStore is not null) return;
        _windowPlacementStore = new WindowPlacementStore(Path.Combine(paths.LocalChatRoot, "data", "window-placement.json"));
        RestoreWindowPlacement(WinRT.Interop.WindowNative.GetWindowHandle(this));
    }

    private void RestoreWindowPlacement(nint hwnd)
    {
        var dpi = GetDpiForWindow(hwnd);
        if (dpi == 0) dpi = 96;
        WindowWorkArea primaryWorkArea;
        IReadOnlyList<WindowWorkArea> workAreas;
        try
        {
            primaryWorkArea = GetPrimaryWorkArea(hwnd);
            workAreas = GetDisplayWorkAreas();
        }
        catch (Exception)
        {
            primaryWorkArea = new WindowWorkArea(0, 0, 1280, 800);
            workAreas = [primaryWorkArea];
        }
        if (workAreas.Count == 0) workAreas = [primaryWorkArea];
        WindowPlacementPreferences? saved = null;
        try
        {
            saved = _windowPlacementStore?.Load();
        }
        catch (Exception)
        {
            // Invalid or read-only preference storage uses the centered default.
        }
        var placement = WindowPlacementPolicy.ResolveUnscaled(
            saved,
            workAreas,
            primaryWorkArea,
            (int)Math.Round(960 * dpi / 96.0),
            (int)Math.Round(740 * dpi / 96.0),
            dpi);
        _appWindow.MoveAndResize(new RectInt32(placement.X, placement.Y, placement.Width, placement.Height));
        // The window obtains its DPI from the display it was actually moved to.
        // Applying the scale after this provisional move prevents a primary-display
        // DPI from repeatedly shrinking or enlarging a window restored on a mixed-DPI monitor.
        var targetDpi = GetDpiForWindow(hwnd);
        if (targetDpi == 0) targetDpi = dpi;
        placement = WindowPlacementPolicy.ScaleAndFit(placement, workAreas, primaryWorkArea, targetDpi);
        _lastNormalPlacement = placement with { IsMaximized = false };
        _appWindow.MoveAndResize(new RectInt32(placement.X, placement.Y, placement.Width, placement.Height));
        if (placement.IsMaximized && _appWindow.Presenter is OverlappedPresenter presenter)
            presenter.Maximize();
    }

    private static IReadOnlyList<WindowWorkArea> GetDisplayWorkAreas()
    {
        var workAreas = new List<WindowWorkArea>();
        MonitorEnumProc callback = (monitor, _, _, _) =>
        {
            if (TryGetWorkArea(monitor, out var area)) workAreas.Add(area);
            return true;
        };
        try
        {
            _ = EnumDisplayMonitors(nint.Zero, nint.Zero, callback, nint.Zero);
        }
        catch (Exception)
        {
            // Position persistence is optional. Startup falls back to the current monitor.
        }
        return workAreas;
    }

    private static WindowWorkArea GetPrimaryWorkArea(nint hwnd)
    {
        var monitor = MonitorFromWindow(hwnd, MonitorDefaultToPrimary);
        return TryGetWorkArea(monitor, out var area)
            ? area
            : new WindowWorkArea(0, 0, 1280, 800);
    }

    private static bool TryGetWorkArea(nint monitor, out WindowWorkArea area)
    {
        var info = new MonitorInfo { Size = (uint)Marshal.SizeOf<MonitorInfo>() };
        if (monitor == nint.Zero || !GetMonitorInfoW(monitor, ref info))
        {
            area = default;
            return false;
        }
        area = new WindowWorkArea(
            info.Work.Left,
            info.Work.Top,
            info.Work.Right - info.Work.Left,
            info.Work.Bottom - info.Work.Top);
        return area.Width > 0 && area.Height > 0;
    }

    private void AppWindow_Changed(AppWindow sender, AppWindowChangedEventArgs args)
    {
        if (!args.DidPositionChange && !args.DidSizeChange && !args.DidPresenterChange) return;
        CaptureNormalPlacement();
    }

    private void CaptureNormalPlacement()
    {
        if (_appWindow.Presenter is not OverlappedPresenter { State: OverlappedPresenterState.Restored }) return;
        var dpi = GetDpiForWindow(WinRT.Interop.WindowNative.GetWindowHandle(this));
        _lastNormalPlacement = new WindowPlacementPreferences
        {
            X = _appWindow.Position.X,
            Y = _appWindow.Position.Y,
            Width = _appWindow.Size.Width,
            Height = _appWindow.Size.Height,
            Dpi = dpi == 0 ? 96u : dpi,
        };
    }

    private void SaveWindowPlacement()
    {
        CaptureNormalPlacement();
        if (_lastNormalPlacement is null || _windowPlacementStore is null) return;
        var isMaximized = _appWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Maximized };
        try
        {
            _windowPlacementStore.Save(_lastNormalPlacement with { IsMaximized = isMaximized });
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            // A locked preference file must never prevent a user-confirmed exit.
        }
    }

    private void RootFrame_Loaded(object sender, RoutedEventArgs e)
    {
        if (RootFrame.XamlRoot is null) return;
        RootFrame.XamlRoot.Changed += RootFrameXamlRoot_Changed;
        _iconDpi = GetDpiForWindow(WinRT.Interop.WindowNative.GetWindowHandle(this));
    }

    private void RootFrameXamlRoot_Changed(XamlRoot sender, XamlRootChangedEventArgs args)
    {
        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        var dpi = GetDpiForWindow(hwnd);
        if (dpi == 0 || dpi == _iconDpi) return;
        ApplyDpiIcons(hwnd);
    }

    private void ApplyDpiIcons(nint hwnd)
    {
        var dpi = GetDpiForWindow(hwnd);
        if (dpi == 0) dpi = 96;
        _iconDpi = dpi;
        var iconPath = Path.Combine(AppContext.BaseDirectory, "Assets", "AppIcon.ico");
        ReplaceWindowIcon(hwnd, IconSmall, GetSystemMetricsForDpi(SmCxSmallIcon, dpi), GetSystemMetricsForDpi(SmCySmallIcon, dpi), ref _smallIcon, iconPath);
        ReplaceWindowIcon(hwnd, IconBig, GetSystemMetricsForDpi(SmCxIcon, dpi), GetSystemMetricsForDpi(SmCyIcon, dpi), ref _largeIcon, iconPath);
    }

    private static void ReplaceWindowIcon(nint hwnd, int iconKind, int width, int height, ref nint ownedIcon, string iconPath)
    {
        var replacement = LoadImageW(nint.Zero, iconPath, ImageIcon, width, height, LrLoadFromFile);
        if (replacement == nint.Zero) return;
        var previous = SendMessageW(hwnd, WmSetIcon, (nint)iconKind, replacement);
        var priorOwnedIcon = ownedIcon;
        ownedIcon = replacement;
        if (previous == priorOwnedIcon && priorOwnedIcon != nint.Zero)
            DestroyIcon(priorOwnedIcon);
    }

    private void ReleaseOwnedIcons(nint hwnd)
    {
        ReleaseOwnedIcon(hwnd, IconSmall, ref _smallIcon);
        ReleaseOwnedIcon(hwnd, IconBig, ref _largeIcon);
    }

    private static void ReleaseOwnedIcon(nint hwnd, int iconKind, ref nint ownedIcon)
    {
        if (ownedIcon == nint.Zero) return;
        var previous = SendMessageW(hwnd, WmSetIcon, (nint)iconKind, nint.Zero);
        if (previous == ownedIcon) DestroyIcon(ownedIcon);
        ownedIcon = nint.Zero;
    }

    internal void ApplyAppearanceTheme(ElementTheme theme, Windows.UI.Color foreground, Windows.UI.Color accent)
    {
        if (Content is FrameworkElement root && root.RequestedTheme != theme)
            root.RequestedTheme = theme;

        _titleBarForeground = foreground;
        _titleBarAccent = accent;
        ApplyTitleBarColors();
    }

    /// <summary>
    /// XAML provides the scrim under the caption. Only the native glyphs and
    /// interactive states need to mirror its dimming.
    /// </summary>
    internal void SetNativeCaptionOverlayLayers(int layerCount)
    {
        layerCount = Math.Max(0, layerCount);
        if (_nativeCaptionOverlayLayerCount == layerCount) return;
        _nativeCaptionOverlayLayerCount = layerCount;
        ApplyTitleBarColors();
    }

    private void ApplyTitleBarColors()
    {
        var titleBar = _appWindow.TitleBar;
        Windows.UI.Color Tint(Windows.UI.Color color) =>
            _nativeCaptionOverlayLayerCount == 0 ? color : ApplyModalScrim(color);

        // Native caption updates can be presented before XAML commits a new
        // palette. Let the extended client paint one continuous background in
        // both activation states, including the first frame and modal layers.
        titleBar.BackgroundColor = Colors.Transparent;
        titleBar.ForegroundColor = Tint(_titleBarForeground);
        titleBar.ButtonBackgroundColor = Colors.Transparent;
        titleBar.ButtonForegroundColor = Tint(_titleBarForeground);
        titleBar.ButtonHoverBackgroundColor = Tint(_titleBarAccent);
        titleBar.ButtonHoverForegroundColor = Tint(AppearanceTheme.Color("PrimaryActionTextBrush"));
        titleBar.InactiveBackgroundColor = Colors.Transparent;
        titleBar.InactiveForegroundColor = Tint(_titleBarForeground);
        titleBar.ButtonPressedBackgroundColor = _nativeCaptionOverlayLayerCount > 0 ? Tint(_titleBarAccent) : null;
        titleBar.ButtonPressedForegroundColor = _nativeCaptionOverlayLayerCount > 0 ? Tint(AppearanceTheme.Color("PrimaryActionTextBrush")) : null;
        titleBar.ButtonInactiveBackgroundColor = Colors.Transparent;
        titleBar.ButtonInactiveForegroundColor = Tint(_titleBarForeground);
    }

    private Windows.UI.Color ApplyModalScrim(Windows.UI.Color color)
    {
        var result = color;
        var scrim = AppearanceTheme.Color("ModalScrimBrush");
        var transparent = 255 - scrim.A;
        for (var layer = 0; layer < _nativeCaptionOverlayLayerCount; layer++)
        {
            result = Windows.UI.Color.FromArgb(
                255,
                (byte)((result.R * transparent + scrim.R * scrim.A + 127) / 255),
                (byte)((result.G * transparent + scrim.G * scrim.A + 127) / 255),
                (byte)((result.B * transparent + scrim.B * scrim.A + 127) / 255));
        }
        return result;
    }

    private void InitializeTitleBarAfterLayout(object? sender, object e)
    {
        var caption = _appWindow.TitleBar;
        if (RootFrame.XamlRoot is null || RootFrame.ActualWidth <= 0 || RootFrame.ActualHeight <= 0
            || _appWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Minimized }
            || caption.LeftInset < 0 || caption.RightInset < 0)
            return;

        RootFrame.LayoutUpdated -= InitializeTitleBarAfterLayout;
        AppTitleBar.Visibility = Visibility.Visible;
        AppTitleBar.ApplyTemplate();
    }

    public void BringToFront()
    {
        if (HiddenForOtherWindows)
        {
            HiddenForOtherWindows = false;
            _appWindow.Show();
        }
        if (_appWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Minimized } presenter)
            presenter.Restore();

        Activate();
        SetForegroundWindow(WinRT.Interop.WindowNative.GetWindowHandle(this));
    }

    private async void AppWindow_Closing(AppWindow sender, AppWindowClosingEventArgs args)
    {
        if (!_closeCoordinator.ShouldCancelClose) return;
        args.Cancel = true;
        if (App.Exiting || !_closeCoordinator.TryBeginCleanup()) return;

        try
        {
            if (RootFrame.Content is not MainPage page)
            {
                FinishClose();
                return;
            }

            if (App.WorkspaceWindows.Any(w => w != this && !w.HiddenForOtherWindows))
            {
                if (!page.SaveWindowDraft())
                {
                    _closeCoordinator.AbortCleanup();
                    return;
                }
                if (this == App.Window || page.HasOutstandingChat)
                {
                    // The studio owns media jobs and shared services. Keep that owner
                    // alive without a taskbar window until the final window exits.
                    HiddenForOtherWindows = true;
                    _appWindow.Hide();
                    _closeCoordinator.AbortCleanup();
                }
                else
                {
                    page.DetachConversationWindow();
                    FinishClose();
                }
                return;
            }

            App.Exiting = true;
            var decision = await page.RequestCloseDecisionAsync();
            if (decision == AppCloseDecision.Cancel)
            {
                App.Exiting = false;
                _closeCoordinator.AbortCleanup();
                return;
            }

            var owner = (MainWindow)App.Window;
            var windows = App.WorkspaceWindows.ToArray();
            foreach (var w in windows)
                if (w.Page is { } editor && !editor.SaveWindowDraft())
                {
                    App.Exiting = false;
                    _closeCoordinator.AbortCleanup();
                    w.BringToFront();
                    return;
                }
            page.RestoreThisChatOnExit();
            await owner.Page!.ShutdownAsync(stopOwnedModel: decision == AppCloseDecision.ExitStopModel);
            foreach (var w in windows.Where(w => w != owner))
            {
                w.Page?.DetachConversationWindow();
                w.FinishClose();
            }
            owner.FinishClose();
        }
        catch
        {
            App.Exiting = false;
            _closeCoordinator.AbortCleanup();
            throw;
        }
    }

    internal void AbortNewWindow()
    {
        Page?.DetachConversationWindow();
        FinishClose();
    }

    private void FinishClose()
    {
        App.Detach(this);
        _closeCoordinator.ApproveClose();
        _appWindow.Closing -= AppWindow_Closing;
        _appWindow.Changed -= AppWindow_Changed;
        RootFrame.Loaded -= RootFrame_Loaded;
        if (RootFrame.XamlRoot is not null) RootFrame.XamlRoot.Changed -= RootFrameXamlRoot_Changed;
        SaveWindowPlacement();
        ReleaseOwnedIcons(WinRT.Interop.WindowNative.GetWindowHandle(this));
        Close();
    }
}
