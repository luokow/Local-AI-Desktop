using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    internal IReadOnlyList<HistoryEntry<HanhuaSession>> Shelved => _sessions.Shelved;

    internal bool ChangeHistory(string id, bool restore, bool deleted = false)
    {
        if (_sessionStore is null || _sessionStore.JobsReadPending) return false;
        bool Save()
        {
            PersistSessions();
            return !_sessionSavePending;
        }
        if (restore)
        {
            if (!_sessions.RestoreShelved(id, Save)) return false;
        }
        else
        {
            if (ActiveSession.Id != id || ViewingRunning || IsQueued(id)) return false;
            CaptureActiveForm();
            var settings = _settings?.Invoke() ?? LocalChatSettings.SafeDefaults;
            if (!_sessions.ShelveActive(id, deleted, Save, HanhuaEngineCodec.Parse(settings.HanhuaEngine), settings.NewHanhuaKind))
                return false;
            ApplyActiveSessionToForm();
        }
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }
}

public sealed partial class VideoGenerationPanel
{
    internal IReadOnlyList<HistoryEntry<VideoSession>> Shelved => _sessions.Shelved;

    internal async Task<bool> ChangeHistoryAsync(string id, bool restore, bool deleted = false)
    {
        if (_sessionStore is null || _sessionStore.HistoryReadPending) return false;
        if (restore)
        {
            if (!_sessions.RestoreShelved(id, () => SaveCurrentHistory())) return false;
        }
        else
        {
            if (!IsViewingSession(id) || IsActiveSessionGenerating || IsActiveSessionQueued || ActiveSession.ApiPending != null)
                return false;
            CaptureIntoSession(ActiveSession);
            if (!_sessions.ShelveActive(id, deleted, () => SaveCurrentHistory())) return false;
            _studioEntrySessions.Remove(id);
            await ApplySessionToUiAsync(_sessions.Active);
        }
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        return true;
    }
}

public sealed partial class MainPage
{
    private bool MoveActiveChat(string id, bool deleted)
    {
        if (ChatHasPendingTurn(id) || id != _sessions.Active.Id || _sessions.Active.IsTemporary) return false;
        CaptureActiveSession();
        if (!_sessions.ShelveActive(id, deleted, PersistSessions)) return false;
        _failedChatGenerations.Remove(id);
        SetNotice(string.Empty, MutedText);
        ApplySessionToUi(_sessions.Active, restoreDraft: true);
        RefreshSessionPicker();
        RefreshComposerBusyState();
        return true;
    }

    private bool MoveActiveImage(string id, bool deleted)
    {
        if (!ShowingImages || _images == null || _images.ActiveId != id || _images.Active == _runningImage) return false;
        CaptureImageDraft(_images.Active);
        if (!_images.ShelveActive(id, deleted, () => SaveImages(allowUnopened: true))) return false;
        RestoreImageView();
        BindImageTask();
        return true;
    }

    private static string RecoverLocation => UiLanguage.Pick(
        "可从「搜索 → 归档与找回」恢复。不会删除文件。", "Restore from Search → Archive and restore. Files are kept.");
}
