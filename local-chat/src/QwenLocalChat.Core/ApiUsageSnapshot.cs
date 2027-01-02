using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record ApiUsageSnapshot(IReadOnlyList<ApiUsageEntry> Entries, int Unreadable)
{
    public static ApiUsageSnapshot Load(string localChatRoot)
    {
        var data = Path.Combine(localChatRoot, "data");
        var entries = new List<ApiUsageEntry>();
        int skipped = 0;
        foreach (var name in new[] { "api-usage", "hanhua-api-batches" })
        {
            var folder = Path.Combine(data, name);
            try
            {
                if (!Directory.Exists(folder)) continue;
                if ((File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0) { skipped++; continue; }
                foreach (var path in Directory.EnumerateFiles(folder, "*.json"))
                {
                    try
                    {
                        var file = new FileInfo(path);
                        if (file.Length is 0 or > 1_048_576 || file.Attributes.HasFlag(FileAttributes.ReparsePoint))
                            throw new InvalidDataException();
                        using var reader = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
                        var entry = name == "api-usage" ? JsonSerializer.Deserialize<ApiUsageEntry>(reader)
                            : ReadTranslation(reader, Path.GetFileNameWithoutExtension(path));
                        if (entry == null || !Valid(entry)) throw new InvalidDataException();
                        // Optional hints never override the amount, status or request counts.
                        if (name == "api-usage" && entry.Limits != null && !HasSingleRefusal(entry))
                            entry = entry with { Limits = null };
                        entries.Add(entry);
                    }
                    catch (Exception error) when (error is InvalidDataException or IOException or UnauthorizedAccessException
                        or JsonException or FormatException or InvalidOperationException or KeyNotFoundException) { skipped++; }
                }
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException) { skipped++; }
        }
        ApiVideoUsage.AttachReports(entries);
        return new(entries.OrderByDescending(entry => entry.StartedUtc).ToArray(), skipped);
    }

    private static bool Valid(ApiUsageEntry entry) =>
        Enum.IsDefined(entry.Workspace) && Guid.TryParseExact(entry.ScopeId, "N", out _)
        && (entry.ServiceId == null || Guid.TryParseExact(entry.ServiceId, "N", out _))
        && entry.StartedUtc != default && entry is { Attempted: >= 0, Received: >= 0, Unknown: >= 0, Rejected: >= 0 }
        && entry.Attempted == (long)entry.Received + entry.Rejected + entry.Unknown
        && entry.Saved is not < 0 && !(entry.Saved > entry.Received) && !(entry.Limit < entry.Attempted)
        && entry.PromptTokens is not < 0 && entry.CompletionTokens is not < 0 && entry.ProviderCost is not < 0
        && (!entry.Interim.OutputTokens || entry.CompletionTokens.HasValue && entry.EstimatedUsd is null)
        && (!entry.Interim.Cost || entry.ProviderCost.HasValue)
        && (entry.Video is null || entry.Workspace == WorkspaceKind.Video && entry.Video.Valid)
        && (entry.ClientRequestId == null || Guid.TryParseExact(entry.ClientRequestId, "N", out _))
        && (entry.EstimatedUsd is null || entry is { EstimatedUsd: >= 0m, Credits: true, PriceListedUtc: not null });

    private static bool HasSingleRefusal(ApiUsageEntry entry) =>
        entry is { HttpStatus: 429, Attempted: 1, Rejected: 1, Limits: [{ Count: 1 } item] }
        && Enum.IsDefined(item.Reason)
        && (item.RetryAtUtc == null || item.Reason == ApiLimitReason.Rate && item.RetryAtUtc.Value.Offset == TimeSpan.Zero);

    private static ApiLimitDetail[]? BatchLimits(JsonElement row, long rejected)
    {
        if (!row.TryGetProperty("rejected_429", out var counts) || counts.ValueKind != JsonValueKind.Array ||
            counts.GetArrayLength() != (int)ApiLimitReason.Quota + 1) return null;
        var details = new List<ApiLimitDetail>();
        for (int n = 0; n < counts.GetArrayLength(); n++)
        {
            if (counts[n].ValueKind != JsonValueKind.Number || !counts[n].TryGetInt32(out var count)
                || count < 0 || count > rejected) return null;
            if (count > 0) details.Add(new((ApiLimitReason)n, count));
            rejected -= count;
        }
        return details.Count > 0 ? details.ToArray() : null;
    }

    private static ApiUsageEntry ReadTranslation(Stream reader, string job)
    {
        using var data = JsonDocument.Parse(reader);
        var r = data.RootElement;
        if (r.GetProperty("version").GetInt32() != 1 || r.GetProperty("job_id").GetString() != job ||
            job.Length is < 12 or > 32 || !job.All(char.IsAsciiHexDigit)) throw new InvalidDataException();
        var attempted = r.GetProperty("sent").GetInt32();
        var received = r.GetProperty("received").GetInt32();
        var unknown = r.GetProperty("unknown").GetInt32();
        return new(WorkspaceKind.Hanhua, r.GetProperty("scope_id").GetString()!, null,
            r.GetProperty("session_id").GetString(), r.GetProperty("updated_utc").GetDateTimeOffset(),
            attempted, received, unknown, attempted - received - unknown, r.GetProperty("saved").GetInt32(),
            r.GetProperty("limit").GetInt32(), ChatApiWireFormat.Count(r, "prompt_tokens"),
            ChatApiWireFormat.Count(r, "completion_tokens"),
            r.TryGetProperty("cost", out var cost) && cost.ValueKind == JsonValueKind.Number && cost.TryGetDecimal(out var c)
                ? c : null)
        {
            Limits = BatchLimits(r, (long)attempted - received - unknown)
        };
    }
}
