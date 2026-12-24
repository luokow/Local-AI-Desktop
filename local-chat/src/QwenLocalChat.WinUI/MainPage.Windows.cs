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

    internal bool SaveWindowDraft()
    {
        if (_shared.SessionStore is null || _disposed) return true;
        try
        {
            CommitExpandedEditorDraft();
            CaptureActiveSession();
            _shared.SessionStore.Save(_sessions);
            return true;
        }
        catch (Exception error)
        {
            SetNotice(UiLanguage.Pick($"草稿未保存，暂时保留窗口。{error.Message}",
                $"This window stayed open because the draft could not be saved. {error.Message}"), ErrorText);
            return false;
        }
    }
}
