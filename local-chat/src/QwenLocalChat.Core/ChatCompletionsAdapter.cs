using System.Net.Http.Headers;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>One text-only Chat Completions request. Credentials never become client defaults.</summary>
internal sealed class ChatCompletionsAdapter : IChatApiAdapter
{
    private bool _finished;

    public HttpRequestMessage Build(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream)
    {
        var profile = connection.Profile;
        var options = profile.Options;
        bool completionLimit = profile.Protocol is ChatApiProtocol.OpenAIChat or ChatApiProtocol.AzureOpenAI;
        var request = ChatApiWireFormat.Post(profile.Endpoint, new
        {
            model = profile.Model,
            messages = messages.Select(m => new { role = m.Role, content = m.Content }),
            stream,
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

    public ChatApiFrame Read(JsonElement root, bool streaming)
    {
        var frame = new ChatApiFrame();
        if (root.TryGetProperty("usage", out var usage) && usage.ValueKind == JsonValueKind.Object)
        {
            frame = new(PromptTokens: ChatApiWireFormat.Count(usage, "prompt_tokens"),
                CompletionTokens: ChatApiWireFormat.Count(usage, "completion_tokens"));
        }
        if (!root.TryGetProperty("choices", out var choices))
        {
            if (streaming && usage.ValueKind == JsonValueKind.Object) return frame;
            throw ChatApiWireFormat.Invalid();
        }
        if (choices.ValueKind != JsonValueKind.Array) throw ChatApiWireFormat.Invalid();
        if (streaming && choices.GetArrayLength() == 0) return frame; // Usage may follow the final delta.
        if (_finished || choices.GetArrayLength() != 1) throw ChatApiWireFormat.Invalid();
        var choice = choices[0];
        if (choice.ValueKind != JsonValueKind.Object ||
            choice.TryGetProperty("index", out var index) &&
            (index.ValueKind != JsonValueKind.Number || !index.TryGetInt32(out var slot) || slot != 0))
            throw ChatApiWireFormat.Invalid();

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
            _finished = true;
            frame = frame with { FinishReason = reason };
        }

        if (!choice.TryGetProperty(streaming ? "delta" : "message", out var part) ||
            part.ValueKind == JsonValueKind.Null)
        {
            if (streaming && _finished) return frame;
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
