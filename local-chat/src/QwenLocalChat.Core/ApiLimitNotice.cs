using System.Text.Json;

using Reason = QwenLocalChat.Core.ApiLimitReason;

namespace QwenLocalChat.Core;

// Stable numeric values also index the non-content counts in workspace_api_ledger.py.
public enum ApiLimitReason
{
    Unknown = 0, Rate = 1, Balance = 2, Project = 3, Key = 4, Organization = 5, Usage = 6, Quota = 7
}

public readonly record struct ApiLimitDetail(ApiLimitReason Reason, int Count, DateTimeOffset? RetryAtUtc = null);

/// <summary>Provider details are untrusted. Only recognized 429 codes and a parsed wait time reach the UI.</summary>
internal readonly record struct ApiLimitNotice(string Chinese, string English)
{
    internal ApiLimitReason Cause { get; init; }
    internal DateTimeOffset? RetryAtUtc { get; init; }

    private const int MaxBytes = 16 * 1024;
    internal static readonly ApiLimitNotice Unclear = new(
        "请求受限，服务未说明原因。请先核对用量和限额。", "Request limited. Check usage and limits with the provider.");

    public static async Task<ApiLimitNotice> ReadAsync(HttpResponseMessage response, CancellationToken token)
    {
        if (response.Content.Headers.ContentLength is > MaxBytes) return Unclear;
        var received = DateTimeOffset.UtcNow;
        using var read = CancellationTokenSource.CreateLinkedTokenSource(token);
        read.CancelAfter(TimeSpan.FromSeconds(2));
        try
        {
            await response.Content.LoadIntoBufferAsync(MaxBytes, read.Token).ConfigureAwait(false);
            using var doc = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(read.Token).ConfigureAwait(false),
                new JsonDocumentOptions { MaxDepth = 12 });
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return Unclear;
            var detail = root.TryGetProperty("error", out var nested) && nested.ValueKind == JsonValueKind.Object
                ? nested : root;
            var code = Classify(Field(detail, "code")) ?? Classify(Field(detail, "type"));
            if (code is not { } kind) return Unclear;
            if (kind is not Reason.Rate) return ForQuota(kind) with { Cause = kind };
            var wait = response.Headers.RetryAfter;
            var interval = wait?.Delta ?? (wait?.Date - received);
            if (interval is { TotalSeconds: > 0 and <= 86400 } time)
            {
                var seconds = (int)Math.Ceiling(time.TotalSeconds);
                return new($"请求过于频繁，服务建议等待 {seconds} 秒后再试。",
                    $"Rate limit reached. The provider suggests waiting {seconds} seconds before retrying.")
                    { Cause = kind, RetryAtUtc = received.Add(time) };
            }
            return new("请求过于频繁，请降低频率，稍后再试。", "Rate limit reached. Slow down and retry later.") { Cause = kind };
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
        catch (Exception error) when (error is HttpRequestException or IOException or JsonException or OperationCanceledException
            or FormatException or InvalidOperationException)
        {
            return Unclear;
        }
    }

    private static string? Field(JsonElement node, string name) =>
        node.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static Reason? Classify(string? code) => code switch
    {
        "rate_limit_error" or "rate_limit_exceeded" or "slow_down" or "requests" or "tokens" or "Throttling"
            or "Throttling.BurstRate" or "Throttling.RateQuota" or "Throttling.Concurrency"
            or "LimitRequests" or "limit_requests" or "limit_burst_rate" => Reason.Rate,
        "credit_balance_exhausted" => Reason.Balance,
        "project_spend_limit_exceeded" => Reason.Project,
        "api_key_spend_limit_exceeded" => Reason.Key,
        "organization_spend_limit_exceeded" => Reason.Organization,
        "organization_usage_limit_exceeded" => Reason.Usage,
        "insufficient_quota" or "Throttling.AllocationQuota" => Reason.Quota,
        _ => null,
    };

    private static ApiLimitNotice ForQuota(Reason kind) => kind switch
    {
        Reason.Balance => new("服务余额已用完，请查看账户账单。", "The credit balance is exhausted. Check billing."),
        Reason.Project => new("已到项目支出上限，请核对项目限额。", "Check the project spending limit."),
        Reason.Key => new("已到此密钥的支出上限，请核对密钥限额。", "Check the spending limit for this API key."),
        Reason.Organization => new("已到组织支出上限，请核对组织账单。", "Check the organization spending limit."),
        Reason.Usage => new("已到组织用量上限，请核对组织配额。", "Check the organization usage limit."),
        _ => new("服务提示额度受限，请先检查用量、可用配额和账单。", "Check provider usage, quota and billing."),
    };
}
