using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>One run of one game. Repeated writes are operations, not additional distinct sources.</summary>
public sealed record HanhuaCoverage(int Extracted, int? Translated, int? WriteKeys, int? Locations, bool BeforeReview)
{
    public static async Task<HanhuaCoverage?> ReadAsync(HanhuaJob job, LocalChatSettings settings)
    {
        if (job.HistoryOnly || job.Kind != HanhuaKind.Game || string.IsNullOrWhiteSpace(job.OutputPath)
            || string.IsNullOrWhiteSpace(job.Id) || string.IsNullOrWhiteSpace(job.CoverageRunId)) return null;

        // A copied game can itself contain a report from a different run. Only an exact
        // owner can claim the result, including when another report exists next to it.
        foreach (var direct in new[] { true, false })
        {
            try
            {
                var path = direct ? Path.Combine(job.OutputPath, "LocalAI-翻译结果.json")
                    : Path.Combine(HanhuaCommand.ReviewWork(settings, job.OutputPath), "coverage-summary.json");
                if (!File.Exists(path)) continue;
                using var stream = File.OpenRead(path);
                using var document = await JsonDocument.ParseAsync(stream).ConfigureAwait(false);
                var root = document.RootElement;
                if (direct) root = root.GetProperty("coverage");
                if (root.GetProperty("version").GetInt32() != 1
                    || root.GetProperty("job_id").GetString() != job.Id
                    || root.GetProperty("run_id").GetString() != job.CoverageRunId
                    || root.GetProperty("unit").GetString() != "distinct_source_keys") continue;

                int? Count(string key)
                {
                    if (!root.TryGetProperty(key, out var value) || value.ValueKind == JsonValueKind.Null) return null;
                    int n = value.GetInt32();
                    if (n < 0) throw new JsonException();
                    return n;
                }
                if (Count("extracted") is not { } extracted) continue;
                var translated = Count(direct ? "translated" : "translated_before_review");
                var written = Count(direct ? "written_keys" : "write_key_operations");
                var locations = Count(direct ? "written_locations" : "write_location_operations");
                if (translated > extracted || direct && written > extracted) continue;
                return new(extracted, translated, written, locations, !direct);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException
                or InvalidOperationException or KeyNotFoundException or FormatException or OverflowException or ArgumentException)
            {
                // A damaged or stale report does not invalidate the other producer.
            }
        }
        return null;
    }
}
