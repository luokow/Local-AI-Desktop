using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private readonly WorkspaceRuntime _shared = new();
    private sealed class WorkspaceRuntime
    {
        internal readonly MemoryWriteQueue MemoryQueue = new();
        // Memory writes are not persisted with the transcript, but their outcome still
        // belongs to the originating stable chat ID while this application is running.
        internal readonly Dictionary<string, MemoryWriteOutcome> MemoryWriteFailures = new(StringComparer.Ordinal);
        internal readonly SemaphoreSlim MemosGate = new(1, 1);
        internal AppPaths? Paths;
        internal ModelServiceConfig? ModelConfig;
        internal ModelProfileCatalog? ModelProfiles;
        internal VideoModelProfileCatalog? VideoProfiles;
        internal ConversationSessionStore? SessionStore;
        internal QwenServiceManager? ModelManager;
        internal QwenServiceManager? HanhuaFillManager;
        internal QwenChatClient? ChatClient;
        internal MemosStdioClient? Memos;
        internal LocalChatSettings Settings = LocalChatSettings.SafeDefaults;
        internal LocalChatSettings ActiveModelSettings = LocalChatSettings.SafeDefaults;
        internal readonly Dictionary<string, SessionGeneration> Generations = new(StringComparer.Ordinal);
        internal readonly SessionJobQueue<ChatQueuedTurn> ChatQueue = new(turn => turn.SessionId);
        internal bool DrainChatQueue = true;
        internal string? LastModelSessionId;
        internal ModelLifecycleState ChatModelState = ModelLifecycleState.NotStarted;
        internal ModelLifecycleState HanhuaFillModelState = ModelLifecycleState.NotStarted;
        internal ModelLifecycleState VideoModelState = ModelLifecycleState.NotStarted;
        internal bool ChatCloseFailed;
        internal bool HanhuaCloseFailed;
        internal bool VideoCloseFailed;
        internal bool TextModelPageActionInFlight;
        internal bool VideoModelPageActionInFlight;
        internal bool ApplyingSettings;
    }

    internal MainWindow? HostWindow { get; set; }
    private VideoGenerationPanel VideoPanel => HostedVideo;
    private HanhuaPanel HanhuaPanel => HostedTranslation;

    // A page-specific warning can be hidden behind a different workspace.
    // Keep the exit choices usable and retry only on another explicit click.
    internal async Task<AppCloseDecision> ConfirmAndSaveWindowAsync()
    {
        string? problem = null;
        while (true)
        {
            var prompt = RequestCloseDecisionAsync();
            if (problem != null)
            {
                ClosePromptMessage.Text = problem + (_runningImage == null ? "" : Environment.NewLine + ClosePromptMessage.Text);
                CloseCancelButton.Focus(Microsoft.UI.Xaml.FocusState.Programmatic);
            }
            var decision = await prompt;
            if (decision == AppCloseDecision.Cancel || _disposed) return decision;
            try
            {
                if (_restoreSessions is { IsCompleted: false }) await _restoreSessions;
                problem = SaveWindowDraft();
                if (problem == null) return decision;
            }
            catch (HistoryIdentityException error)
            {
                problem = UiLanguage.Pick(error.Message + "新稿未保存。请修复记录后重试退出，或点取消继续编辑。",
                    "Invalid history IDs. The original file is unchanged and new drafts are unsaved. Repair the history and retry, or cancel to keep editing.");
                continue;
            }
            catch (Exception error)
            {
                System.Diagnostics.Trace.WriteLine(error);
                problem = UiLanguage.Pick("草稿未保存，窗口已保留。", "Drafts could not be saved. ");
            }
            problem += UiLanguage.Pick(
                "请检查文件占用和可用空间，再点退出重试。点取消可继续编辑。",
                "Check file access and free space, then try exiting again. Cancel to continue editing.");
        }
    }

    private string? SaveWindowDraft()
    {
        CommitExpandedEditorDraft();
        if (VideoPanel?.TrySaveWindowDraft() == false)
            return UiLanguage.Pick("视频草稿未保存。", "Video draft not saved. ");
        if (HanhuaPanel?.TrySaveWindowDraft() == false)
            return UiLanguage.Pick("汉化记录未保存。", "Translation history not saved. ");
        if (!SaveImages()) return UiLanguage.Pick("生图记录未保存。", "Image history not saved. ");
        if (_sessions.Sessions.Count == 0) return null;
        CaptureActiveSession();
        if (_shared.SessionStore is { } store)
        {
            store.Save(_sessions);
            return null;
        }
        if (_restoreSessions is not { IsCompletedSuccessfully: true } || _shared.Paths == null) return null;
        if (_sessions.ChatRules.Count == 0 && !_sessions.Sessions.Any(s =>
                WorkspaceHistoryPolicy.HasConversationContent(s) || !s.IsDefaultTitle || s.Project.Length != 0 ||
                s.SystemInstruction.Length != 0 || s.SkippedRuleIds.Count != 0 || s.Revisions.Count != 0)) return null;

        // Startup could not read the old file. Never replace it
        // with a bootstrap session, or move it aside during an exit attempt.
        var recovered = new ConversationSessionWorkspace();
        var retry = new ConversationSessionStore(_shared.Paths.SessionsFile);
        if (!retry.LoadInto(recovered, backupOnError: false).Restored ||
            _sessions.Sessions.Any(s => recovered.Find(s.Id) != null))
            return UiLanguage.Pick("未能安全合并旧会话与新稿。", "Could not safely merge the old chats with the new draft. ");
        recovered.ReplaceAll([.. _sessions.Sessions, .. recovered.Sessions], _sessions.Active.Id);
        recovered.LoadRules([.. _sessions.ChatRules, .. recovered.ChatRules]);
        retry.Save(recovered);
        _sessions.ReplaceAll(recovered.Sessions, recovered.Active.Id);
        _sessions.AdoptMemory(recovered);
        _sessions.AdoptShelf(recovered);
        _sessions.LoadRules(recovered.ChatRules);
        _shared.SessionStore = retry;
        return null;
    }
}
