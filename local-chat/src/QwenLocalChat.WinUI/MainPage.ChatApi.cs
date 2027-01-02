using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal enum ChatApiAction { Use, Local, RemoveModel, RemoveService, ClearUnreadable }

// A catalog write can succeed even if the chat selection cannot be persisted.
internal sealed record ChatApiProblem(string Message, bool ReloadCatalog = false, string? SavedScope = null);

internal sealed record ChatApiEdit(ChatApiAction Action, ChatApiProfile? Expected, bool AddModel,
    string Name, ChatApiProtocol Protocol, string Address, string Model, ChatApiOptions Options,
    ApiModelEvidence? Evidence = null)
{
    internal static ChatApiEdit Select(ChatApiProfile? profile) => profile is null
        ? new(ChatApiAction.Local, null, false, "", default, "", "", new())
        : new(ChatApiAction.Use, profile, false, profile.ServiceName, profile.Protocol,
            profile.Endpoint.AbsoluteUri, profile.Model, profile.Options);

    internal bool IsSelection => Action == ChatApiAction.Use && Expected is { } prior && !AddModel
        && prior.ServiceName == Name && prior.Protocol == Protocol && prior.Endpoint.AbsoluteUri == Address
        && prior.Model == Model && prior.Options == Options && (Evidence is null || Evidence == prior.Evidence);
}

public sealed partial class MainPage
{
    private ChatApiProfile? _chatApiProfile;
    private readonly Dictionary<string, (string OldScope, string NewScope)> _parameterHistoryCandidates = new();
    private readonly Dictionary<string, ApiHistoryApproval> _parameterHistoryApprovals = new();
    private int _chatApiServiceNumber;
    private bool ChatUsesApi => _sessions.Active.ApiScopeId is not null;
    private bool ShowingChatApi => SelectedWorkspace == ChatModeItem && ChatUsesApi;
    private ChatApiProfile? SelectedChatApi => ChatUsesApi && _sessions.Active.ApiScopeId == _chatApiProfile?.ScopeId
        ? _chatApiProfile : null;
    private static string SelectApiAgain => UiLanguage.Pick("此对话的 API 连接已更改或清除。请重新选择连接，或切回本机。",
        "This chat's API connection changed or was cleared. Select a connection again or switch to local.");
    private static string ApiLabel(ChatApiProfile profile) => profile.ServiceName == profile.Endpoint.Authority
        ? $"{profile.Model}  {profile.Endpoint.Authority}"
        : $"{profile.ServiceName}  {profile.Model}  {profile.Endpoint.Authority}";
    private string CurrentApiLabel(ChatApiProfile api)
        => _chatApiServiceNumber == 0 ? ApiLabel(api) : $"{_chatApiServiceNumber}. {ApiLabel(api)}";
    private string ChatApiHelp => SelectedChatApi is { } api
        ? UiLanguage.Pick($"API  {CurrentApiLabel(api)}\n点击管理连接，右键切换服务和模型。",
            $"API  {CurrentApiLabel(api)}\nClick to manage connections. Right-click to switch service or model.")
        : SelectApiAgain;
    private string ChatSendLabel => ChatUsesApi ? UiLanguage.Pick("发给 API", "Send to API") : UiWorkspaceText.ActionLabel("chat");

    private void ChatApiMenu_Click(object sender, RoutedEventArgs args)
        => OpenSettings(SettingsSectionKind.Text, showChatApi: true);

    private IReadOnlyList<ChatApiProfile> ReadChatApi()
    {
        var profiles = new ChatApiStore(_shared.Paths!.LocalChatRoot).LoadAll();
        _chatApiProfile = profiles.FirstOrDefault(p => p.ScopeId == _sessions.Active.ApiScopeId);
        // The display index matches the settings picker and quick menu, even for two
        // accounts with identical names, hosts and models. Never store it on a chat.
        _chatApiServiceNumber = _chatApiProfile is { } selected
            ? profiles.Select(p => p.ServiceId).Distinct().TakeWhile(id => id != selected.ServiceId).Count() + 1 : 0;
        return profiles;
    }

    private void RefreshChatConnection(bool reload)
    {
        if (reload && ChatUsesApi && _shared.Paths is not null)
        {
            try { ReadChatApi(); }
            catch (Exception error) when (error is IOException or InvalidOperationException)
            {
                _chatApiProfile = null;
                SetNotice(error.Message, WarningText);
            }
        }
        if (SendButton is not null && !_busy) SetSendLabel();
        if (ChatAttachmentsHost is not null) RebuildChatAttachmentChips();
        if (SelectedWorkspace != ChatModeItem) return;
        ShowWorkspaceModel();
        RefreshModelSignal();
    }

    private bool ChatHasPendingTurn(string id) => FindGeneration(id) is not null || _shared.ChatQueue.Position(id) is not null;

