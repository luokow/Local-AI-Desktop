using System.Globalization;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>A directory quote for plain text. This is never a provider charge or an account limit.</summary>
public sealed record ApiTextTariff(decimal Input, decimal Output, decimal Request)
{
    // Older snapshots did not distinguish a missing cache rate from an explicit zero.
    public bool? FreeCacheRead { get; init; }

    public static ApiTextTariff? Read(Uri endpoint, JsonElement row)
    {
        if (!IsOrigin(endpoint) || row.ValueKind != JsonValueKind.Object ||
            !row.TryGetProperty("pricing", out var rates) || rates.ValueKind != JsonValueKind.Object ||
            row.EnumerateObject().Count(p => p.NameEquals("pricing")) != 1) return null;
        // Even a zero special price can change which tokens pay the base rate.
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var field in rates.EnumerateObject())
        {
            if (!names.Add(field.Name)) return null;
            if (field.Name is "prompt" or "completion" or "request" or "image" or "web_search"
                or "audio" or "image_output" or "audio_output") continue;
            if (field.Name == "overrides" && field.Value.ValueKind == JsonValueKind.Array
                && field.Value.GetArrayLength() == 0) continue;
            if (field.Name != "input_cache_read" || !Zero(field.Value)) return null;
        }
        var input = Rate("prompt");
        var output = Rate("completion");
        var request = rates.TryGetProperty("request", out _) ? Rate("request") : 0m;
        return input != null && output != null && request != null
            ? new(input.Value, output.Value, request.Value) { FreeCacheRead = names.Contains("input_cache_read") } : null;

        decimal? Rate(string name)
        {
            if (!rates.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.String) return null;
            var s = value.GetString();
            if (string.IsNullOrEmpty(s) || s.Length > 29 || !char.IsAsciiDigit(s[0]) || !char.IsAsciiDigit(s[^1])
                || !decimal.TryParse(s, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var rate)
                || rate is < 0m or > 1_000_000m || rate == 0 && !Zero(value)) return null;
            return rate;
        }

        static bool Zero(JsonElement value) => value.ValueKind == JsonValueKind.String
            && value.GetString() is { } s && s.Length is > 0 and <= 29 && s[0] == '0' && s[^1] == '0'
            && s.All(c => c is '0' or '.') && s.Count(c => c == '.') <= 1;
    }

    internal static bool IsOrigin(Uri endpoint) => endpoint.IsAbsoluteUri && endpoint.Scheme == Uri.UriSchemeHttps
        && endpoint.IsDefaultPort && endpoint.IdnHost.Equals("openrouter.ai", StringComparison.OrdinalIgnoreCase);

    internal bool TryReadCache(JsonElement usage, out int? cached)
    {
        cached = null;
        // Other protocols report cache reads separately, or use a different total.
        // This quote only covers a read count included in the Chat/Responses input.
        if (!UniqueObject(usage) || NonzeroOrInvalid(usage, "cached_tokens") || NonzeroOrInvalid(usage, "cache_write_tokens")
            || NonzeroOrInvalid(usage, "cache_read_input_tokens") || NonzeroOrInvalid(usage, "cache_creation_input_tokens")
            || NonzeroOrInvalid(usage, "cachedContentTokenCount") || usage.TryGetProperty("deferred_tools_details", out _))
            return false;
        // Legacy quotes also discarded zero-priced reasoning, so they cannot price that split.
        if (FreeCacheRead is null && (HasReasoning("completion_tokens_details") || HasReasoning("output_tokens_details")))
            return false;
        var chat = usage.TryGetProperty("prompt_tokens_details", out var prompt);
        var responses = usage.TryGetProperty("input_tokens_details", out var input);
        if (!chat && !responses) return true;
        var details = chat ? prompt : input;
        if (chat && responses || !UniqueObject(details) || NonzeroOrInvalid(details, "cache_write_tokens"))
            return false;
        if (!details.TryGetProperty("cached_tokens", out _)) return true;
        cached = ChatApiWireFormat.Count(details, "cached_tokens");
        return cached.HasValue;

        static bool NonzeroOrInvalid(JsonElement item, string field) =>
            item.TryGetProperty(field, out _) && ChatApiWireFormat.Count(item, field) != 0;

        bool HasReasoning(string name) => usage.TryGetProperty(name, out var output)
            && (!UniqueObject(output) || NonzeroOrInvalid(output, "reasoning_tokens") || NonzeroOrInvalid(output, "thinking_tokens"));

        static bool UniqueObject(JsonElement item)
        {
            if (item.ValueKind != JsonValueKind.Object) return false;
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var field in item.EnumerateObject())
                if (!names.Add(field.Name)) return false;
            return true;
        }
    }

    public decimal? Estimate(int? input, int? output) => Estimate(input, output, null);

    public decimal? Estimate(int? input, int? output, int? cachedInput)
    {
        if (input is not >= 0 || output is not >= 0 || cachedInput is < 0 || cachedInput > input ||
            Input is < 0 or > 1_000_000m || Output is < 0 or > 1_000_000m || Request is < 0 or > 1_000_000m)
            return null;
        if (cachedInput is null && FreeCacheRead != false) return null;
        if (cachedInput > 0 && FreeCacheRead != true) return null;
        return (input - (cachedInput ?? 0)) * Input + output * Output + Request;
    }
}
