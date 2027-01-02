using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>A video lookup can return the original generation's metering even when the file download fails.</summary>
public sealed record ApiVideoUsage(string TaskTag, decimal? TotalSeconds, decimal? InputSeconds,
    decimal? OutputSeconds, string? ServedModel, decimal? LookupCost)
{
    [System.Text.Json.Serialization.JsonIgnore]
    public bool UnmatchedLookup { get; init; }

    private static bool Known(string? model) => model is "wan3.0-video" or "wan3.0-video-prime";
    internal bool Valid => TaskTag is { Length: 64 } && TaskTag.All(char.IsAsciiHexDigit)
        && (ServedModel is null || Known(ServedModel)) && LookupCost is not < 0
        && TotalSeconds is not < 0 && InputSeconds is not < 0
        && OutputSeconds is not < 0;

    internal static ApiVideoUsage Read(string task, JsonElement root, bool lookup)
    {
        // The task ID stays in the existing pending marker. The ledger only needs an equality key.
        var tag = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(task)));
        bool reported = root.TryGetProperty("usage", out var usage) && usage.ValueKind == JsonValueKind.Object;
        var model = reported && usage.TryGetProperty("served_model", out var served) && served.ValueKind == JsonValueKind.String
            ? served.GetString() : null;
        decimal? Seconds(string name) => reported && usage.TryGetProperty(name, out var field)
            && field.ValueKind == JsonValueKind.Number && field.TryGetDecimal(out var n) && n >= 0 ? n : null;
        return new(tag, Seconds("duration"), Seconds("input_video_duration"), Seconds("output_video_duration"),
            Known(model) ? model : null, lookup ? ApiUsageAttempt.ReadCost(root) : null);
    }

    // Match only a unique accepted POST on the same connection, work item and test/production path.
    // Keep each lookup in the audit trail. Only the submission contributes to billed totals.
    internal static void AttachReports(List<ApiUsageEntry> entries)
    {
        var groups = entries.Select((row, i) => (row, i))
            .Where(x => x.row.Video != null && x.row.Received == 1)
            .GroupBy(x => (x.row.ScopeId, x.row.ServiceId, x.row.SessionId, x.row.Trial, x.row.Video!.TaskTag));
        foreach (var group in groups)
        {
            var sent = group.Where(x => !x.row.Query).ToArray();
            if (sent.Length != 1)
            {
                // A restored legacy order, a missing receipt, or a reused task ID.
                // Keep the visible evidence but do not assign a bill to a guessed submission.
                foreach (var (row, i) in group.Where(x => x.row.Query))
                {
                    var data = row.Video!;
                    if (data.LookupCost != null || data.TotalSeconds != null || data.OutputSeconds != null
                        || data.InputSeconds != null || data.ServedModel != null)
                        entries[i] = row with { Video = data with { UnmatchedLookup = true } };
                }
                continue;
            }
            var (entry, index) = sent[0];
            var meter = entry.Video!;
            var charge = entry.ProviderCost;
            foreach (var (lookup, _) in group.Where(x => x.row.Query).OrderBy(x => x.row.StartedUtc))
            {
                var data = lookup.Video!;
                meter = meter with
                {
                    ServedModel = data.ServedModel ?? meter.ServedModel,
                    TotalSeconds = data.TotalSeconds ?? meter.TotalSeconds,
                    InputSeconds = data.InputSeconds ?? meter.InputSeconds,
                    OutputSeconds = data.OutputSeconds ?? meter.OutputSeconds
                };
                charge = data.LookupCost ?? charge;
            }
            entries[index] = entry with { Video = meter, ProviderCost = charge };
        }
    }
}
