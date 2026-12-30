using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class RuntimeSettingsPanel
{
    private ChatApiStore? _previewStore;
    private CancellationTokenSource? _apiCheck;
    private bool _checkingApiModel;
    private ChatApiProfile? _directoryService;
    private IReadOnlyList<string> _availableModels = [];
    private string _directoryNote = "";
    private bool _updatingDirectory;

    private bool CanCheckApi => EditingChatApi && !_isClosing && ChatApiFields.Visibility == Visibility.Visible
        && _displayedSection == SettingsSectionKind.Text && _previewStore is not null && ChatApiPresetBox.SelectedIndex >= 0;

    private ChatApiConnection ReadPreview(bool testModel)
    {
        var target = _apiAddingModel ? SelectedApiService : SelectedApiModel;
        var protocol = ChatApiPresets.All[ChatApiPresetBox.SelectedIndex].Protocol;
        return _previewStore!.OpenPreview(target, protocol, ChatApiAddress.Text,
            _apiAddingModel ? "" : ChatApiKey.Password, testModel ? ChatApiModel.Text : null,
            testModel ? ReadApiOptions() : null);
    }

    private void ApiCheckStatus(string text)
    {
        ChatApiDiscoveryStatus.Text = text;
        ChatApiDiscoveryStatus.Visibility = text.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
    }

    private void SetApiBusy(bool busy)
    {
        ChatApiFetchButton.IsEnabled = !busy;
        ChatApiTryButton.IsEnabled = !busy;
        ChatApiStopTestButton.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
    }

    // Revoke ownership before cancellation. An older response or finally block must
    // not affect a new edit, even if the user switched away and back to the same URL.
    private void InvalidateApiCheck(bool clearDirectory)
    {
        var previous = _apiCheck;
        _apiCheck = null;
        previous?.Cancel();
        if (previous is not null) SetApiBusy(false);
        ChatApiTryConfirmation.Visibility = Visibility.Collapsed;
        ChatApiTryCaption.Text = "";
        if (clearDirectory)
        {
            _directoryService = null;
            _availableModels = [];
            _directoryNote = "";
            ChatApiDirectory.Visibility = Visibility.Collapsed;
            _updatingDirectory = true;
            try
            {
                ChatApiSearchBox.Text = "";
                ChatApiDiscoveredBox.ItemsSource = null;
                ChatApiDiscoveredBox.SelectedIndex = -1;
            }
            finally { _updatingDirectory = false; }
        }
        ApiCheckStatus(_directoryNote);
    }

    private void ChatApiStopTest_Click(object sender, RoutedEventArgs args)
    {
        if (_apiCheck is null) return;
        InvalidateApiCheck(clearDirectory: false);
        ApiCheckStatus(UiLanguage.Pick("已停止等待，未更改配置。", "Stopped waiting. No changes were saved."));
    }

    private void ChatApiSearch_TextChanged(object sender, TextChangedEventArgs args)
    {
        if (!_updatingDirectory && _availableModels.Count > 0 && EditingChatApi) FilterApiModels();
    }

    private void FilterApiModels()
    {
        var term = ChatApiSearchBox.Text.Trim();
        var filtered = term.Length == 0 ? _availableModels :
            _availableModels.Where(id => id.Contains(term, StringComparison.OrdinalIgnoreCase)).ToArray();
        _updatingDirectory = true;
        try
        {
            // Bind strings so the picker only realizes visible rows, even for large catalogs.
            ChatApiDiscoveredBox.ItemsSource = filtered;
            ChatApiDiscoveredBox.SelectedIndex = -1;
            ChatApiDiscoveredBox.IsEnabled = filtered.Count > 0;
            ChatApiDiscoveredBox.PlaceholderText = filtered.Count == 0
                ? UiLanguage.Pick("没有匹配项，可手填 ID", "No match. Enter an ID manually.")
                : UiLanguage.Pick($"选择模型（{filtered.Count}）", $"Choose a model ({filtered.Count})");
        }
        finally { _updatingDirectory = false; }
    }

    private void ChatApiDiscovered_SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        if (_updatingDirectory || !CanCheckApi || ChatApiDiscoveredBox.SelectedItem is not string model
            || !_availableModels.Contains(model, StringComparer.Ordinal)) return;
        // This only edits the existing ID field. Saving remains the sole write path.
        ChatApiModel.Text = model;
        if (SelectedApiModel is null)
            ApiCheckStatus(UiLanguage.Pick("已填入模型 ID，尚未保存。", "Model ID filled in. Nothing has been saved."));
    }

    private async void ChatApiFetch_Click(object sender, RoutedEventArgs args)
        => await CheckApiAsync(testModel: false);

    private void ChatApiTry_Click(object sender, RoutedEventArgs args)
    {
        if (!CanCheckApi || _apiCheck is not null) return;
        CancelApiRemoval();
        InvalidateApiCheck(clearDirectory: false);
        var preview = ValidatedPreview(testModel: true);
        if (preview is null) return;
        var host = preview.Profile.Endpoint.Authority;
        var model = preview.Profile.Model;
        var service = _apiServiceIndex < 0 ? UiLanguage.Pick("新服务", "New service")
            : UiLanguage.Pick($"服务 {_apiServiceIndex + 1}", $"Service {_apiServiceIndex + 1}");
        var keySource = _apiAddingModel || ChatApiKey.Password.Length == 0
            ? UiLanguage.Pick("已保存的密钥", "saved key") : UiLanguage.Pick("新填写的密钥", "newly entered key");
        var limit = Math.Min(preview.Profile.Options.MaxTokens ?? 128, 128);
        ChatApiTryCaption.Text = UiLanguage.Pick(
            $"{service}（{host}），使用{keySource}。将向 {model} 发送一条固定测试消息，要求只回复 OK。最多请求 {limit} 个输出词元，可能计费。不发送对话或草稿，也不保存回复。",
            $"{service} ({host}), {keySource}. Send one fixed message asking {model} to reply with OK, with up to {limit} output tokens. Charges may apply. No chat or draft is sent. The reply is not saved.");
        ChatApiTryConfirmation.Visibility = Visibility.Visible;
        ChatApiTryConfirmation.StartBringIntoView();
        ChatApiCancelTryButton.Focus(FocusState.Programmatic);
    }

    private void ChatApiCancelTry_Click(object sender, RoutedEventArgs args)
    {
        ChatApiTryConfirmation.Visibility = Visibility.Collapsed;
        ChatApiTryCaption.Text = "";
        ChatApiTryButton.Focus(FocusState.Programmatic);
    }

    private async void ChatApiConfirmTry_Click(object sender, RoutedEventArgs args)
    {
        if (ChatApiTryConfirmation.Visibility == Visibility.Visible)
            await CheckApiAsync(testModel: true);
    }

    private ChatApiConnection? ValidatedPreview(bool testModel)
    {
        try { return ReadPreview(testModel); }
        catch (ArgumentException error) { ApiCheckStatus(error.Message); }
        catch (InvalidOperationException)
        {
            ApiCheckStatus(UiLanguage.Pick("已存连接发生变化，请重新打开 API 连接后再试。",
                "The saved connection changed. Reopen API connections and try again."));
        }
        catch (Exception)
        {
            ApiCheckStatus(UiLanguage.Pick("无法读取此服务的配置。请检查配置后再试。",
                "Cannot read this service. Check the saved settings and try again."));
        }
        ChatApiDiscoveryStatus.StartBringIntoView();
        return null;
    }

    private bool CanReuseApiDirectory()
    {
        // Another window can replace a key without changing the URL or the service name.
        // Profile equality includes the saved revision. Never keep the preview connection.
        if (_directoryService is not { } service || service != SelectedApiService || _previewStore is null)
            return false;
        try { return _previewStore.LoadAll().Contains(service); }
        catch (Exception error) when (error is IOException or InvalidOperationException) { return false; }
    }

    private void ShowApiDirectory(ChatApiModelList result, ChatApiProtocol protocol)
    {
        _availableModels = result.Models;
        var count = _availableModels.Count;
        // OpenPreview accepts a blank key only for the original saved address and protocol.
        _directoryService = !result.Incomplete && count > 0 && ChatApiKey.Password.Length == 0
            ? SelectedApiService : null;
        var summary = result.Incomplete
            ? UiLanguage.Pick($"列表不完整，已取得 {count} 个模型。", $"Partial list. Received {count} models. ")
            : count == 0 ? UiLanguage.Pick("已连接，但目录没有可选模型。", "Connected. No selectable models were listed. ")
            : UiLanguage.Pick($"已连接，取得 {count} 个模型。", $"Connected. Received {count} models. ");
        _directoryNote = summary + (protocol == ChatApiProtocol.AzureOpenAI
            ? UiLanguage.Pick("请核对或手填部署名称。", "Verify or enter your deployment name.")
            : count == 0 ? UiLanguage.Pick("可手填模型 ID 后测试。", "Enter a model ID manually to test it.")
            : UiLanguage.Pick("列表不代表调用权限，可单独测试模型。", "Listing does not verify access. Test a model separately."));
        ApiCheckStatus(_directoryNote);
        if (count == 0) return;
        FilterApiModels();
        ChatApiDirectory.Visibility = Visibility.Visible;
    }

    private async Task CheckApiAsync(bool testModel)
    {
        if (!CanCheckApi || _apiCheck is not null) return;
        CancelApiRemoval();
        InvalidateApiCheck(clearDirectory: !testModel);
        // Validate again after confirmation so a stale credential can never be reused.
        var preview = ValidatedPreview(testModel);
        if (preview is null) return;
        using var request = new CancellationTokenSource();
        _apiCheck = request;
        _checkingApiModel = testModel;
        SetApiBusy(true);
        ApiCheckStatus(testModel
            ? UiLanguage.Pick("正在等待模型回复…", "Waiting for the model…")
            : UiLanguage.Pick("正在连接并获取模型列表…", "Connecting and loading models…"));
        ChatApiDiscoveryStatus.StartBringIntoView();
        try
        {
            if (testModel)
            {
                await ChatApiClient.TestModelAsync(preview, preview.Profile.Options.Stream ?? _original.StreamResponses,
                    TimeSpan.FromSeconds(45), request.Token);
                if (_apiCheck == request)
                    ApiCheckStatus(UiLanguage.Pick("测试成功，已收到所选模型的文字回复。未保存回复。",
                        "Model test passed. Received a text reply. It was not saved."));
            }
            else
            {
                var result = await ChatApiClient.ListModelsAsync(preview, TimeSpan.FromSeconds(20), request.Token);
                if (_apiCheck == request) ShowApiDirectory(result, preview.Profile.Protocol);
            }
        }
        catch (OperationCanceledException) when (request.IsCancellationRequested) { }
        catch (ChatApiRequestException error)
        {
            if (_apiCheck == request)
            {
                var message = UiLanguage.Pick(error.Message, error.EnglishMessage);
                ApiCheckStatus(testModel ? message : UiLanguage.Pick($"未能获取模型列表。{message} 仍可手填模型 ID。",
                    $"Could not load the list. {message} You can still enter a model ID."));
            }
        }
        catch (Exception)
        {
            if (_apiCheck == request)
                ApiCheckStatus(UiLanguage.Pick("测试未完成。请核对服务地址、协议和密钥，也可手填模型 ID。",
                    "Test incomplete. Check the URL, protocol and key. You can also enter a model ID."));
        }
        finally
        {
            if (_apiCheck == request)
            {
                _apiCheck = null;
                SetApiBusy(false);
            }
        }
    }
}
