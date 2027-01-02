using System.Globalization;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>Fields reported before the answer ended and not confirmed in a later report.</summary>
public readonly record struct InterimApiUsage(bool OutputTokens, bool Cost);

/// <summary>Only local opaque IDs and numbers are durable. A response does not imply a saved work product.</summary>
public sealed record ApiUsageEntry(
    WorkspaceKind Workspace, string ScopeId, string? ServiceId, string? SessionId, DateTimeOffset StartedUtc,
    int Attempted, int Received, int Unknown, int Rejected = 0, int? Saved = null, int? Limit = null,
    int? PromptTokens = null, int? CompletionTokens = null, decimal? ProviderCost = null,
    bool Query = false, bool Trial = false, int? HttpStatus = null, bool Credits = false,
    decimal? EstimatedUsd = null, DateTimeOffset? PriceListedUtc = null, string? ClientRequestId = null)
{
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public ApiVideoUsage? Video { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    public InterimApiUsage Interim { get; init; }

    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public ApiLimitDetail[]? Limits { get; init; }
}

internal sealed record ApiUsageTarget(string DataDirectory, WorkspaceKind Workspace, string? SessionId, bool Trial = false)
{
    // Preview profiles are intentionally disconnected from saved conversations. An exact
    // match can still be attributed in local usage records without joining that scope.
    internal ChatApiProfile? TrialOwner { get; init; }
}

internal sealed class ApiUsageUnavailableException(string message) : IOException(message);

internal sealed class ApiUsageAttempt
{
    private readonly string _path;
    private readonly ApiUsageEntry _initial;

    private readonly ApiTextTariff? _rate;
    private readonly DateTimeOffset? _listed;
    private int? _cachedInput;
    private bool _unpriced;

    private ApiUsageAttempt(ApiUsageTarget target, ChatApiProfile profile, bool query, HttpRequestMessage? request, bool plainText)
    {
        var dir = Path.Combine(target.DataDirectory, "api-usage");
        Directory.CreateDirectory(dir);
        if (File.GetAttributes(dir).HasFlag(FileAttributes.ReparsePoint)) throw new IOException();
        var number = Guid.NewGuid().ToString("N");
        _path = Path.Combine(dir, number + ".json");
        var openRouter = ApiTextTariff.IsOrigin(profile.Endpoint);
        if (openRouter && plainText && profile.Evidence.Declaration is { TextTariff: { } rate } declared)
        {
            _rate = rate;
            _listed = declared.ListedAt;
        }
        // A local random ID can help support locate an interrupted POST even when there was no response.
        // Do not reflect arbitrary headers from a gateway, or change requests sent to custom gateways.
        string? clientRequest = null;
        if (!query && request?.RequestUri is { IsDefaultPort: true, Scheme: "https" } uri
            && uri.IdnHost.Equals("api.openai.com", StringComparison.OrdinalIgnoreCase)
            && request.Method == HttpMethod.Post &&
            request.Headers.TryAddWithoutValidation("X-Client-Request-Id", number)) clientRequest = number;
        _initial = new(target.Workspace, profile.ScopeId, profile.ServiceId, target.SessionId,
            DateTimeOffset.UtcNow, 1, 0, 1, Query: query, Trial: target.Trial,
            Credits: openRouter, ClientRequestId: clientRequest);
        AtomicTextFile.Write(_path, JsonSerializer.Serialize(_initial));
    }

    internal static ApiUsageAttempt? Begin(ChatApiConnection connection, bool query = false,
        HttpRequestMessage? request = null, bool plainText = false)
    {
        if (connection.Usage is not { } target) return null;
        try { return new(target, target.Trial && target.TrialOwner is { } saved ? saved : connection.Profile, query, request, plainText); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            // Fetching an already paid-for result must stay possible when accounting is unavailable.
            if (query) return null;
            throw new ApiUsageUnavailableException(CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "en"
                ? "Cannot record the request. No submission was sent. Check workspace storage and permissions."
                : "无法记录本次请求，尚未发送。请检查工作区剩余空间和写入权限。");
        }
    }

    // Record status at headers, then enrich the same attempt only after bounded 429 parsing.
    internal void ResponseError(int status, ApiLimitNotice? detail = null)
    {
        var rejected = status is >= 300 and < 500 and not 408;
        Finish(_initial with
        {
            HttpStatus = status, Rejected = rejected ? 1 : 0, Unknown = rejected ? 0 : 1,
            Limits = status == 429 && detail is { } notice ? [new(notice.Cause, 1, notice.RetryAtUtc)] : null
        });
    }

    internal void IncompleteChat(int? input, int? output, decimal? charge, InterimApiUsage interim)
    {
        if (input.HasValue || output.HasValue || charge.HasValue)
            Finish(_initial with { PromptTokens = input, CompletionTokens = output, ProviderCost = charge, Interim = interim });
    }

    internal void ObserveTextUsage(JsonElement usage)
    {
        if (_rate is null || _unpriced) return;
        try
        {
            _unpriced = !_rate.TryReadCache(usage, out var cached);
            _cachedInput = cached ?? _cachedInput;
        }
        catch (InvalidOperationException)
        {
            // JsonElement decodes escaped names lazily. Bad optional metadata must not lose a paid reply.
            _unpriced = true;
        }
    }

    internal void Received(int? input, int? output, decimal? charge, InterimApiUsage interim = default) => Finish(_initial with
    {
        Received = 1, Unknown = 0, PromptTokens = input, CompletionTokens = output, ProviderCost = charge,
        Interim = interim, PriceListedUtc = _listed,
        EstimatedUsd = _unpriced || interim.OutputTokens ? null : _rate?.Estimate(input, output, _cachedInput)
    });

    internal void ReceivedVideo(string task, JsonElement result)
    {
        result.TryGetProperty("usage", out var usage);
        Finish(_initial with
        {
            Received = 1, Unknown = 0,
            Video = ApiVideoUsage.Read(task, result, _initial.Query),
            ProviderCost = _initial.Query ? null : ReadCost(result),
            PromptTokens = _initial.Query ? null : ChatApiWireFormat.Count(usage, "input_tokens") ?? ChatApiWireFormat.Count(usage, "prompt_tokens"),
            CompletionTokens = _initial.Query ? null : ChatApiWireFormat.Count(usage, "output_tokens") ?? ChatApiWireFormat.Count(usage, "completion_tokens")
        });
    }

    internal void Received(JsonElement result)
    {
        result.TryGetProperty("usage", out var usage);
        Received(ChatApiWireFormat.Count(usage, "input_tokens") ?? ChatApiWireFormat.Count(usage, "prompt_tokens"),
            ChatApiWireFormat.Count(usage, "output_tokens") ?? ChatApiWireFormat.Count(usage, "completion_tokens"),
            ReadCost(result));
    }

    internal static decimal? ReadCost(JsonElement result)
    {
        if (result.TryGetProperty("response", out var nested) && nested.ValueKind == JsonValueKind.Object)
            result = nested;
        return result.TryGetProperty("usage", out var usage) && usage.ValueKind == JsonValueKind.Object
            ? UsageCost(usage) : null;
    }

    internal static decimal? ChatCost(JsonElement usage)
    {
        var amount = UsageCost(usage);
        if (amount != 0m) return amount;
        // TryGetDecimal also succeeds for a nonzero number rounded down to zero.
        var text = usage.GetProperty("cost").GetRawText().AsSpan();
        var exponent = text.IndexOfAny('e', 'E');
        if (exponent >= 0) text = text[..exponent];
        return text.ContainsAnyInRange('1', '9') ? null : 0m;
    }

    private static decimal? UsageCost(JsonElement usage) =>
        usage.TryGetProperty("cost", out var charge) && charge.ValueKind == JsonValueKind.Number
        && charge.TryGetDecimal(out var value) && value >= 0 ? value : null;

    private void Finish(ApiUsageEntry item)
    {
        // A failed receipt write must not discard a paid answer or trigger another POST. Keep the last durable state.
        try { AtomicTextFile.Write(_path, JsonSerializer.Serialize(item)); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
    }
}
