using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>Bind the approved task to its worker and read its non-content request counters.</summary>
public sealed record HanhuaApiBatch(string JobId, string ScopeId, int Limit, int Sent, int Received,
    int Saved, int Unknown, bool Reviewed)
{
    public int Rejected => Sent - Received - Unknown;
    public int ConfirmedTranslations { get; private init; }
    public bool PendingSave => Received != Saved && ConfirmedTranslations == 0;
    public bool Unsettled => PendingSave || Unknown > 0 && !Reviewed;

    private static bool Hex(string value, int min) =>
        value.Length >= min && value.Length <= 32 && value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');

    public static string? Configuration(HanhuaLaunch launch, string folder, string jobId, string sessionId,
        string? scopeId, HanhuaApiPolicy? policy)
    {
        if (scopeId is null || !Hex(scopeId, 32) || !Hex(jobId, 12) || string.IsNullOrWhiteSpace(sessionId)
            || policy is not { Limit: >= 1 and <= 100000, Examples: not null }
            || !launch.Environment.TryGetValue(HanhuaCommand.ApiScopeEnv, out var selected) || selected != scopeId
            || !launch.Environment.TryGetValue(HanhuaCommand.CloudConfigEnv, out var path)
            || !Path.IsPathFullyQualified(path) || Path.GetFileName(path) != "hanhua-api.bin") return null;
        return JsonSerializer.Serialize(new
        {
            directory = folder, job_id = jobId, session_id = sessionId, scope_id = scopeId,
            limit = policy.Limit, domains = policy.Domain,
            tm_list = policy.Examples.Select(item => new { source = item.Source, target = item.Target }).ToArray()
        });
    }

    // Do not derive a path from a legacy/free-form ID. The displayed result can belong
    // to a different connection than the editable form above it.
    public static HanhuaApiBatch? ForReceipt(string folder, HanhuaSession receipt)
    {
        if (receipt.JobId is not { } job || !Hex(job, 12) ||
            receipt.ResultApiScopeId is not { } scope || !Hex(scope, 32) ||
            receipt.ResultStatus == null) return null;
        try
        {
            var batch = Read(Path.Combine(folder, job + ".json"), receipt.Id);
            return batch?.JobId == job && batch.ScopeId == scope ? batch : null;
        }
        catch (Exception error) when (Invalid(error)) { return null; }
    }

    private static bool Invalid(Exception error) =>
        error is IOException or UnauthorizedAccessException or JsonException or InvalidOperationException
            or KeyNotFoundException or FormatException or OverflowException;

    public static HanhuaApiBatch? Read(string path, string sessionId) => Read(path, sessionId, out _);

    private static HanhuaApiBatch? Read(string path, string sessionId, out bool owned)
    {
        owned = false;
        if (HanhuaStateFile.Read(path) is not { } raw) return null;
        using var doc = JsonDocument.Parse(raw);
        var root = doc.RootElement;
        if (root.GetProperty("session_id").GetString() != sessionId) return null;
        owned = true;
        var id = root.GetProperty("job_id").GetString() ?? "";
        var scope = root.GetProperty("scope_id").GetString() ?? "";
        var limit = root.GetProperty("limit").GetInt32();
        var sent = root.GetProperty("sent").GetInt32();
        var received = root.GetProperty("received").GetInt32();
        var saved = root.GetProperty("saved").GetInt32();
        var unknown = root.GetProperty("unknown").GetInt32();
        if (root.GetProperty("version").GetInt32() != 1 || id != Path.GetFileNameWithoutExtension(path)
            || !Hex(id, 12) || !Hex(scope, 32) || limit is < 1 or > 100000 || sent < 0 || sent > limit
            || saved < 0 || received < saved || unknown < 0 || sent < (long)received + unknown)
            throw new JsonException("Invalid translation batch.");

        var reviewed = false;
        var restored = 0;
        if (unknown > 0 || received != saved)
        {
            // Never rewrite billing counters. This receipt drives the UI. The worker
            // checks the actual locked translations and positions again before a POST.
            try
            {
                if (HanhuaStateFile.Read(Path.ChangeExtension(path, ".review")) is { } stamp)
                {
                    using var receipt = JsonDocument.Parse(stamp);
                    var row = receipt.RootElement;
                    var through = row.GetProperty("sent").GetInt32();
                    var lost = row.GetProperty("unknown").GetInt32();
                    if (row.GetProperty("job_id").GetString() == id && row.GetProperty("session_id").GetString() == sessionId
                        && row.GetProperty("scope_id").GetString() == scope && through <= sent && lost >= 0
                        && lost <= unknown && through >= lost)
                    {
                        var version = row.GetProperty("version").GetInt32();
                        switch (version)
                        {
                            case 1 when received == saved && lost == unknown:
                                reviewed = true;
                                break;
                            case 2 when received > saved:
                            case 3 when received > saved && lost > 0 && row.GetProperty("pending_unknown_items").GetInt32() > 0:
                                var accepted = row.GetProperty("received").GetInt32();
                                var committed = row.GetProperty("saved").GetInt32();
                                var gap = received - saved;
                                var items = row.GetProperty("manual_items").GetInt32();
                                var proof = row.GetProperty("proof").GetString();
                                if (committed >= 0 && accepted >= committed && accepted <= received
                                    && accepted <= through - lost && through - lost - accepted <= sent - received - unknown
                                    && accepted - committed == gap && row.GetProperty("resolved_unsaved").GetInt32() == gap
                                    && items >= gap && proof is { Length: 64 } && proof.All(char.IsAsciiHexDigitLower))
                                {
                                    restored = items;
                                    reviewed = version == 2 && lost == unknown;
                                }
                                break;
                        }
                    }
                }
            }
            catch (Exception error) when (Invalid(error)) { reviewed = false; restored = 0; }
        }
        return new(id, scope, limit, sent, received, saved, unknown, reviewed) { ConfirmedTranslations = restored };
    }

    // A draft change is not a transfer of a receipt. A separate, billed game
    // review is eligible only if its own position file and ledger agree.
    public static (string Job, string Scope)? ReviewTarget(string folder, string sessionId,
        HanhuaJob job, string? selected, string? gameWork)
    {
        if (job.HistoryOnly) return null;
        var original = job.ApiScopeId;
        if (job.Kind == HanhuaKind.Image)
            return original == null || !Hex(original, 32) ? null : (job.Id, original);
        if (original != null && Hex(original, 32) && Hex(job.Id, 12)
            && Read(Path.Combine(folder, job.Id + ".json"), sessionId) is { Unsettled: true } main
            && main.ScopeId == original) return (job.Id, original);

        foreach (var scope in new[] { selected, original }.OfType<string>().Distinct())
        {
            if (!Hex(scope, 32)) continue;
            var id = ReviewJob(folder, sessionId, scope, job.Id, gameWork);
            if (id != job.Id) return (id, scope);
        }
        var fallback = original ?? selected;
        return fallback != null && Hex(fallback, 32) ? (job.Id, fallback) : null;
    }

    // An explicit review window has its own approval and budget. Its position
    // files live beside the staged retry, while the main job stays visible.
    public static string ReviewJob(string folder, string sessionId, string scope, string jobId, string? gameWork)
    {
        if (string.IsNullOrEmpty(gameWork)) return jobId;
        var stage = Path.Combine(gameWork, "重译检查");
        if (!Directory.Exists(stage) || !Directory.Exists(folder)) return jobId;
        if (Hex(jobId, 12) && Read(Path.Combine(folder, jobId + ".json"), sessionId) is { Unsettled: true } main
            && main.ScopeId == scope) return jobId;
        foreach (var path in Directory.EnumerateFiles(stage, ".api-positions-*-*.json").Order(StringComparer.Ordinal))
        {
            var parts = Path.GetFileNameWithoutExtension(path).Split('-');
            if (parts.Length != 4 || !Hex(parts[2], 12)) continue;
            var pending = Read(Path.Combine(folder, parts[2] + ".json"), sessionId);
            if (pending is { Unsettled: true } && pending.ScopeId == scope) return pending.JobId;
        }
        return jobId;
    }

    public static bool HasUnsettled(string folder, string sessionId, string? activeJobId, string? continuingId, string scope)
    {
        string[] paths;
        try { paths = Directory.GetFiles(folder, "*.json"); }
        catch (DirectoryNotFoundException) { return false; }
        catch (Exception error) when (Invalid(error)) { return true; }
        foreach (var path in paths)
        {
            var owned = false;
            try
            {
                var batch = Read(path, sessionId, out owned);
                if (batch is null) continue;
                if (batch.JobId == continuingId && batch.ScopeId == scope && !batch.PendingSave) continue;
                if (batch.Unsettled) return true;
            }
            catch (Exception error) when (Invalid(error))
            {
                var id = Path.GetFileNameWithoutExtension(path);
                if (owned || id == activeJobId || id == continuingId) return true;
            }
        }
        return false;
    }
}
