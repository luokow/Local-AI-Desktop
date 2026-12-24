using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using Microsoft.CSharp.RuntimeBinder;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class ChatExportReveal
{
    public static void Show(string path)
    {
        using var process = Process.Start(WindowsFileReveal.CreateExplorerSelectStartInfo(path));
        // Explorer can navigate successfully but drop /select while creating its view.
        // Keep the save notification independent of Shell startup and COM calls.
        _ = Task.Run(() => SelectWhenReadyAsync(path));
    }

    private static async Task SelectWhenReadyAsync(string path)
    {
        try
        {
            var type = Type.GetTypeFromProgID("Shell.Application");
            if (type is null || Activator.CreateInstance(type) is not object instance)
                return;
            dynamic shell = instance;
            var folder = Path.GetDirectoryName(path);
            var elapsed = Stopwatch.StartNew();
            while (elapsed.Elapsed < TimeSpan.FromSeconds(5))
            {
                try
                {
                    dynamic windows = shell.Windows();
                    object? match = null;
                    for (int i = 0; i < windows.Count; i++)
                    {
                        dynamic window = windows.Item(i);
                        if (window is null) continue;
                        if (window.Busy) continue;
                        dynamic view = window.Document;
                        if (view is null || !string.Equals((string)view.Folder.Self.Path, folder,
                                                          StringComparison.OrdinalIgnoreCase)) continue;
                        if (match is not null) return; // Never guess between two views of the same folder.
                        match = view;
                    }
                    if (match is not null)
                    {
                        dynamic view = match;
                        dynamic item = view.Folder.ParseName(Path.GetFileName(path));
                        if (item is not null && string.Equals((string)item.Path, path, StringComparison.OrdinalIgnoreCase))
                        {
                            const int select = 1, deselectOthers = 4, ensureVisible = 8, focused = 16;
                            view.SelectItem(item, select | deselectOthers | ensureVisible | focused);
                            return;
                        }
                    }
                }
                catch (Exception e) when (e is COMException or RuntimeBinderException)
                {
                    // The Shell collection can change while the window is navigating.
                }
                await Task.Delay(150).ConfigureAwait(false);
            }
        }
        catch (Exception)
        {
            // Shell automation is optional. Never open a second window or fail the saved export.
        }
    }
}
