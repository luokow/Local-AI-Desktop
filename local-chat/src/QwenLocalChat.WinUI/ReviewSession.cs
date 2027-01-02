using System.Diagnostics;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class ReviewJson
{
    public static string Str(this JsonElement node, string name, string fallback = "") =>
        node.TryGetProperty(name, out var item) && item.ValueKind != JsonValueKind.Null ? item.ToString() : fallback;
    public static bool Flag(this JsonElement node, string name) =>
        node.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.True;
    public static int Num(this JsonElement node, string name, int fallback = 0) =>
        node.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.Number && item.TryGetInt32(out int n) ? n : fallback;
    public static JsonElement[] Items(this JsonElement node, string name) =>
        node.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.Array ? item.EnumerateArray().ToArray() : [];
    public static string[] Strings(this JsonElement node, string name) => node.Items(name).Select(i => i.ToString()).ToArray();
}

// One private connection per review. The original stdin/stdout channel remains
// dedicated to GPU leases, cancellation and saved-image notifications.
internal sealed class ReviewSession : IDisposable
{
    private readonly NamedPipeServerStream _pipe;
    private readonly CancellationTokenSource _stop = new();
    private readonly Dictionary<string, ReviewWindow> _windows = [];
    private readonly Channel<string> _outgoing = Channel.CreateUnbounded<string>();
    private int _sequence;

    internal ReviewSession(ProcessStartInfo start)
    {
        var host = Path.Combine(AppContext.BaseDirectory, "ReviewHost", "review_host.py");
        if (!File.Exists(host) || start.ArgumentList.Count < 2 || start.ArgumentList[0] != "-u")
            throw new InvalidOperationException(UiLanguage.Pick("复核组件不完整，请修复安装。", "Repair the review component."));
        var name = $"LocalAI-Review-{Guid.NewGuid():N}";
        _pipe = new NamedPipeServerStream(name, PipeDirection.InOut, 1, PipeTransmissionMode.Byte,
            PipeOptions.CurrentUserOnly | PipeOptions.Asynchronous, 65536, 65536);
        start.Environment["LOCALAI_REVIEW_PIPE"] = @"\\.\pipe\" + name;
        start.Environment["LOCALAI_REVIEW_LANGUAGE"] = UiLanguage.IsEnglish ? "en" : "zh";
        start.ArgumentList.Insert(1, "-B");
        start.ArgumentList.Insert(2, host);
    }

    internal int Send(object action)
    {
        var payload = JsonSerializer.SerializeToNode(action)!.AsObject();
        payload["seq"] = ++_sequence;
        _outgoing.Writer.TryWrite(payload.ToJsonString());
        return _sequence;
    }

