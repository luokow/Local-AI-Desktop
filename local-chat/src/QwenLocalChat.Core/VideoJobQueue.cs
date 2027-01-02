namespace QwenLocalChat.Core;

// A remote take has no local graph, profile or reproducible random seed.
public sealed record VideoApiOrigin(VideoDraftText Editor, IReadOnlyDictionary<string,string> MediaHashes)
{
    public string? ScopeId { get; init; }
    public bool AdaptiveRatio { get; init; }
    public bool SmartDuration { get; init; }
    public bool HadVideoReference { get; init; }
    public bool HadAudioReference { get; init; }
}

public sealed record VideoQueuedJob(
    string SessionId,
    string Prompt,
    VideoGenerationSettings Settings,
    VideoMediaInputs Media,
    bool ResumeRequested = false)
{
    // Kept with the queued/running job: the editor can switch or change while we wait.
    public VideoTakeOrigin? Origin { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? ApiReceipt { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public VideoApiOrigin? ApiOrigin { get; init; }
    public VideoFilmPlan? Film { get; init; }
    public int FilmIndex { get; init; } = -1;
}

/// <summary>
/// FIFO waiting list for video windows. Only one job runs; others wait here.
/// Re-submitting the same window updates the payload and keeps its place.
/// </summary>
public sealed class VideoJobQueue
{
    private readonly SessionJobQueue<VideoQueuedJob> _inner = new(job => job.SessionId);

    public IReadOnlyList<VideoQueuedJob> Items => _inner.Items;
    public int Count => _inner.Count;

    public int Enqueue(VideoQueuedJob job) => _inner.Enqueue(job);
    public VideoQueuedJob? Dequeue() => _inner.Dequeue();
    public bool Remove(string sessionId) => _inner.Remove(sessionId);
    public int? Position(string sessionId) => _inner.Position(sessionId);
    public void ReplaceAll(IEnumerable<VideoQueuedJob> jobs) => _inner.ReplaceAll(jobs);
    public static string FormatStatus(int position) => SessionJobQueue<VideoQueuedJob>.FormatStatus(position);
}
