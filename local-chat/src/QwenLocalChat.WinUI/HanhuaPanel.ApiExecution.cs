using System.Text.Json;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    internal HanhuaApiBatch? BatchReceipt(HanhuaSession session)
        => _store is null ? null : HanhuaApiBatch.ForReceipt(
            Path.Combine(Path.GetDirectoryName(_store.FilePath)!, "hanhua-api-batches"), session);

    private (int Limit, string Summary)? ApiBatchSummary(string scope, string source)
    {
        var job = DisplayedJob();
        if (_store is null || job is null || job.ApiScopeId != scope || !HanhuaCatchUp.SameSource(job.SourcePath, source)) return null;
        var path = Path.Combine(Path.GetDirectoryName(_store.FilePath)!, "hanhua-api-batches", job.Id + ".json");
        if (!File.Exists(path)) return null;
        try
        {
            var batch = HanhuaApiBatch.Read(path, _sessions.Active.Id);
            if (batch is null || batch.ScopeId != scope) return null;
            var confirmed = batch.ConfirmedTranslations > 0
                ? UiLanguage.Pick($"另已核对保存 {batch.ConfirmedTranslations} 条。", $" {batch.ConfirmedTranslations} entries were saved after review.") : "";
            var pending = batch.Unsettled ? UiLanguage.Pick("仍有待核对或未保存的结果。", "Some results still need review or saving.")
                : batch.Reviewed && batch.Unknown > 0 ? UiLanguage.Pick("未知位置已全部核对。", "All unknown entries have been reviewed.") : "";
            return (batch.Limit, UiLanguage.Pick(
                $"已有请求预留 {batch.Sent}/{batch.Limit}。收到 {batch.Received}，已落盘 {batch.Saved}，已拒绝 {batch.Rejected}，曾有 {batch.Unknown} 次结果未知。{confirmed}{pending}续做时可明确提高累计上限。",
                $"Reserved {batch.Sent}/{batch.Limit}. Received {batch.Received}, saved {batch.Saved}, rejected {batch.Rejected}, previously unknown {batch.Unknown}.{confirmed} {pending} You can raise the total limit."));
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException
                                       or InvalidOperationException or KeyNotFoundException or FormatException or OverflowException) { return null; }
    }

    private static string ApiReviewJob(LocalChatSettings settings, string folder, string session, string scope, HanhuaJob job)
        => HanhuaApiBatch.ReviewJob(folder, session, scope, job.Id,
            job.Kind == HanhuaKind.Game && !string.IsNullOrEmpty(job.OutputPath)
                ? HanhuaCommand.ReviewWork(settings, job.OutputPath) : null);

    private async Task<bool> HasUnsettledApiBatchAsync(LocalChatSettings settings, string scope,
        HanhuaJob? checkpoint, string? continuingId)
    {
        if (_store is null || !_store.TryLoad(out _)) return true;
        var folder = Path.Combine(Path.GetDirectoryName(_store.FilePath)!, "hanhua-api-batches");
        var owner = _sessions.Active;
        var glossary = ActiveGlossary;
        bool Blocked() => HanhuaApiBatch.HasUnsettled(folder, owner.Id, owner.JobId, continuingId, scope);
        var verify = !Blocked();
        if (verify && BatchReceipt(owner) is not { ConfirmedTranslations: > 0 }) return false;
        if (_apiCatalog is null || checkpoint is null || checkpoint.Id != owner.JobId || checkpoint.IsActive) return true;
        // Older workers (or an interrupted final review) may have durable
        // decisions but no completion receipt. Rebuild only from this job's files.
        try
        {
            if (verify)
            {
                // The task list records what was saved at the time. A later
                // local edit needs another look before showing a cost prompt.
                var source = SourcePath;
                var kind = SelectedKind;
                using var check = await RunApiReviewAsync(new
                {
                    action = "confirm_resume", pack = settings.HanhuaPackRoot, source = checkpoint.SourcePath,
                    kind = "game", ledger_dir = folder, job = checkpoint.Id, session = owner.Id, scope = checkpoint.ApiScopeId
                }, _apiCatalog.TranslationReviewSettings(settings));
                return !check.RootElement.GetProperty("reviewed").GetBoolean() || _shuttingDown
                    || _sessions.Active.Id != owner.Id || _sessions.Active.JobId != checkpoint.Id
                    || _sessions.Active.ApiScopeId != scope || SelectedEngine != HanhuaEngine.Aliyun
                    || SelectedKind != kind || SourcePath != source || ActiveGlossary != glossary || Blocked();
            }
            var reviewJobId = ApiReviewJob(settings, folder, owner.Id, scope, checkpoint);
            if (reviewJobId == checkpoint.Id && checkpoint.ApiScopeId != scope) return true;
            var batch = HanhuaApiBatch.Read(Path.Combine(folder, reviewJobId + ".json"), owner.Id);
            if (batch is null || batch.ScopeId != scope || !batch.Unsettled) return true;
            if (batch.PendingSave && checkpoint.Kind != HanhuaKind.Game) return true;
            if (!batch.PendingSave && checkpoint.Id == continuingId) return true;
            var available = _apiCatalog.TranslationSettings(settings, scope);
            using var response = await RunApiReviewAsync(new
            {
                action = "refresh_review", pack = available.HanhuaPackRoot, source = checkpoint.SourcePath,
                kind = checkpoint.Kind == HanhuaKind.Image ? "image" : "game", work = checkpoint.WorkPath,
                ledger_dir = folder, job = reviewJobId, session = owner.Id, scope
            }, available);
            return !response.RootElement.GetProperty("reviewed").GetBoolean() || _shuttingDown
                || _sessions.Active.Id != owner.Id || _sessions.Active.JobId != owner.JobId
                || _sessions.Active.ApiScopeId != scope || SelectedEngine != HanhuaEngine.Aliyun
                || SelectedKind != checkpoint.Kind || !HanhuaCatchUp.SameSource(SourcePath, checkpoint.SourcePath)
                || ActiveGlossary != glossary || Blocked();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException
            or InvalidOperationException or KeyNotFoundException or FormatException or OverflowException
            or System.ComponentModel.Win32Exception) { return true; }
    }

    private HanhuaLaunch AttachApiBatch(HanhuaLaunch launch, string jobId, string sessionId,
        string? scopeId, HanhuaApiPolicy? policy)
    {
        if (_store is null) throw new InvalidOperationException(HistorySaveWarning);
        var folder = Path.Combine(Path.GetDirectoryName(_store.FilePath)!, "hanhua-api-batches");
        var config = HanhuaApiBatch.Configuration(launch, folder, jobId, sessionId, scopeId, policy)
            ?? throw new InvalidOperationException(UiLanguage.Pick("汉化 API 的连接或请求上限与本次确认不符，未发送。",
                "The translation API connection or request limit does not match this approval. Nothing was sent."));
        var env = new Dictionary<string, string>(launch.Environment, StringComparer.Ordinal)
        {
            ["HANHUA_API_BATCH"] = config,
            ["LOCALAI_REVIEW_LANGUAGE"] = UiLanguage.IsEnglish ? "en" : "zh"
        };
        return launch with { Environment = env };
    }
}
