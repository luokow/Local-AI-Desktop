using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private ChatApiStore? _apiCatalog;
    internal string? SelectedApiScope => _sessions.Sessions.Count == 0 || CurrentEngine != HanhuaEngine.Aliyun
        ? null : WaitingSubmission is { } queued ? queued.ApiScopeId : _sessions.Active.ApiScopeId;

    internal void SetApiScope(string? scope)
    {
        var store = _sessionStore ?? throw new InvalidOperationException(HistorySaveWarning);
        if (ViewingRunning || WaitingSubmission != null) throw new InvalidOperationException(
            Pick("请先完成此稿的任务。","Wait for this draft’s job to finish."));
        if (store.JobsReadPending) PersistSessions(SessionSave.RetryRead);
        if (store.JobsReadPending) throw new InvalidOperationException(HistorySaveWarning);
        var staged = new HanhuaSessionWorkspace();
        staged.ReplaceAll(_sessions.Sessions, _sessions.Active.Id);
        CaptureActiveForm(staged);
        staged.Remember(staged.Active with
        {
            Engine = scope == null ? HanhuaEngine.LocalQwen : HanhuaEngine.Aliyun, ApiScopeId = scope
        });
        store.Save(staged, _queue.Items);
        _sessions = staged;
        _sessionSavePending = false;
        ApplyActiveSessionToForm();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
    }

    private async Task<LocalChatSettings?> TranslationApiAsync(LocalChatSettings settings, string scope,
        string source, string glossary, bool queued = false, bool live = false)
    {
        try
        {
            var catalog = _apiCatalog ?? throw new InvalidOperationException(HistorySaveWarning);
            var target = catalog.Require(scope);
            var available = catalog.TranslationSettings(settings, scope);
            if (queued) return available;
            var owner = _sessions.Active.Id;
            var kind = SelectedKind;
            var what = live
                ? Pick("这次运行期间，新增的待译文字会分批发送。", "New text may be translated in batches throughout this session.")
                : Pick("分批发送提取的待译文字。原图和游戏文件留在本机。", "Extracted text is sent in batches. Images and game files stay local.");
            if (!string.IsNullOrWhiteSpace(glossary))
                what += Pick("可能附带术语表。", " The glossary may be included.");
            if (!string.Equals(settings.HanhuaPackRoot, available.HanhuaApiPack, StringComparison.OrdinalIgnoreCase))
                what += Pick("\n本次使用随应用安装的汉化工具。原工具目录和本机设置保留。",
                    "\nThis request uses the included tools. Your tool folder and local settings are kept.");
            var detail = $"{target.ServiceName}  {target.Model}\n{target.Endpoint.AbsoluteUri}\n\n" +
                HanhuaSession.TitleFor(source) + "\n" + what +
                Pick("服务商可能按次或用量收费。"," The provider may charge per request or by usage.");
            if (!await WorkspaceConfirmation.AskAsync(this,"HanhuaApiSend",Pick("使用汉化 API？","Use the translation API?"),
                detail, Pick("允许本次翻译","Allow translation"))) return null;
            if (_shuttingDown || _sessions.Active.Id != owner || scope != SelectedApiScope || SelectedKind != kind ||
                ActiveGlossary != glossary || !live && SourcePath != source)
                throw new InvalidOperationException(Pick("待译内容已变，请重新确认。","Translation inputs changed. Check them again."));
            _ = catalog.Open(target);
            return available;
        }
        catch (Exception error) { SetIdleStatus(error.Message); return null; }
    }
}
