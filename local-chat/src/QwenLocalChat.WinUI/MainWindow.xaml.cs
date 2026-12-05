using Microsoft.UI;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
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

    private readonly AppCloseCoordinator _closeCoordinator = new();
    private readonly AppWindow _appWindow;
    private nint _smallIcon;
    private nint _largeIcon;
    private uint _iconDpi;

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
        _appWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", "AppIcon.ico"));
        ApplyDpiIcons(hwnd);
        _appWindow.Closing += AppWindow_Closing;
        var scale = GetDpiForWindow(hwnd) / 96.0;
        _appWindow.Resize(new SizeInt32((int)(960 * scale), (int)(740 * scale)));

        RootFrame.LayoutUpdated += InitializeTitleBarAfterLayout;
        RootFrame.Loaded += RootFrame_Loaded;
        RootFrame.Navigate(typeof(MainPage));
    }

    public WindowId AppWindowId => _appWindow.Id;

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

    internal void ApplyAppearanceTheme(ElementTheme theme, Windows.UI.Color foreground, Windows.UI.Color background, Windows.UI.Color accent)
    {
        if (Content is FrameworkElement root && root.RequestedTheme != theme)
            root.RequestedTheme = theme;
        var titleBar = _appWindow.TitleBar;
        titleBar.BackgroundColor = background;
        titleBar.ForegroundColor = foreground;
        titleBar.ButtonBackgroundColor = background;
        titleBar.ButtonForegroundColor = foreground;
        titleBar.ButtonHoverBackgroundColor = accent;
        titleBar.ButtonHoverForegroundColor = AppearanceTheme.Color("PrimaryActionTextBrush");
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
        if (_appWindow.Presenter is OverlappedPresenter { State: OverlappedPresenterState.Minimized } presenter)
            presenter.Restore();

        Activate();
        SetForegroundWindow(WinRT.Interop.WindowNative.GetWindowHandle(this));
    }

    private async void AppWindow_Closing(AppWindow sender, AppWindowClosingEventArgs args)
    {
        if (!_closeCoordinator.ShouldCancelClose) return;
        args.Cancel = true;
        if (!_closeCoordinator.TryBeginCleanup()) return;

        try
        {
            if (RootFrame.Content is not MainPage page)
            {
                FinishClose();
                return;
            }

            var decision = await page.RequestCloseDecisionAsync();
            if (decision == AppCloseDecision.Cancel)
            {
                _closeCoordinator.AbortCleanup();
                return;
            }

            await page.ShutdownAsync(stopOwnedModel: decision == AppCloseDecision.ExitStopModel);
            FinishClose();
        }
        catch
        {
            _closeCoordinator.AbortCleanup();
            throw;
        }
    }

    private void FinishClose()
    {
        _closeCoordinator.ApproveClose();
        _appWindow.Closing -= AppWindow_Closing;
        RootFrame.Loaded -= RootFrame_Loaded;
        if (RootFrame.XamlRoot is not null) RootFrame.XamlRoot.Changed -= RootFrameXamlRoot_Changed;
        ReleaseOwnedIcons(WinRT.Interop.WindowNative.GetWindowHandle(this));
        Close();
    }
}
