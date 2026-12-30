using System.Globalization;
using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

internal sealed record ChatApiDirectoryPage(IReadOnlyList<string> Models, string? Next, bool Incomplete, bool Numbered = false)
{
    internal static ChatApiDirectoryPage Parse(JsonElement root, ChatApiProtocol protocol, string key, int number)
    {
        try
        {
            bool gemini = protocol == ChatApiProtocol.Gemini;
            if (!Enum.IsDefined(protocol) || string.IsNullOrEmpty(key) || root.ValueKind != JsonValueKind.Object
                || root.TryGetProperty("error", out var error) && error.ValueKind != JsonValueKind.Null
                || root.TryGetProperty("success", out var success) && success.ValueKind == JsonValueKind.False)
                throw Invalid();
        bool numbered = (protocol is ChatApiProtocol.ChatCompletions or ChatApiProtocol.OpenAIChat or ChatApiProtocol.Responses
                or ChatApiProtocol.QwenMt or ChatApiProtocol.TranslationChat)
                && success.ValueKind == JsonValueKind.True && !root.TryGetProperty("data", out _)
                && root.TryGetProperty("output", out _);
            var body = numbered ? root.GetProperty("output") : root;
            bool languageModels = protocol == ChatApiProtocol.Responses && !root.TryGetProperty("data", out _);
            if (!body.TryGetProperty(numbered || gemini || languageModels ? "models" : "data", out var rows)
                || rows.ValueKind != JsonValueKind.Array)
                throw Invalid();

            // Check decoded strings even in metadata and rows excluded by the capability filter.
            RejectEcho(root, key);
            var models = new List<string>();
            var seen = new HashSet<string>(StringComparer.Ordinal);
            foreach (var row in rows.EnumerateArray())
            {
                if (row.ValueKind != JsonValueKind.Object
                    || !row.TryGetProperty(numbered ? "model" : gemini ? "name" : "id", out var value) || value.ValueKind != JsonValueKind.String)
                    throw Invalid();
                if (numbered && !Allows(row, "capabilities", "TG")) continue;
                if (gemini && !Allows(row, "supportedGenerationMethods", "generateContent")) continue;
            var modality = protocol == ChatApiProtocol.OpenAIImages ? "image" : "text";
            if (!Allows(row, "output_modalities", modality)
                    || row.TryGetProperty("architecture", out var architecture) && architecture.ValueKind == JsonValueKind.Object
                   && !Allows(architecture, "output_modalities", modality)) continue;

                // Use the same normalization as SaveModel. In particular, only Gemini strips "models/".
                var id = ChatApiProtocolInfo.ValidateModel(CheckedValue(value), protocol);
                if (Encoding.UTF8.GetByteCount(id) > 8192) throw Invalid();
                if (!seen.Add(id)) continue;
                if (models.Count == 10_000) return new(models, null, true);
                models.Add(id);
            }

            if (numbered)
            {
                int page = Count(body, "page_no"), size = Count(body, "page_size"), total = Count(body, "total");
                if (page != number || size == 0) throw Invalid();
                long outstanding = total - (long)(page - 1) * size;
                if (rows.GetArrayLength() != Math.Min(size, outstanding)) return new(models, null, true);
                string? next = outstanding > size ? (page + 1).ToString(CultureInfo.InvariantCulture) : null;
                return new(models, next, false, Numbered: true);
            }
            if (!gemini)
            {
                if (!root.TryGetProperty("has_more", out var more) || more.ValueKind == JsonValueKind.False)
                    return new(models, null, false);
                if (more.ValueKind != JsonValueKind.True) throw Invalid();
            }

            // A missing last_id after has_more is a truncated list. Gemini omits its token on the last page.
            if (!root.TryGetProperty(gemini ? "nextPageToken" : "last_id", out var token)
                || token.ValueKind == JsonValueKind.Null || token.ValueKind == JsonValueKind.String && token.ValueEquals(""))
                return new(models, null, !gemini);
            var cursor = CheckedValue(token);
            if (Encoding.UTF8.GetByteCount(cursor) > 8192) throw Invalid();
            return new(models, cursor, false);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or JsonException)
        {
            throw Invalid();
        }
    }

    private static int Count(JsonElement body, string name)
        => body.TryGetProperty(name, out var value) && value.TryGetInt32(out int number) && number >= 0
            ? number : throw Invalid();

    private static bool Allows(JsonElement owner, string field, string required)
    {
        if (!owner.TryGetProperty(field, out var list) || list.ValueKind == JsonValueKind.Null) return true;
        if (list.ValueKind != JsonValueKind.Array) throw Invalid();
        bool supported = false;
        foreach (var item in list.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.String) throw Invalid();
            if (item.ValueEquals(required)) supported = true;
        }
        return supported;
    }

    private static string CheckedValue(JsonElement element)
    {
        if (element.ValueKind != JsonValueKind.String) throw Invalid();
        var text = element.GetString()!;
        if (text.Length == 0 || text.Trim() != text || text.Contains("***", StringComparison.Ordinal)
            || text.Contains("•••", StringComparison.Ordinal) || text.Contains("●●●", StringComparison.Ordinal))
            throw Invalid();
        foreach (var rune in text.EnumerateRunes())
        {
            if (Rune.GetUnicodeCategory(rune) is UnicodeCategory.Control or UnicodeCategory.Format
                or UnicodeCategory.LineSeparator or UnicodeCategory.ParagraphSeparator
                || rune.Value is 0x034F or 0x3164 or 0xFFA0 or >= 0xFE00 and <= 0xFE0F or >= 0xE0100 and <= 0xE01EF)
                throw Invalid();
        }
        return text;
    }

    private static void RejectEcho(JsonElement element, string key)
    {
        switch (element.ValueKind)
        {
            case JsonValueKind.String:
                if (element.GetString()!.Contains(key, StringComparison.Ordinal)) throw Invalid();
                break;
            case JsonValueKind.Array:
                foreach (var item in element.EnumerateArray()) RejectEcho(item, key);
                break;
            case JsonValueKind.Object:
                foreach (var field in element.EnumerateObject()) RejectEcho(field.Value, key);
                break;
        }
    }

    private static ChatApiRequestException Invalid() => new(
        "无法读取服务返回的模型列表，请核对协议或手动填写模型 ID。",
        "Could not read the model list. Check the protocol or enter a model ID manually.");
}
