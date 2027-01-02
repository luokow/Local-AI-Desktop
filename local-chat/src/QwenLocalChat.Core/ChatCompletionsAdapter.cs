using System.Net.Http.Headers;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>One Chat Completions request. Credentials never become client defaults.</summary>
internal sealed class ChatCompletionsAdapter : IChatApiAdapter
{
    private string? _completionId;
    private string? _finishReason;
    private string? _nativeFinish;
    private bool _sawUsageChoice;

    public HttpRequestMessage Build(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream)
    {
        var profile = connection.Profile;
        var options = profile.Options;
        bool completionLimit = profile.Protocol is ChatApiProtocol.OpenAIChat or ChatApiProtocol.AzureOpenAI;
        var request = ChatApiWireFormat.Post(profile.Endpoint, new
        {
            model = profile.Model,
            messages = messages.Select(m => new { role = m.Role, content = m.ApiImage is null ? (object)m.Content : new object[]
            {
                new { type = "text", text = m.Content },
                new { type = "image_url", image_url = new { url = $"data:{m.ApiImage.MediaType};base64,{Convert.ToBase64String(m.ApiImage.Bytes)}" } },
            } }),
            stream,
            // Some compatible gateways reject unsupported options. Never retry a paid POST to probe capabilities.
            stream_options = stream && profile.Protocol == ChatApiProtocol.OpenAIChat
                ? new { include_usage = true } : null,
            max_tokens = completionLimit ? null : options.MaxTokens,
            max_completion_tokens = completionLimit ? options.MaxTokens : null,
            temperature = options.Temperature,
        });
        switch (profile.Protocol)
        {
            case ChatApiProtocol.ChatCompletions:
            case ChatApiProtocol.OpenAIChat:
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", connection.ApiKey);
                break;
            case ChatApiProtocol.AzureOpenAI:
                request.Headers.Add("api-key", connection.ApiKey);
                break;
            case ChatApiProtocol.XApiKeyChat:
                request.Headers.Add("x-api-key", connection.ApiKey);
                break;
            default:
                request.Dispose();
                throw ChatApiWireFormat.Invalid();
        }
        return request;
    }

    private static string? NativeFinish(JsonElement choice) =>
        choice.TryGetProperty("native_finish_reason", out var native) && native.ValueKind == JsonValueKind.String
            ? native.GetString() : null;

    // OpenRouter repeats the terminal choice once to report usage. It cannot supply another answer.
    private ChatApiFrame UsageChoice(JsonElement choice, JsonElement usage, ChatApiFrame frame)
    {
        if (_sawUsageChoice || usage.ValueKind != JsonValueKind.Object ||
            !(frame.PromptTokens.HasValue || frame.CompletionTokens.HasValue ||
              ChatApiWireFormat.Count(usage, "total_tokens").HasValue || ApiUsageAttempt.ChatCost(usage).HasValue))
            throw ChatApiWireFormat.Invalid();

        if (!choice.TryGetProperty("finish_reason", out var repeated) ||
            repeated.ValueKind != JsonValueKind.String || repeated.GetString() != _finishReason ||
            _nativeFinish is not null && NativeFinish(choice) is { } native && native != _nativeFinish ||
            choice.TryGetProperty("message", out var message) && message.ValueKind != JsonValueKind.Null ||
            !choice.TryGetProperty("delta", out var delta) || !EmptyDelta(delta))
            throw ChatApiWireFormat.Invalid();

        _sawUsageChoice = true;
        return frame with { UsageTrailer = true };
    }

    private static bool EmptyDelta(JsonElement delta) =>
        delta.ValueKind == JsonValueKind.Object && delta.EnumerateObject().All(field =>
            field.Value.ValueKind == JsonValueKind.Null || field.Name switch
            {
                "role" => field.Value.ValueKind == JsonValueKind.String && field.Value.GetString() is "" or "assistant",
                "content" => field.Value.ValueKind == JsonValueKind.String && field.Value.GetString() == "",
                "tool_calls" => field.Value.ValueKind == JsonValueKind.Array && field.Value.GetArrayLength() == 0,
                _ => false,
            });

