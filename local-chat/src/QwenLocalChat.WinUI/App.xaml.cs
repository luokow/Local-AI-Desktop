using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Data;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Navigation;
using System.Threading;

// To learn more about WinUI, the WinUI project structure,
// and more about our project templates, see: http://aka.ms/winui-project-info.

namespace QwenLocalChat_WinUI;

/// <summary>
/// Provides application-specific behavior to supplement the default Application class.
/// </summary>
public partial class App : Application
{
    private static int _redirectedActivationPending;
    private static bool _presented;
    internal static bool Exiting { get; set; }
    internal static bool IsPresented => _presented;
    internal static WorkspaceStartup? Startup { get; private set; }

    internal static WorkspaceStartup? TakeStartup()
    {
        var startup = Startup;
        Startup = null; // A recovery attempt must discover the newly selected root.
        return startup;
    }

    /// <summary>
    /// The main application window. Use <c>App.Window</c> from any class that needs
    /// the window reference (for dialogs, pickers, interop, etc.).
    /// </summary>
    public static Window Window { get; private set; } = null!;

    /// <summary>
    /// The UI thread dispatcher. Use <c>App.DispatcherQueue</c> to marshal calls
    /// to the UI thread. Fully qualified to avoid CS0104 ambiguity with
    /// <see cref="Windows.System.DispatcherQueue"/>.
    /// </summary>
    public static Microsoft.UI.Dispatching.DispatcherQueue DispatcherQueue { get; private set; } = null!;

    /// <summary>
    /// The native window handle (HWND) for WinRT interop that requires
    /// <c>InitializeWithWindow</c>.
    /// </summary>
    public static nint WindowHandle =>
        WinRT.Interop.WindowNative.GetWindowHandle(Window);

    // Repeated launches only raise the owner of the resolved data directory.
    // Activation can arrive before the dispatcher or the first layout is ready.
    internal static void RecallWorkspace()
    {
        if (Interlocked.Exchange(ref _redirectedActivationPending, 1) == 0)
            DispatcherQueue?.TryEnqueue(RecallIfReady);
    }

    private static void RecallIfReady()
    {
        if (!_presented || Exiting || Window is not MainWindow window) return;
        if (Interlocked.Exchange(ref _redirectedActivationPending, 0) != 0)
            window.BringToFront();
    }

    /// <summary>
    /// Initializes the singleton application object.
    /// </summary>
    internal App(WorkspaceStartup? startup)
    {
        Startup = startup;
        UiLanguage.Initialize(startup?.Paths);
        InitializeComponent();
    }

    /// <summary>
    /// Invoked when the application is launched.
    /// </summary>
    /// <param name="args">Details about the launch request and process.</param>
    protected override void OnLaunched(Microsoft.UI.Xaml.LaunchActivatedEventArgs args)
    {
        var window = new MainWindow();
        Window = window;
        DispatcherQueue = Microsoft.UI.Dispatching.DispatcherQueue.GetForCurrentThread();
        window.PrepareForActivation();
        // Allow the first page layout to run before showing the native window.
        if (!DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, Show))
            Show();

        async void Show()
        {
            try { await window.ShowWorkspaceAsync(); }
            finally { StartupMark.Dismiss(); }
            _presented = true;
            RecallIfReady();
        }
    }

}
