using System.Net.Http.Json;
using System.Text;
using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>
/// Generation knobs sent to llama.cpp OpenAI-compatible chat completions.
/// Anti-repetition defaults target long free-form Chinese text (paragraph loops),
/// where server defaults (repeat_penalty=1.0, dry off, last_n=64) are too weak.
/// </summary>
public sealed record ChatGenerationOptions(
    string ModelAlias,
    double Temperature,
    int MaxOutputTokens,
    bool Stream,
    TimeSpan RequestTimeout,
    double FrequencyPenalty = LocalChatSettings.DefaultFrequencyPenalty,
    double PresencePenalty = LocalChatSettings.DefaultPresencePenalty,
    double RepeatPenalty = LocalChatSettings.DefaultRepeatPenalty,
    int RepeatLastN = LocalChatSettings.DefaultRepeatLastN,
    double DryMultiplier = LocalChatSettings.DefaultDryMultiplier,
    /// <summary>
    /// When set, overrides per-request thinking via chat_template_kwargs.enable_thinking.
    /// null keeps the server / --reasoning default. Continue-generation passes false so
    /// the budget is not spent entirely on reasoning_content with an empty body.
    /// </summary>
    bool? EnableThinking = null,
    /// <summary>
    /// llama.cpp thinking cap. null omits it. 0 force-closes thinking immediately.
    /// </summary>
    int? ReasoningBudget = null,
    /// <summary>Prepended to the forced end-of-think tag when the cap is hit.</summary>
    string? ReasoningBudgetMessage = null,
    /// <summary>
    /// When true, trim trailing loops/slogan tails and may abort stream early on loops.
    /// Default false — keep model text intact unless user opts in.
    /// </summary>
    bool ClientRepetitionGuard = false,
    /// <summary>llama.cpp slot pin. null lets the server pick.</summary>
    int? SlotId = null,
    /// <summary>
    /// llama.cpp prompt-cache reuse. false after switching Local AI threads so
    /// the previous conversation's KV is not treated as a prefix of the new one.
    /// </summary>
    bool? CachePrompt = null,
    string? ReasoningEffort = null)
{
    // Bound to a single turn. Counting, fitting and sending share the same PNG data URLs.
    private sealed record ImageBatch(IReadOnlyList<byte[]> Frames, object[] Parts);
    private ImageBatch? Batch { get; init; }
    [System.Text.Json.Serialization.JsonIgnore]
    public IReadOnlyList<byte[]> Images
    {
        get => Batch?.Frames ?? [];
        init => Batch = value.Count == 0 ? null : new ImageBatch(value, value.Select(png => (object)new
        {
            type = "image_url", image_url = new { url = "data:image/png;base64," + Convert.ToBase64String(png) }
        }).ToArray());
    }
    public ChatGenerationOptions WithImagesFrom(ChatGenerationOptions template)
        => this with { Batch = template.Batch };
    /// <summary>Set only for callers that require a structured response. Free-form chat omits this key.</summary>
    public object? ResponseFormat { get; init; }

    internal object? TemplateArguments => EnableThinking switch
    {
        true when ReasoningEffort == "low" => new { enable_thinking = true, reasoning_effort = "low" },
        bool enabled => new { enable_thinking = enabled },
        _ => null,
    };

    public static ChatGenerationOptions FromSettings(
        LocalChatSettings settings,
        string modelAlias,
        int maxOutputTokens,
        bool? enableThinking = null,
        bool reasoningEnabled = false,
        int thinkingTokens = 0)
    {
        // Silently extend timeout if the user set max_tokens high but left a short timeout —
        // avoids mid-stream aborts without pushing noisy UI.
        var timeoutSec = Math.Max(
            settings.RequestTimeoutSeconds,
            ContextBudget.SuggestMinTimeoutSeconds(maxOutputTokens));

        int? reasoningBudget = null;
        if (enableThinking is not false && (reasoningEnabled || enableThinking is true))
            reasoningBudget = Math.Max(0, thinkingTokens);

        return new(
            ModelAlias: modelAlias,
            Temperature: settings.Temperature,
            MaxOutputTokens: maxOutputTokens,
            Stream: settings.StreamResponses,
            RequestTimeout: TimeSpan.FromSeconds(timeoutSec),
            FrequencyPenalty: settings.FrequencyPenalty,
            PresencePenalty: settings.PresencePenalty,
            RepeatPenalty: settings.RepeatPenalty,
            RepeatLastN: settings.RepeatLastN,
            DryMultiplier: settings.DryMultiplier,
            EnableThinking: enableThinking,
            ReasoningBudget: reasoningBudget,
            ClientRepetitionGuard: settings.ClientRepetitionGuard);
    }

    public static ChatGenerationOptions FromSettings(
        LocalChatSettings settings,
        ModelProfileCatalog catalog,
        int maxOutputTokens,
        bool? enableThinking = null)
    {
        var profile = settings.ResolveTextProfile(catalog);
        return FromSettings(settings, profile.Service.ModelAlias, maxOutputTokens, enableThinking, profile.Service.ReasoningEnabled);
    }

    private object WireMessages(IReadOnlyList<ChatMessage> messages)
    {
        if (Images.Count == 0)
            return messages.Select(m => new { role = m.Role, content = m.Content }).ToArray();
        if (messages.Count == 0 || messages[^1].Role != "user")
            throw new InvalidOperationException("请在本次提问中添加图片。");
        var parts = new List<object>(Images.Count + 1);
        parts.AddRange(Batch!.Parts);
        parts.Add(new { type = "text", text = messages[^1].Content });
        return messages.Select((m, i) => new
        {
            role = m.Role, content = i == messages.Count - 1 ? (object)parts : m.Content
        }).ToArray();
    }

    /// <summary>JSON body shared by streaming and non-streaming completions.</summary>
    public object ToRequestBody(IReadOnlyList<ChatMessage> messages)
    {
        var payload = new Dictionary<string, object?>
        {
            ["model"] = ModelAlias,
            ["messages"] = WireMessages(messages),
            ["temperature"] = Temperature,
            ["max_tokens"] = MaxOutputTokens,
            ["stream"] = Stream,
            ["frequency_penalty"] = FrequencyPenalty,
            ["presence_penalty"] = PresencePenalty,
            // llama.cpp extensions: short-window token repeat + long-range DRY n-gram penalty.
            ["repeat_penalty"] = RepeatPenalty,
            ["repeat_last_n"] = RepeatLastN,
        };
        if (DryMultiplier != 0)
            payload["dry_multiplier"] = DryMultiplier;
        if (Stream)
            payload["stream_options"] = new { include_usage = true };
        // Qwen3 / llama.cpp: thinking tokens arrive as reasoning_content, not content.
        // Forcing enable_thinking=false on continue avoids emptying the whole max_tokens budget.
        if (TemplateArguments is { } arguments)
            payload["chat_template_kwargs"] = arguments;
        // thinking_budget_tokens is the chat alias; reasoning_budget_tokens is the canonical field.
        // The old reasoning_budget name is ignored, so thinking runs until max_tokens.
        if (ReasoningBudget is int thinkingBudget)
        {
            payload["thinking_budget_tokens"] = thinkingBudget;
            payload["reasoning_budget_tokens"] = thinkingBudget;
            if (!string.IsNullOrEmpty(ReasoningBudgetMessage))
                payload["reasoning_budget_message"] = ReasoningBudgetMessage;
        }
        if (SlotId is int slotId)
            payload["id_slot"] = slotId;
        if (CachePrompt is bool cachePrompt)
            payload["cache_prompt"] = cachePrompt;
        if (ResponseFormat is not null)
            payload["response_format"] = ResponseFormat;
        return payload;
    }
}