    private bool PendingApiEdit(ChatApiEdit edit, bool changingKey)
    {
        if (edit.Action == ChatApiAction.Local || edit.IsSelection && !changingKey) return false;
        bool Affected(ChatApiProfile? target)
        {
            if (target is null) return false;
            if (edit.Action == ChatApiAction.ClearUnreadable) return true;
            if (edit.Expected is not { } old || old.ServiceId != target.ServiceId) return false;
            if (edit.Action == ChatApiAction.RemoveService) return true;
            if (edit.Action == ChatApiAction.RemoveModel) return old.ScopeId == target.ScopeId;
            if (changingKey || edit.Protocol != old.Protocol || edit.Address != old.Endpoint.AbsoluteUri) return true;
            return !edit.AddModel && old.ScopeId == target.ScopeId && (edit.Model != old.Model || edit.Options != old.Options);
        }

        return _shared.ChatQueue.Items.Any(turn => Affected(turn.Api?.Profile))
            || _shared.Generations.Values.Any(job => Affected(job.Submission.Api?.Profile));
    }

    private ChatApiProblem? ChangeChatApi(string sessionId, ChatApiEdit edit, string key)
    {
        var owner = _sessions.Active;
        if (_disposed || owner.Id != sessionId || _shared.Paths is null || _shared.SessionStore is null
            || _restoreSessions is { IsCompleted: false })
            return new(UiLanguage.Pick("请等会话恢复完成，在目标对话中重新打开 API 连接。",
                "After chat history loads, open API connections again in the intended chat."));
        if (ChatHasPendingTurn(owner.Id) || PendingApiEdit(edit, key.Length > 0))
            return new(UiLanguage.Pick("请等相关对话的请求完成，或先停止请求。",
                "Wait for the affected requests to finish, or stop them first."));

        var store = new ChatApiStore(_shared.Paths.LocalChatRoot);
        var previous = owner.ApiScopeId;
        var next = previous;
        var expected = edit.Expected;
        var current = SelectedChatApi;
        try
        {
            switch (edit.Action)
            {
                case ChatApiAction.Use:
                    // A switch reads an existing route. It never re-saves a stale settings snapshot.
                    // Blank service names default to the host. Do not keep the previous host
                    // as a misleading label when a legacy single connection changes URL.
                    var name = expected is not null && expected.ServiceName == expected.Endpoint.Authority
                        && edit.Name == expected.ServiceName ? "" : edit.Name;
                    current = edit.IsSelection && key.Length == 0
                        ? store.Open(expected!).Profile
                        : store.SaveModel(expected, edit.AddModel, name, edit.Protocol, edit.Address, edit.Model, key, edit.Options, edit.Evidence);
                    next = current.ScopeId;
                    break;
                case ChatApiAction.RemoveModel when expected is not null:
                    store.RemoveModel(expected);
                    if (previous == expected.ScopeId) next = null;
                    break;
                case ChatApiAction.RemoveService when expected is not null:
                    store.RemoveService(expected);
                    if (current?.ServiceId == expected.ServiceId || previous == expected.ScopeId) next = null;
                    break;
                case ChatApiAction.ClearUnreadable:
                    store.ClearUnreadable();
                    next = null;
                    break;
                case ChatApiAction.Local:
                    next = null;
                    break;
                default:
                    return new(SelectApiAgain);
            }
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException)
        {
            RefreshChatConnection(reload: true);
            return new(error.Message);
        }

        if (next != previous)
        {
            CaptureActiveSession();
            owner.ApiScopeId = next;
            if (!PersistSessions())
            {
                owner.ApiScopeId = previous;
                RefreshChatConnection(reload: true);
                var message = edit.Action switch
                {
                    ChatApiAction.Local => UiLanguage.Pick("未能切换到本机，请检查会话文件后再试。", "Could not switch to local. Check the chat file and retry."),
                    ChatApiAction.Use => UiLanguage.Pick("连接可用，但此对话未切换。请检查会话文件后再试。", "The connection is available. This chat did not switch. Check the chat file and retry."),
                    _ => UiLanguage.Pick("已删除所选配置，但未能保存会话选择。请检查会话文件。", "Settings removed. Could not save the chat selection. Check the chat file.")
                };
                return new(message, ReloadCatalog: edit.Action != ChatApiAction.Local,
                    SavedScope: edit.Action == ChatApiAction.Use ? next : null);
            }
            ClearRequestPrefix();
            _recentImage.Clear();
        }
        if (next != previous)
        {
            _parameterHistoryApprovals.Remove(owner.Id);
            _parameterHistoryCandidates.Remove(owner.Id);
            if (edit.Action == ChatApiAction.Use && !edit.AddModel && key.Length == 0
                && expected is not null && previous == expected.ScopeId && current is not null
                && expected.ServiceId == current.ServiceId && expected.Protocol == current.Protocol
                && expected.Endpoint.AbsoluteUri == current.Endpoint.AbsoluteUri && expected.Model == current.Model
                && expected.Options != current.Options)
                _parameterHistoryCandidates[owner.Id] = (expected.ScopeId, current.ScopeId);
        }
        _chatApiProfile = next is null ? null : current;
        RefreshChatConnection(reload: true);
        UpdateContinueButtonState();
        if (ChatUsesApi && SelectedChatApi is null)
        {
            SetNotice(SelectApiAgain, WarningText);
            return null;
        }
        var removed = edit.Action is ChatApiAction.ClearUnreadable or ChatApiAction.RemoveModel or ChatApiAction.RemoveService;
        SetNotice(removed && previous == next
            ? UiLanguage.Pick("已删除所选配置，当前对话的连接不变。", "Settings removed. The current chat connection is unchanged.")
            : SelectedChatApi is { } profile
                ? UiLanguage.Pick($"此对话使用 {CurrentApiLabel(profile)}，提交前请核对选用的材料和历史范围。",
                    $"This chat uses {CurrentApiLabel(profile)}. Review the selected material and history before sending.")
                : removed
                    ? UiLanguage.Pick("已删除所选配置，此对话已切回本机。", "Settings removed. This chat is local again.")
                    : UiLanguage.Pick("此对话已切回本机。", "This chat is local again."), MutedText);
        return null;
    }

