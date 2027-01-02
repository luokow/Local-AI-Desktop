using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

public enum HanhuaKind
{
    Game,
    Image,
}

public enum HanhuaEngine
{
    LocalQwen,
    Aliyun,
}

public enum HanhuaPhase
{
    Copy,
    Extract,
    Translate,
    Inject,
    Ocr,
    Fill,
    Typeset,
}

public enum HanhuaJobStatus
{
    Queued,
    Running,
    Cancelling,
    Succeeded,
    Failed,
    Interrupted,
    Cancelled,
}

public enum HanhuaGpuNeed
{
    None,
    Qwen,
    GalTransl,
    Mit,
    Story,
}

public sealed record HanhuaApiExample(string Source, string Target);
public sealed record HanhuaApiPolicy(int Limit, string Domain, IReadOnlyList<HanhuaApiExample> Examples);

public static class HanhuaEngineCodec
{
    public const string Local = "local";
    public const string Aliyun = "aliyun";

    public static HanhuaEngine Parse(string? value)
    {
        var text = value?.Trim();
        if (string.Equals(text, Aliyun, StringComparison.OrdinalIgnoreCase)
            || string.Equals(text, "cloud", StringComparison.OrdinalIgnoreCase)
            || string.Equals(text, "mt", StringComparison.OrdinalIgnoreCase))
            return HanhuaEngine.Aliyun;
        return HanhuaEngine.LocalQwen;
    }

    public static string ToJson(HanhuaEngine engine)
        => engine == HanhuaEngine.Aliyun ? Aliyun : Local;
}

public sealed record HanhuaJob(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("kind")] HanhuaKind Kind,
    [property: JsonPropertyName("engine")] HanhuaEngine Engine,
    [property: JsonPropertyName("phase")] HanhuaPhase Phase,
    [property: JsonPropertyName("status")] HanhuaJobStatus Status,
    [property: JsonPropertyName("source_path")] string SourcePath,
    [property: JsonPropertyName("work_path")] string? WorkPath,
    [property: JsonPropertyName("output_path")] string? OutputPath,
    [property: JsonPropertyName("done")] int Done,
    [property: JsonPropertyName("total")] int Total,
    [property: JsonPropertyName("message")] string? Message,
    [property: JsonPropertyName("error")] string? Error,
    [property: JsonPropertyName("started_utc")] DateTimeOffset StartedUtc,
    [property: JsonPropertyName("updated_utc")] DateTimeOffset UpdatedUtc)
{
    // True survives a stopped preview scan. False explicitly blocks direct launch.
    // Null keeps legacy and other engines' own completion checks.
    [JsonPropertyName("game_ready"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool? GameReady { get; init; }

    [JsonPropertyName("api_scope_id"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? ApiScopeId { get; init; }

    [JsonPropertyName("api_policy"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public HanhuaApiPolicy? ApiPolicy { get; init; }

    [JsonPropertyName("coverage_run_id"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? CoverageRunId { get; init; }

    public bool IsActive => Status is HanhuaJobStatus.Queued or HanhuaJobStatus.Running or HanhuaJobStatus.Cancelling;

    // An imported receipt documents progress only. Even identical source paths
    // cannot identify a local work directory or the original billing ledger.
    [JsonPropertyName("history_only"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool HistoryOnly { get; init; }

    public bool CanResume => !HistoryOnly && Status is (HanhuaJobStatus.Running or HanhuaJobStatus.Interrupted or HanhuaJobStatus.Cancelling);

    public bool CanRestartInPlace(string? scope) => !HistoryOnly &&
        (CanResume && (scope is null || ApiScopeId == scope)
         || scope is not null && ApiScopeId == scope && Status is (HanhuaJobStatus.Failed or HanhuaJobStatus.Cancelled));
}

public sealed record HanhuaLaunch(
    string FileName,
    IReadOnlyList<string> Arguments,
    string WorkingDirectory,
    IReadOnlyDictionary<string, string> Environment);

public readonly record struct HanhuaProgressEvent(
    string Type,
    string? Phase,
    int Done,
    int Total,
    string? Message,
    string? Output,
    int Empty,
    string? Outcome,
    int ImagePages,
    string RawLine,
    bool IsJson,
    string? ReviewState = null);

public sealed record HanhuaSnapshot(
    [property: JsonPropertyName("schema_version")] int SchemaVersion,
    [property: JsonPropertyName("jobs")] IReadOnlyList<HanhuaJob> Jobs)
{
    public const int CurrentSchemaVersion = 1;

    public static HanhuaSnapshot Empty { get; } = new(CurrentSchemaVersion, []);

    public HanhuaJob? Active
        => Jobs.FirstOrDefault(job => job.IsActive)
           ?? Jobs.FirstOrDefault(job => job.CanResume);
}
