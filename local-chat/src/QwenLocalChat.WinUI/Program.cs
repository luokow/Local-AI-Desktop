using System.Diagnostics;
using System.Runtime.InteropServices;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.Windows.AppLifecycle;

namespace QwenLocalChat_WinUI;

public static class Program
{
    private const string MainInstanceKey = "QwenLocalChat.MainWindow";
    private const uint RedirectTimeoutMilliseconds = 10_000;
    private const int S_OK = 0;
    private const int RpcSCallPending = unchecked((int)0x80010115);

    private enum InstanceStartupResult
    {
        Primary,
        Redirected,
        RedirectFailed,
    }

    [STAThread]
    private static int Main(string[] args)
    {
        WinRT.ComWrappersSupport.InitializeComWrappers();

        var instanceStartup = HandleInstanceStartup();
        if (instanceStartup == InstanceStartupResult.Redirected) return 0;
        if (instanceStartup == InstanceStartupResult.RedirectFailed) return 1;

        var startup = WorkspaceStartup.Discover();
        StartupMark.Begin(startup);
        try
        {
            Application.Start(_ =>
            {
                var dispatcherQueue = DispatcherQueue.GetForCurrentThread();
                SynchronizationContext.SetSynchronizationContext(new DispatcherQueueSynchronizationContext(dispatcherQueue));
                new App(startup);
                startup = null;
            });
        }
        finally { StartupMark.Dismiss(); }
        return 0;
    }

    private static InstanceStartupResult HandleInstanceStartup()
    {
        var mainInstance = AppInstance.FindOrRegisterForKey(GetInstanceKey());

        if (mainInstance.IsCurrent)
        {
            mainInstance.Activated += MainInstance_Activated;
            return InstanceStartupResult.Primary;
        }

        var activation = AppInstance.GetCurrent().GetActivatedEventArgs();
        _ = AllowSetForegroundWindow((uint)mainInstance.ProcessId);
        return RedirectActivationAndWait(activation, mainInstance)
            ? InstanceStartupResult.Redirected
            : InstanceStartupResult.RedirectFailed;
    }

    private static string GetInstanceKey()
    {
        // Each private UI fixture has its own data. A launch in that fixture
        // must never redirect activation to the desktop window used for work.
        var fixture = Environment.GetEnvironmentVariable("LOCAL_AI_FRAME_TEST");
        var workspace = Environment.GetEnvironmentVariable("QWEN_LOCAL_CHAT_ROOT");
        if (string.IsNullOrWhiteSpace(fixture) || !Path.IsPathFullyQualified(fixture)
            || !string.Equals(workspace, Path.Combine(fixture, "local-chat"), StringComparison.OrdinalIgnoreCase))
            return MainInstanceKey;

        var bytes = System.Text.Encoding.UTF8.GetBytes(Path.GetFullPath(fixture).ToUpperInvariant());
        return MainInstanceKey + ".Fixture." + Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes));
    }

    private static void MainInstance_Activated(object? sender, AppActivationArguments args)
        => App.BringMainWindowToFront();

    private static bool RedirectActivationAndWait(AppActivationArguments activation, AppInstance mainInstance)
    {
        var redirectTask = Task.Run(async () =>
            await mainInstance.RedirectActivationToAsync(activation).AsTask().ConfigureAwait(false));
        var completionHandle = ((IAsyncResult)redirectTask).AsyncWaitHandle;
        try
        {
            var waitResult = CoWaitForMultipleObjects(
                0,
                RedirectTimeoutMilliseconds,
                1,
                [completionHandle.SafeWaitHandle.DangerousGetHandle()],
                out _);

            if (waitResult == S_OK)
            {
                try
                {
                    redirectTask.GetAwaiter().GetResult();
                    return true;
                }
                catch (Exception exception)
                {
                    Trace.WriteLine($"Local AI activation redirect faulted: {exception}");
                    return false;
                }
            }

            ObserveRedirectFailure(redirectTask);
            var reason = waitResult == RpcSCallPending
                ? "timed out"
                : $"failed with HRESULT 0x{waitResult:X8}";
            Trace.WriteLine($"Local AI activation redirect {reason}; exiting duplicate process.");
            return false;
        }
        finally
        {
            GC.KeepAlive(completionHandle);
            GC.KeepAlive(redirectTask);
        }
    }

    private static void ObserveRedirectFailure(Task redirectTask)
    {
        _ = redirectTask.ContinueWith(
            static completed => Trace.WriteLine($"Local AI activation redirect faulted: {completed.Exception}"),
            CancellationToken.None,
            TaskContinuationOptions.OnlyOnFaulted | TaskContinuationOptions.ExecuteSynchronously,
            TaskScheduler.Default);
    }

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool AllowSetForegroundWindow(uint processId);

    [DllImport("ole32.dll")]
    private static extern int CoWaitForMultipleObjects(uint flags, uint milliseconds, uint handleCount, nint[] handles, out uint index);
}
