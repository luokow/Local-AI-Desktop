using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatApiWireTests
{
    private const string KeyA = "synthetic-wire-alpha-109";
    private const string KeyB = "synthetic-wire-bravo-482";
    private const string Hidden = "private-service-error";
    private const string Json = """{"choices":[{"index":0,"message":{"role":"assistant","content":"江面","reasoning_content":"private-service-error"},"finish_reason":"stop"}],"usage":{"prompt_tokens":7,"completion_tokens":2}}""";
    private const string First = "data: {\"choices\":[{\"delta\":{\"content\":\"江\"}}]}\r\n";
    private const string Last = "data: {\"choices\":[{\"delta\":{\"content\":\"面\"},\"finish_reason\":\"length\"}]}\n";
    private const string Done = "data: [DONE]\n\n";
    private const string Question = """[{"role":"user","content":"旧问"},{"role":"assistant","content":"旧答"},{"role":"user","content":"北岸？"}]""";
    private static readonly TimeSpan Deadline = TimeSpan.FromSeconds(10);

    public static void ChatProtocolRequests()
    {
        const string legacy = ""","max_tokens":47,"temperature":0""";
        const string current = ""","max_completion_tokens":47,"temperature":0""";
        foreach (var (protocol, header, extra) in new[]
        {
            (ChatApiProtocol.ChatCompletions, "Authorization", legacy),
            (ChatApiProtocol.OpenAIChat, "Authorization", current),
            (ChatApiProtocol.AzureOpenAI, "api-key", current),
            (ChatApiProtocol.XApiKeyChat, "x-api-key", legacy),
        })
        {
            var result = Exchange(false, "application/json", Json, protocol, header, new(47, 0, false), extra);
            Check(result.Answer is { Content: "江面", FinishReason: "stop", PromptTokens: 7, CompletionTokens: 2 }
                && result.Deltas.Count == 0, "A Chat protocol lost its one-shot answer or unexpectedly streamed.");
        }
    }

    public static void JsonFallback()
    {
        var result = Exchange(true, "application/json", Json, ChatApiProtocol.AzureOpenAI, "api-key");
        Check(result.Answer is { Content: "江面", FinishReason: "stop" } && result.Deltas is ["江面"],
            "An ordinary JSON response to a streaming request must deliver exactly one visible answer.");
    }

    public static void EventBoundaries()
    {
        // Older gateways omit event separators, while a standard SSE record may split one JSON over data lines.
        var legacy = Exchange(true, "text/event-stream", First + Last +
            "data: {\"choices\":[],\"usage\":{\"prompt_tokens\":8,\"completion_tokens\":2}}\n\n");
        Check(legacy.Answer is { Content: "江面", FinishReason: "length", PromptTokens: 8, CompletionTokens: 2 }
            && legacy.Deltas is ["江", "面"], "Consecutive Chat records or final usage were lost.");
        var split = Exchange(true, "text/event-stream",
            ": heartbeat\n\nevent: message\r\ndata: {\"choices\":\r\ndata: [{\"delta\":{\"content\":\"北\"}}]}\r\n\r\n" + Done);
        Check(split.Answer?.Content == "北" && split.Deltas is ["北"], "Multiline data or a Chat [DONE] was lost.");
        OpenEndedChatAsync().GetAwaiter().GetResult();
    }

    private static async Task OpenEndedChatAsync()
    {
        using var listener = Listen();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var root = Directory.CreateTempSubdirectory("local-ai-open-stream-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var profile = store.Save(Address(listener), "shared", KeyA);
            var visible = new List<string>();
            var call = ChatApiClient.CompleteAsync(store.Open(profile), [new("user", "C")], true,
                Deadline, visible.Add, limit.Token);
            using var peer = await Receive(listener, call, "Authorization", KeyA,
                """{"model":"shared","stream":true,"messages":[{"role":"user","content":"C"}]}""", limit.Token);
            // A safe prefix of the key at the end of normal prose is held until [DONE].
            // The peer sends neither the terminating zero chunk nor a FIN before the assertion.
            const string answer = "data: {\"choices\":[{\"delta\":{\"content\":\"江syn\"}}]}\n\n";
            await OpenEvents(peer, answer + Done + First, limit.Token);
            var reply = await call.WaitAsync(TimeSpan.FromSeconds(4), limit.Token);
            Check(reply.Content == "江syn" && string.Concat(visible) == reply.Content && !listener.Pending(),
                "Open-ended Chat did not finish exactly once at [DONE].");
        }
        finally { limit.Cancel(); root.Delete(recursive: true); }
    }

    public static void RejectBadFrames()
    {
        foreach (var body in new[]
        {
            First + "event: error\ndata: {\"message\":\"private-service-error\"}\n\n",
            First + "data: {\"error\":{\"message\":\"private-service-error\"}}\n\n",
            First + "data: {\"choices\":[{\"delta\":{\"content\":\"private-service-error\",\"tool_calls\":[{}]}}]}\n\n",
            First + "data: {\"choices\":[{\"delta\":{\"content\":\"private-service-error\"}},{\"index\":1,\"delta\":{}}]}\n\n",
            First + "data: {\"choices\":[{\"delta\":{\"content\":\"private-service-error\"},\"finish_reason\":\"tool_calls\"}]}\n\n",
            First + "data: {\"choices\":[{\"delta\":{\"content\":\"synthetic-wire-\"}}]}\n" +
                "data: {\"choices\":[{\"delta\":{\"content\":\"alpha-109\"}}]}\n",
            First + Last + Last,
            First + Last + First,
            First + Done,
            First + Done + First
        })
        {
            var rejected = Exchange(true, "text/event-stream", body + Done, ChatApiProtocol.XApiKeyChat, "x-api-key");
            Check(rejected.Error is ChatApiRequestException && string.Concat(rejected.Deltas) is "江" or "江面",
                "An invalid event was accepted or its private text was displayed.");
        }
        var json = Exchange(false, "application/json",
            """{"choices":[{"message":{"content":"private-service-error","function_call":{"name":"call"}}}]}""");
        Check(json.Error is ChatApiRequestException && json.Deltas.Count == 0, "Function output became a text reply.");
    }

    public static void IndependentRequests() => InterleaveAsync().GetAwaiter().GetResult();

    private static async Task InterleaveAsync()
    {
        using var a = Listen();
        using var b = Listen();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        using var stopA = CancellationTokenSource.CreateLinkedTokenSource(limit.Token);
        var root = Directory.CreateTempSubdirectory("local-ai-channels-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var a1 = store.SaveModel(null, false, "A", ChatApiProtocol.OpenAIChat, Address(a), "shared", KeyA, new());
            var a2 = store.SaveModel(a1, true, "A", ChatApiProtocol.OpenAIChat, Address(a), "other", "", new(23));
            var b1 = store.SaveModel(null, false, "B", ChatApiProtocol.XApiKeyChat, Address(b), "shared", KeyB, new(17));
            var seenA = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
            var jobA = ChatApiClient.CompleteAsync(store.Open(a1), [new("user", "A1")], true, Deadline,
                t => seenA.TrySetResult(t), stopA.Token);
            using var peerA = await Receive(a, jobA, "Authorization", KeyA,
                """{"model":"shared","stream":true,"messages":[{"role":"user","content":"A1"}]}""", limit.Token);
            await OpenEvents(peerA, First + "\n", limit.Token);
            Check(await seenA.Task.WaitAsync(Deadline, limit.Token) == "江", "A did not deliver the initial partial.");

            var seenB = new List<string>();
            var jobB = ChatApiClient.CompleteAsync(store.Open(b1), [new("user", "B1")], true, Deadline, seenB.Add, limit.Token);
            using var peerB = await Receive(b, jobB, "x-api-key", KeyB,
                """{"model":"shared","stream":true,"max_tokens":17,"messages":[{"role":"user","content":"B1"}]}""", limit.Token);
            stopA.Cancel();
            try { await jobA.WaitAsync(TimeSpan.FromSeconds(3), limit.Token); throw new InvalidOperationException("A did not cancel."); }
            catch (OperationCanceledException) when (!limit.IsCancellationRequested) { }
            const string usage = "data: {\"choices\":[],\"usage\":{\"prompt_tokens\":4,\"completion_tokens\":1}}\n\n";
            await OpenEvents(peerB, Last + "\n" + usage + Done, limit.Token);
            var reply = await jobB.WaitAsync(TimeSpan.FromSeconds(4), limit.Token);
            Check(reply is { Content: "面", FinishReason: "length", PromptTokens: 4, CompletionTokens: 1 } && seenB is ["面"],
                "Cancelling A changed B, or B stopped before its final usage and [DONE].");

            var jobA2 = ChatApiClient.CompleteAsync(store.Open(a2), [new("user", "A2")], false, Deadline, null, limit.Token);
            using var peerA2 = await Receive(a, jobA2, "Authorization", KeyA,
                """{"model":"other","stream":false,"max_completion_tokens":23,"messages":[{"role":"user","content":"A2"}]}""", limit.Token);
            await Respond(peerA2, "application/json", Json, limit.Token);
            Check((await jobA2).Content == "江面" && !a.Pending() && !b.Pending(), "A sibling model failed or a request retried.");
        }
        finally { limit.Cancel(); root.Delete(recursive: true); }
    }

    private sealed record Result(ChatCompletionResult? Answer, ChatApiRequestException? Error, List<string> Deltas);

    private static Result Exchange(bool stream, string media, string body,
        ChatApiProtocol protocol = ChatApiProtocol.ChatCompletions, string header = "Authorization",
        ChatApiOptions? options = null, string extra = "")
        => ExchangeAsync(stream, media, body, protocol, header, options ?? new(), extra).GetAwaiter().GetResult();

    private static async Task<Result> ExchangeAsync(bool stream, string media, string body,
        ChatApiProtocol protocol, string header, ChatApiOptions options, string extra)
    {
        using var listener = Listen();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var root = Directory.CreateTempSubdirectory("local-ai-chat-wire-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var profile = store.SaveModel(null, false, "fixture", protocol, Address(listener), "shared", KeyA, options);
            var deltas = new List<string>();
            ChatMessage[] messages = [new("user", "旧问") { TurnId = Hidden }, new("assistant", "旧答"), new("user", "北岸？")];
            var call = ChatApiClient.CompleteAsync(store.Open(profile), messages, stream, Deadline, deltas.Add, limit.Token);
            var expected = $$"""{"model":"shared","messages":{{Question}},"stream":{{(stream ? "true" : "false")}}{{extra}}}""";
            using var peer = await Receive(listener, call, header, KeyA, expected, limit.Token);
            await Respond(peer, media, body, limit.Token);
            Result result;
            try { result = new(await call, null, deltas); }
            catch (ChatApiRequestException error)
            {
                Check(!error.EnglishMessage.Contains("timed out", StringComparison.OrdinalIgnoreCase)
                    && !new[] { KeyA, KeyB, Hidden }.Any(secret => error.ToString().Contains(secret)
                        || error.EnglishMessage.Contains(secret)), "Unsafe or timed-out service failure.");
                result = new(null, error, deltas);
            }
            Check(!listener.Pending(), "Unexpected duplicate connection.");
            return result;
        }
        finally { limit.Cancel(); root.Delete(recursive: true); }
    }

    private static TcpListener Listen()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        return listener;
    }

    private static string Address(TcpListener server) => $"http://127.0.0.1:{((IPEndPoint)server.LocalEndpoint).Port}/openai/v1/chat/completions";

    private static async Task<TcpClient> Receive(TcpListener server, Task<ChatCompletionResult> call, string auth,
        string key, string expected, CancellationToken token)
    {
        var incoming = server.AcceptTcpClientAsync(token).AsTask();
        if (await Task.WhenAny(incoming, call) == call)
        {
            await call;
            throw new InvalidOperationException("No request reached the expected server.");
        }
        var peer = await incoming;
        try
        {
            using var reader = new StreamReader(peer.GetStream(), Encoding.Latin1, false, 1024, leaveOpen: true);
            async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
            Check((await Line()).StartsWith("POST /openai/v1/chat/completions HTTP/"), "Incorrect Chat route.");
            var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            while (await Line() is { Length: > 0 } text)
            {
                var pair = text.Split(':', 2);
                Check(pair.Length == 2 && headers.TryAdd(pair[0], pair[1].Trim()), "Malformed or duplicated header.");
            }
            Check(headers.GetValueOrDefault(auth) == (auth == "Authorization" ? "Bearer " : "") + key,
                "Incorrect Chat authentication.");
            foreach (var (name, value) in headers)
            {
                if (name.Equals(auth, StringComparison.OrdinalIgnoreCase)) continue;
                Check(!value.Contains(KeyA) && !value.Contains(KeyB) &&
                    name.ToLowerInvariant() is not ("authorization" or "proxy-authorization" or "api-key" or "x-api-key" or "x-goog-api-key" or "cookie"),
                    "Unexpected credential or cross-request state.");
            }
            Check(headers["Content-Type"].Split(';')[0].Trim().Equals("application/json", StringComparison.OrdinalIgnoreCase),
                "Expected a JSON request.");
            var body = new StringBuilder();
            async Task ReadBody(int size)
            {
                Check(size > 0 && size <= 16384 - body.Length, "Unexpected fixture length.");
                var chars = new char[size];
                Check(await reader.ReadBlockAsync(chars.AsMemory(), token) == size, "Request body was truncated.");
                body.Append(chars);
            }
            if (headers.TryGetValue("Content-Length", out var count))
                await ReadBody(int.Parse(count, CultureInfo.InvariantCulture));
            else
            {
                Check(headers["Transfer-Encoding"].Equals("chunked", StringComparison.OrdinalIgnoreCase), "Unexpected request framing.");
                while (true)
                {
                    var size = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                    if (size == 0) break;
                    await ReadBody(size);
                    Check((await Line()).Length == 0, "Invalid chunk terminator.");
                }
                Check((await Line()).Length == 0, "Unexpected request trailers.");
            }
            using var actual = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
            using var wanted = JsonDocument.Parse(expected);
            Check(JsonElement.DeepEquals(actual.RootElement, wanted.RootElement), "Unexpected model, messages or generation options.");
            return peer;
        }
        catch { peer.Dispose(); throw; }
    }

    private static async Task OpenEvents(TcpClient peer, string body, CancellationToken token)
    {
        const string headers = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\nTransfer-Encoding: chunked\r\nConnection: keep-alive\r\n\r\n";
        var chunk = $"{Encoding.UTF8.GetByteCount(body):X}\r\n{body}\r\n";
        await peer.GetStream().WriteAsync(Encoding.UTF8.GetBytes(headers + chunk), token);
    }

    private static async Task Respond(TcpClient peer, string media, string body, CancellationToken token)
    {
        var content = Encoding.UTF8.GetBytes(body);
        var headers = $"HTTP/1.1 200 OK\r\nContent-Type: {media}; charset=utf-8\r\nContent-Length: {content.Length}\r\nConnection: close\r\n\r\n";
        await peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes(headers), token);
        await peer.GetStream().WriteAsync(content, token);
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
