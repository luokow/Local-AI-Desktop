using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed class ChatApiRequestException : Exception
{
    internal ChatApiRequestException(string message, string englishMessage, int? statusCode = null) : base(message)
    {
        EnglishMessage = englishMessage;
        StatusCode = statusCode;
    }

    public string EnglishMessage { get; }
    public int? StatusCode { get; }
}

/// <summary>Text-only API requests. The caller supplies the connection and its conversation snapshot.</summary>
public static partial class ChatApiClient
{
    private static readonly HttpClient Http = new(new SocketsHttpHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        UseProxy = false,
    }) { Timeout = System.Threading.Timeout.InfiniteTimeSpan };

    public static async Task<ChatCompletionResult> CompleteAsync(
        ChatApiConnection connection, IReadOnlyList<ChatMessage> messages, bool stream,
        TimeSpan timeout, Action<string>? onDelta, CancellationToken cancellationToken, string? previousAssistant = null)
    {
        cancellationToken.ThrowIfCancellationRequested();
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        limit.CancelAfter(timeout);
        var token = limit.Token;
        try
        {
            var adapter = Adapter(connection.Profile.Protocol);
            using var request = adapter.Build(connection, messages, stream);
            using var response = await Http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) throw StatusError((int)response.StatusCode);

            await using var body = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
            var reply = new Reply(adapter, connection.ApiKey, stream ? onDelta : null, previousAssistant);
            var media = response.Content.Headers.ContentType?.MediaType;
            if (stream && !string.Equals(media, "application/json", StringComparison.OrdinalIgnoreCase) &&
                media?.EndsWith("+json", StringComparison.OrdinalIgnoreCase) != true)
                return await ReadEventsAsync(body, reply, response.Content.Headers.ContentLength is null, token).ConfigureAwait(false);

            // Some compatible services return a complete JSON reply even when streaming is requested.
            using var document = await JsonDocument.ParseAsync(body, cancellationToken: token).ConfigureAwait(false);
            token.ThrowIfCancellationRequested();
            reply.Read(document.RootElement, streaming: false);
            token.ThrowIfCancellationRequested();
            return reply.Complete();
        }
        // No response text, HTTP reason phrase, URI or inner transport error reaches the UI or logs.
        catch (Exception) when (cancellationToken.IsCancellationRequested)
        {
            throw new OperationCanceledException(cancellationToken);
        }
        catch (Exception) when (limit.IsCancellationRequested)
        {
            throw new ChatApiRequestException("API 请求超时，请稍后重试。", "The API request timed out. Try again later.");
        }
        catch (Exception error) when (error is HttpRequestException or IOException)
        {
            throw new ChatApiRequestException("API 连接失败或中断，请检查网络和服务地址。",
                "The API connection failed or was interrupted. Check the network and service URL.");
        }
        catch (Exception error) when (error is JsonException or FormatException or DecoderFallbackException
            or InvalidOperationException or KeyNotFoundException)
        {
            throw ChatApiWireFormat.Invalid();
        }
    }

    private static IChatApiAdapter Adapter(ChatApiProtocol protocol) => protocol switch
    {
        ChatApiProtocol.ChatCompletions or ChatApiProtocol.OpenAIChat or ChatApiProtocol.AzureOpenAI
            or ChatApiProtocol.XApiKeyChat => new ChatCompletionsAdapter(),
        ChatApiProtocol.Anthropic => new AnthropicChatApiAdapter(),
        ChatApiProtocol.Gemini => new GeminiChatApiAdapter(),
        ChatApiProtocol.Responses => new ResponsesChatApiAdapter(),
        _ => throw ChatApiWireFormat.Invalid(),
    };

    private static async Task<ChatCompletionResult> ReadEventsAsync(
        Stream body, Reply reply, bool openEnded, CancellationToken token)
    {
        using var reader = new StreamReader(body, new UTF8Encoding(false, true), detectEncodingFromByteOrderMarks: false);
        StringBuilder? fragments = null;
        bool done = false, firstLine = true;
        // A fixed response has a declared boundary. Validate all of it, including data after a terminal.
        // An open SSE connection can stay alive indefinitely after its protocol's final event.
        while (!(openEnded && (done || reply.TerminalFrame)) &&
               await reader.ReadLineAsync(token).ConfigureAwait(false) is { } line)
        {
            token.ThrowIfCancellationRequested();
            if (firstLine) line = line.TrimStart('\uFEFF');
            firstLine = false;
            if (line.Length == 0)
            {
                if (fragments is not null)
                {
                    reply.ReadEvent(fragments.ToString());
                    fragments = null;
                }
                continue;
            }
            if (line.StartsWith("event:", StringComparison.Ordinal) && line[6..].Trim() == "error")
                throw ChatApiWireFormat.Invalid();
            if (!line.StartsWith("data:", StringComparison.Ordinal)) continue;
            var data = line[5..].Trim();
            if (data.Length == 0) continue;
            if (done) throw ChatApiWireFormat.Invalid();
            if (fragments is not null)
            {
                fragments.Append('\n').Append(data);
                continue;
            }
            if (data == "[DONE]")
            {
                if (!reply.IsChat) throw ChatApiWireFormat.Invalid();
                done = true;
                continue;
            }
            // Older Chat gateways send one complete JSON per line without blank event separators.
            // Only buffer incomplete JSON until the next event boundary.
            JsonDocument document;
            try { document = JsonDocument.Parse(data); }
            catch (JsonException) { fragments = new StringBuilder(data); continue; }
            using (document) reply.Read(document.RootElement, streaming: true);
        }
        token.ThrowIfCancellationRequested();
        if (fragments is not null) reply.ReadEvent(fragments.ToString());
        if (!done && !reply.Finished)
            throw new ChatApiRequestException("API 回复中断，未收到完整结果，请重试。",
                "The API stream ended before the reply was complete. Try again.");
        return reply.Complete();
    }

    private sealed class Reply(IChatApiAdapter adapter, string key, Action<string>? onDelta, string? previousAssistant)
    {
        private readonly StringBuilder _content = new();
        private string _held = "";
        // The UI trims the new response and may join it to a partial answer from a previous request.
        private readonly string _previousTail = string.IsNullOrEmpty(previousAssistant) ? ""
            : previousAssistant[^Math.Min(previousAssistant.Length, key.Length - 1)..];
        private string _newHead = "";
        private string? _finishReason;
        private int? _promptTokens;
        private int? _completionTokens;
        private int _reasoningChars;
        internal bool Finished => _finishReason is not null;
        internal bool IsChat => adapter is ChatCompletionsAdapter;
        // Chat's finish_reason can precede usage and [DONE]. Gemini can also send usage separately.
        internal bool TerminalFrame => Finished && !IsChat &&
            (adapter is not GeminiChatApiAdapter || _promptTokens.HasValue && _completionTokens.HasValue);

        internal void ReadEvent(string data)
        {
            using var document = JsonDocument.Parse(data);
            Read(document.RootElement, streaming: true);
        }

        internal void Read(JsonElement root, bool streaming)
        {
            if (root.ValueKind != JsonValueKind.Object ||
                root.TryGetProperty("error", out var error) && error.ValueKind != JsonValueKind.Null)
                throw ChatApiWireFormat.Invalid();
            var frame = adapter.Read(root, streaming);
            if (frame.FinishReason is not (null or "stop" or "length") ||
                Finished && (frame.FinishReason is not null || !string.IsNullOrEmpty(frame.Text)))
                throw ChatApiWireFormat.Invalid();

            _finishReason ??= frame.FinishReason;
            _promptTokens = frame.PromptTokens ?? _promptTokens;
            _completionTokens = frame.CompletionTokens ?? _completionTokens;
            _reasoningChars += frame.ReasoningChars;
            if (frame.Text is { Length: > 0 } text) Append(text);
        }

        private void Append(string text)
        {
            // A key can straddle events. Only hold the suffix that could still become a complete key.
            var combined = _held + text;
            if (combined.Contains(key, StringComparison.Ordinal) || EchoesAcrossContinuation(text))
                throw new ChatApiRequestException("API 回复中含有密钥，已停止显示。请检查服务并更换密钥。",
                    "The API echoed the key. The reply was blocked. Check the service and replace the key.");
            var held = Math.Min(combined.Length, key.Length - 1);
            while (held > 0 && !combined.AsSpan(combined.Length - held).SequenceEqual(key.AsSpan(0, held))) held--;
            _held = combined[^held..];
            Publish(combined[..^held]);
        }

        private bool EchoesAcrossContinuation(string text)
        {
            if (_previousTail.Length == 0 || _newHead.Length >= key.Length - 1) return false;
            if (_newHead.Length == 0) text = text.TrimStart();
            _newHead += text[..Math.Min(text.Length, key.Length - 1 - _newHead.Length)];
            return (_previousTail + _newHead).Contains(key, StringComparison.Ordinal);
        }

        private void Publish(string text)
        {
            if (text.Length == 0) return;
            _content.Append(text);
            onDelta?.Invoke(text);
        }

        internal ChatCompletionResult Complete()
        {
            if (!IsChat && !Finished) throw ChatApiWireFormat.Invalid();
            Publish(_held);
            var answer = _content.ToString();
            if (string.IsNullOrWhiteSpace(answer))
                throw new ChatApiRequestException("API 没有返回可显示的正文，请检查模型或重试。",
                    "The API returned no visible text. Check the model or try again.");
            return new ChatCompletionResult(answer, _finishReason, _promptTokens, _completionTokens, _reasoningChars);
        }
    }

    private static ChatApiRequestException StatusError(int status)
    {
        var (zh, en) = status switch
        {
            >= 300 and < 400 => ("已拒绝跳转，请填写服务的最终地址。", "Redirect refused. Enter the final service URL."),
            401 => ("认证失败，请检查 API Key。", "Authentication failed. Check the API key."),
            403 => ("访问被拒绝，请检查密钥和模型权限。", "Access denied. Check the key and model permissions."),
            404 => ("未找到接口或模型，请检查地址和模型名。", "Endpoint or model not found. Check the URL and model name."),
            408 or 504 => ("服务响应超时，请稍后重试。", "The service timed out. Try again later."),
            413 => ("请求过长，请缩短内容或新建对话。", "Request too large. Shorten the message or start a new chat."),
            429 => ("请求受限，请检查额度或稍后重试。", "Request limited. Check your quota or try again later."),
            >= 500 => ("服务暂时不可用，请稍后重试。", "Service temporarily unavailable. Try again later."),
            _ => ("请求被拒绝，请检查地址、模型和消息内容。", "Request rejected. Check the URL, model and message."),
        };
        return new ChatApiRequestException($"API 请求失败（HTTP {status}）。{zh}", $"API request failed (HTTP {status}). {en}", status);
    }
}
