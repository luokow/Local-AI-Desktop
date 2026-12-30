using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.CSharp.RuntimeBinder;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class ExplorerFileReveal
{
    private static int _request;

    public static void Show(string path)
    {
        var start = WindowsFileReveal.CreateExplorerSelectStartInfo(path);
        int request = Interlocked.Increment(ref _request);
        var before = ExplorerWindows();
        using var process = Process.Start(start);
        // /select is still the only launch. Do not block the caller or send keystrokes
        // when the Shell drops the selection during first navigation.
        if (before is not null)
            _ = Task.Run(() => SelectWhenReadyAsync(Path.GetFullPath(path), before, request));
    }

    private static async Task SelectWhenReadyAsync(string path, HashSet<nint> before, int request)
    {
        try
        {
            var elapsed = Stopwatch.StartNew();
            nint window = 0;
            while (elapsed.Elapsed < TimeSpan.FromSeconds(6))
            {
                await Task.Delay(150).ConfigureAwait(false);
                if (Volatile.Read(ref _request) != request) return;
                var current = ExplorerWindows();
                if (current is null) return;
                current.ExceptWith(before);
                if (current.Count == 0 && window == 0) continue;
                if (current.Count != 1 || (window != 0 && !current.Contains(window))) return;
                window = current.Single();
                if (!IsWindowVisible(window)) continue;
                GetWindowThreadProcessId(window, out int pid);
                using var owner = Process.GetProcessById(pid);
                if (!string.Equals(owner.MainModule?.FileName,
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"),
                    StringComparison.OrdinalIgnoreCase)) return;
                bool StillCurrent() => Volatile.Read(ref _request) == request
                    && elapsed.Elapsed < TimeSpan.FromSeconds(6) && File.Exists(path)
                    && GetWindowThreadProcessId(window, out int actual) != 0 && actual == pid;
                try
                {
                    if (TryShellView(window, path, StillCurrent)
                        || ExplorerItemsView.TrySelect(window, path, StillCurrent)) return;
                }
                catch (COMException)
                {
                    // The view is being created or replaced during navigation.
                }
            }
        }
        catch (Exception)
        {
            // Supplementary selection is best effort. Never reopen the window or fail a saved result.
        }
    }

    private static bool TryShellView(nint handle, string path, Func<bool> stillCurrent)
    {
        try
        {
            var type = Type.GetTypeFromProgID("Shell.Application");
            if (type is null || Activator.CreateInstance(type) is not object instance) return false;
            dynamic shell = instance;
            dynamic windows = shell.Windows();
            object? match = null;
            for (int i = 0; i < windows.Count; i++)
            {
                dynamic window = windows.Item(i);
                if (window is null || (long)window.HWND != handle.ToInt64()) continue;
                if (match is not null) return true; // Multiple tabs, do not guess.
                match = window;
            }
            if (match is null) return false; // Some views never register in ShellWindows.
            dynamic browser = match;
            if (browser.Busy) return false;
            dynamic view = browser.Document;
            if (view is null || !string.Equals((string)view.Folder.Self.Path, Path.GetDirectoryName(path),
                                              StringComparison.OrdinalIgnoreCase)) return false;
            dynamic item = view.Folder.ParseName(Path.GetFileName(path));
            if (item is null || !string.Equals((string)item.Path, path, StringComparison.OrdinalIgnoreCase))
                return false;
            if (view.SelectedItems().Count != 0 || !stillCurrent()) return true;
            const int select = 1, ensureVisible = 8, focused = 16;
            view.SelectItem(item, select | ensureVisible | focused);
            return view.SelectedItems().Count != 0;
        }
        catch (Exception e) when (e is COMException or RuntimeBinderException)
        {
            return false;
        }
    }

    private static HashSet<nint>? ExplorerWindows()
    {
        var result = new HashSet<nint>();
        var name = new StringBuilder(64);
        bool enumerated = EnumWindows((hwnd, _) =>
        {
            if (GetClassNameW(hwnd, name, name.Capacity) > 0 && name.ToString() == "CabinetWClass")
                result.Add(hwnd);
            return true;
        }, 0);
        // An empty desktop may return FALSE without setting a Win32 error.
        return enumerated || Marshal.GetLastPInvokeError() == 0 ? result : null;
    }

    private delegate bool EnumProc(nint window, nint data);
    [DllImport("user32.dll", SetLastError = true)] private static extern bool EnumWindows(EnumProc callback, nint data);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(nint hwnd);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint hwnd, out int pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int GetClassNameW(nint hwnd, StringBuilder name, int length);
}