public sealed record ChatCompletionResult(
    string Content,
    string? FinishReason,
    int? PromptTokens,
    int? CompletionTokens,
    int ReasoningChars = 0)
{
    public decimal? ApiCost { get; init; }
    public InterimApiUsage Interim { get; init; }
}

public interface IPromptTokenCounter
{
    Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default);
}

public sealed class QwenChatClient(Uri endpoint, HttpClient? httpClient = null) : ILocalChatClient, IPromptTokenCounter
{
    private readonly HttpClient _http = httpClient ?? new HttpClient(new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false });

    internal bool UsesLoopback => endpoint.IsLoopback;

    private void RequireLocalImages(ChatGenerationOptions options)
    {
        if (options.Images.Count > 0 && !endpoint.IsLoopback)
            throw new InvalidOperationException("聊天图片只能发送到本机看图模型。");
    }

    public Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
        => CountPromptTokensAsync(messages, cancellationToken);

    public IPromptTokenCounter ForTemplate(ChatGenerationOptions options)
    {
        if (options.Images.Count != 0)
        {
            RequireLocalImages(options);
            return new VisionTokenCounter(_http, new Uri(endpoint, "/v1/chat/completions/input_tokens"), options);
        }
        return new TemplateCounter(this, options.TemplateArguments,
            endpoint.IsLoopback ? new Uri(endpoint, "/v1/chat/completions/input_tokens") : null);
    }

    // /apply-template followed by /tokenize only counts text. Ask the same local model
    // to count the actual image parts. Reuse repeated fits of the same turn only.
    private sealed class VisionTokenCounter(HttpClient http, Uri uri, ChatGenerationOptions options) : IPromptTokenCounter
    {
        private ChatMessage[]? _last;
        private int _count;

        public async Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (_last is not null && _last.SequenceEqual(messages)) return _count;
            using var response = await http.PostAsJsonAsync(uri, options.ToRequestBody(messages), cancellationToken);
            if (!response.IsSuccessStatusCode)
                throw new InvalidOperationException($"本机模型无法核对图片所需的上下文（HTTP {(int)response.StatusCode}）。请切换到看图模型，或减少图片后重试。");
            using var body = await JsonDocument.ParseAsync(await response.Content.ReadAsStreamAsync(cancellationToken),
                cancellationToken: cancellationToken);
            if (!body.RootElement.TryGetProperty("input_tokens", out var value)
                || !value.TryGetInt32(out var count) || count < 1)
                throw new InvalidOperationException("本机模型没有返回图文用量，未发送本次提问。");
            _last = messages.ToArray();
            return _count = count;
        }
    }

    // One counter per send. New llama-server builds can count text without
    // round-tripping the rendered prompt and every token id through the UI.
    private sealed class TemplateCounter(QwenChatClient client, object? args, Uri? countUri) : IPromptTokenCounter
    {
        public async Task<int> CountAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (countUri is not null)
            {
                using var response = await client._http.PostAsJsonAsync(
                    countUri, TextTemplate(messages, args), cancellationToken);
                if (response.IsSuccessStatusCode)
                {
                    try
                    {
                        using var json = await JsonDocument.ParseAsync(
                            await response.Content.ReadAsStreamAsync(cancellationToken), cancellationToken: cancellationToken);
                        if (json.RootElement.ValueKind == JsonValueKind.Object &&
                            json.RootElement.TryGetProperty("input_tokens", out var value) &&
                            value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out var count) && count > 0)
                            return count;
                    }
                    catch (JsonException) { /* Some older servers serve HTML on unknown routes. */ }
                }
                // Never estimate from the number of characters. Fall back to
                // the exact template path for the rest of this fit, including retries.
                countUri = null;
                cancellationToken.ThrowIfCancellationRequested();
            }
            return await client.CountPromptTokensAsync(messages, cancellationToken, args);
        }
    }

    private static object TextTemplate(IReadOnlyList<ChatMessage> messages, object? templateArguments)
    {
        var body = new Dictionary<string, object>
        {
            ["messages"] = messages.Select(message => new { role = message.Role, content = message.Content }).ToArray(),
        };
        if (templateArguments is not null) body["chat_template_kwargs"] = templateArguments;
        return body;
    }

    /// <summary>
    /// Token count of the prompt llama-server would actually score:
    /// /apply-template renders the chat template, /tokenize counts that string.
    /// add_special stays false because the template already includes special tokens.
    /// </summary>
    public async Task<int> CountPromptTokensAsync(IReadOnlyList<ChatMessage> messages,
        CancellationToken cancellationToken = default, object? templateArguments = null)
    {
        var root = new Uri(endpoint.GetLeftPart(UriPartial.Authority) + "/");
        using var templateResponse = await _http.PostAsJsonAsync(
            new Uri(root, "apply-template"),
            TextTemplate(messages, templateArguments),
            cancellationToken);
        var templateRaw = await templateResponse.Content.ReadAsStringAsync(cancellationToken);
        if (!templateResponse.IsSuccessStatusCode)
            throw new HttpRequestException($"apply-template 返回 HTTP {(int)templateResponse.StatusCode}: {templateRaw}");
        using var templateJson = JsonDocument.Parse(templateRaw);
        var prompt = templateJson.RootElement.GetProperty("prompt").GetString() ?? string.Empty;

        using var tokenResponse = await _http.PostAsJsonAsync(
            new Uri(root, "tokenize"),
            new { content = prompt, add_special = false },
            cancellationToken);
        var tokenRaw = await tokenResponse.Content.ReadAsStringAsync(cancellationToken);
        if (!tokenResponse.IsSuccessStatusCode)
            throw new HttpRequestException($"tokenize 返回 HTTP {(int)tokenResponse.StatusCode}: {tokenRaw}");
        using var tokenJson = JsonDocument.Parse(tokenRaw);
        return tokenJson.RootElement.GetProperty("tokens").GetArrayLength();
    }

    public async Task<string> CompleteAsync(IReadOnlyList<ChatMessage> messages, CancellationToken cancellationToken = default)
        => (await CompleteWithDetailsAsync(
            messages,
            new ChatGenerationOptions(LocalChatSettings.DefaultModelAlias, 0.7, 4_096, false, TimeSpan.FromMinutes(15)),
            cancellationToken)).Content;

    public async Task<ChatCompletionResult> CompleteWithDetailsAsync(
        IReadOnlyList<ChatMessage> messages,
        ChatGenerationOptions options,
        CancellationToken cancellationToken = default)
    {
        if (options.Stream) throw new NotSupportedException("流式响应必须通过 CompleteStreamingAsync 调用");
        RequireLocalImages(options);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(options.RequestTimeout);
        using var response = await _http.PostAsJsonAsync(endpoint, options.ToRequestBody(messages), timeout.Token);
        var raw = await response.Content.ReadAsStringAsync(timeout.Token);
        if (!response.IsSuccessStatusCode && options.Images.Count > 0)
            throw new HttpRequestException($"本机看图请求失败（HTTP {(int)response.StatusCode}），请检查模型或减少图片后重试。");
        if (!response.IsSuccessStatusCode)
            throw new HttpRequestException($"文本模型返回 HTTP {(int)response.StatusCode}: {raw}");

        using var document = JsonDocument.Parse(raw);
        var choice = document.RootElement.GetProperty("choices")[0];
        var message = choice.GetProperty("message");
        var content = message.TryGetProperty("content", out var contentElement)
            && contentElement.ValueKind == JsonValueKind.String
            ? contentElement.GetString()?.Trim()
            : null;
        var reasoningChars = 0;
        if (message.TryGetProperty("reasoning_content", out var reasoningElement)
            && reasoningElement.ValueKind == JsonValueKind.String)
            reasoningChars = reasoningElement.GetString()?.Length ?? 0;

        if (string.IsNullOrWhiteSpace(content))
            throw EmptyAnswerException(reasoningChars, choice);

        if (options.ClientRepetitionGuard)
        {
            content = GenerationRepetitionGuard.TrimTrailingLoops(content).Text;
            if (string.IsNullOrWhiteSpace(content))
                throw EmptyAnswerException(reasoningChars, choice);
        }

        var finishReason = choice.TryGetProperty("finish_reason", out var finishElement)
            ? finishElement.GetString()
            : null;
        int? promptTokens = null;
        int? completionTokens = null;
        if (document.RootElement.TryGetProperty("usage", out var usage))
        {
            if (usage.TryGetProperty("prompt_tokens", out var prompt)) promptTokens = prompt.GetInt32();
            if (usage.TryGetProperty("completion_tokens", out var completion)) completionTokens = completion.GetInt32();
        }
        return new ChatCompletionResult(content, finishReason, promptTokens, completionTokens, reasoningChars);
    }

    public async Task<ChatCompletionResult> CompleteStreamingAsync(
        IReadOnlyList<ChatMessage> messages,
        ChatGenerationOptions options,
        Action<string>? onDelta = null,
        CancellationToken cancellationToken = default)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(options.RequestTimeout);
        RequireLocalImages(options);
        using var request = new HttpRequestMessage(HttpMethod.Post, endpoint)
        {
            Content = JsonContent.Create(options.ToRequestBody(messages)),
        };
        using var response = await _http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
        if (!response.IsSuccessStatusCode)
        {
            if (options.Images.Count > 0)
                throw new HttpRequestException($"本机看图请求失败（HTTP {(int)response.StatusCode}），请检查模型或减少图片后重试。");
            var error = await response.Content.ReadAsStringAsync(timeout.Token);
            throw new HttpRequestException($"文本模型返回 HTTP {(int)response.StatusCode}: {error}");
        }

        await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
        using var reader = new StreamReader(stream, Encoding.UTF8);
        var content = new StringBuilder();
        var reasoningChars = 0;
        string? finishReason = null;
        int? promptTokens = null;
        int? completionTokens = null;
        var stoppedForLoop = false;
        try
        {
            while (await reader.ReadLineAsync(timeout.Token) is { } line)
            {
                if (!line.StartsWith("data:", StringComparison.OrdinalIgnoreCase)) continue;
                var data = line[5..].TrimStart();
                if (data.Length == 0 || data == "[DONE]") continue;
                using var document = JsonDocument.Parse(data);
                if (document.RootElement.TryGetProperty("choices", out var choices)
                    && choices.GetArrayLength() > 0)
                {
                    var choice = choices[0];
                    if (choice.TryGetProperty("delta", out var delta))
                    {
                        // Visible answer only — reasoning_content is internal thinking.
                        if (delta.TryGetProperty("content", out var deltaContent)
                            && deltaContent.ValueKind == JsonValueKind.String)
                        {
                            var visible = deltaContent.GetString();
                            if (!string.IsNullOrEmpty(visible))
                            {
                                content.Append(visible);
                                onDelta?.Invoke(visible);
                                // Opt-in only: false positives used to cancel normal long Chinese mid-story.
                                if (options.ClientRepetitionGuard
                                    && GenerationRepetitionGuard.ShouldStopStreaming(content.ToString()))
                                {
                                    stoppedForLoop = true;
                                    finishReason = "length";
                                    break;
                                }
                            }
                        }
                        if (delta.TryGetProperty("reasoning_content", out var deltaReasoning)
                            && deltaReasoning.ValueKind == JsonValueKind.String)
                        {
                            reasoningChars += deltaReasoning.GetString()?.Length ?? 0;
                        }
                    }
                    if (choice.TryGetProperty("finish_reason", out var finish)
                        && finish.ValueKind == JsonValueKind.String)
                        finishReason = finish.GetString();
                }
                if (document.RootElement.TryGetProperty("usage", out var usage)
                    && usage.ValueKind == JsonValueKind.Object)
                {
                    if (usage.TryGetProperty("prompt_tokens", out var prompt)) promptTokens = prompt.GetInt32();
                    if (usage.TryGetProperty("completion_tokens", out var completion)) completionTokens = completion.GetInt32();
                }
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            // User-initiated stop: keep any tokens already streamed.
            var partial = content.ToString();
            if (options.ClientRepetitionGuard)
                partial = GenerationRepetitionGuard.TrimTrailingLoops(partial).Text;
            else
                partial = partial.TrimEnd();
            if (partial.Length > 0)
                return new ChatCompletionResult(partial, "cancelled", promptTokens, completionTokens, reasoningChars);
            throw;
        }

        var visibleContent = content.ToString();
        if (options.ClientRepetitionGuard)
            visibleContent = GenerationRepetitionGuard.TrimTrailingLoops(visibleContent).Text;
        else
            visibleContent = visibleContent.TrimEnd();
        if (visibleContent.Length == 0)
            throw EmptyAnswerException(reasoningChars, finishReason);
        if (stoppedForLoop)
            finishReason = "length";
        return new ChatCompletionResult(visibleContent, finishReason, promptTokens, completionTokens, reasoningChars);
    }

    private static InvalidOperationException EmptyAnswerException(int reasoningChars, JsonElement choice)
    {
        var finish = choice.TryGetProperty("finish_reason", out var finishElement)
            ? finishElement.GetString()
            : null;
        return EmptyAnswerException(reasoningChars, finish);
    }

    private static InvalidOperationException EmptyAnswerException(int reasoningChars, string? finishReason)
    {
        if (reasoningChars > 0)
        {
            var lengthHint = string.Equals(finishReason, "length", StringComparison.OrdinalIgnoreCase)
                ? "本轮输出额度已在思考阶段用尽，"
                : "模型只产生了思考内容、没有正文，";
            return new InvalidOperationException(
                lengthHint
                + "因此回答为空。可关闭「思考模式」后点「继续」，或提高最大输出 Token 后再试。");
        }

        return new InvalidOperationException("文本模型返回了空回答");
    }

    public void Dispose() => _http.Dispose();
}