    private void AppendChatApiChoices(MenuFlyout menu)
    {
        if (SelectedWorkspace != ChatModeItem || _shared.Paths is null) return;
        IReadOnlyList<ChatApiProfile> profiles;
        try { profiles = ReadChatApi(); }
        catch (Exception error) when (error is IOException or InvalidOperationException)
        {
            _chatApiProfile = null;
            profiles = [];
            AddQuickModelNotice(menu, error.Message, "QuickChatApi_Error");
        }
        var owner = _sessions.Active.Id;
        var scope = _sessions.Active.ApiScopeId;
        string? Blocked()
        {
            if (_shared.ApplyingSettings || SettingsPanel.IsHitTestVisible && SettingsPanel.IsDirty())
                return UiLanguage.Pick("请先保存或放弃设置中的修改。", "Save or discard the changes in Settings first.");
            if (ChatHasPendingTurn(owner))
                return UiLanguage.Pick("此对话正在回复或排队。", "This chat is generating or queued.");
            return null;
        }
        var blocked = Blocked();
        if (blocked is not null) AddQuickModelNotice(menu, blocked, "QuickChatApi_Blocked");
        void AddChoice(string id, string label, ChatApiProfile? choice)
        {
            var selected = choice?.ScopeId == scope;
            var item = new MenuFlyoutItem { Text = label, IsEnabled = !selected && blocked is null };
            AutomationProperties.SetAutomationId(item, "QuickChatApi_" + id);
            if (selected) item.Icon = new FontIcon { Glyph = "\uE73E" };
            AutomationProperties.SetName(item, selected
                ? UiLanguage.Pick($"当前连接 {label}", $"Current connection {label}")
                : UiLanguage.Pick($"切换到 {label}", $"Switch to {label}"));
            var hint = blocked ?? (choice is null ? label : $"{label}\n{choice.Endpoint.AbsoluteUri}");
            ToolTipService.SetToolTip(item, hint);
            AutomationProperties.SetHelpText(item, hint);
            item.Click += (_, _) =>
            {
                if (_disposed || SelectedWorkspace != ChatModeItem) return;
                var problem = owner != _sessions.Active.Id || scope != _sessions.Active.ApiScopeId
                    ? SelectApiAgain : Blocked() ?? ChangeChatApi(owner, ChatApiEdit.Select(choice), "")?.Message;
                if (problem is not null) SetNotice(problem, WarningText);
            };
            menu.Items.Add(item);
        }
        var index = 0;
        foreach (var group in profiles.GroupBy(profile => profile.ServiceId))
        {
            var model = 0;
            foreach (var profile in group)
            {
                AddChoice($"{index}_{model}", $"API  {index + 1}. {ApiLabel(profile)}", profile);
                model++;
            }
            index++;
        }
        if (ChatUsesApi) AddChoice("Local", UiLanguage.Pick("此对话切回本机", "Use local for this chat"), null);
        var manage = new MenuFlyoutItem { Text = UiLanguage.Pick("管理 API 连接…", "Manage API connections…") };
        AutomationProperties.SetAutomationId(manage, "QuickChatApi_Settings");
        manage.Click += ChatApiMenu_Click;
        menu.Items.Add(manage);
        AppendChatComparison(menu, owner, blocked);
        AppendApiUsage(menu, WorkspaceKind.Chat, owner);
        if (!ChatUsesApi) menu.Items.Add(new MenuFlyoutSeparator());
    }

