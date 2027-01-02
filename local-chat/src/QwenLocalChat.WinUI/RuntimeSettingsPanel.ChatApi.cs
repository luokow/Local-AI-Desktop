using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class RuntimeSettingsPanel
{
    internal event Action<WorkspaceKind>? WorkspaceApiRequested;

    private void WorkspaceApiOpen_Click(object sender, RoutedEventArgs args)
    {
        if (sender is Button { Tag: string key } && WorkspaceIdentity.TryParse(key, out var area))
            WorkspaceApiRequested?.Invoke(area);
    }

    private string _apiChatId = "";
    private Func<string?>? _readChatScope;
    private Func<IReadOnlyList<ChatApiProfile>>? _readChatApi;
    private Func<string, ChatApiEdit, string, ChatApiProblem?>? _changeChatApi;
    private ChatApiProfile[][] _apiServices = [];
    private int _apiServiceIndex = -1, _apiModelIndex = -1;
    private int _apiInitialPreset, _apiCurrentPreset;
    private bool _apiFilling, _apiAddingModel, _apiUnreadable;
    private ChatApiAction? _apiRemoval;

    // Indices select rows in this one read. All writes use the original profile, including its revision.
    private ChatApiProfile? SelectedApiModel => _apiModelIndex < 0 ? null : _apiServices[_apiServiceIndex][_apiModelIndex];
    private ChatApiProfile? SelectedApiService => _apiServiceIndex < 0 ? null : _apiServices[_apiServiceIndex][0];
    private bool EditingChatApi => !_apiFilling && ChatApiEditor?.Visibility == Visibility.Visible;
    private bool ChatApiDirty => EditingChatApi && ChatApiFields.Visibility == Visibility.Visible
        && (ChatApiKey.Password.Length > 0 || ApiFormChanged());

    internal void BindChatApi(string chatId, Func<string?> scope, Func<IReadOnlyList<ChatApiProfile>> read,
        Func<string, ChatApiEdit, string, ChatApiProblem?> change, ChatApiStore previewStore, Func<IEnumerable<string?>>? linkedScopes = null)
    {
        if (_apiChatId != chatId) HideChatApi();
        _apiChatId = chatId;
        _readChatScope = scope;
        _readChatApi = read;
        _changeChatApi = change;
        _previewStore = previewStore;
        _linkedChatScopes = linkedScopes;
        ChatApiOpen.Visibility = Visibility.Visible;
    }

    private void InitializeChatApiFields()
    {
        Unloaded += (_, _) => InvalidateApiCheck(clearDirectory: true);
        foreach (var field in new[] { ChatApiName, ChatApiAddress, ChatApiModel, ChatApiMaxTokens, ChatApiTemperature })
            field.RegisterPropertyChangedCallback(TextBox.TextProperty, (box, _) =>
                ChatApiFieldChanged(box == ChatApiAddress, rename: box == ChatApiName));
    }

    private void ChatApiFields_SizeChanged(object sender, SizeChangedEventArgs args)
    {
        if (sender is not Grid row) return;
        var scale = Math.Max(1, _readingLayout.UiFontSize / 14d);
        var wide = args.NewSize.Width >= (UiLanguage.IsEnglish ? 600 : 520) * scale;
        row.RowSpacing = wide ? 0 : 8;
        // The shared compact style centers a capped field in a wider cell.
        // Keep header and input together at the same leading edge as the pickers.
        var cell = wide ? (args.NewSize.Width - (row.Children.Count - 1) * row.ColumnSpacing) / row.Children.Count
                        : args.NewSize.Width;
        for (var i = 0; i < row.Children.Count; i++)
        {
            if (row.Children[i] is not FrameworkElement field) continue;
            Grid.SetRow(field, wide ? 0 : i);
            Grid.SetColumn(field, wide ? i : 0);
            Grid.SetColumnSpan(field, wide ? 1 : row.Children.Count);
            if (field is TextBox or PasswordBox || field == ChatApiDiscoveredBox)
                field.Width = Math.Min(field.MaxWidth, Math.Max(field.MinWidth, Math.Floor(cell)));
        }
    }

    private static void FillApiChoices(ComboBox box, IEnumerable<string> choices)
    {
        box.SelectedIndex = -1;
        box.Items.Clear();
        foreach (var label in choices)
        {
            var item = new ComboBoxItem { Content = label, Tag = box.Items.Count.ToString(CultureInfo.InvariantCulture) };
            ToolTipService.SetToolTip(item, label);
            box.Items.Add(item);
        }
    }

    private static string ServiceLabel(ChatApiProfile service, int index)
    {
        var host = service.Endpoint.Authority;
        return string.IsNullOrWhiteSpace(service.ServiceName) || service.ServiceName == host
            ? $"{index + 1}. {host}" : $"{index + 1}. {service.ServiceName} ({host})";
    }

    private static int MatchApiPreset(ChatApiProfile? service)
    {
        if (service is null) return 0;
        var presets = ChatApiPresets.All;
        int fallback = -1;
        for (var i = 0; i < presets.Count; i++)
        {
            var preset = presets[i];
            if (preset.Protocol != service.Protocol) continue;
            if (fallback < 0) fallback = i;
            if (!string.IsNullOrWhiteSpace(preset.Address)
                && ChatApiProtocolInfo.ParseEndpoint(preset.Address, preset.Protocol).AbsoluteUri == service.Endpoint.AbsoluteUri)
                return i;
        }
        return fallback;
    }

    private void ChatApiOpen_Click(object sender, RoutedEventArgs args) => ShowChatApi();

    internal void ShowChatApi()
    {
        if (!EditingChatApi) LoadChatApi(null);
        if (EditingChatApi) FocusChatApi();
    }

    private bool LoadChatApi(string? savedScope)
    {
        string? problem = null;
        _apiUnreadable = false;
        _apiServices = [];
        try
        {
            if (_readChatApi is null) return false;
            _apiServices = _readChatApi().GroupBy(p => p.ServiceId).Select(g => g.ToArray()).ToArray();
        }
        catch (Exception error) when (error is IOException or InvalidOperationException)
        {
            problem = error.Message;
            _apiUnreadable = error is ChatApiStore.UnreadableCatalogException;
        }

        // This is a fresh snapshot. Even the same row number can now refer to a different service.
        _apiServiceIndex = _apiModelIndex = -1;
        ChatApiModelPicker.SelectedIndex = -1;
        ChatApiModelPicker.Items.Clear();
        FillApiChoices(ChatApiServicePicker, _apiServices.Select((g, i) => ServiceLabel(g[0], i)));
        FillApiChoices(ChatApiPresetBox, ChatApiPresets.All.Select(p => p.Name));
        var active = _readChatScope?.Invoke();
        var scope = savedScope ?? active;
        var service = Array.FindIndex(_apiServices, g => g.Any(p => p.ScopeId == scope));
        var model = service < 0 ? -1 : Array.FindIndex(_apiServices[service], p => p.ScopeId == scope);
        // Do not silently retarget an invalid conversation or choose among multiple providers.
        if (scope is null && _apiServices.Length == 1)
        {
            service = 0;
            if (_apiServices[0].Length == 1) model = 0;
        }
        ChatApiLocal.IsEnabled = active is not null;
        ChatApiSelection.Visibility = ChatApiActions.Visibility = _apiServices.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        ChatApiEditor.Visibility = Visibility.Visible;
        ChatApiOpen.Visibility = Visibility.Collapsed;
        ShowApiTarget(service, model, newService: problem is null && _apiServices.Length == 0);
        if (problem is not null) ChatApiStatus.Text = problem;
        else if (scope is not null && model < 0)
            ChatApiStatus.Text = UiLanguage.Pick("原连接已失效，请重新选择或切回本机。",
                "The previous connection is unavailable. Choose a model again or use local.");
        return problem is null && (savedScope is null || model >= 0);
    }

    private static string TokenText(ChatApiProfile? profile) => profile?.Options.MaxTokens?.ToString(CultureInfo.InvariantCulture) ?? "";
    private static string TemperatureText(ChatApiProfile? profile) => profile?.Options.Temperature?.ToString("R", CultureInfo.InvariantCulture) ?? "";
    private static int StreamIndex(ChatApiProfile? profile) => profile?.Options.Stream switch { true => 1, false => 2, _ => 0 };

    private void ShowApiTarget(int service, int model, bool newService = false, bool addModel = false)
    {
        // The completed directory and filter belong to the saved connection.
        // A selection, a running test and its confirmation belong to one model edit.
        var keepDirectory = service == _apiServiceIndex && CanReuseApiDirectory();
        InvalidateApiCheck(clearDirectory: !keepDirectory);
        _chatFacts.Reset(!keepDirectory);
        _apiFilling = true;
        try
        {
            CancelApiRemoval();
            if (keepDirectory) ChatApiDiscoveredBox.SelectedIndex = -1;
            ChatApiKey.Password = "";
            // A model selection can arrive while its popup is open. Leave its items intact.
            var serviceChanged = service != _apiServiceIndex;
            _apiServiceIndex = service;
            _apiModelIndex = model;
            _apiAddingModel = addModel;
            var provider = SelectedApiService;
            var selected = SelectedApiModel;
            var editable = newService || addModel || selected is not null;
            ChatApiServicePicker.SelectedIndex = service;
            if (serviceChanged)
                FillApiChoices(ChatApiModelPicker, service < 0 ? Array.Empty<string>() : _apiServices[service].Select(p => p.Model));
            ChatApiModelPicker.SelectedIndex = model;
            ChatApiModelPicker.IsEnabled = provider is not null;
            ChatApiAddModel.IsEnabled = provider is not null && !addModel;
            ChatApiNewService.IsEnabled = !newService;
            ChatApiFields.Visibility = ChatApiApply.Visibility = editable ? Visibility.Visible : Visibility.Collapsed;
            ChatApiServiceFields.Visibility = addModel ? Visibility.Collapsed : Visibility.Visible;
            ChatApiKey.IsEnabled = !addModel;
            ChatApiName.Text = provider?.ServiceName ?? "";
            _apiCurrentPreset = _apiInitialPreset = MatchApiPreset(provider);
            ChatApiPresetBox.SelectedIndex = _apiInitialPreset;
            ChatApiAddress.Text = provider?.Endpoint.AbsoluteUri ?? "";
            ChatApiKey.PlaceholderText = addModel
                ? UiLanguage.Pick("沿用此服务的密钥", "Uses the saved key")
                : provider is null ? UiLanguage.Pick("输入密钥", "Enter your API key")
                : UiLanguage.Pick("留空沿用原密钥", "Leave blank to keep key");
            ChatApiModel.Text = selected?.Model ?? "";
            ChatApiMaxTokens.Text = TokenText(selected);
            ChatApiTemperature.Text = TemperatureText(selected);
            ChatApiStream.SelectedIndex = StreamIndex(selected);
            ChatApiRemoveModel.Visibility = selected is not null ? Visibility.Visible : Visibility.Collapsed;
            ChatApiForget.Visibility = selected is not null || _apiUnreadable ? Visibility.Visible : Visibility.Collapsed;
            ChatApiForget.Content = _apiUnreadable ? UiLanguage.Pick("清除损坏的配置…", "Clear unreadable settings…")
                : UiLanguage.Pick("删除服务…", "Delete service…");
            ChatApiStatus.Text = newService ? UiLanguage.Pick("填好地址和密钥即可获取模型，也可手填模型 ID。保存时不发送请求。",
                    "Enter the URL and key to list models, or enter the model ID manually. Saving sends no request.")
                : addModel ? UiLanguage.Pick($"将模型添加到 {ServiceLabel(provider!, service)}。", $"Add a model to {ServiceLabel(provider!, service)}.")
                : selected is null ? UiLanguage.Pick("请选择服务和模型，或添加新服务。", "Choose a service and model, or add a service.")
                : _readChatScope?.Invoke() == selected.ScopeId
                    ? UiLanguage.Pick($"此对话正在使用 {selected.Model}。", $"This chat uses {selected.Model}.")
                    : UiLanguage.Pick("点「保存并用于此对话」后才会切换。", "Save and use in this chat to switch.");
            UpdateApiHint();
        }
        finally { _apiFilling = false; }
        UpdateApiActions();
    }

    private void UpdateApiHint()
    {
        var claude = ChatApiPresetBox.SelectedIndex >= 0
            && ChatApiPresets.All[ChatApiPresetBox.SelectedIndex].Protocol == ChatApiProtocol.Anthropic;
        ChatApiServiceHint.Text = (_apiAddingModel
            ? UiLanguage.Pick("新模型沿用此服务的地址和密钥。", "This model shares the service URL and key.")
            : SelectedApiService is null
                ? UiLanguage.Pick("填密钥前请核对地址和版本路径。密钥由当前 Windows 用户加密保存。", "Check the URL and version path before entering a key. Keys are encrypted for this Windows user.")
                : UiLanguage.Pick("换地址或协议请重填密钥。更改地址、协议或密钥后，此服务的所有模型都不再带上旧问答。改模型 ID 或参数只影响该模型。",
                    "Re-enter the key if you change the URL or protocol. Changing the URL, protocol or key starts fresh history for all models here. Model ID or option changes affect only that model."))
            + (claude ? UiLanguage.Pick(" 最大输出留空时为 4096。", " Default output limit: 4096 tokens.") : "");
    }

    private bool ApiFormChanged()
    {
        var provider = SelectedApiService;
        var model = SelectedApiModel;
        return ChatApiName.Text != (provider?.ServiceName ?? "")
            || ChatApiPresetBox.SelectedIndex != _apiInitialPreset
            || ChatApiAddress.Text != (provider?.Endpoint.AbsoluteUri ?? "")
            || ChatApiModel.Text != (model?.Model ?? "")
            || ChatApiMaxTokens.Text != TokenText(model) || ChatApiTemperature.Text != TemperatureText(model)
            || ChatApiStream.SelectedIndex != StreamIndex(model);
    }

    private string ApiReplacementHint()
    {
        if (SelectedApiModel is not { } current || ChatApiPresetBox.SelectedIndex < 0
            || string.IsNullOrWhiteSpace(ChatApiModel.Text)) return "";
        // Compare the ID that Save will use, including Gemini's optional models/ prefix.
        string id;
        try
        {
            id = ChatApiProtocolInfo.ValidateModel(ChatApiModel.Text, ChatApiPresets.All[ChatApiPresetBox.SelectedIndex].Protocol);
        }
        catch (ArgumentException) { return ""; }

        if (id == current.Model) return "";
        if (_apiServices[_apiServiceIndex].Any(profile => profile.Model == id))
            return UiLanguage.Pick("此服务已保存该模型。点「恢复已存内容」，再从「已存模型」中选择。",
                "This model is already saved. Restore saved values, then choose it under Saved model.");
        return UiLanguage.Pick("保存会替换当前模型。要保留原模型，点「恢复已存内容」放弃修改，再点「添加模型」。",
            "Saving will replace the current model. To keep it, choose Restore saved values to discard edits, then Add model.");
    }

    private void UpdateApiActions()
    {
        RefreshChatFacts();
        var dirty = ChatApiDirty;
        var hint = dirty ? ApiReplacementHint() : "";
        if (ChatApiReplacementHint.Text != hint)
        {
            ChatApiReplacementHint.Text = hint;
            ChatApiReplacementHint.Visibility = hint.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
        }
        ChatApiResetDraft.Visibility = dirty ? Visibility.Visible : Visibility.Collapsed;
        ChatApiResetDraft.Content = _apiAddingModel || _apiServiceIndex < 0
            ? UiLanguage.Pick("重置表单", "Reset form")
            : UiLanguage.Pick("恢复已存内容", "Restore saved values");
        ChatApiCancel.Content = dirty ? UiLanguage.Pick("放弃并关闭", "Discard and close") : UiLanguage.Pick("取消", "Cancel");
        ChatApiForget.IsEnabled = !dirty && (SelectedApiModel is not null || _apiUnreadable);
        ChatApiRemoveModel.IsEnabled = !dirty && SelectedApiModel is not null && _apiServices[_apiServiceIndex].Length > 1;
        QueueSaveHint();
    }

    private void ChatApiFieldChanged(bool clearKey, bool keyChanged = false, bool rename = false)
    {
        if (!EditingChatApi) return;
        CancelApiRemoval();
        // A display name doesn't change the request that already completed.
        if (!rename) _chatFacts.Reset(clearKey || keyChanged);
        // Directory reads don't use the model or its options. A trial always belongs
        // to the exact form shown at confirmation, including while it is in flight.
        if (clearKey || keyChanged || _apiCheck is null || _checkingApiModel)
            InvalidateApiCheck(clearDirectory: clearKey || keyChanged);
        if (ChatApiDiscoveredBox.SelectedItem is string model && ChatApiModel.Text != model)
            ChatApiDiscoveredBox.SelectedIndex = -1;
        if (clearKey && ChatApiKey.Password.Length > 0)
        {
            ChatApiKey.Password = "";
            ChatApiStatus.Text = UiLanguage.Pick("地址或协议已改，已清空刚输入的密钥。请核对地址后重新填写。",
                "The URL or protocol changed. Your draft key was cleared. Check the URL and re-enter the key.");
        }
        UpdateApiActions();
    }

    private void ChatApiKey_PasswordChanged(object sender, RoutedEventArgs args) => ChatApiFieldChanged(false, keyChanged: true);
    private void ChatApiStream_SelectionChanged(object sender, SelectionChangedEventArgs args) => ChatApiFieldChanged(false);

    private void ChatApiPreset_SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        var index = ChatApiPresetBox.SelectedIndex;
        if (!EditingChatApi || index < 0 || index == _apiCurrentPreset) return;
        var presets = ChatApiPresets.All;
        var preset = presets[index];
        var protocolChanged = _apiCurrentPreset < 0 || presets[_apiCurrentPreset].Protocol != preset.Protocol;
        _apiCurrentPreset = index;
        var address = ChatApiAddress.Text;
        var hasTemplate = !string.IsNullOrWhiteSpace(preset.Address);
        // A saved standard URL includes its endpoint suffix. Custom gateways may be displayed
        // under the first matching protocol preset, so the selected label alone is insufficient.
        var useCustom = !hasTemplate && !protocolChanged && !string.IsNullOrWhiteSpace(address)
            && !MatchesTemplate(address, preset.Protocol);
        var target = hasTemplate ? preset.Address : useCustom ? address : "";
        var clearedKey = ChatApiKey.Password.Length > 0 && (protocolChanged || target != address);
        if (target != address) ChatApiAddress.Text = target;
        ChatApiFieldChanged(protocolChanged || target != address);
        var note = hasTemplate
            ? UiLanguage.Pick("已填入所选预设的地址。使用自定义网关时，请核对或改填地址。",
                "The preset URL is filled in. Check or replace it if you use a custom gateway.")
            : useCustom
                ? UiLanguage.Pick("已保留手填网关，请核对服务地址。", "Your custom gateway was kept. Check the service URL.")
                : string.IsNullOrWhiteSpace(address)
                    ? UiLanguage.Pick("此预设需要手动填写服务地址。", "Enter a service URL for this preset.")
                    : UiLanguage.Pick("此预设没有默认地址，已清空原地址以免发往上一服务。请重新填写网关地址。",
                        "This preset has no default URL. The previous URL was cleared to avoid sending to the wrong service. Enter the gateway URL.");
        ChatApiStatus.Text = note + (clearedKey ? UiLanguage.Pick(" 已清空刚输入的密钥。", " The draft key was cleared.") : "");
        UpdateApiHint();
    }

    private static bool MatchesTemplate(string address, ChatApiProtocol protocol)
    {
        try
        {
            var endpoint = ChatApiProtocolInfo.ParseEndpoint(address, protocol).AbsoluteUri;
            return ChatApiPresets.All.Any(p => p.Protocol == protocol && !string.IsNullOrWhiteSpace(p.Address)
                && ChatApiProtocolInfo.ParseEndpoint(p.Address, protocol).AbsoluteUri == endpoint);
        }
        catch (ArgumentException) { return false; }
    }

    private bool CanLeaveApiTarget()
    {
        CancelApiRemoval();
        // A blocked switch leaves the original target and its entire draft in place.
        if (!ChatApiDirty) return true;
        _apiFilling = true;
        try
        {
            ChatApiServicePicker.SelectedIndex = _apiServiceIndex;
            ChatApiModelPicker.SelectedIndex = _apiModelIndex;
        }
        finally { _apiFilling = false; }
        ChatApiStatus.Text = UiLanguage.Pick("已保留当前修改。切换前请先保存或放弃更改。",
            "Your edits were kept. Save or discard changes before switching.");
        ChatApiStatus.StartBringIntoView();
        return false;
    }

    private void ChatApiService_SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        int index = ChatApiServicePicker.SelectedIndex;
        if (!EditingChatApi || index < 0 || index == _apiServiceIndex || !CanLeaveApiTarget()) return;
        ShowApiTarget(index, _apiServices[index].Length == 1 ? 0 : -1);
    }

    private void ChatApiModel_SelectionChanged(object sender, SelectionChangedEventArgs args)
    {
        int index = ChatApiModelPicker.SelectedIndex;
        if (!EditingChatApi || index < 0 || index == _apiModelIndex || !CanLeaveApiTarget()) return;
        ShowApiTarget(_apiServiceIndex, index);
    }

    private void ChatApiNewService_Click(object sender, RoutedEventArgs args)
    {
        if (!CanLeaveApiTarget()) return;
        ShowApiTarget(-1, -1, newService: true);
        ChatApiPresetBox.Focus(FocusState.Programmatic);
    }

    private void ChatApiAddModel_Click(object sender, RoutedEventArgs args)
    {
        if (SelectedApiService is null || !CanLeaveApiTarget()) return;
        ShowApiTarget(_apiServiceIndex, -1, addModel: true);
        ChatApiModel.Focus(FocusState.Programmatic);
    }

    private void ChatApiResetDraft_Click(object sender, RoutedEventArgs args)
        => ShowApiTarget(_apiServiceIndex, _apiModelIndex, newService: _apiServiceIndex < 0, addModel: _apiAddingModel);

    private void FocusChatApi()
    {
        if (_displayedSection != SettingsSectionKind.Text) SettingsSectionSelector.SelectedItem = TextSettingsSectionItem;
        ResetSettingsScroll(0);
        DispatcherQueue.TryEnqueue(() =>
        {
            if (_isClosing || !EditingChatApi) return;
            if (ChatApiSelection.Visibility == Visibility.Visible) ChatApiServicePicker.Focus(FocusState.Programmatic);
            else if (ChatApiFields.Visibility == Visibility.Visible) ChatApiPresetBox.Focus(FocusState.Programmatic);
            else ChatApiCancel.Focus(FocusState.Programmatic);
        });
    }

    private void HideChatApi()
    {
        if (ChatApiEditor?.Visibility != Visibility.Visible) return;
        InvalidateApiCheck(clearDirectory: true);
        _chatFacts.Reset(true);
        ChatApiFacts.Text = "";
        ChatApiEditor.Visibility = Visibility.Collapsed;
        ChatApiKey.Password = "";
        ChatApiName.Text = ChatApiAddress.Text = ChatApiModel.Text = "";
        ChatApiMaxTokens.Text = ChatApiTemperature.Text = "";
        ChatApiServicePicker.Items.Clear();
        ChatApiModelPicker.Items.Clear();
        ChatApiPresetBox.Items.Clear();
        _apiServices = [];
        _apiServiceIndex = _apiModelIndex = -1;
        CancelApiRemoval();
        ChatApiOpen.Visibility = Visibility.Visible;
        QueueSaveHint();
    }

    private void ChatApiApply_Click(object sender, RoutedEventArgs args) => FinishChatApi(ChatApiAction.Use);
    private void ChatApiLocal_Click(object sender, RoutedEventArgs args)
    {
        if (CanLeaveApiTarget()) FinishChatApi(ChatApiAction.Local);
    }
    private void ChatApiRemoveModel_Click(object sender, RoutedEventArgs args) => RequestApiRemoval(ChatApiAction.RemoveModel);
    private void ChatApiForget_Click(object sender, RoutedEventArgs args)
        => RequestApiRemoval(_apiUnreadable ? ChatApiAction.ClearUnreadable : ChatApiAction.RemoveService);

    private void RequestApiRemoval(ChatApiAction action)
    {
        if (ChatApiDirty || !EditingChatApi) return;
        var selected = SelectedApiModel;
        if (_apiUnreadable && action == ChatApiAction.ClearUnreadable)
            ChatApiConfirmText.Text = UiLanguage.Pick("确认清除无法读取的全部 API 配置和密钥？所有服务都需重新配置，对话会保留。",
                "Clear all unreadable API settings and keys? All services must be set up again. Chats will be kept.");
        else if (selected is not null)
        {
            var label = ServiceLabel(selected, _apiServiceIndex);
            var count = _apiServices[_apiServiceIndex].Length;
            if (action == ChatApiAction.RemoveModel && count < 2) return;
            ChatApiConfirmText.Text = action == ChatApiAction.RemoveModel
                ? UiLanguage.Pick($"从「{label}」删除模型「{selected.Model}」？保留此服务的密钥、其他模型和所有对话。",
                    $"Delete model “{selected.Model}” from “{label}”? The key, other models and chats will be kept.")
                : UiLanguage.Pick($"删除服务「{label}」及其密钥和全部 {count} 个模型？对话会保留，使用此服务的对话需重新选择。",
                    $"Delete service “{label}”, its key and all its models ({count})? Chats are kept. Choose a new connection in affected chats.");
        }
        else return;
        InvalidateApiCheck(clearDirectory: true);
        _apiRemoval = action;
        ChatApiConfirmation.Visibility = Visibility.Visible;
        ChatApiConfirmation.StartBringIntoView();
        ChatApiKeep.Focus(FocusState.Programmatic);
    }

    private void CancelApiRemoval()
    {
        _apiRemoval = null;
        ChatApiConfirmation.Visibility = Visibility.Collapsed;
    }

    private void ChatApiConfirmForget_Click(object sender, RoutedEventArgs args)
    {
        if (_apiRemoval is { } action && !ChatApiDirty && ChatApiConfirmation.Visibility == Visibility.Visible)
            FinishChatApi(action);
    }

    private void ChatApiKeep_Click(object sender, RoutedEventArgs args) => CancelApiRemoval();

    private void ChatApiCancel_Click(object sender, RoutedEventArgs args)
    {
        HideChatApi();
        CloseAfterChatApi();
    }

    private void CloseAfterChatApi()
    {
        // Applying a chat connection must not commit or discard pending local model settings.
        if (!IsDirty()) CloseRequested?.Invoke(this, EventArgs.Empty);
        else ChatApiOpen.Focus(FocusState.Programmatic);
    }

    private ChatApiOptions ReadApiOptions()
    {
        int? tokens = null;
        double? temperature = null;
        if (!string.IsNullOrWhiteSpace(ChatApiMaxTokens.Text))
        {
            if (!int.TryParse(ChatApiMaxTokens.Text.Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out var limit) || limit <= 0)
                throw new ArgumentException(UiLanguage.Pick("最大输出请填正整数，或留空。", "Use a positive integer for max output tokens or leave it blank."));
            tokens = limit;
        }
        if (!string.IsNullOrWhiteSpace(ChatApiTemperature.Text))
        {
            var text = ChatApiTemperature.Text.Trim();
            if ((!double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value)
                 && !double.TryParse(text, NumberStyles.Float, CultureInfo.CurrentCulture, out value)) || !double.IsFinite(value))
                throw new ArgumentException(UiLanguage.Pick("温度请填有效数字，或留空。", "Enter a valid temperature or leave it blank."));
            temperature = value;
        }
        return new ChatApiOptions(tokens, temperature, ChatApiStream.SelectedIndex switch { 1 => true, 2 => false, _ => null });
    }

    private void FinishChatApi(ChatApiAction action)
    {
        if (_changeChatApi is null || _isClosing || !EditingChatApi) return;
        CancelApiRemoval();
        InvalidateApiCheck(clearDirectory: false);
        var apply = action == ChatApiAction.Use;
        var addModel = apply && _apiAddingModel;
        var expected = addModel ? SelectedApiService : SelectedApiModel;
        if (apply && (ChatApiFields.Visibility != Visibility.Visible || ChatApiPresetBox.SelectedIndex < 0)) return;
        ChatApiProblem? problem;
        try
        {
            var edit = new ChatApiEdit(action, expected, addModel,
                ChatApiName.Text, apply ? ChatApiPresets.All[ChatApiPresetBox.SelectedIndex].Protocol : ChatApiProtocol.ChatCompletions,
                ChatApiAddress.Text, ChatApiModel.Text, apply ? ReadApiOptions() : new ChatApiOptions(),
                apply ? CurrentChatFacts() : null);
            problem = _changeChatApi(_apiChatId, edit, apply && !addModel ? ChatApiKey.Password : "");
        }
        catch (ArgumentException error) { problem = new(error.Message); }
        if (problem is not null)
        {
            // Never retry "add" or submit the draft key twice after the catalog committed.
            // Reload by the exact saved scope, without changing the conversation route.
            if (problem.ReloadCatalog)
            {
                HideChatApi();
                if (!LoadChatApi(problem.SavedScope))
                {
                    ChatApiStatus.StartBringIntoView();
                    return;
                }
            }
            ChatApiStatus.Text = problem.Message;
            ChatApiStatus.StartBringIntoView();
            return;
        }
        HideChatApi();
        CloseAfterChatApi();
    }
}
