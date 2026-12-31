using System.Diagnostics;
using System.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal enum ChatApiAction { Use, Local, RemoveModel, RemoveService, ClearUnreadable }

// A catalog write can succeed even if the chat selection cannot be persisted.
internal sealed record ChatApiProblem(string Message, bool ReloadCatalog = false, string? SavedScope = null);

internal sealed record ChatApiEdit(ChatApiAction Action, ChatApiProfile? Expected, bool AddModel,
    string Name, ChatApiProtocol Protocol, string Address, string Model, ChatApiOptions Options)
{
    internal static ChatApiEdit Select(ChatApiProfile? profile) => profile is null
        ? new(ChatApiAction.Local, null, false, "", default, "", "", new())
        : new(ChatApiAction.Use, profile, false, profile.ServiceName, profile.Protocol,
            profile.Endpoint.AbsoluteUri, profile.Model, profile.Options);

    internal bool IsSelection => Action == ChatApiAction.Use && Expected is { } prior && !AddModel
        && prior.ServiceName == Name && prior.Protocol == Protocol && prior.Endpoint.AbsoluteUri == Address
        && prior.Model == Model && prior.Options == Options;
}

public sealed partial class MainPage
{
    private ChatApiProfile? _chatApiProfile;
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
                        : store.SaveModel(expected, edit.AddModel, name, edit.Protocol, edit.Address, edit.Model, key, edit.Options);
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
                ? UiLanguage.Pick($"此对话使用 {CurrentApiLabel(profile)}，只发送文本和同一连接的近期问答。",
                    $"This chat uses {CurrentApiLabel(profile)}. Only text and recent exchanges on this connection are sent.")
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
        if (!ChatUsesApi) menu.Items.Add(new MenuFlyoutSeparator());
    }

    private bool ApiCanContinue => SelectedChatApi is { } api
        && ChatApiHistory.Build(_history, api.ScopeId, ConversationExport.ContinuePrompt, 1,
            ChatApiHistory.CaptureEdits(_sessions.Active)).Count == 3;

    private Task<bool> SendChatApiAsync(ConversationSession owner, bool continuing, bool segment,
        ChatTurnInput? edited, ConversationEdit.RegenerationRollback? rollback, string? editDraft,
        IReadOnlyList<ChatMessage>? history, IReadOnlyList<ConversationTurn>? transcript)
    {
        Task<bool> Refuse(string warning)
        {
            SetNotice(warning, WarningText);
            return Task.FromResult(false);
        }

        if (SelectedChatApi is not { } profile) return Refuse(SelectApiAgain);
        if (rollback is not null && (history is null || history.Count >= rollback.History.Count
            || rollback.History[history.Count].ApiScopeId != profile.ScopeId))
            return Refuse(UiLanguage.Pick("此问题来自其他连接。请将要发送的文字粘贴到输入框后再发送。", "This message belongs to another connection. Paste the text you want to send in the composer."));
        var input = InputBox.Text;
        var question = continuing ? ConversationExport.ContinuePrompt : (edited?.Prompt ?? input).Trim();
        if (segment || continuing && (!ApiCanContinue || !ConversationExport.CanContinue(_history, _lastFinishReason)))
            return Refuse(UiLanguage.Pick("只能续写此 API 连接刚才的回复。", "Only the latest reply on this API connection can be continued."));
        if (!continuing && ((edited is null ? _attachmentPaths.Count != 0 || owner.DraftReference is not null
                : edited.Files.Count != 0 || edited.Reference is not null)
            || ManuscriptRequest.Requested(question)
            || ChatReferenceSearch.ParseFor(question, owner, _sessions.Sessions).Count != 0))
            return Refuse(UiLanguage.Pick("API 只发送输入的文字。请切回本机使用附件、引用或当前稿，或移除后直接粘贴要发送的文字。",
                "API chat sends plain text only. Switch to local for attachments, references or manuscripts, or remove them and paste the text you want to send."));
        if (string.IsNullOrWhiteSpace(question))
            return Refuse(UiLanguage.Pick("请先输入要发送的文字。", "Enter text to send first."));
        var settings = _shared.Settings;
        var skipHistory = !continuing && rollback is null && _skipMemoryOnce.Contains(owner.Id);
        var turn = new ChatQueuedTurn(owner.Id, question, continuing ? ConversationExport.ContinueUserLabel : question,
            input, continuing, false, false, settings.SaveChatLogs, owner.MemosSessionId,
            (history ?? owner.History).ToList(), profile.Options.MaxTokens ?? settings.MaxOutputTokens, RestoreInputOnCancel: !continuing && rollback is null,
            RegenerationRollback: rollback, RegenerationDraftInput: editDraft, RegenerationTranscriptBase: transcript,
            PlainPrompt: question)
        {
            IgnoreMemory = skipHistory,
            Api = new ChatApiSubmission(profile, profile.Options.Stream ?? settings.StreamResponses, TimeSpan.FromSeconds(settings.RequestTimeoutSeconds),
                skipHistory ? 0 : settings.MaxHistoryRounds) { EditedTurnIds = ChatApiHistory.CaptureEdits(owner) }
        };
        return SubmitChatTurnAsync(turn, owner);
    }

    private async Task RunChatApiAsync(SessionGeneration gen, ChatApiSubmission api, CancellationToken token)
    {
        // A queued job must still be using the exact connection it was submitted to.
        if (_shared.Paths is null || gen.Session.ApiScopeId != api.Profile.ScopeId)
            throw new InvalidOperationException(SelectApiAgain);
        var connection = new ChatApiStore(_shared.Paths.LocalChatRoot).Open(api.Profile);
        var messages = ChatApiHistory.Build(gen.RequestHistory, api.Profile.ScopeId, gen.UserMessage, api.HistoryRounds,
            api.EditedTurnIds);
        if (gen.IsContinuation && messages.Count < 3) throw new InvalidOperationException(SelectApiAgain);

        gen.StartedTimestamp = Stopwatch.GetTimestamp();
        if (IsViewingSession(gen.SessionId))
        {
            EnsureLiveGenerationBubbles(gen);
            SetGenerationProgress(gen, UiLanguage.Pick($"正在等待 {api.Profile.Endpoint.Authority} 回复…",
                $"Waiting for {api.Profile.Endpoint.Authority}…"));
        }
        var dispatcher = DispatcherQueue;
        var stream = new StringBuilder();
        long displayed = 0;
        string Visible(string body) => gen.IsContinuation
            ? AssistantContinuation.MergeResponse(gen.RequestHistory[^1].Content, body) : body;
        void OnDelta(string delta)
        {
            stream.Append(delta);
            if (displayed != 0 && Stopwatch.GetElapsedTime(displayed) < TimeSpan.FromMilliseconds(120)) return;
            displayed = Stopwatch.GetTimestamp();
            var snapshot = stream.ToString();
            dispatcher.TryEnqueue(() =>
            {
                if (_disposed || gen.Settled || token.IsCancellationRequested || !ReferenceEquals(FindGeneration(gen.SessionId), gen)) return;
                gen.Accumulated.Clear().Append(snapshot);
                if (!IsViewingSession(gen.SessionId)) return;
                if (FindStreamingReplyForGeneration(gen) is not { } live) return;
                live.UpdateStreamingText(Visible(snapshot));
                TranscriptContentChanged();
            });
        }

        var reply = await ChatApiClient.CompleteAsync(connection, messages, api.Stream, api.Timeout, OnDelta, token,
            gen.IsContinuation ? gen.RequestHistory[^1].Content : null);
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
        if (!gen.IsContinuation)
            gen.Evidence = AnswerEvidence.ForApi(gen.RequestHistory, messages, api.Profile.ScopeId, gen.Submission.IgnoreMemory);
        CommitGenerationSuccess(gen, reply with { Content = body }, 0, null);
        gen.Settled = true;
    }
}
