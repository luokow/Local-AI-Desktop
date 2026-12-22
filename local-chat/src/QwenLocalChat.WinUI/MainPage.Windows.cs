using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using QwenLocalChat.Core;
using Windows.System;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    // All windows use the application's UI dispatcher. Each chat view has its own
    // composer, selection and scroll position. Services, job limits and stores are shared.
    private readonly MainPage _studio;
    private readonly WorkspaceRuntime _shared;
    private sealed class WorkspaceRuntime
    {
        internal readonly MemoryWriteQueue MemoryQueue = new();
        internal readonly SemaphoreSlim MemosGate = new(1, 1);
        internal AppPaths? Paths;
        internal ModelServiceConfig? ModelConfig;
        internal ModelProfileCatalog? ModelProfiles;
        internal VideoModelProfileCatalog? VideoProfiles;
        internal ConversationSessionStore? SessionStore;
        internal ConversationSessionWorkspace? RestoreOnExit;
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

    private MainPage? _firstModelRequester;
    internal void RestoreThisChatOnExit() => _shared.RestoreOnExit = _sessions;
    internal MainWindow? HostWindow { get; set; }
    private bool IsStudio => _studio == this;
    // Forward the generated x:Load fields without constructing a second panel.
    // Like the generated fields, use EnsureVideoPanel / EnsureHanhuaPanel before
    // commands, and conditional access for updates before the workspace opens.
    private VideoGenerationPanel VideoPanel => _studio.HostedVideo;
    private HanhuaPanel HanhuaPanel => _studio.HostedTranslation;
    private IEnumerable<MainPage> OtherEditors => App.WorkspaceWindows
        .Select(w => w.Page).OfType<MainPage>().Where(p => p != this && !p._disposed && p._initialized);
    internal bool HasOutstandingChat => _shared.Generations.Values.Any(g => g.Editor == this && !g.Settled);

    internal async Task<bool> ReadyForAnotherWindowAsync()
    {
        if (_restoreSessions is not null) await _restoreSessions;
        if (_disposed || _workspaceRecovery != null || _shared.SessionStore is null) return false;
        if (!_reading.Workspaces.ChatVisible)
        {
            ShowBriefNotice(UiLanguage.Pick("请先在设置中显示聊天工作区，再打开新对话窗口。",
                "Show Chat in settings before opening another chat window."));
            return false;
        }
        return true;
    }

    internal void WindowFailed(Exception error) =>
        SetNotice(UiLanguage.Pick($"无法打开新窗口。{error.Message}", $"Could not open another window. {error.Message}"), ErrorText);

    private void NewWindow_Click(object sender, RoutedEventArgs args) => App.OpenAnotherWindow();

    private void InitializeChatWindow()
    {
        _restoreSessions = _studio._restoreSessions;
        _instructionPresetStore = _studio._instructionPresetStore;
        _readingStore = _studio._readingStore;
        ApplyReadingLayout(_studio._reading);
        _chatLog = NewLog();
        ModeSelector.IsEnabled = true;
        ApplySessionToUi(_sessions.Active);
        ShowWorkspaceModel();
        UpdateTextModelStatus(_shared.ChatModelState);
        RefreshSessionPicker();
        UpdateOtherEditors();
        InputBox.Focus(FocusState.Keyboard);
    }

    private void BringStudioForward(ListViewItem? workspace = null)
    {
        _studio.HostWindow?.BringToFront();
        if (workspace != null && !_studio.SettingsPanel.IsHitTestVisible && !_studio.ExpandedEditorOverlay.IsHitTestVisible)
            _studio.ModeSelector.SelectedItem = workspace;
    }

    private MainPage? OtherOwner(string id)
    {
        var active = OtherEditors.FirstOrDefault(p => p._sessions.Active.Id == id);
        if (active != null) return active;
        return FindGeneration(id) is { Editor: var editor } && editor != this && !editor._disposed ? editor : null;
    }

    private void RevealChat(string id)
    {
        HostWindow?.BringToFront();
        if (SettingsPanel.IsHitTestVisible || ExpandedEditorOverlay.IsHitTestVisible) return;
        ModeSelector.SelectedItem = ChatModeItem;
        if (_sessions.Active.Id != id)
        {
            RefreshSessionPicker();
            SessionPicker.SelectedItem = SessionPicker.Items.OfType<SessionPickerItem<ConversationSession>>()
                .FirstOrDefault(item => item.Session.Id == id);
        }
        InputBox.Focus(FocusState.Keyboard);
    }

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

    internal void DetachConversationWindow()
    {
        if (_disposed || IsStudio) return;
        _disposed = true;
        _adviceCancellation?.Cancel();
        _shared.MemoryQueue.StateChanged -= MemoryQueue_StateChanged;
        _layoutSaveTimer.Stop();
        _activityRefreshTimer?.Stop();
        _sessions.ReleaseWindowView();
        foreach (var other in OtherEditors) other.RefreshSessionPicker();
    }

    private void UpdateOtherEditors()
    {
        foreach (var other in OtherEditors)
        {
            other.RefreshSessionPicker();
            if (other.ActivityDrawer.IsOpen) other.RefreshActivityDrawer();
        }
    }

    private void PublishSettings()
    {
        foreach (var other in OtherEditors)
        {
            other.ClearRequestPrefix();
            other._recentImage.Clear();
            other.ShowWorkspaceModel();
            other.UpdateTextModelStatus(_shared.ChatModelState);
            other.UpdateContinueButtonState();
            other.RefreshSessionPicker();
            if (other._chatLog is not null) other._chatLog.Enabled = _shared.Settings.SaveChatLogs;
        }
    }
}
