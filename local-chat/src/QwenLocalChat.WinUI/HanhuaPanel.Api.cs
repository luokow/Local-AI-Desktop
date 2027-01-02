using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private ChatApiStore? _apiCatalog;
    internal string? SelectedApiScope => _sessions.Sessions.Count == 0 || CurrentEngine != HanhuaEngine.Aliyun
        ? null : WaitingSubmission is { } queued ? queued.ApiScopeId : _sessions.Active.ApiScopeId;

    // The header describes what the queue will run. Quick choices edit the
    // independent form and take effect only on an explicit submission.
    internal string? DraftApiScope => _sessions.Sessions.Count == 0 || SelectedEngine != HanhuaEngine.Aliyun
        ? null : _sessions.Active.ApiScopeId;
    internal bool CanChooseDraftConnection => !_shuttingDown && _sessions.Sessions.Count != 0
        && !ViewingRunning && !_reviewRendering && _documentStop == null;

    internal void SetApiScope(string? scope)
    {
        var store = _sessionStore ?? throw new InvalidOperationException(HistorySaveWarning);
        if (!CanChooseDraftConnection) throw new InvalidOperationException(
            Pick("请先完成此稿的任务。","Wait for this draft’s job to finish."));
        if (store.JobsReadPending) PersistSessions(SessionSave.RetryRead);
        if (store.JobsReadPending) throw new InvalidOperationException(HistorySaveWarning);
        var staged = _sessions.CopyForEdit();
        CaptureActiveForm(staged);
        staged.Remember(staged.Active with
        {
            Engine = scope == null ? HanhuaEngine.LocalQwen : HanhuaEngine.Aliyun, ApiScopeId = scope
        });
        try { store.Save(staged, _queue.Items); }
        catch (Exception error) when (IsHistoryError(error))
        {
            throw new IOException(HistorySaveWarning, error);
        }
        _sessions = staged;
        _sessionSavePending = false;
        ApplyActiveSessionToForm();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
        WorkspaceContextChanged?.Invoke(this, EventArgs.Empty);
    }

    private async Task<LocalChatSettings?> TranslationApiAsync(LocalChatSettings settings, string? scope,
        string source, string glossary, bool queued = false, bool live = false, bool review = false,
        bool catchUp = false, bool continuing = false)
    {
        try
        {
            if (string.IsNullOrWhiteSpace(scope))
                throw new InvalidOperationException(Pick(
                    "请先在本稿的 API 菜单选择汉化连接，再确认发送范围和次数上限。旧云端配置已保留，不会自动使用。",
                    "Choose a translation connection in this draft’s API menu, then confirm the scope and request limit. Your legacy cloud settings are kept and won’t be used automatically."));
            var catalog = _apiCatalog ?? throw new InvalidOperationException(HistorySaveWarning);
            var target = catalog.Require(scope);
            var available = catalog.TranslationSettings(settings, scope);
            if (queued)
            {
                _ = catalog.Open(target);
                return available;
            }
            var owner = _sessions.Active.Id;
            var kind = SelectedKind;
            var job = _sessions.Active.JobId;
            var pending = WaitingSubmission;
            var what = review
                ? Pick("仅在正文复核中再次确认后，发送所选重译文字。", "Only text you select and confirm again in the review window will be sent.")
                : live
                ? Pick("这次运行期间，新增的待译文字会分批发送。", "New text may be translated in batches throughout this session.")
                : catchUp
                ? Pick("只补译未译文字。已记录的未知请求不会自动重投。原图和游戏文件留在本机。",
                    "Only untranslated text is eligible. Unknown requests are skipped. Images and game files stay local.")
                : Pick("分批发送提取的待译文字。原图和游戏文件留在本机。", "Extracted text is sent in batches. Images and game files stay local.");
            if (!string.IsNullOrWhiteSpace(glossary))
                what += Pick("只附带这批文字命中的普通术语。", " Only general terms matched in this batch are included.");
            if (kind == HanhuaKind.Game && !live && !review)
                what += Pick("\nRPG 译表写入失败时，可用译文会在当前 Windows 账户下加密暂存，可在「核对 API 内容」取回或清除。",
                    "\nIf an RPG table cannot be written, valid replies are protected locally under this Windows account. Restore or clear them in Review API entries.");
            if (!string.Equals(settings.HanhuaPackRoot, available.HanhuaApiPack, StringComparison.OrdinalIgnoreCase))
                what += Pick("\n本次使用随应用安装的汉化工具。原工具目录和本机设置保留。",
                    "\nThis request uses the included tools. Your tool folder and local settings are kept.");
            var detail = $"{target.ServiceName}  {target.Model}\n{target.Endpoint.AbsoluteUri}\n\n" +
                HanhuaSession.TitleFor(source) + "\n" + what +
                Pick("服务商可能按次或用量收费。"," The provider may charge per request or by usage.");
            var previous = continuing ? ApiBatchSummary(scope, source) : null;
            if (previous is { } info) detail += "\n\n" + info.Summary;
            var policy = await HanhuaApiApproval.AskAsync(this, detail, target.Protocol == ChatApiProtocol.QwenMt, previous?.Limit ?? 10);
            if (policy is null) return null;
            if (_shuttingDown || _sessions.Active.Id != owner || _sessions.Active.JobId != job
                || !ReferenceEquals(pending, WaitingSubmission) || ViewingRunning
                || SelectedEngine != HanhuaEngine.Aliyun || scope != _sessions.Active.ApiScopeId || SelectedKind != kind ||
                ActiveGlossary != glossary || !live && !review && SourcePath != source)
                throw new InvalidOperationException(Pick("待译内容已变，请重新确认。","Translation inputs changed. Check them again."));
            _ = catalog.Open(target);
            return available with { HanhuaApiPolicy = policy };
        }
        catch (Exception error) { SetIdleStatus(error.Message); return null; }
    }
}
