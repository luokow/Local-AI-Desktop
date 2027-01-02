using System.Text.Json;

namespace QwenLocalChat.Core;

// Only typed fields survive the directory. Never cache provider descriptions, response bodies,
// free-form tags, endpoints, account identifiers or unrecognised strings.
public sealed record ApiModelDeclaration(
    int? ContextWindowTokens, string? LimitSource, bool? AcceptsImages, string? ImageSource,
    bool? AcceptsText, bool? OutputsText, bool? OutputsImages, bool? OutputsVideo, DateTimeOffset ListedAt)
{
    public ApiTextTariff? TextTariff { get; init; }

    internal static ApiModelDeclaration Read(JsonElement row, ChatApiProtocol protocol, DateTimeOffset listedAt,
        Uri endpoint, bool numbered)
    {
        static JsonElement Get(JsonElement value, string name) =>
            value.ValueKind == JsonValueKind.Object && value.TryGetProperty(name, out var child) ? child : default;
        static bool? Includes(JsonElement values, string item)
        {
            if (values.ValueKind != JsonValueKind.Array || values.GetArrayLength() == 0) return null;
            bool found = false;
            foreach (var value in values.EnumerateArray())
            {
                if (value.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(value.GetString())) return null;
                if (value.ValueEquals(item)) found = true;
            }
            return found;
        }
        var source = protocol switch
        {
            ChatApiProtocol.Gemini => "inputTokenLimit",
            ChatApiProtocol.Anthropic => "max_input_tokens",
            _ => "context_length"
        };
        var limit = ChatApiWireFormat.Count(row, source);
        // Bailian's numbered catalog reports an input cap separately from the total context.
        if (numbered && ChatApiWireFormat.Count(Get(row, "model_info"), "max_input_tokens") is int inputLimit && inputLimit > 0)
        {
            limit = inputLimit;
            source = "max_input_tokens";
        }
        var architecture = Get(row, "architecture");
        var inputs = Get(architecture, "input_modalities");
        var imageSource = "architecture.input_modalities";
        if (inputs.ValueKind is JsonValueKind.Undefined or JsonValueKind.Null)
        {
            inputs = Get(row, "input_modalities");
            imageSource = "input_modalities";
        }
        var outputs = Get(architecture, "output_modalities");
        if (outputs.ValueKind is JsonValueKind.Undefined or JsonValueKind.Null)
            outputs = Get(row, "output_modalities");
        var metadata = numbered ? Get(row, "inference_metadata") : default;
        var request = Get(metadata, "request_modality");
        var response = Get(metadata, "response_modality");
        bool? images = Includes(request, "Image");
        if (images.HasValue) imageSource = "inference_metadata.request_modality";
        else images = Includes(inputs, "image");
        if (protocol == ChatApiProtocol.Anthropic &&
            Get(Get(Get(row, "capabilities"), "image_input"), "supported") is { ValueKind: JsonValueKind.True or JsonValueKind.False } supported)
        {
            images = supported.GetBoolean();
            imageSource = "capabilities.image_input.supported";
        }
        var flags = Get(row, "capabilities");
        // VU describes visual understanding. Its omission does not rule out reference frames.
        if (images is null && Includes(flags, "VU") == true)
        {
            images = true;
            imageSource = "capabilities.VU";
        }
        return new(limit > 0 ? limit : null, limit > 0 ? source : null, images, images.HasValue ? imageSource : null,
            Includes(request, "Text") ?? Includes(inputs, "text"),
            Includes(response, "Text") ?? Includes(outputs, "text") ?? Includes(flags, "TG"),
            Includes(response, "Image") ?? Includes(outputs, "image") ?? Includes(flags, "IG"),
            Includes(response, "Video") ?? Includes(outputs, "video") ?? Includes(flags, "VG"), listedAt)
        {
            TextTariff = ApiTextTariff.Read(endpoint, row)
        };
    }
}

[Flags]
public enum ApiTrialReceipt { None = 0, Text = 1, Image = 2, Edit = 4, TranslationList = 8, VideoId = 16, VideoDownload = 32, ChatWithImage = 64 }

public sealed record ApiModelEvidence(ApiModelDeclaration? Declaration = null,
    ApiTrialReceipt Received = ApiTrialReceipt.None, DateTimeOffset? LastReceivedAt = null)
{
    public ApiModelEvidence WithReceipt(ApiTrialReceipt receipt) =>
        this with { Received = Received | receipt, LastReceivedAt = DateTimeOffset.UtcNow };
}