    private bool ApiCanContinue => SelectedChatApi is { } api
        && ChatApiHistory.BuildContinuation(_history, api.ScopeId, 1,
            ChatApiHistory.CaptureEdits(_sessions.Active)).Count == 3;

    private static string? ApiEditProblem(ChatApiProfile? profile, ConversationEdit.RegenerationRollback rollback,
        IReadOnlyList<ChatMessage>? history)
    {
        if (profile is null) return SelectApiAgain;
        if (history is null || history.Count >= rollback.History.Count
            || rollback.History[history.Count].ApiScopeId != profile.ScopeId)
            return UiLanguage.Pick("此问题来自其他连接。请将要发送的文字粘贴到输入框后再发送。", "This message belongs to another connection. Paste the text you want to send in the composer.");
        return null;
    }

    private async Task<bool> SendChatApiAsync(ConversationSession owner, bool continuing, bool segment,
        ChatTurnInput? edited, ConversationEdit.RegenerationRollback? rollback, string? editDraft,
        IReadOnlyList<ChatMessage>? history, IReadOnlyList<ConversationTurn>? transcript)
    {
        bool Refuse(string warning)
        {
            SetNotice(warning, WarningText);
            return false;
        }

        if (SelectedChatApi is not { } profile) return Refuse(SelectApiAgain);
        if (rollback is not null && ApiEditProblem(profile, rollback, history) is { } editProblem)
            return Refuse(editProblem);
        var input = InputBox.Text;
        var question = continuing ? ConversationExport.ContinuePrompt : (edited?.Prompt ?? input).Trim();
        if (segment || continuing && (!ApiCanContinue || !ConversationExport.CanContinue(_history, _lastFinishReason)))
            return Refuse(UiLanguage.Pick("只能续写此 API 连接刚才的回复。", "Only the latest reply on this API connection can be continued."));
        var draftReference = owner.DraftReference;
        var reference = continuing ? null : edited?.Reference ?? (edited is null ? draftReference : null);
        var manuscriptRequested = !continuing && ManuscriptRequest.Requested(question);
        if (!continuing && edited is not null && (edited.Files.Count != 0 || manuscriptRequested))
            return Refuse(UiLanguage.Pick("用 API 编辑旧问题时不能附带文件或当前稿。请粘贴要发送的文字。",
                "Edited API questions cannot include files or the current manuscript. Paste the text you want to send."));
        var originalPaths = edited is null && !continuing ? _attachmentPaths.ToArray() : [];
        var settings = _shared.Settings;
        // A material selection authorizes only that copy and the new question.
        // Do not silently attach otherwise eligible history to that request.
        var skipHistory = !continuing && OmitApiHistory(owner, reference is not null || manuscriptRequested || originalPaths.Length > 0);
        string? approvedHistoryScope = null;
        var approvedRounds = settings.MaxHistoryRounds;
        if (!skipHistory && !continuing && rollback is null && _parameterHistoryApprovals.ContainsKey(owner.Id))
        {
            if (!ValidApiHistoryApproval(owner, profile, out var approval) || !(history ?? owner.History).SequenceEqual(approval.History))
                return Refuse(UiLanguage.Pick("已核对的上文发生变化，请重新选择。", "The reviewed history changed. Select it again."));
            approvedHistoryScope = approval.OldScope;
            approvedRounds = approval.Rounds;
        }
        if (!continuing && reference is null && !manuscriptRequested)
        {
            if (ChatReferenceSearch.RequiresApiSelection(question, owner, _sessions.Sessions,
                approvedHistoryScope ?? profile.ScopeId, skipHistory ? 0 : approvedRounds,
                requestHistory: history, selectingText: SelectingApiText(originalPaths)))
                return Refuse(UiLanguage.Pick("API 不会自动引用其他对话。请手动选取引用，或粘贴要发送的文字。",
                    "API chat cannot automatically include other conversations. Select a reference or paste the text to send."));
        }
        if (string.IsNullOrWhiteSpace(question))
            return Refuse(UiLanguage.Pick("请先输入要发送的文字。", "Enter text to send first."));
        ChatManuscript? manuscriptSnapshot = null;
        if (manuscriptRequested)
        {
            if (originalPaths.Length != 0)
                return Refuse(UiLanguage.Pick("选取当前稿前请移除附件。已选引用会分别显示确认。", "Remove file attachments first. Selected excerpts will be listed separately."));
            var book = owner.Manuscript;
            if (book is null || book.Parts.Count == 0)
                return Refuse(UiLanguage.Pick("当前稿没有可选文字。", "The current draft has no text to select."));
            manuscriptSnapshot = book;
            var manuscriptPanel = new StackPanel { Spacing = 8 };
            manuscriptPanel.Children.Add(ChatNote(UiLanguage.Pick("选择一段当前稿，再选中要发送的文字。", "Choose a draft section and select the text to send.")));
            var choices = ChatChoice(UiLanguage.Pick("段落", "Section"), "ApiManuscriptPart",
                book.Parts.Select((part, index) => (part.Id, UiLanguage.Pick($"第 {index + 1} 段", $"Section {index + 1}"))), book.Parts[0].Id);
            manuscriptPanel.Children.Add(choices);
            var draftBox = ChatField("ApiManuscriptSelection", UiLanguage.Pick("当前稿文字", "Draft text"), book.Parts[0].Text, multiline: true);
            draftBox.IsReadOnly = true;
            draftBox.MinHeight = 140;
            draftBox.MaxHeight = 300;
            manuscriptPanel.Children.Add(draftBox);
            var draftDialog = ChatDialog(UiLanguage.Pick("选择当前稿选段", "Select draft excerpt"), manuscriptPanel, UiLanguage.Pick("选用这段", "Use selection"));
            draftDialog.IsPrimaryButtonEnabled = false;
            choices.SelectionChanged += (_, _) =>
            {
                var part = book.Parts.FirstOrDefault(item => item.Id == ChoiceKey(choices));
                draftBox.Text = part?.Text ?? "";
                draftDialog.IsPrimaryButtonEnabled = false;
            };
            draftBox.SelectionChanged += (_, _) => draftDialog.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(draftBox.SelectedText);
            if (await draftDialog.ShowAsync() != ContentDialogResult.Primary || string.IsNullOrWhiteSpace(draftBox.SelectedText)) return false;
            if (_disposed || !ReferenceEquals(owner, _sessions.Active) || !ReferenceEquals(owner.Manuscript, book)
                || SelectedChatApi != profile || InputBox.Text != input || !_attachmentPaths.SequenceEqual(originalPaths)
                || owner.DraftReference != draftReference)
                return Refuse(UiLanguage.Pick("对话、连接或草稿已变化，请重新核对。", "The chat, connection or draft changed. Review it again."));
            var part = book.Parts.FirstOrDefault(item => item.Id == ChoiceKey(choices));
            if (part is null) return Refuse(UiLanguage.Pick("段落已变化，请重新选择。", "The section changed. Select it again."));
            var manuscriptPart = part.Source.WithExcerpt(draftBox.SelectedText) with { Title = UiLanguage.Pick("当前稿  ", "Draft  ") + part.Source.Title,
                Purpose = "raw", Additional = null, Retained = null, InferPurpose = false, MatchedQuery = null };
            reference = reference == null ? manuscriptPart : ChatReference.Combine([manuscriptPart, reference]);
        }
        ChatAttachment[] selectedFiles = [];
        if (originalPaths.Length > 0)
        {
            if (originalPaths.Length != 1)
                return Refuse(UiLanguage.Pick("请一次只选择一份附件。", "Select one attachment at a time."));
            if (ChatAttachmentCatalog.KindFor(originalPaths[0]) == ChatAttachmentKind.Image)
            {
                if (profile.Protocol is not (ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses) || profile.AcceptsImages != true)
                    return Refuse(UiLanguage.Pick("仅已声明支持图片的 OpenAI Chat 或 Responses 模型可发送图片；该模型的图片能力未知或不支持。", "Images require an OpenAI Chat or Responses model declared to support images. This model is unsupported or its capability is unknown."));
                var extension = Path.GetExtension(originalPaths[0]).ToLowerInvariant();
                if (extension is not (".png" or ".jpg" or ".jpeg" or ".webp"))
                    return Refuse(UiLanguage.Pick("支持 PNG、JPEG 和 WebP 图片。", "PNG, JPEG and WebP images are supported."));
                var loadedImage = ChatAttachmentComposer.Load(originalPaths, CurrentAttachmentPolicy());
                if (loadedImage.Readable.Count != 1 || !loadedImage.Readable[0].HasImageForModel)
                    return Refuse(UiLanguage.Pick("无法读取此图片。", "Could not read this image."));
                var picture = loadedImage.Readable[0];
                selectedFiles = [picture with { ImageBytes = picture.ImageBytes!.ToArray() }];
            }
            else
            {
            ChatAttachment file;
            if (PdfAttachmentText.IsPdf(originalPaths[0]))
            {
                var pagePanel = new StackPanel { Spacing = 8 };
                pagePanel.Children.Add(ChatNote(UiLanguage.Pick("只提取指定页的文字，扫描图片不会作为图片发送。", "Only text from the specified page is extracted; scanned images are not sent.")));
                var pageBox = ChatField("ApiPdfPage", UiLanguage.Pick("页码（从 1 开始）", "Page number (starting at 1)"), "1");
                pagePanel.Children.Add(pageBox);
                var pageDialog = ChatDialog(UiLanguage.Pick("选择 PDF 页", "Choose PDF page"), pagePanel, UiLanguage.Pick("读取这一页", "Read this page"));
                if (await pageDialog.ShowAsync() != ContentDialogResult.Primary) return false;
                if (_disposed || !ReferenceEquals(owner, _sessions.Active) || SelectedChatApi != profile || InputBox.Text != input
                    || !_attachmentPaths.SequenceEqual(originalPaths) || owner.DraftReference != draftReference)
                    return Refuse(UiLanguage.Pick("对话、连接或草稿已变化，请重新核对。", "The chat, connection or draft changed. Review it again."));
                if (!int.TryParse(pageBox.Text, out var pageNumber) || pageNumber < 1)
                    return Refuse(UiLanguage.Pick("请输入有效页码。", "Enter a valid page number."));
                try
                {
                    var policy = CurrentAttachmentPolicy().Normalized();
                    var path = originalPaths[0];
                    if (!policy.AllowText || !policy.Allows(path) || new FileInfo(path).Length > policy.MaxBytesPerFile)
                        return Refuse(UiLanguage.Pick("该 PDF 未被允许或超过附件大小上限。", "This PDF is not allowed or exceeds the attachment size limit."));
                    var text = PdfAttachmentText.ExtractPage(path, pageNumber, policy.MaxCharsPerFile, out var truncated);
                    if (string.IsNullOrWhiteSpace(text))
                        return Refuse(UiLanguage.Pick("该页没有可读取的文字，可能是扫描页。", "No readable text was found on this page; it may be scanned."));
                    file = new ChatAttachment(path, $"{Path.GetFileName(path)}  {pageNumber}", ChatAttachmentKind.Text, text, truncated);
                }
                catch (Exception)
                {
                    return Refuse(UiLanguage.Pick("无法读取该页，请检查文件和页码。", "Could not read this page. Check the file and page number."));
                }
            }
            else
            {
                if (ChatAttachmentCatalog.KindFor(originalPaths[0]) != ChatAttachmentKind.Text)
                    return Refuse(UiLanguage.Pick("请选择可读取的文字附件或支持的图片。", "Choose a readable text file or a supported image."));
                var loaded = ChatAttachmentComposer.Load(originalPaths, CurrentAttachmentPolicy());
                if (loaded.Readable.Count != 1 || !loaded.Readable[0].HasTextForModel)
                    return Refuse(UiLanguage.Pick("无法读取此文字附件。", "Could not read this text attachment."));
                file = loaded.Readable[0];
            }
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(ChatNote(UiLanguage.Pick("请在下方选中文字。只发送选中的部分；取消不会发送。", "Select text below. Only the selection is sent; cancel sends nothing.")));
            if (file.Truncated) panel.Children.Add(ChatNote(UiLanguage.Pick("文件预览已按本机读取上限截断。", "The preview was truncated at the local read limit.")));
            var box = ChatField("ApiFileSelection", file.FileName, file.TextContent!, multiline: true);
            box.IsReadOnly = true;
            box.MinHeight = 140;
            box.MaxHeight = 300;
            panel.Children.Add(box);
            var pick = ChatDialog(UiLanguage.Pick("选择附件文字", "Select file text"), panel, UiLanguage.Pick("选用这段", "Use selection"));
            pick.IsPrimaryButtonEnabled = false;
            box.SelectionChanged += (_, _) => pick.IsPrimaryButtonEnabled = !string.IsNullOrWhiteSpace(box.SelectedText);
            if (await pick.ShowAsync() != ContentDialogResult.Primary || string.IsNullOrWhiteSpace(box.SelectedText)) return false;
            if (_disposed || !ReferenceEquals(owner, _sessions.Active) || SelectedChatApi != profile || InputBox.Text != input
                || !_attachmentPaths.SequenceEqual(originalPaths) || owner.DraftReference != draftReference)
                return Refuse(UiLanguage.Pick("对话、连接或草稿已变化，请重新核对。", "The chat, connection or draft changed. Review it again."));
            selectedFiles = [file with { TextContent = box.SelectedText, Truncated = false }];
            }
        }
        if (reference is not null || selectedFiles.Length > 0)
        {
            if (reference is not null && !reference.ValidSnapshot()) return Refuse(UiLanguage.Pick("引用副本无效，请重新选取。", "The selected reference is invalid. Select it again."));
            var selected = reference;
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(ChatNote(UiLanguage.Pick($"仅本次发送到 {CurrentApiLabel(profile)}，不自动带入旧问答。请核对完整资料。", $"Send only this time to {CurrentApiLabel(profile)} without prior exchanges. Review the complete material.")));
            var plannedText = new ChatTurnInput(question, selectedFiles, reference).ModelText;
            var outputTokens = profile.RequestedOutputLimit;
            var budget = ApiContextBudget.For(profile, [plannedText], selectedFiles.Any(file => file.HasImageForModel));
            panel.Children.Add(Identify(ChatNote(DescribeApiBudget(budget)), "ApiSelectedBudget"));
            var userPrompt = ChatField("ApiSelectedQuestion", UiLanguage.Pick("本次提问", "Question"), question, multiline: true);
            userPrompt.IsReadOnly = true;
            userPrompt.MaxHeight = 140;
            panel.Children.Add(userPrompt);
            var partIndex = 0;
            foreach (var part in selected?.Parts() ?? [])
            {
                AddApiSourceNotice(panel, part, partIndex);
                var box = ChatField("ApiSelectedExcerpt" + partIndex++, $"{part.Title}  {part.PurposeLabel}", part.Evidence, multiline: true);
                box.IsReadOnly = true;
                box.MaxHeight = 200;
                panel.Children.Add(box);
            }
            foreach (var file in selectedFiles)
            {
                if (file.HasImageForModel)
                {
                    panel.Children.Add(ChatNote(file.FileName));
                    try { panel.Children.Add(await ApiFrozenImagePreviewAsync(file.ImageBytes!)); }
                    catch (Exception) { return Refuse(UiLanguage.Pick("无法预览图片，未发送。", "Could not preview the image. Nothing was sent.")); }
                }
                else
                {
                    var box = ChatField("ApiSelectedFile", file.FileName, file.TextContent!, multiline: true);
                    box.IsReadOnly = true;
                    box.MaxHeight = 200;
                    panel.Children.Add(box);
                }
            }
            var dialog = ChatDialog(UiLanguage.Pick("核对发送资料", "Review material to send"), panel,
                UiLanguage.Pick("确认发送", "Send"));
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return false;
            if (_disposed || !ReferenceEquals(owner, _sessions.Active) || SelectedChatApi != profile
                || InputBox.Text != input || profile.RequestedOutputLimit != outputTokens
                || manuscriptSnapshot is not null && !ReferenceEquals(owner.Manuscript, manuscriptSnapshot)
                || edited is null && (owner.DraftReference != draftReference || !_attachmentPaths.SequenceEqual(originalPaths)))
                return Refuse(UiLanguage.Pick("对话、连接或草稿已变化，请重新核对。", "The chat, connection or draft changed. Review it again."));
        }
        var sourceHistory = (history ?? owner.History).ToArray();
        var editSnapshot = ChatApiHistory.CaptureEdits(owner);
        _parameterHistoryApprovals.Remove(owner.Id);
        var selectedInput = new ChatTurnInput(question, selectedFiles, reference);
        var modelQuestion = selectedInput.Build(out _);
        var visible = selectedInput.Visible;
        var turn = new ChatQueuedTurn(owner.Id, modelQuestion, continuing ? ConversationExport.ContinueUserLabel : visible,
            input, continuing, false, false, owner.AllowsChatLog(settings.SaveChatLogs), owner.MemosSessionId,
            sourceHistory, profile.RequestedOutputLimit ?? 0, RestoreInputOnCancel: !continuing && rollback is null,
            AttachmentSnapshot: selectedFiles, SubmittedAttachmentPaths: originalPaths,
            RegenerationRollback: rollback, RegenerationDraftInput: editDraft, RegenerationTranscriptBase: transcript,
            Reference: reference, PlainPrompt: question)
        {
            IgnoreMemory = skipHistory,
            Api = new ChatApiSubmission(profile, profile.Options.Stream ?? settings.StreamResponses, TimeSpan.FromSeconds(settings.RequestTimeoutSeconds),
                skipHistory ? 0 : approvedRounds)
            {
                DraftReference = !continuing && edited is null ? draftReference : null,
                EditedTurnIds = editSnapshot,
                AuthorizedHistoryScopeId = approvedHistoryScope,
            }
        };
        if ((reference is not null || selectedFiles.Length > 0) && edited is null)
        {
            owner.DraftReference = null;
            _attachmentPaths.Clear();
            RebuildChatAttachmentChips();
        }
        return await SubmitChatTurnAsync(turn, owner);
    }