    public ChatApiFrame Read(JsonElement root, bool streaming)
    {
        // Chat chunks that identify their completion must agree, including usage-only frames.
        // Some compatible services omit the ID on one or all chunks.
        if (streaming && root.TryGetProperty("id", out var id) && id.ValueKind != JsonValueKind.Null)
        {
            if (id.ValueKind != JsonValueKind.String) throw ChatApiWireFormat.Invalid();
            if (id.GetString() is { Length: > 0 } value)
            {
                _completionId ??= value;
                if (_completionId != value)
                    throw new ChatApiRequestException("同一次请求收到不同的答复编号，已停止接收。重发前请核对服务记录。",
                        "The stream returned different completion IDs. Reading stopped. Check the provider records before resubmitting.");
            }
        }
        var frame = new ChatApiFrame();
        if (root.TryGetProperty("usage", out var usage) && usage.ValueKind == JsonValueKind.Object)
        {
            frame = new(PromptTokens: ChatApiWireFormat.Count(usage, "prompt_tokens"),
                CompletionTokens: ChatApiWireFormat.Count(usage, "completion_tokens"));
        }
        if (!root.TryGetProperty("choices", out var choices))
        {
            if (streaming && usage.ValueKind == JsonValueKind.Object) return frame with { UsageTrailer = true };
            throw ChatApiWireFormat.Invalid();
        }
        if (choices.ValueKind != JsonValueKind.Array) throw ChatApiWireFormat.Invalid();
        if (streaming && choices.GetArrayLength() == 0) return frame with { UsageTrailer = true };
        if (choices.GetArrayLength() != 1) throw ChatApiWireFormat.Invalid();
        var choice = choices[0];
        if (choice.ValueKind != JsonValueKind.Object ||
            choice.TryGetProperty("index", out var index) &&
            (index.ValueKind != JsonValueKind.Number || !index.TryGetInt32(out var slot) || slot != 0))
            throw ChatApiWireFormat.Invalid();

        if (_finishReason is not null)
            return streaming ? UsageChoice(choice, usage, frame) : throw ChatApiWireFormat.Invalid();

        if (choice.TryGetProperty("finish_reason", out var finish) && finish.ValueKind != JsonValueKind.Null)
        {
            if (finish.ValueKind != JsonValueKind.String) throw ChatApiWireFormat.Invalid();
            var reason = finish.GetString() switch
            {
                "stop" => "stop",
                "length" => "length",
                "content_filter" => throw new ChatApiRequestException("API 服务限制了本次回复，请调整提问。",
                    "The API service filtered this reply. Try rephrasing the request."),
                _ => throw ChatApiWireFormat.Invalid(),
            };
            _finishReason = reason;
            _nativeFinish = NativeFinish(choice);
            frame = frame with { FinishReason = reason };
        }

        if (!choice.TryGetProperty(streaming ? "delta" : "message", out var part) ||
            part.ValueKind == JsonValueKind.Null)
        {
            if (streaming && _finishReason is not null) return frame;
            throw ChatApiWireFormat.Invalid();
        }
        if (part.ValueKind != JsonValueKind.Object ||
            part.TryGetProperty("role", out var role) && role.ValueKind != JsonValueKind.Null &&
                (role.ValueKind != JsonValueKind.String || role.GetString() is not ("" or "assistant")) ||
            part.TryGetProperty("tool_calls", out var tools) && tools.ValueKind != JsonValueKind.Null &&
                (tools.ValueKind != JsonValueKind.Array || tools.GetArrayLength() != 0) ||
            part.TryGetProperty("function_call", out var function) && function.ValueKind != JsonValueKind.Null)
            throw ChatApiWireFormat.Invalid();

        if (part.TryGetProperty("reasoning_content", out var reasoning) && reasoning.ValueKind == JsonValueKind.String)
            frame = frame with { ReasoningChars = reasoning.GetString()?.Length ?? 0 };
        if (!part.TryGetProperty("content", out var content) || content.ValueKind == JsonValueKind.Null) return frame;
        if (content.ValueKind != JsonValueKind.String) throw ChatApiWireFormat.Invalid();
        return frame with { Text = content.GetString() };
    }
}
