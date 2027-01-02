using System.Text;

namespace QwenLocalChat.Core;

/// <summary>Describe exactly the pending text without a second, billable call or a local model's tokenizer.</summary>
public sealed record ApiContextBudget(
    long Characters, int? OutputLimit, int? ServiceLimit, bool InputLimitOnly,
    long? EstimatedTextTokens, long? EstimatedSpare, bool HasImage, bool DeepSeek)
{
    public static ApiContextBudget For(ChatApiProfile profile, IEnumerable<string> texts, bool hasImage = false)
    {
        long ascii = 0, han = 0, other = 0;
        foreach (var text in texts)
            foreach (var rune in text.EnumerateRunes())
                if (rune.IsAscii) ascii++;
                else if (rune.Value is >= 0x3400 and <= 0x9fff or >= 0x3000 and <= 0x303f
                    or >= 0xff01 and <= 0xff60) han++;
                else other++;

        var endpoint = profile.Endpoint;
        var deepSeek = endpoint.Scheme == Uri.UriSchemeHttps && endpoint.IsDefaultPort &&
            string.Equals(endpoint.IdnHost, "api.deepseek.com", StringComparison.OrdinalIgnoreCase);
        long? estimate = other != 0 ? null : deepSeek ? (ascii * 3 + han * 6 + 9) / 10
            : han == 0 ? (ascii + 3) / 4 : null;
        int? window = profile.ContextWindowTokens is > 0 ? profile.ContextWindowTokens : null;
        var inputOnly = profile.Evidence.Declaration?.LimitSource is "max_input_tokens" or "inputTokenLimit";
        var output = profile.RequestedOutputLimit;
        long? spare = hasImage ? null : window - estimate - (inputOnly ? 0 : output);
        return new(ascii + han + other, output, window, inputOnly, estimate, spare, hasImage, deepSeek);
    }
}