    private async Task RunChatApiAsync(SessionGeneration gen, ChatApiSubmission api, CancellationToken token)
    {
        // A queued job must still be using the exact connection it was submitted to.
        if (_shared.Paths is null || gen.Session.ApiScopeId != api.Profile.ScopeId
            || api.Chapter is not null && (_disposed || !ReferenceEquals(_sessions.FindSubmission(gen.SessionId), gen.Session)))
            throw new InvalidOperationException(SelectApiAgain);
        var connection = new ChatApiStore(_shared.Paths.LocalChatRoot).OpenForChat(api.Profile, gen.Session);
        if (gen.Submission.AttachmentSnapshot is { Count: > 0 } files)
        {
            var frozen = new ChatTurnInput(gen.Submission.PlainPrompt ?? "", files, gen.Submission.Reference);
            var frozenText = frozen.Build(out var sources);
            if (frozenText != gen.UserMessage) throw new InvalidOperationException(UiLanguage.Pick("已选资料与冻结请求不一致，请重新选择。", "Selected material does not match the frozen request. Select it again."));
            gen.Sources = sources;
        }
        var messages = (gen.IsContinuation
            ? ChatApiHistory.BuildContinuation(gen.RequestHistory, api.Profile.ScopeId, api.HistoryRounds, api.EditedTurnIds)
            : ChatApiHistory.Build(gen.RequestHistory, api.AuthorizedHistoryScopeId ?? api.Profile.ScopeId,
                api.Chapter?.Text ?? gen.UserMessage, api.HistoryRounds, api.EditedTurnIds)).ToArray();
        if (gen.Submission.AttachmentSnapshot?.SingleOrDefault() is { HasImageForModel: true } image)
        {
            if (api.Profile.AcceptsImages != true || connection.Profile.AcceptsImages != true
                || api.Profile.Protocol is not (ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses))
                throw new InvalidOperationException(UiLanguage.Pick("当前模型未声明支持图片。", "The model is not declared to support images."));
            var mediaType = Path.GetExtension(image.FileName).ToLowerInvariant() switch
            {
                ".png" => "image/png", ".jpg" or ".jpeg" => "image/jpeg", ".webp" => "image/webp",
                _ => throw new InvalidOperationException("Unsupported image format.")
            };
            messages[^1] = messages[^1] with { ApiImage = new ChatApiImage(mediaType, image.ImageBytes!.ToArray()) };
        }
        if (gen.IsContinuation && messages.Length < 3) throw new InvalidOperationException(SelectApiAgain);

        gen.ProgressBaseNote = UiLanguage.Pick($"正在等待 {api.Profile.Endpoint.Authority} 回复…",
            $"Waiting for {api.Profile.Endpoint.Authority}…");
        if (IsViewingSession(gen.SessionId))
        {
            EnsureLiveGenerationBubbles(gen);
            // Anchor a new question once, as in local chat. A continuation
            // or a later delta must not pull the reader out of the passage.
            if (gen.SubmittedEntry is { } question)
                ScrollTranscriptToQuestion(question);
            SetGenerationProgress(gen, TimedChatPhase(gen));
        }
        var dispatcher = DispatcherQueue;
        long displayed = 0;
        string Visible(string body) => gen.IsContinuation
            ? AssistantContinuation.MergeResponse(gen.RequestHistory[^1].Content, body) : body;
        void OnDelta(string delta)
        {
            // Display updates are throttled. A stop or window close still owns
            // every visible delta already released by the protocol reader.
            string snapshot;
            lock (gen.Accumulated)
            {
                gen.Accumulated.Append(delta);
                if (displayed != 0 && Stopwatch.GetElapsedTime(displayed) < TimeSpan.FromMilliseconds(120)) return;
                displayed = Stopwatch.GetTimestamp();
                snapshot = gen.Accumulated.ToString();
            }
            dispatcher.TryEnqueue(() =>
            {
                if (_disposed || gen.Settled || token.IsCancellationRequested || !ReferenceEquals(FindGeneration(gen.SessionId), gen)) return;
                if (!IsViewingSession(gen.SessionId)) return;
                if (FindStreamingReplyForGeneration(gen) is not { } live) return;
                gen.ProgressBaseNote = UiLanguage.Pick("正在接收回复…", "Receiving reply…");
                live.UpdateStreamingText(Visible(snapshot));
                TranscriptContentChanged();
            });
        }

        if (api.Chapter is { } chapter)
            gen.Evidence = chapter.TakeForDispatch(StudioStore.Load(), gen.Session, connection.Profile, messages);
        else if (!gen.IsContinuation)
            gen.Evidence = AnswerEvidence.ForApi(gen.RequestHistory, messages, api.AuthorizedHistoryScopeId ?? api.Profile.ScopeId, gen.Submission.IgnoreMemory);
        var reply = await ChatApiClient.CompleteAsync(connection, messages, api.Stream, api.Timeout, OnDelta, token,
            gen.IsContinuation ? gen.RequestHistory[^1].Content : null, onContextFull: () => gen.ApiContextFull = true);
        token.ThrowIfCancellationRequested();
        if (gen.Settled || _disposed) return;
        var body = Visible(reply.Content);
        gen.Accumulated.Clear().Append(reply.Content);
        if (IsViewingSession(gen.SessionId))
        {
            var live = FindStreamingReplyForGeneration(gen);
            if (live is not null) live.Complete(body);
            else live = AppendTurn(TranscriptPresentationPolicy.AssistantLabel, body, PrimaryText, turnId: gen.TurnId);
            gen.ReplyEntry = live;
        }
        CommitGenerationReply(gen, reply with { Content = body }, 0, null);
        gen.Settled = true;
    }
}
