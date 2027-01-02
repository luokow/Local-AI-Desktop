using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using static QwenLocalChat.Core.ChatApiWireFormat;

namespace QwenLocalChat.Core;

internal sealed class ResponsesChatApiAdapter : IChatApiAdapter
{
    private readonly StringBuilder _visible = new();
    private readonly Dictionary<int, string> _items = [];
    private string? _responseId;
    private bool _finished;
    internal bool HasUsage { get; private set; }

    public HttpRequestMessage Build(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream)
    {
        var profile = connection.Profile;
        var request = Post(profile.Endpoint, new
        {
            model = profile.Model,
            input = messages.Select(message => new { role = message.Role, content = message.ApiImage is null ? (object)message.Content : new object[]
            {
                new { type = "input_text", text = message.Content },
                new { type = "input_image", image_url = $"data:{message.ApiImage.MediaType};base64,{Convert.ToBase64String(message.ApiImage.Bytes)}" },
            } }),
            store = false,
            stream,
            max_output_tokens = profile.Options.MaxTokens,
            temperature = profile.Options.Temperature,
        });
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", connection.ApiKey);
        return request;
    }

    public ChatApiFrame Read(JsonElement root, bool streaming)
    {
        if (_finished) throw Invalid();
        HasUsage = false;
        CheckObject(root);
        if (!streaming) return Finish(root, null);

        CheckEventIdentity(root);
        switch (RequiredString(root, "type"))
        {
            case "response.output_text.delta":
                var delta = RequiredString(root, "delta");
                if (delta.Length == 0) return default;
                _visible.Append(delta);
                return new(Text: delta);
            case "response.completed":
                return Finish(Child(root, "response"), "completed");
            case "response.incomplete":
                return Finish(Child(root, "response"), "incomplete");
            case "response.created":
            case "response.queued":
            case "response.in_progress":
                var pending = Child(root, "response");
                if (pending.TryGetProperty("status", out _) && RequiredString(pending, "status") is not ("queued" or "in_progress"))
                    throw Invalid();
                return Usage(pending);
            case "response.output_item.added":
            case "response.output_item.done":
                ReadItem(Child(root, "item"), null, null);
                return default;
            case "response.content_part.added":
            case "response.content_part.done":
                ReadPart(Child(root, "part"), null);
                return default;
            case "response.output_text.done":
            case "response.output_text.annotation.added":
            case "response.reasoning_summary_part.added":
            case "response.reasoning_summary_part.done":
            case "response.reasoning_summary_text.delta":
            case "response.reasoning_summary_text.done":
            case "response.reasoning_text.delta":
            case "response.reasoning_text.done":
                return default;
            default:
                // Error, refusal and tool events cannot be treated as a successful text turn.
                throw Invalid();
        }
    }

    // Optional identifiers are scoped to this request. One response may have several output items.
    private void CheckEventIdentity(JsonElement root)
    {
        if (HasValue(root, "response_id")) TrackResponse(RequiredString(root, "response_id"));
        if (HasValue(root, "response"))
        {
            var response = Child(root, "response");
            if (HasValue(response, "id")) TrackResponse(RequiredString(response, "id"));
        }
        if (!root.TryGetProperty("output_index", out var index)) return;
        if (index.ValueKind != JsonValueKind.Number || !index.TryGetInt32(out var position) || position < 0)
            throw Invalid();
        if (HasValue(root, "item_id")) TrackItem(position, RequiredString(root, "item_id"));
        if (HasValue(root, "item"))
        {
            var item = Child(root, "item");
            if (HasValue(item, "id")) TrackItem(position, RequiredString(item, "id"));
        }
    }

    private void TrackResponse(string id)
    {
        _responseId ??= id;
        if (id != _responseId) throw Invalid();
    }

    private void TrackItem(int position, string id)
    {
        if (_items.TryGetValue(position, out var old) && old != id) throw Invalid();
        _items[position] = id;
    }

    private ChatApiFrame Finish(JsonElement response, string? eventStatus)
    {
        var status = response.TryGetProperty("status", out _) ? RequiredString(response, "status") : eventStatus;
        if (eventStatus is not null && status != eventStatus) throw Invalid();
        var reason = status switch
        {
            "completed" when !HasValue(response, "incomplete_details") => "stop",
            "incomplete" when RequiredString(Child(response, "incomplete_details"), "reason") == "max_output_tokens" => "length",
            _ => throw Invalid(),
        };

        // A terminal snapshot can contain a tail missing from the last delta. Only append
        // that tail if the entire visible prefix matches, and send it through the same key filter.
        string? tail = null;
        if (response.TryGetProperty("output", out var output))
        {
            if (output.ValueKind != JsonValueKind.Array) throw Invalid();
            var text = new StringBuilder();
            int position = 0;
            foreach (var item in output.EnumerateArray())
            {
                ReadItem(item, text, reason);
                if (HasValue(item, "id")) TrackItem(position, RequiredString(item, "id"));
                position++;
            }
            var full = text.ToString();
            if (!full.StartsWith(_visible.ToString(), StringComparison.Ordinal)) throw Invalid();
            if (full.Length != _visible.Length) tail = full[_visible.Length..];
        }
        _finished = true;
        // A terminal response can consume the entire budget on reasoning. The client checks visible text separately.
        return Usage(response) with { Text = tail, FinishReason = reason };
    }

    private ChatApiFrame Usage(JsonElement response)
    {
        if (!response.TryGetProperty("usage", out var usage) || usage.ValueKind != JsonValueKind.Object) return default;
        HasUsage = true;
        return new(PromptTokens: Count(usage, "input_tokens"), CompletionTokens: Count(usage, "output_tokens"));
    }

    private static void ReadItem(JsonElement item, StringBuilder? text, string? finish)
    {
        CheckObject(item);
        var type = RequiredString(item, "type");
        if (type == "reasoning") return;
        if (type != "message" || item.TryGetProperty("role", out _) && RequiredString(item, "role") != "assistant")
            throw Invalid();
        if (item.TryGetProperty("status", out _))
        {
            var status = RequiredString(item, "status");
            if (status != "completed" && !(status == "incomplete" && finish != "stop")
                && !(status == "in_progress" && finish is null))
                throw Invalid();
        }
        if (!item.TryGetProperty("content", out var content) && finish is null) return;
        if (content.ValueKind != JsonValueKind.Array) throw Invalid();
        foreach (var part in content.EnumerateArray()) ReadPart(part, text);
    }

    private static void ReadPart(JsonElement part, StringBuilder? text)
    {
        CheckObject(part);
        var type = RequiredString(part, "type");
        if (type is "reasoning_text" or "summary_text") return;
        if (type != "output_text" || !part.TryGetProperty("text", out var value) || value.ValueKind != JsonValueKind.String)
            throw Invalid();
        text?.Append(value.GetString());
    }

    private static bool HasValue(JsonElement obj, string name)
        => obj.TryGetProperty(name, out var value) && value.ValueKind != JsonValueKind.Null;

    private static void CheckObject(JsonElement obj)
    {
        if (obj.ValueKind != JsonValueKind.Object || HasValue(obj, "error") || HasValue(obj, "refusal"))
            throw Invalid();
    }

    private static JsonElement Child(JsonElement obj, string name)
    {
        if (!obj.TryGetProperty(name, out var child)) throw Invalid();
        CheckObject(child);
        return child;
    }

    private static string RequiredString(JsonElement obj, string name)
        => obj.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()! : throw Invalid();
}
