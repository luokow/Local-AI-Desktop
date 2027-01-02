using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public enum ImageApiOutcome { NotSent, Unknown, Rejected, Received, Saved }

public sealed partial class ImageSession
{
    // A refusal is a response to a submitted request, never a successful image response.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? ApiRejectionStatus { get; set; }

    // Keep the API label for the submitted canvas: it can exceed the local
    // renderer's bounds even when dispatch was blocked before transport.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool ApiDispatchBlocked { get; set; }

    // Remember the old batch's target before editing the next draft. In
    // particular a crash can leave neither a dispatch time nor a receipt.
    [JsonInclude, JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    internal bool? OriginalApiTarget { get; set; }

    [JsonIgnore]
    internal bool IsApiBatch => ApiSubmissionStartedAt != null || ApiReceipt != null || ApiDispatchBlocked
        || ApiResponseReceivedAt != null || ReceivedInLedger || ApiRejectionStatus != null
        || (OriginalApiTarget ?? ApiScopeId != null);

    // Keep a matched receipt on the submitted image. The next draft's
    // target can change, and the journal has no response timestamp.
    [JsonInclude, JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    internal bool ReceivedInLedger { get; set; }

    [JsonIgnore]
    public ImageApiOutcome ApiOutcome =>
        State == ImageState.Completed ? ImageApiOutcome.Saved :
        ApiResponseReceivedAt != null || ReceivedInLedger ? ImageApiOutcome.Received :
        IsRejection(ApiRejectionStatus) ? ImageApiOutcome.Rejected :
        ApiSubmissionStartedAt != null || ApiRejectionStatus != null || State == ImageState.Interrupted ||
            ApiReceipt != null && !ApiDispatchBlocked ? ImageApiOutcome.Unknown : ImageApiOutcome.NotSent;

    // A portable copy can omit siblings and always detaches continuations.
    // Null means no portable restriction. A negative value marks missing evidence,
    // never permission to resume. A nonnegative value is the original ceiling.
    internal const int MissingProgress = -1;
    [JsonInclude, JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    internal int? PortableUnsentLimit { get; set; }

    [JsonIgnore]
    public bool NeedsNewImageRequest => State == ImageState.Draft && PortableUnsentLimit == MissingProgress;

    [JsonIgnore]
    internal bool UnverifiedBatch => State != ImageState.Draft && (PortableUnsentLimit is < 0 ||
        PortableUnsentLimit > BatchSize || PortableUnsentLimit == null && ApiReceipt == "API");

    // Match ApiUsageAttempt.ResponseError. A timeout or server error does
    // not establish that the provider declined the request.
    internal static bool IsRejection(int? status) => status is >= 300 and < 500 and not 408;

    public void MarkApiDispatchBlocked()
    {
        ApiSubmissionStartedAt = null;
        ApiDispatchBlocked = true;
    }

    public void RecordApiFailure(Exception error)
    {
        // The usage journal refused the operation before Http.SendAsync.
        if (error is ApiUsageUnavailableException)
            MarkApiDispatchBlocked();
        else if (error is HttpRequestException { StatusCode: { } status } && IsRejection((int)status))
            ApiRejectionStatus = (int)status;
    }
}

public sealed partial class ImageWorkspace
{
    // Mark a restored directory once. Otherwise a normal draft created in that
    // copy tomorrow could be mistaken for a detached part of an old batch.
    [JsonInclude, JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    internal bool PortableBatchLimitsRecorded { get; set; }

    internal void CheckRestoredBatchLimits()
    {
        if (PortableBatchLimitsRecorded) return;
        var all = Sessions.Concat(Shelved.Select(e => e.Session)).ToArray();
        // Reopening an older copy and preparing another draft can create a new
        // link, but cannot bring back the batch history discarded at export.
        foreach (var row in all)
            if (row.State != ImageState.Draft && row.IsApiBatch && row.ApiReceipt is null or "API")
                row.PortableUnsentLimit ??= ImageSession.MissingProgress;
        var owners = all.Where(row => row.UnsentContinuationId != null)
            .ToLookup(row => row.UnsentContinuationId!, StringComparer.Ordinal);
        foreach (var draft in all.Where(row => row.State == ImageState.Draft))
        {
            // A parked target or parent alone cannot distinguish a fork from a continuation.
            var uncertain = owners.Contains(draft.Id) ? owners[draft.Id].Any(row => row.UnverifiedBatch)
                : draft.InactiveParameters != null || draft.ApiScopeId != null || draft.ParentId != null;
            if (uncertain) draft.PortableUnsentLimit ??= ImageSession.MissingProgress;
        }
        PortableBatchLimitsRecorded = true;
    }

    // A draft made by an older version can be opened directly from history,
    // bypassing ContinueUnsent. Leave it editable, but never submit a larger tail.
    public void ValidateApiContinuation(ImageSession draft, bool asNewRequest = false)
    {
        if (draft.State != ImageState.Draft || draft.ApiScopeId == null) return;
        var separate = draft.NeedsNewImageRequest && asNewRequest;
        if (!separate && draft.DraftCount > draft.PortableUnsentLimit ||
            Sessions.Concat(Shelved.Select(e => e.Session)).Any(owner => owner.UnsentContinuationId == draft.Id &&
                (owner.Id != draft.ParentId || !(separate && owner.UnverifiedBatch) && draft.DraftCount > UnsentTail(owner))))
            throw new InvalidDataException(System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "en"
                ? "Cannot confirm that all images in this continuation are unsent. Check the original batch, reduce the count or start a new draft."
                : "无法确认续稿中的图片都未发送。请核对原批次，减少张数或另起新稿。");
    }

    public (int Saved, int ReceivedNotSaved, int Rejected, int Unknown, int Unsent) ApiBatchProgress(ImageSession task)
    {
        var saved = task.BatchId == null ? (task.State == ImageState.Completed ? 1 : 0) :
            Sessions.Count(s => string.Equals(s.BatchId, task.BatchId, StringComparison.OrdinalIgnoreCase) &&
                s.State == ImageState.Completed && s.Result != null);
        var outcome = task.ApiOutcome;
        return (saved, outcome == ImageApiOutcome.Received ? 1 : 0, outcome == ImageApiOutcome.Rejected ? 1 : 0,
            outcome == ImageApiOutcome.Unknown ? 1 : 0, UnsentOnCard(task).Count);
    }

    private bool MissingBatchHistory(ImageSession task) => task.UnverifiedBatch &&
        (task.BatchIndex < task.BatchSize || task.ApiOutcome == ImageApiOutcome.NotSent) && task.BatchRetiredThrough < task.BatchSize &&
        !BatchPeers(task).Any(s => s.BatchIndex == task.BatchSize || s.BatchRetiredThrough >= task.BatchSize);

    private static string MissingBatchNotice(bool chinese) => chinese
        ? "  副本缺少整组发送进度，剩余张数请查原记录。"
        : "  Check the original record for the remaining count. This copy lacks the full batch history.";

    public string CopiedBatchNotice(ImageSession task, bool chinese) =>
        MissingBatchHistory(task) ? MissingBatchNotice(chinese) : "";

    public string ApiBatchNotice(ImageSession task, bool chinese)
    {
        if (!task.IsApiBatch) return "";
        var (saved, received, rejected, unknown, unsent) = ApiBatchProgress(task);
        var unverified = MissingBatchHistory(task);
        if (task.ApiOutcome == ImageApiOutcome.NotSent)
        {
            if (unverified) return MissingBatchNotice(chinese);
            if (unsent > 0)
                return chinese ? $"  已完成记录 {saved}，未发送 {unsent}（含本张）。"
                    : $"  Completed records {saved}, not sent {unsent} (including this image).";
            return chinese ? $"  本张未发送，已完成记录 {saved}。本记录没有可续的图片。"
                : $"  This image was not sent. Completed records {saved}. No images to resume here.";
        }
        var remaining = unverified
            ? (chinese ? "副本缺少整组发送进度，剩余张数请查原记录" : "check the original record for the remaining count")
            : task.UnsentContinuationId != null && unsent == 0
            ? (chinese ? "余下图片已另起续稿" : "remaining images moved to a separate draft")
            : (chinese ? $"未发送 {unsent}" : $"not sent {unsent}");
        return chinese
            ? $"  已完成记录 {saved}，本张已收响应但未确认保存 {received}，拒绝 {rejected}，结果未知 {unknown}，{remaining}。请核对原图和服务商记录。"
            : $"  Completed records {saved}, response received but not confirmed saved {received}, rejected {rejected}, outcome unknown {unknown}, {remaining}. Check the files and provider record.";
    }
}

public sealed partial class ImageSessionStore
{
    // An older history (or a crash between writes) may only have the dispatch
    // timestamp. Never infer an outcome from localized text or a missing receipt.
    private void RestoreImageReceipts(ImageWorkspace work)
    {
        var pending = work.Sessions.Concat(work.Shelved.Select(e => e.Session))
            .Where(t => t.ApiSubmissionStartedAt != null && t.ApiScopeId != null && t.ApiOutcome == ImageApiOutcome.Unknown)
            .ToDictionary(t => t.Id);
        if (pending.Count == 0) return;
        var attempts = ApiUsageSnapshot.Load(localChatRoot).Entries
            .Where(e => e.Workspace == WorkspaceKind.Image && !e.Trial && !e.Query &&
                e.SessionId != null && pending.ContainsKey(e.SessionId))
            .GroupBy(e => e.SessionId!);
        foreach (var group in attempts)
        {
            var task = pending[group.Key];
            if (group.Take(2).ToArray() is not [{ Attempted: 1 } entry] ||
                entry.ScopeId != task.ApiScopeId || entry.StartedUtc < task.ApiSubmissionStartedAt) continue;
            if (entry.Rejected == 1 && ImageSession.IsRejection(entry.HttpStatus))
                task.ApiRejectionStatus = entry.HttpStatus;
            else if (entry is { Received: 1, HttpStatus: null })
                task.ReceivedInLedger = true;
        }
    }
}
