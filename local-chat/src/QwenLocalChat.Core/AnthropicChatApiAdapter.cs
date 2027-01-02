using System.Text;
using System.Text.Json;
using static QwenLocalChat.Core.ChatApiWireFormat;

namespace QwenLocalChat.Core;

internal sealed class AnthropicChatApiAdapter : IChatApiAdapter
{
    private enum Phase { Initial, Content, MessageDelta, Complete }

    private Phase _phase;
    private string? _messageId;
    private string? _blockType;
    private int _index;
    private string? _pendingReason;

    public HttpRequestMessage Build(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream)
    {
        var profile = connection.Profile;
        // Check every role before handing the body to a potentially deferred serializer.
        var turns = messages.Select(m => m.Role is "user" or "assistant"
            ? new { role = m.Role, content = m.Content } : throw Invalid()).ToArray();
        var request = Post(profile.Endpoint, new
        {
            model = profile.Model,
            messages = turns,
            max_tokens = profile.RequestedOutputLimit,
            temperature = profile.Options.Temperature,
            stream
        });
        request.Headers.Add("x-api-key", connection.ApiKey);
        request.Headers.Add("anthropic-version", "2023-06-01");
        return request;
    }

    public ChatApiFrame Read(JsonElement root, bool streaming)
    {
        try
        {
            RequireObject(root);
            if (streaming) return ReadEvent(root);
            if (_phase != Phase.Initial) throw Invalid();
            _phase = Phase.Complete;
            return ReadMessage(root);
        }
        catch (InvalidOperationException)
        {
            // JsonElement can defer decoding malformed escaped strings until they are read.
            throw Invalid();
        }
    }

    private static ChatApiFrame ReadMessage(JsonElement message)
    {
        CheckMessage(message);
        var reason = Finish(message);
        if (!message.TryGetProperty("content", out var content) || content.ValueKind != JsonValueKind.Array)
            throw Invalid();
        var text = new StringBuilder();
        var hidden = 0;
        foreach (var block in content.EnumerateArray())
        {
            RequireObject(block);
            var frame = ReadBlock(block, out _);
            text.Append(frame.Text);
            hidden += frame.ReasoningChars;
        }
        return Usage(message) with
        {
            Text = text.ToString(), FinishReason = reason, ReasoningChars = hidden,
            ContextFull = reason == ChatApiHistory.ContextLimitReason
        };
    }

    private ChatApiFrame ReadEvent(JsonElement root)
    {
        var type = RequiredString(root, "type");
        var isBlock = type is "content_block_start" or "content_block_delta" or "content_block_stop";
        // An event cannot carry another event's payload, even if its declared type is harmless.
        if (root.TryGetProperty("message", out _) != (type == "message_start")
            || root.TryGetProperty("content_block", out _) != (type == "content_block_start")
            || root.TryGetProperty("delta", out _) != (type is "content_block_delta" or "message_delta")
            || root.TryGetProperty("index", out _) != isBlock
            || root.TryGetProperty("stop_reason", out _) || root.TryGetProperty("content", out _)
            || root.TryGetProperty("text", out _))
            throw Invalid();

        if (type == "message_start") return StartMessage(root);
        CheckMessageId(root);
        if (type == "ping") return default;
        if (_phase is Phase.Initial or Phase.Complete) throw Invalid();
        if (isBlock) return ReadBlockEvent(root, type);

        if (_blockType is not null) throw Invalid();
        if (type == "message_delta") return ReadMessageDelta(root);
        if (type == "message_stop" && _phase == Phase.MessageDelta && _pendingReason is not null)
        {
            _phase = Phase.Complete;
            return new(FinishReason: _pendingReason);
        }
        throw Invalid();
    }

    private ChatApiFrame StartMessage(JsonElement root)
    {
        if (_phase != Phase.Initial) throw Invalid();
        var message = Child(root, "message");
        CheckMessage(message);
        if (message.TryGetProperty("content", out var content)
            && (content.ValueKind != JsonValueKind.Array || content.GetArrayLength() != 0))
            throw Invalid();
        if (message.TryGetProperty("stop_reason", out var stop) && stop.ValueKind != JsonValueKind.Null)
            throw Invalid();
        if (message.TryGetProperty("id", out _))
        {
            _messageId = RequiredString(message, "id");
            if (string.IsNullOrWhiteSpace(_messageId)) throw Invalid();
        }
        CheckMessageId(root);
        _phase = Phase.Content;
        return Usage(message);
    }

