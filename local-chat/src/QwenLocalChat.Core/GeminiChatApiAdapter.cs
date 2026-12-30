using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

internal sealed class GeminiChatApiAdapter : IChatApiAdapter
{
    private string? _responseId;

    public HttpRequestMessage Build(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream)
    {
        var profile = connection.Profile;
        var options = profile.Options;
        var method = stream ? "streamGenerateContent?alt=sse" : "generateContent";
        var endpoint = new Uri($"{profile.Endpoint.AbsoluteUri.TrimEnd('/')}/models/{Uri.EscapeDataString(profile.Model)}:{method}");
        var request = ChatApiWireFormat.Post(endpoint, new
        {
            contents = messages.Select(message => new
            {
                role = message.Role switch
                {
                    "user" => "user",
                    "assistant" => "model",
                    _ => throw ChatApiWireFormat.Invalid(),
                },
                parts = new[] { new { text = message.Content } },
            }).ToArray(),
            generationConfig = options.MaxTokens is null && options.Temperature is null ? null
                : new { maxOutputTokens = options.MaxTokens, temperature = options.Temperature },
        });
        request.Headers.Add("x-goog-api-key", connection.ApiKey);
        return request;
    }

    public ChatApiFrame Read(JsonElement root, bool streaming)
    {
        if (root.ValueKind != JsonValueKind.Object ||
            root.TryGetProperty("error", out var error) && error.ValueKind != JsonValueKind.Null)
            throw ChatApiWireFormat.Invalid();
        if (streaming && root.TryGetProperty("responseId", out var id) && id.ValueKind != JsonValueKind.Null)
        {
            if (id.ValueKind != JsonValueKind.String) throw ChatApiWireFormat.Invalid();
            var current = id.GetString();
            _responseId ??= current;
            if (_responseId != current) throw ChatApiWireFormat.Invalid();
        }
        if (root.TryGetProperty("promptFeedback", out var feedback)) CheckSafety(feedback);

        var frame = default(ChatApiFrame);
        if (root.TryGetProperty("usageMetadata", out var usage))
        {
            if (usage.ValueKind != JsonValueKind.Object) throw ChatApiWireFormat.Invalid();
            frame = new ChatApiFrame(PromptTokens: ChatApiWireFormat.Count(usage, "promptTokenCount"),
                CompletionTokens: ChatApiWireFormat.Count(usage, "candidatesTokenCount"));
        }

        // Usage can follow the finish event. It neither ends the reply nor starts another answer.
        if (!root.TryGetProperty("candidates", out var candidates) ||
            candidates.ValueKind == JsonValueKind.Array && candidates.GetArrayLength() == 0)
        {
            if (streaming && (usage.ValueKind == JsonValueKind.Object || feedback.ValueKind == JsonValueKind.Object
                || candidates.ValueKind == JsonValueKind.Array)) return frame;
            throw ChatApiWireFormat.Invalid();
        }
        if (candidates.ValueKind != JsonValueKind.Array || candidates.GetArrayLength() != 1)
            throw ChatApiWireFormat.Invalid();
        var candidate = candidates[0];
        CheckSafety(candidate);
        if (candidate.TryGetProperty("index", out var index) &&
            (index.ValueKind != JsonValueKind.Number || !index.TryGetInt32(out var slot) || slot != 0))
            throw ChatApiWireFormat.Invalid();

        if (candidate.TryGetProperty("finishReason", out var reason) && reason.ValueKind != JsonValueKind.Null)
        {
            if (reason.ValueKind != JsonValueKind.String) throw ChatApiWireFormat.Invalid();
            frame = frame with
            {
                FinishReason = reason.GetString() switch
                {
                    "STOP" => "stop",
                    "MAX_TOKENS" => "length",
                    _ => throw ChatApiWireFormat.Invalid(),
                },
            };
        }
        if (!streaming && frame.FinishReason is null) throw ChatApiWireFormat.Invalid();
        if (candidate.TryGetProperty("content", out var content))
        {
            if (content.ValueKind != JsonValueKind.Object ||
                content.TryGetProperty("role", out var role) && (role.ValueKind != JsonValueKind.String || !role.ValueEquals("model")))
                throw ChatApiWireFormat.Invalid();
            if (content.TryGetProperty("parts", out var parts)) return ReadParts(parts, frame);
        }
        // Gemini can send a final reason on its own after the last text chunk.
        return streaming && frame.FinishReason is not null ? frame : throw ChatApiWireFormat.Invalid();
    }

    private static ChatApiFrame ReadParts(JsonElement parts, ChatApiFrame frame)
    {
        if (parts.ValueKind != JsonValueKind.Array) throw ChatApiWireFormat.Invalid();
        // Validate the whole candidate before returning any visible prefix to the streaming callback.
        var visible = new StringBuilder();
        var reasoningChars = 0;
        foreach (var part in parts.EnumerateArray())
        {
            if (part.ValueKind != JsonValueKind.Object) throw ChatApiWireFormat.Invalid();
            string? text = null;
            bool? thought = null;
            foreach (var field in part.EnumerateObject())
            {
                switch (field.Name)
                {
                    case "text" when text is null && field.Value.ValueKind == JsonValueKind.String:
                        text = field.Value.GetString();
                        break;
                    case "thought" when thought is null && field.Value.ValueKind is JsonValueKind.True or JsonValueKind.False:
                        thought = field.Value.GetBoolean();
                        break;
                    case "thoughtSignature" when field.Value.ValueKind == JsonValueKind.String:
                        break;
                    default: // Function calls, tool results and other non-text payloads are not chat replies.
                        throw ChatApiWireFormat.Invalid();
                }
            }
            if (thought == true) reasoningChars += text?.Length ?? 0;
            else visible.Append(text);
        }
        return frame with { Text = visible.Length == 0 ? null : visible.ToString(), ReasoningChars = reasoningChars };
    }

    private static void CheckSafety(JsonElement item)
    {
        if (item.ValueKind != JsonValueKind.Object ||
            item.TryGetProperty("blockReason", out var reason) && reason.ValueKind != JsonValueKind.Null)
            throw ChatApiWireFormat.Invalid();
        if (!item.TryGetProperty("safetyRatings", out var ratings)) return;
        if (ratings.ValueKind != JsonValueKind.Array) throw ChatApiWireFormat.Invalid();
        foreach (var rating in ratings.EnumerateArray())
            if (rating.ValueKind != JsonValueKind.Object ||
                rating.TryGetProperty("blocked", out var blocked) && blocked.ValueKind != JsonValueKind.False)
                throw ChatApiWireFormat.Invalid();
    }
}
