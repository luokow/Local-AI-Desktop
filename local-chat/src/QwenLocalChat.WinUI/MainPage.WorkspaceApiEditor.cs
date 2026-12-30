using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _editingWorkspaceApi;

    private async void OpenWorkspaceApi(WorkspaceKind area)
    {
        if (_disposed || _editingWorkspaceApi || _shared.Paths == null || XamlRoot == null) return;
        _editingWorkspaceApi = true;
        try
        {
            // A pending task can belong to a different draft, including after a restart.
            if (area == WorkspaceKind.Video) EnsureVideoPanel();
            if (area == WorkspaceKind.Hanhua) EnsureHanhuaPanel();
            if (area == WorkspaceKind.Video && CurrentApiArea == area && VideoPanel.ActiveSession.ApiPending != null)
            {
                await VideoPanel.OfferEndTrackingAsync();
                return;
            }
            var store = ApiStore(area);
            IReadOnlyList<ChatApiProfile> profiles;
            try { profiles = store.LoadAll(); }
            catch (ChatApiStore.UnreadableCatalogException error)
            {
                if (ApiBlocked(area) is { } reason) throw new InvalidOperationException(reason);
                if (!await WorkspaceConfirmation.AskAsync(this, "WorkspaceApiReset",
                    Pick("清除损坏的连接？", "Clear damaged connections?"), error.Message,
                    Pick("清除此模块的连接", "Clear this workspace"))) return;
                store.ClearUnreadable();
                profiles = store.LoadAll();
            }
            await EditWorkspaceApiAsync(area, store, profiles);
        }
        catch (Exception error) { if (!_disposed) ShowQuickModelError(error.Message); }
        finally
        {
            _editingWorkspaceApi = false;
            _workspaceApiLabels.Remove(area);
            RefreshWorkspaceApi(area);
        }
    }

    private static Button WorkspaceApiButton(string id, string text) => Identify(new Button
    {
        Content = text,
        Style = (Style)Application.Current.Resources["ToolbarButtonStyle"]
    }, "WorkspaceApi" + id);

    private async Task EditWorkspaceApiAsync(WorkspaceKind area, ChatApiStore store, IReadOnlyList<ChatApiProfile> all)
    {
        string? owner = area == CurrentApiArea ? MenuSessionId : null;
        var scope = CurrentApiScope(area);
        var (title, mode, placeholder, sample) = area switch
        {
            WorkspaceKind.Image => (Pick("生图 API", "Image API"), ChatApiProtocol.OpenAIImages,
                "https://api.openai.com/v1", "gpt-image-2.6-flare"),
            WorkspaceKind.Video => (Pick("视频 API", "Video API"), ChatApiProtocol.DashScopeVideo,
                "https://<workspace>.cn-beijing.maas.aliyuncs.com/api/v1", "wan3.0-video"),
            _ => (Pick("汉化 API", "Translation API"), ChatApiProtocol.QwenMt,
                "https://<workspace>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", "qwen-mt-plus"),
        };
        var options = area == WorkspaceKind.Hanhua
            ? new[] { (mode.ToString(), "Qwen-MT"), (nameof(ChatApiProtocol.TranslationChat), "Chat Completions") }
            : [(mode.ToString(), area == WorkspaceKind.Video ? "DashScope  Wan 3.0" : "OpenAI Images  PNG")];
        var picker = ChatChoice(Pick("已存服务和模型", "Saved services and models"), "WorkspaceApiSaved",
            all.Select(p => (p.ScopeId, $"{ApiNumber(all, p)}. {ApiLabel(p)}")), scope ?? "");
        var create = WorkspaceApiButton("New", Pick("添加服务", "Add service"));
        var add = WorkspaceApiButton("AddModel", Pick("添加模型", "Add model"));
        var reset = WorkspaceApiButton("Reset", Pick("放弃更改", "Discard edits"));
        var local = WorkspaceApiButton("Local", Pick("切回本机", "Use local"));
        var name = ChatField("WorkspaceApiName", Pick("服务名称（选填）", "Service name (optional)"), "");
        var protocol = ChatChoice(Pick("协议", "Protocol"), "WorkspaceApiProtocol", options, mode.ToString());
        var address = ChatField("WorkspaceApiAddress", Pick("服务地址", "Service URL"), "");
        var key = Identify(new PasswordBox { Header = "API Key", PasswordRevealMode = PasswordRevealMode.Hidden },
            "WorkspaceApiKey");
        AutomationProperties.SetName(key, "API Key");
        var model = ChatField("WorkspaceApiModel", Pick("模型 ID", "Model ID"), "");
        foreach (var field in new Control[] { name, address, key, model })
        {
            field.BorderThickness = new Thickness(1);
            field.CornerRadius = new CornerRadius(6);
            field.BorderBrush = (Brush)Application.Current.Resources["StrongBorderBrush"];
            field.Background = (Brush)Application.Current.Resources["SurfaceBrush"];
        }
        var fetch = WorkspaceApiButton("Fetch", Pick("获取模型", "List models"));
        var directory = ChatChoice(Pick("从列表填入", "Fill from list"), "WorkspaceApiModels", [], "");
        var delete = WorkspaceApiButton("RemoveService", Pick("删除服务…", "Delete service…"));
        var remove = WorkspaceApiButton("RemoveModel", Pick("删除模型…", "Delete model…"));
        var message = Identify(ChatNote(""), "WorkspaceApiMessage");
        var help = ChatNote(owner == null
            ? Pick("仅保存连接。回到对应稿件后，从模型菜单选用。", "Save here, then choose the connection in the draft’s model menu.")
            : Pick("仅此稿选用。发送前会列出外发内容和服务地址。", "Applies to this draft. Review the data and destination before sending."));
        var form = new StackPanel { Spacing = 9 };
        form.Children.Add(help);
        form.Children.Add(picker);
        form.Children.Add(new ChipWrapPanel { Children = { create, add, reset, local } });
        form.Children.Add(options.Length > 1 ? protocol : ChatNote(options[0].Item2));
        form.Children.Add(name);
        form.Children.Add(address);
        form.Children.Add(key);
        form.Children.Add(model);
        form.Children.Add(fetch);
        form.Children.Add(directory);
        form.Children.Add(new ChipWrapPanel { Children = { remove, delete } });
        form.Children.Add(message);
        var dialog = Identify(ChatDialog(title, form, owner == null ? Pick("保存","Save") :
            Pick("保存并选用","Save and use"), owner == null ? null : Pick("仅保存","Save only")), "WorkspaceApiEditor");
        ChatApiProfile? edit = null;
        bool adding = false, filling = false, alive = true, saved = false;
        CancellationTokenSource? lookup = null;

        void Show(string text)
        {
            message.Text = text;
            message.Visibility = string.IsNullOrEmpty(text) ? Visibility.Collapsed : Visibility.Visible;
            if (message.IsLoaded && text != "") message.StartBringIntoView();
        }
        void ClearList()
        {
            lookup?.Cancel();
            lookup = null;
            directory.Items.Clear();
            directory.Visibility = Visibility.Collapsed;
            fetch.IsEnabled = true;
        }
        void Hint()
        {
            var chat = ChoiceKey(protocol) == nameof(ChatApiProtocol.TranslationChat);
            address.PlaceholderText = chat ? "https://api.openai.com/v1" : placeholder;
            model.PlaceholderText = chat ? Pick("选择或填写服务商提供的模型 ID","Choose or enter the provider’s model ID") : sample;
        }
        void Fill(ChatApiProfile? profile, bool newModel = false)
        {
            filling = true;
            ClearList();
            edit = profile;
            adding = newModel;
            picker.Visibility = create.Visibility = all.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
            picker.SelectedIndex = profile == null ? -1 : all.ToList().IndexOf(profile);
            add.Visibility = profile != null && !adding ? Visibility.Visible : Visibility.Collapsed;
            local.Visibility = owner != null && scope != null ? Visibility.Visible : Visibility.Collapsed;
            protocol.SelectedIndex = profile?.Protocol == ChatApiProtocol.TranslationChat ? 1 : 0;
            protocol.IsEnabled = options.Length > 1 && !adding;
            name.Text = profile?.ServiceName ?? "";
            address.Text = profile?.Endpoint.AbsoluteUri ?? "";
            key.Password = "";
            key.PlaceholderText = profile == null ? Pick("仅在此 Windows 帐户加密保存", "Encrypted for this Windows account")
                : Pick("留空沿用原密钥", "Leave blank to keep the saved key");
            name.IsEnabled = address.IsEnabled = key.IsEnabled = !adding;
            model.Text = adding ? "" : profile?.Model ?? "";
            delete.Visibility = add.Visibility;
            remove.Visibility = profile != null && !adding && all.Count(p => p.ServiceId == profile.ServiceId) > 1
                ? Visibility.Visible : Visibility.Collapsed;
            fetch.Visibility = area == WorkspaceKind.Video ? Visibility.Collapsed : Visibility.Visible;
            reset.Visibility = newModel ? Visibility.Visible : Visibility.Collapsed;
            Hint();
            filling = false;
            Show(adding ? Pick("新模型沿用此服务的地址、协议和密钥。", "The new model uses this service’s URL, protocol and key.")
                : profile != null && all.Count(p => p.ServiceId == profile.ServiceId) > 1
                    ? Pick("更改地址、协议或密钥会影响此服务的全部模型，旧稿需要重新选择。",
                        "URL, protocol and key changes affect every model on this service. Select the connection again in older drafts.") : "");
        }
        void Changed(bool route = false, bool secret = false)
        {
            if (filling) return;
            if (route || secret) ClearList();
            bool cleared = route && key.Password.Length > 0;
            if (route) { Hint(); key.Password = ""; }
            reset.Visibility = Visibility.Visible;
            Show(cleared ? Pick("地址或协议更改，请为新地址重新输入密钥。", "The route changed. Enter a key for this destination.") : "");
        }
        Fill(all.FirstOrDefault(p => p.ScopeId == scope) ?? all.FirstOrDefault());
        picker.SelectionChanged += (_, _) =>
        {
            if (!filling && picker.SelectedIndex >= 0) Fill(all[picker.SelectedIndex]);
        };
        create.Click += (_, _) => Fill(null);
        add.Click += (_, _) => { if (edit != null) Fill(edit, true); };
        reset.Click += (_, _) => Fill(edit ?? all.FirstOrDefault(p => p.ScopeId == scope) ?? all.FirstOrDefault());
        name.TextChanged += (_, _) => Changed();
        protocol.SelectionChanged += (_, _) => Changed(route: true);
        address.TextChanged += (_, _) => Changed(route: true);
        key.PasswordChanged += (_, _) => Changed(secret: true);
        model.TextChanged += (_, _) => Changed();
        directory.SelectionChanged += (_, _) => { if (directory.SelectedItem is string id) model.Text = id; };

        ChatApiProtocol Protocol() => Enum.Parse<ChatApiProtocol>(ChoiceKey(protocol));
        fetch.Click += async (_, _) =>
        {
            ClearList();
            using var request = new CancellationTokenSource();
            lookup = request;
            fetch.IsEnabled = false;
            try
            {
                var connection = store.OpenPreview(edit, Protocol(), address.Text, key.Password);
                Show(Pick("正在读取模型列表…", "Loading models…"));
                var result = await ChatApiClient.ListModelsAsync(connection, TimeSpan.FromSeconds(15), request.Token);
                if (request.IsCancellationRequested || !alive) return;
                foreach (var id in result.Models) directory.Items.Add(id);
                directory.Visibility = result.Models.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
                Show(Pick($"读到 {result.Models.Count} 个模型。请核对模型是否支持所选协议，也可以手填 ID。",
                    $"Found {result.Models.Count} models. Check protocol support or enter the ID manually.") +
                    (result.Incomplete ? Pick(" 列表不完整。"," Partial list.") : ""));
            }
            catch (Exception error) { if (alive && !request.IsCancellationRequested) Show(error.Message); }
            finally
            {
                if (lookup == request) { lookup = null; fetch.IsEnabled = true; }
            }
        };

        bool Save(bool select)
        {
            try
            {
                if (ApiBlocked(area, edit?.ServiceId) is { } reason) throw new InvalidOperationException(reason);
                if (select && (owner == null || CurrentApiArea != area || owner != MenuSessionId || CurrentApiScope(area) != scope))
                    throw new InvalidOperationException(Pick("稿件已切换，请重新打开连接。","The draft changed. Reopen connections."));
                var serviceName = edit != null && edit.ServiceName == edit.Endpoint.Authority && name.Text == edit.ServiceName
                    ? "" : name.Text;
                var profile = store.SaveModel(edit, adding, serviceName, Protocol(), address.Text, model.Text, key.Password, new());
                saved = true;
                _workspaceApiLabels.Remove(area);
                if (select) SelectWorkspaceApi(area, owner!, profile);
                return true;
            }
            catch (Exception error)
            {
                Show((saved ? Pick("已保存连接，未能选用。", "Saved, but could not apply. ") : "") + error.Message);
                return false;
            }
        }
        dialog.PrimaryButtonClick += (_, args) => args.Cancel = !Save(owner != null);
        dialog.SecondaryButtonClick += (_, args) => args.Cancel = !Save(false);
        bool? deleteService = null;
        delete.Click += (_, _) => { deleteService = true; dialog.Hide(); };
        remove.Click += (_, _) => { deleteService = false; dialog.Hide(); };
        local.Click += (_, _) =>
        {
            try { SelectWorkspaceApi(area,owner!,null); dialog.Hide(); }
            catch (Exception error) { Show(error.Message); }
        };
        try { await dialog.ShowAsync(); }
        finally { alive = false; lookup?.Cancel(); key.Password = ""; }
        if (deleteService is not { } whole || edit == null || _disposed) return;
        var target = whole ? $"{edit.ServiceName}  {edit.Endpoint.Authority} ({all.Count(p => p.ServiceId == edit.ServiceId)})" : ApiLabel(edit);
        var selecting = owner != null && (edit.ScopeId == scope || whole &&
            all.Any(p => p.ScopeId == scope && p.ServiceId == edit.ServiceId));
        var effect = selecting
            ? Pick("当前稿会切回本机。其他稿件保留，使用前请重新选择连接。",
                "This draft will switch to local. Other drafts are kept and need a new connection.")
            : Pick("原稿保留，受影响的稿件需要重新选择连接。",
                "Drafts are kept. Select a new connection in any affected draft.");
        if (!await WorkspaceConfirmation.AskAsync(this, "WorkspaceApiDelete",
            whole ? Pick("删除服务和全部模型？", "Delete service and all models?") : Pick("删除这个模型？", "Delete model?"),
            target + "\n" + effect,
            Pick("删除", "Delete"))) return;
        if (ApiBlocked(area, edit.ServiceId) is { } problem) throw new InvalidOperationException(problem);
        if (whole) store.RemoveService(edit); else store.RemoveModel(edit);
        if (selecting && CurrentApiArea == area && MenuSessionId == owner && CurrentApiScope(area) == scope)
        {
            try { SelectWorkspaceApi(area, owner!, null); }
            catch (Exception error)
            {
                throw new InvalidOperationException(Pick("已删除连接，当前稿未能切回本机。", "Connection removed. Could not switch this draft to local. ") + error.Message);
            }
        }
    }
}