    private void CheckMessageId(JsonElement root)
    {
        if (root.TryGetProperty("message_id", out _) && RequiredString(root, "message_id") != _messageId)
            throw Invalid();
    }

    private ChatApiFrame ReadBlockEvent(JsonElement root, string type)
    {
        if (_phase != Phase.Content || Count(root, "index") != _index) throw Invalid();
        switch (type)
        {
            case "content_block_start" when _blockType is null:
                return ReadBlock(Child(root, "content_block"), out _blockType);
            case "content_block_delta" when _blockType is not null:
                return ReadDelta(Child(root, "delta"), _blockType);
            case "content_block_stop" when _blockType is not null:
                _blockType = null;
                _index++;
                return default;
            default:
                throw Invalid();
        }
    }

    private ChatApiFrame ReadMessageDelta(JsonElement root)
    {
        var delta = Child(root, "delta");
        if (delta.TryGetProperty("type", out _) || delta.TryGetProperty("text", out _)
            || delta.TryGetProperty("content", out _)) throw Invalid();
        if (delta.TryGetProperty("stop_reason", out var reason) && reason.ValueKind != JsonValueKind.Null)
        {
            if (_pendingReason is not null) throw Invalid();
            _pendingReason = Finish(delta);
        }
        else if (!root.TryGetProperty("usage", out _)) throw Invalid();
        // A full context can stop a continuation before the first block. It still has no usable answer.
        if (_index == 0 && _pendingReason != ChatApiHistory.ContextLimitReason) throw Invalid();
        _phase = Phase.MessageDelta;
        // Usage counters are cumulative. A final reason alone does not prove delivery.
        return Usage(root) with
        {
            UsageTrailer = true,
            ContextFull = _pendingReason == ChatApiHistory.ContextLimitReason && reason.ValueKind == JsonValueKind.String
        };
    }

    private static ChatApiFrame ReadBlock(JsonElement block, out string type)
    {
        type = RequiredString(block, "type");
        return type switch
        {
            "text" => Visible(RequiredString(block, "text")),
            "thinking" => new(ReasoningChars: RequiredString(block, "thinking").Length),
            "redacted_thinking" => default,
            _ => throw Invalid()
        };
    }

    private static ChatApiFrame ReadDelta(JsonElement delta, string block)
        => (block, RequiredString(delta, "type")) switch
        {
            ("text", "text_delta") => Visible(RequiredString(delta, "text")),
            ("thinking", "thinking_delta") => new(ReasoningChars: RequiredString(delta, "thinking").Length),
            ("thinking", "signature_delta") when RequiredString(delta, "signature").Length > 0 => default,
            _ => throw Invalid()
        };

    private static ChatApiFrame Visible(string text) => text.Length == 0 ? default : new(Text: text);

    private static string Finish(JsonElement item) => RequiredString(item, "stop_reason") switch
    {
        "end_turn" or "stop_sequence" => "stop",
        "max_tokens" => "length",
        ChatApiHistory.ContextLimitReason => ChatApiHistory.ContextLimitReason,
        _ => throw Invalid()
    };

    private static ChatApiFrame Usage(JsonElement item)
    {
        if (!item.TryGetProperty("usage", out var usage)) return default;
        RequireObject(usage);
        return new(PromptTokens: Count(usage, "input_tokens"), CompletionTokens: Count(usage, "output_tokens"));
    }

    private static void CheckMessage(JsonElement message)
    {
        if (RequiredString(message, "type") != "message" || RequiredString(message, "role") != "assistant")
            throw Invalid();
    }

    private static string RequiredString(JsonElement item, string name)
        => item.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()! : throw Invalid();

    private static JsonElement Child(JsonElement item, string name)
    {
        if (!item.TryGetProperty(name, out var child)) throw Invalid();
        RequireObject(child);
        return child;
    }

    private static void RequireObject(JsonElement item)
    {
        if (item.ValueKind != JsonValueKind.Object
            || item.TryGetProperty("error", out var error) && error.ValueKind != JsonValueKind.Null)
            throw Invalid();
        // TryGetProperty returns the last match. Conflicting discriminators must not hide a tool or another block.
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var property in item.EnumerateObject())
            if (!names.Add(property.Name)) throw Invalid();
    }
}
