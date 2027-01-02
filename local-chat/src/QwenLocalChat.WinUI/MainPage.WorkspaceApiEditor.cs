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
        // Manage the draft selected in the menu. A queued translation keeps its own header and recipient.
        var scope = ChoiceScope(area);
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
        string RowLabel(ChatApiProfile p) => $"{ApiNumber(all, p)}. {ApiLabel(p)}";
        var picker = ChatChoice(Pick("已存服务和模型", "Saved services and models"), "WorkspaceApiSaved",
            all.Select(p => (p.ScopeId, RowLabel(p))), scope ?? "");
        var create = WorkspaceApiButton("New", Pick("添加服务", "Add service"));
        var add = WorkspaceApiButton("AddModel", Pick("添加模型", "Add model"));
        var reset = WorkspaceApiButton("DiscardEdits", Pick("恢复已存内容", "Restore saved values"));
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
        help.Text += Pick(" 密钥由当前 Windows 帐户加密保存。", " Keys are encrypted for this Windows account.");
        form.Children.Add(help);
        form.Children.Add(picker);
        form.Children.Add(new ChipWrapPanel { Children = { create, add, reset, local } });
        form.Children.Add(options.Length > 1 ? protocol : ChatNote(options[0].Item2));
        form.Children.Add(name);
        form.Children.Add(address);
        form.Children.Add(key);
        form.Children.Add(model);
        var view = new ApiEvidenceView();
        var details = Identify(ChatNote(""), "WorkspaceApiFacts");
        var scopeNote = Identify(ChatNote(""), "WorkspaceApiScope");
        var evidence = Identify(new Expander
        {
            Header = Pick("服务能力与试发详情", "Service capabilities and test details"),
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = details
        }, "WorkspaceApiEvidence");
        var dialog = Identify(ChatDialog(title, form, owner == null ? Pick("保存","Save") :
            Pick("保存并选用","Save and use"), owner == null ? null : Pick("仅保存","Save only")), "WorkspaceApiEditor");
        Identify((ScrollViewer)dialog.Content, "WorkspaceApiForm");
        ChatApiProfile? edit = null;
        bool adding = false, filling = false, alive = true;
        CancellationTokenSource? lookup = null;

        void Show(string text)
        {
            message.Text = text;
            message.Visibility = string.IsNullOrEmpty(text) ? Visibility.Collapsed : Visibility.Visible;
            if (!message.IsLoaded || text.Length == 0) return;
            // Fill can replace a short note with a wrapped error in the same click.
            // Wait for the final layout before WinUI reads the target's render bounds.
            message.DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
            {
                if (!message.IsLoaded || message.Text != text) return;
                message.UpdateLayout();
                message.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false });
            });
        }
        ChatApiProtocol Protocol() => Enum.Parse<ChatApiProtocol>(ChoiceKey(protocol));
        ChatApiProfile? SavedTarget() => edit != null && !adding && key.Password.Length == 0 &&
            edit.Protocol == Protocol() && edit.Endpoint.AbsoluteUri == address.Text && edit.Model == model.Text ? edit : null;
        ApiModelEvidence CurrentFacts() => view.For(adding ? null : edit, Protocol(), address.Text, model.Text, key.Password.Length == 0);

        WorkspaceApiTrials trials = null!;
        trials = new WorkspaceApiTrials(area, store, fetch, form,
            () => store.OpenPreview(edit, Protocol(), address.Text, key.Password, model.Text),
            SavedTarget,
            () => (edit == null ? Pick("新服务", "New service") : Pick($"服务 {ApiNumber(all, edit)}", $"Service {ApiNumber(all, edit)}")) +
                (key.Password.Length == 0 ? Pick("  已保存的密钥", "  saved key") : Pick("  新填写的密钥", "  new key")),
            Show, Receive, ClearList);
        form.Children.Add(directory);
        form.Children.Add(scopeNote);
        form.Children.Add(evidence);
        form.Children.Add(new ChipWrapPanel { Children = { remove, delete } });
        form.Children.Add(message);

        void Receive(ApiTrialReceipt receipt)
        {
            if (!alive) return;
            if (receipt != ApiTrialReceipt.None) view.Received(receipt);
            if (area == WorkspaceKind.Video && SavedTarget() is { } target)
            {
                try
                {
                    var current = store.Open(target).Profile;
                    edit = current;
                    all = all.Select(row => row.ScopeId == current.ScopeId ? current : row).ToArray();
                }
                catch (Exception) { Show(Pick("已存连接已变化，请重新打开。", "Saved connection changed. Reopen this editor.")); }
            }
            Refresh();
        }
        bool Dirty() => key.Password.Length != 0 || address.Text != (edit?.Endpoint.AbsoluteUri ?? "") ||
            model.Text != (adding ? "" : edit?.Model ?? "") || name.Text != (edit?.ServiceName ?? "") ||
            Protocol() != (edit?.Protocol ?? mode);
        void Refresh()
        {
            var dirty = Dirty();
            dialog.CloseButtonText = dirty ? Pick("放弃并关闭", "Discard and close") : Pick("取消", "Cancel");
            reset.Visibility = dirty || adding || edit == null && all.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            reset.Content = adding ? Pick("返回已存模型", "Return to saved model")
                : edit == null && all.Count > 0 ? Pick("返回已存连接", "Return to saved connection")
                : edit == null ? Pick("重置表单", "Reset form")
                : Pick("恢复已存内容", "Restore saved values");
            details.Text = ApiEvidenceView.Describe(Protocol(), CurrentFacts());
            scopeNote.Text = ApiEvidenceView.Scope(edit, all, LinkedDraftScopes(area), scope) + trials.Refresh();
            key.PlaceholderText = edit == null || address.Text != edit.Endpoint.AbsoluteUri || Protocol() != edit.Protocol
                ? Pick("输入此地址的密钥", "Enter the key for this URL") : Pick("留空沿用原密钥", "Leave blank to keep the saved key");
        }
        bool CanLeave()
        {
            if (!Dirty() && !trials.Running) return true;
            filling = true;
            try { picker.SelectedIndex = edit == null ? -1 : all.ToList().FindIndex(p => p.ScopeId == edit.ScopeId); }
            finally { filling = false; }
            Show(trials.Running ? Pick("请先停止等待再切换。", "Stop waiting before switching.") :
                Pick("已保留当前修改。切换前请先保存或放弃更改。", "Edits kept. Save or discard them before switching."));
            return false;
        }
        void ClearList()
        {
            lookup?.Cancel();
            lookup = null;
            directory.Items.Clear();
            directory.Visibility = Visibility.Collapsed;
            view.Directory = null;
            trials.Listing(false);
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
            trials.Invalidate();
            view.Reset(true);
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
            name.IsEnabled = address.IsEnabled = key.IsEnabled = !adding;
            model.Text = adding ? "" : profile?.Model ?? "";
            delete.Visibility = add.Visibility;
            remove.Visibility = profile != null && !adding && all.Count(p => p.ServiceId == profile.ServiceId) > 1
                ? Visibility.Visible : Visibility.Collapsed;
            Hint();
            Refresh();
            filling = false;
            Show(adding ? Pick("新模型沿用此服务的地址、协议和密钥。", "The new model uses this service’s URL, protocol and key.")
                : profile != null && all.Count(p => p.ServiceId == profile.ServiceId) > 1
                    ? Pick("更改地址、协议或密钥会影响此服务的全部模型，旧稿需要重新选择。",
                        "URL, protocol and key changes affect every model on this service. Select the connection again in older drafts.") : "");
        }
        void Changed(bool route = false, bool secret = false, bool rename = false)
        {
            if (filling || !alive) return;
            trials.Invalidate();
            if (!rename) view.Reset(route || secret);
            if (route || secret) ClearList();
            if (directory.SelectedItem is string chosen && chosen != model.Text) directory.SelectedIndex = -1;
            bool cleared = route && key.Password.Length > 0;
            if (route) { Hint(); key.Password = ""; }
            Refresh();
            Show(cleared ? Pick("地址或协议更改，请为新地址重新输入密钥。", "The route changed. Enter a key for this destination.") : "");
        }
        Fill(all.FirstOrDefault(p => p.ScopeId == scope) ?? all.FirstOrDefault());
        picker.SelectionChanged += (_, _) =>
        {
            if (!filling && picker.SelectedIndex >= 0 && CanLeave()) Fill(all[picker.SelectedIndex]);
        };
        create.Click += (_, _) => { if (CanLeave()) Fill(null); };
        add.Click += (_, _) => { if (edit != null && CanLeave()) Fill(edit, true); };
        reset.Click += (_, _) => Fill(edit ?? all.FirstOrDefault(p => p.ScopeId == scope) ?? all.FirstOrDefault());
        name.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => Changed(rename: true));
        protocol.SelectionChanged += (_, _) => Changed(route: true);
        address.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => Changed(route: true));
        // PasswordChanged can arrive after Fill and erase a selection failure.
        // Handle the change while programmatic edits are still marked as such.
        key.PasswordChanging += (_, _) => Changed(secret: true);
        model.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => Changed());
        directory.SelectionChanged += (_, _) => { if (directory.SelectedItem is string id) model.Text = id; };

        fetch.Click += async (_, _) =>
        {
            if (trials.Running || lookup != null) return;
            ClearList();
            Refresh();
            using var request = new CancellationTokenSource();
            lookup = request;
            trials.Listing(true);
            try
            {
                var connection = store.OpenPreview(edit, Protocol(), address.Text, key.Password);
                Show(Pick("正在读取模型列表…", "Loading models…"));
                var result = await ChatApiClient.ListModelsAsync(connection, TimeSpan.FromSeconds(15), request.Token);
                if (request.IsCancellationRequested || !alive) return;
                view.Directory = result;
                Refresh();
                foreach (var id in result.Models) directory.Items.Add(id);
                directory.Visibility = result.Models.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
                Show(Pick($"读到 {result.Models.Count} 个模型。请核对模型是否支持所选协议，也可以手填 ID。",
                    $"Found {result.Models.Count} models. Check protocol support or enter the ID manually.") +
                    (result.Incomplete ? Pick(" 列表不完整。"," Partial list.") : ""));
            }
            catch (ChatApiRequestException error)
            {
                if (alive && !request.IsCancellationRequested) Show(Pick(error.Message, error.EnglishMessage));
            }
            catch (Exception error) { if (alive && !request.IsCancellationRequested) Show(error.Message); }
            finally
            {
                if (alive && lookup == request) { lookup = null; trials.Listing(false); }
            }
        };

        bool Save(bool select)
        {
            ChatApiProfile? saved = null;
            try
            {
                if (trials.Running) throw new InvalidOperationException(Pick("请先停止等待。", "Stop waiting first."));
                if (ApiBlocked(area, edit?.ServiceId) is { } reason) throw new InvalidOperationException(reason);
                if (select && (owner == null || CurrentApiArea != area || owner != MenuSessionId || ChoiceScope(area) != scope))
                    throw new InvalidOperationException(Pick("稿件已切换，请重新打开连接。","The draft changed. Reopen connections."));
                var serviceName = edit != null && edit.ServiceName == edit.Endpoint.Authority && name.Text == edit.ServiceName
                    ? "" : name.Text;
                saved = store.SaveModel(edit, adding, serviceName, Protocol(), address.Text, model.Text, key.Password, new(), CurrentFacts());
                _workspaceApiLabels.Remove(area);
                if (select) SelectWorkspaceApi(area, owner!, saved);
                return true;
            }
            catch (Exception error)
            {
                if (saved == null) { Show(error.Message); return false; }
                // The catalog committed, but the draft did not. Retry from the saved row,
                // never from Add service / Add model or an obsolete service revision.
                ChatApiProfile current;
                try
                {
                    all = store.LoadAll();
                    current = all.Single(p => p.ScopeId == saved.ScopeId);
                }
                catch (Exception reload) when (reload is IOException or InvalidOperationException)
                {
                    alive = false;
                    ClearList();
                    key.Password = "";
                    dialog.IsPrimaryButtonEnabled = dialog.IsSecondaryButtonEnabled = false;
                    form.Children.Clear();
                    form.Children.Add(message);
                    Show(Pick("已保存连接，未能选用。无法重新读取，请关闭后重新打开。",
                        "Saved, but could not apply or reload. Close and reopen connections."));
                    return false;
                }
                filling = true;
                picker.Items.Clear();
                foreach (var p in all)
                    picker.Items.Add(new ComboBoxItem { Tag = p.ScopeId, Content = RowLabel(p) });
                Fill(current);
                Show(Pick("已保存连接，未能选用。", "Saved, but could not apply. ") + error.Message);
                return false;
            }
        }
        dialog.PrimaryButtonClick += (_, args) => args.Cancel = !Save(owner != null);
        dialog.SecondaryButtonClick += (_, args) => args.Cancel = !Save(false);
        bool? deleteService = null;
        delete.Click += (_, _) => { if (!CanLeave()) return; deleteService = true; dialog.Hide(); };
        remove.Click += (_, _) => { if (!CanLeave()) return; deleteService = false; dialog.Hide(); };
        local.Click += (_, _) =>
        {
            if (!CanLeave()) return;
            try { SelectWorkspaceApi(area,owner!,null); dialog.Hide(); }
            catch (Exception error) { Show(error.Message); }
        };
        try { await dialog.ShowAsync(); }
        finally { alive = false; trials.Invalidate(); lookup?.Cancel(); key.Password = ""; }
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
        if (selecting && CurrentApiArea == area && MenuSessionId == owner && ChoiceScope(area) == scope)
        {
            try { SelectWorkspaceApi(area, owner!, null); }
            catch (Exception error)
            {
                throw new InvalidOperationException(Pick("已删除连接，当前稿未能切回本机。", "Connection removed. Could not switch this draft to local. ") + error.Message);
            }
        }
    }
}
