using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

// Stored values have stable protocol identities; provider names and menu positions are display details.
public enum ChatApiProtocol
{
    ChatCompletions = 0,
    OpenAIChat = 1,
    AzureOpenAI = 2,
    XApiKeyChat = 3,
    Anthropic = 4,
    Gemini = 5,
    Responses = 6,
    OpenAIImages = 7,
    DashScopeVideo = 8,
    QwenMt = 9,
    TranslationChat = 10,
}

public sealed record ChatApiOptions(int? MaxTokens = null, double? Temperature = null, bool? Stream = null);

/// <summary>Public, immutable submission target. No credential material is stored on a queued job.</summary>
public sealed record ChatApiProfile(Uri Endpoint, string Model, string ScopeId)
{
    public string ServiceId { get; init; } = ScopeId;
    public string Revision { get; init; } = ScopeId;
    public string ServiceName { get; init; } = "";
    public ChatApiProtocol Protocol { get; init; } = ChatApiProtocol.ChatCompletions;
    public ChatApiOptions Options { get; init; } = new();

    // Supplemental facts are not part of a session, job or credential.
    [JsonIgnore] public int? ContextWindowTokens { get; init; }
    [JsonIgnore] public bool? AcceptsImages { get; init; }
    [JsonIgnore] public int? RequestedOutputLimit => Options.MaxTokens ?? (Protocol == ChatApiProtocol.Anthropic ? 4096 : null);
    [JsonIgnore] public ApiModelEvidence Evidence { get; init; } = new();

    // Preserve the pre-catalog value contract for queued submissions and directory reuse.
    public bool Equals(ChatApiProfile? other) => other is not null && Endpoint == other.Endpoint &&
        Model == other.Model && ScopeId == other.ScopeId && ServiceId == other.ServiceId && Revision == other.Revision &&
        ServiceName == other.ServiceName && Protocol == other.Protocol && Options == other.Options;

    public override int GetHashCode() => HashCode.Combine(Endpoint, Model, ScopeId, ServiceId, Revision, ServiceName, Protocol, Options);
}

internal interface IChatApiAdapter
{
    HttpRequestMessage Build(ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream);
    ChatApiFrame Read(JsonElement root, bool streaming);
}

internal readonly record struct ChatApiFrame(string? Text = null, string? FinishReason = null,
    int? PromptTokens = null, int? CompletionTokens = null, int ReasoningChars = 0)
{
    // Messages can report its final counts before message_stop. Some Chat gateways only send [DONE].
    internal bool UsageTrailer { get; init; }
    // A provider can rule out continuation before the stream has actually completed.
    internal bool ContextFull { get; init; }
}

internal static class ChatApiWireFormat
{
    private static readonly JsonSerializerOptions Json = new() { DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull };

    internal static ChatApiRequestException Invalid() => new(
        "API 回复的格式不正确或内容不完整，请检查所选协议和模型。",
        "The API reply was incomplete or invalid. Check the selected protocol and model.");

    internal static int? Count(JsonElement element, string field)
        => element.ValueKind == JsonValueKind.Object && element.TryGetProperty(field, out var n)
           && n.ValueKind == JsonValueKind.Number && n.TryGetInt32(out var value) && value >= 0 ? value : null;

    internal static HttpRequestMessage Post(Uri endpoint, object body)
        => new(HttpMethod.Post, endpoint)
        {
            Content = new StringContent(JsonSerializer.Serialize(body, Json), Encoding.UTF8, "application/json")
        };
}