    internal async Task RunAsync(Process process)
    {
        var token = _stop.Token;
        using var connecting = CancellationTokenSource.CreateLinkedTokenSource(token);
        void Exited(object? sender, EventArgs args) => connecting.Cancel();
        process.EnableRaisingEvents = true;
        process.Exited += Exited;
        try
        {
            if (process.HasExited) return;
            try { await _pipe.WaitForConnectionAsync(connecting.Token); }
            catch (OperationCanceledException) when (connecting.IsCancellationRequested) { return; }
            using var reader = new StreamReader(_pipe, Encoding.UTF8, false, 65536, leaveOpen: true);
            var writing = WriteAsync(token);
            try
            {
                while (await reader.ReadLineAsync(token) is { } line)
                {
                    using var json = JsonDocument.Parse(line);
                    var data = json.RootElement;
                    switch (data.Str("type"))
                    {
                        case "state": Present(data); break;
                        case "dialog": await RespondAsync(data); break;
                        case "clipboard":
                            var text = new Windows.ApplicationModel.DataTransfer.DataPackage();
                            text.SetText(data.Str("text"));
                            Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(text);
                            break;
                        case "error": throw new InvalidDataException(data.Str("message"));
                    }
                }
            }
            finally
            {
                _outgoing.Writer.TryComplete();
                await writing;
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        finally
        {
            process.Exited -= Exited;
            _pipe.Dispose();
            CloseAll();
        }
    }

    private async Task WriteAsync(CancellationToken token)
    {
        // One complete UTF-8 frame per write. Disposing a StreamWriter after a clean
        // peer EOF would flush the broken pipe and turn a normal close into an error.
        await foreach (var line in _outgoing.Reader.ReadAllAsync(token).ConfigureAwait(false))
            await _pipe.WriteAsync(Encoding.UTF8.GetBytes(line + "\n"), token).ConfigureAwait(false);
    }

    private void Present(JsonElement state)
    {
        var views = state.Items("windows");
        var live = views.Select(n => n.Str("id")).ToHashSet();
        bool removed = false;
        foreach (var id in _windows.Keys.Where(id => !live.Contains(id)).Reverse().ToArray())
        {
            _windows[id].Finish();
            _windows.Remove(id);
            removed = true;
        }
        var modal = Array.FindLastIndex(views, n => n.Flag("modal"));
        for (int i = 0; i < views.Length; ++i)
        {
            var view = views[i];
            var id = view.Str("id");
            bool added = !_windows.TryGetValue(id, out var window);
            if (added) _windows.Add(id, window = new ReviewWindow(this, view));
            window!.Present(view, state.Num("ack"), i >= modal);
            if (added || (removed && i == views.Length - 1)) window.Activate();
        }
    }

    private async Task RespondAsync(JsonElement data)
    {
        Window owner = _windows.Values.LastOrDefault() ?? App.Window;
        var kind = data.Str("kind");
        object answer;
        if (kind == "askdirectory")
        {
            var picker = new FolderPicker(owner.AppWindow.Id) { CommitButtonText = UiLanguage.Pick("选择此文件夹", "Select folder") };
            answer = (await picker.PickSingleFolderAsync())?.Path ?? "";
        }
        else if (kind is "askopenfilename" or "askopenfilenames")
        {
            var picker = new FileOpenPicker(owner.AppWindow.Id);
            var sheet = kind == "askopenfilename"
                && data.Items("filetypes").Any(pair => pair.ValueKind == JsonValueKind.Array
                    && pair.GetArrayLength() == 2 && pair[1].ToString() == "*.csv");
            foreach (var extension in sheet ? new[] { ".csv" } : new[] { ".png", ".jpg", ".jpeg", ".webp", ".bmp" })
                picker.FileTypeFilter.Add(extension);
            if (kind == "askopenfilenames")
                answer = (await picker.PickMultipleFilesAsync())?.Select(item => item.Path).ToArray() ?? [];
            else answer = (await picker.PickSingleFileAsync())?.Path ?? "";
        }
        else
        {
            bool confirm = kind is "askyesno" or "askokcancel";
            var dialog = new ContentDialog
            {
                Tag = new FloatingPanel.Purpose("review-prompt"),
                XamlRoot = owner.Content.XamlRoot,
                Title = data.Str("title"),
                Content = new ScrollViewer { MaxHeight = 420, Content = new TextBlock
                    { Text = data.Str("message"), TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true } },
                PrimaryButtonText = confirm ? UiLanguage.Pick("确认", "Confirm") : "",
                CloseButtonText = confirm ? UiLanguage.Pick("取消", "Cancel") : UiLanguage.Pick("关闭", "Close"),
                DefaultButton = ContentDialogButton.Close
            };
            if (!confirm) DialogAppearance.AllowPreviewDismiss(dialog);
            answer = await dialog.ShowAsync() == ContentDialogResult.Primary;
        }
        Send(new { op = "answer", value = answer });
    }

    private void CloseAll()
    {
        foreach (var window in _windows.Values.Reverse()) window.Finish();
        _windows.Clear();
    }

    public void Dispose()
    {
        _stop.Cancel();
        _outgoing.Writer.TryComplete();
        _pipe.Dispose();
        CloseAll();
        _stop.Dispose();
    }
}
