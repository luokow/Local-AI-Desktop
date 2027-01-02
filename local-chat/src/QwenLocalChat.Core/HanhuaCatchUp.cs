using System.Security.Cryptography;
using System.Text;

namespace QwenLocalChat.Core;

public static class HanhuaCatchUp
{
    public static readonly HashSet<string> ImageSuffixes = new(StringComparer.OrdinalIgnoreCase)
    {
        ".png", ".jpg", ".jpeg", ".webp", ".bmp",
    };

    public static bool CanCatchUp(HanhuaJob? job)
    {
        if (job is null || job.HistoryOnly || job.IsActive)
            return false;
        if (job.Kind == HanhuaKind.Game)
            return HanhuaCommand.LooksLikeUnity(job.SourcePath)
                && HanhuaCommand.UnityHasDump(job.SourcePath);
        return job.Kind == HanhuaKind.Image && HasTranslations(job.WorkPath);
    }

    private static bool HasTranslations(string? workPath) =>
        !string.IsNullOrWhiteSpace(workPath) && Directory.Exists(workPath)
        && File.Exists(Path.Combine(workPath, "translations.json"));

    // Queue admission replaces the old receipt. When the target is no longer
    // in the bounded job list, only reuse the submitted image's own workspace.
    public static HanhuaJob? QueuedImageTarget(HanhuaQueuedStart submission, HanhuaJob? pending)
        => submission is { CatchUp: true, Kind: HanhuaKind.Image, CatchUpJobId.Length: > 0 }
            && pending is { Status: HanhuaJobStatus.Queued, Kind: HanhuaKind.Image }
            && submission.Engine == pending.Engine && SameSource(submission.SourcePath, pending.SourcePath)
            && submission.ApiScopeId == pending.ApiScopeId
            && (submission.ApiScopeId is null || submission.MatchesApiCatchUp(pending))
            && HasTranslations(submission.CatchUpWorkPath)
                ? pending with { Id = submission.CatchUpJobId, WorkPath = submission.CatchUpWorkPath } : null;

    public static string? ExecutionId(HanhuaJob target, string? scope, string? ownerJobId, HanhuaQueuedStart? queued)
    {
        if (target.HistoryOnly) return null;
        if (scope is not null && target.ApiScopeId == scope)
        {
            // A same-source history entry can belong to a different draft.
            // Its billing ID cannot be borrowed or replaced by a queue ID.
            return ownerJobId == target.Id && (queued is null || queued.MatchesApiCatchUp(target)) ? target.Id : null;
        }
        if (queued is not null) return ownerJobId;
        return scope == target.ApiScopeId ? target.Id : Guid.NewGuid().ToString("N")[..12];
    }

    public static HanhuaJob? UnityFromSource(string sourcePath)
    {
        var root = HanhuaCommand.ResolveUnityRoot(sourcePath);
        if (root is null || !HanhuaCommand.UnityHasDump(root))
            return null;
        var now = DateTimeOffset.UtcNow;
        return new HanhuaJob(
            "unity-" + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(root.ToLowerInvariant())))[..12].ToLowerInvariant(),
            HanhuaKind.Game,
            HanhuaEngine.LocalQwen,
            HanhuaPhase.Translate,
            HanhuaJobStatus.Succeeded,
            root,
            null,
            root,
            0,
            0,
            "unity",
            null,
            now,
            now);
    }

    public static HanhuaJob? Latest(IEnumerable<HanhuaJob> jobs)
        => jobs
            .Where(CanCatchUp)
            .OrderByDescending(job => job.UpdatedUtc)
            .FirstOrDefault();

    public static bool SameSource(string? left, string? right)
        => !string.IsNullOrWhiteSpace(left)
            && string.Equals(left, right, StringComparison.OrdinalIgnoreCase);

    public static bool ShouldPromptInsteadOfFreshStart(
        HanhuaKind kind,
        string sourcePath,
        HanhuaJob? currentJob,
        IEnumerable<HanhuaJob> jobs,
        HanhuaQueuedStart? waiting = null)
    {
        ArgumentNullException.ThrowIfNull(jobs);
        if (string.IsNullOrWhiteSpace(sourcePath))
            return false;
        if (kind != HanhuaKind.Image)
            return false;
        if (waiting?.IsImageCatchUpFor(kind, sourcePath) == true)
            return true;
        if (waiting is not null && waiting.ResumesImage(currentJob) && SameSource(waiting.SourcePath, sourcePath))
            return false;
        if (currentJob is { CanResume: true, Kind: HanhuaKind.Image }
            && SameSource(currentJob.SourcePath, sourcePath))
            return false;
        var history = jobs as IReadOnlyList<HanhuaJob> ?? jobs.ToArray();
        if (currentJob is { Kind: HanhuaKind.Image } && SameSource(currentJob.SourcePath, sourcePath)
            && !history.Any(job => job.Id == currentJob.Id) && CanCatchUp(currentJob))
            return true;
        return Latest(history.Where(job => job.Kind == kind && SameSource(job.SourcePath, sourcePath))) is not null;
    }

    public static IReadOnlyList<string> ListImageFiles(string folder)
    {
        if (HanhuaImageFiles.IsSingleImage(folder) && File.Exists(folder)) return [folder];
        if (string.IsNullOrWhiteSpace(folder) || !Directory.Exists(folder))
            return [];
        return Directory.EnumerateFiles(folder)
            .Where(path => ImageSuffixes.Contains(Path.GetExtension(path)))
            .OrderBy(path => path, StringComparer.OrdinalIgnoreCase)
            .ToArray();
    }

    public static bool NeedsOcr(string sourcePath, string workPath)
    {
        if (string.IsNullOrWhiteSpace(workPath) || !Directory.Exists(workPath))
            return true;
        var typesetIn = Path.Combine(workPath, "typeset_in");
        var sidecarDirs = new[]
        {
            typesetIn,
            Path.Combine(workPath, "ocr_sidecars"),
            Path.Combine(workPath, "ocr_dump"),
        };
        var sourceImages = ListImageFiles(sourcePath);
        if (sourceImages.Count == 0)
            sourceImages = ListImageFiles(typesetIn);
        foreach (var src in sourceImages)
        {
            var name = Path.GetFileName(src);
            if (!File.Exists(Path.Combine(typesetIn, name)))
                return true;
            var stem = Path.GetFileNameWithoutExtension(src);
            if (!sidecarDirs.Any(dir => File.Exists(Path.Combine(dir, stem + "_ocr.json"))))
                return true;
        }
        return false;
    }

    public static IReadOnlyList<HanhuaPhase> Phases(string sourcePath, string workPath)
    {
        var phases = new List<HanhuaPhase>(3);
        if (NeedsOcr(sourcePath, workPath))
            phases.Add(HanhuaPhase.Ocr);
        phases.Add(HanhuaPhase.Fill);
        phases.Add(HanhuaPhase.Typeset);
        return phases;
    }

    public static IReadOnlyList<HanhuaPhase> Phases(HanhuaJob job)
    {
        ArgumentNullException.ThrowIfNull(job);
        if (job.Kind == HanhuaKind.Game)
            return HanhuaCommand.UnityCatchUpPhases;
        return Phases(job.SourcePath, job.WorkPath ?? "");
    }

    public static HanhuaJob Begin(HanhuaJob job)
    {
        ArgumentNullException.ThrowIfNull(job);
        var start = Phases(job).First();
        return job with
        {
            Status = HanhuaJobStatus.Running,
            Phase = start,
            Done = 0,
            Total = 0,
            Error = null,
            Message = "补翻译",
            UpdatedUtc = DateTimeOffset.UtcNow,
        };
    }
}
