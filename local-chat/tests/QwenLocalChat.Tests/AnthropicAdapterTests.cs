using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class AnthropicAdapterTests
{
    private const string Key = "fixture-anthropic-only";
    private const string OtherKey = "fixture-anthropic-other";
    private const string Private = "fixture-private-detail";
    private enum Response { AsRequested, Json, Unauthorized }
    private const string Message = """
        {"id":"msg_a","type":"message","role":"assistant","model":"fixture-claude",
         "content":[{"type":"thinking","thinking":"fixture-private-detail","signature":"sig"},
                    {"type":"text","text":"雨"},{"type":"redacted_thinking","data":"opaque"},
                    {"type":"text","text":"过天晴"}],
         "stop_reason":"max_tokens","stop_sequence":null,"usage":{"input_tokens":23,"output_tokens":7}}
        """;

    public static void JsonRequest()
    {
        var json = Exchange(Message, stream: false);
        Check(json.Success() is { Content: "雨过天晴", FinishReason: "length", PromptTokens: 23, CompletionTokens: 7 }
            && json.Preview == "", "Expected only visible text, a length limit and native message usage.");

        var fallback = Exchange(Message.Replace("max_tokens", "stop_sequence")
            .Replace("\"stop_sequence\":null", "\"stop_sequence\":\"END\""), response: Response.Json);
        Check(fallback.Success() is { Content: "雨过天晴", FinishReason: "stop" },
            "A complete JSON message returned for a streaming request lost its stop sequence or text.");
    }

    public static void AuthenticationFailure()
    {
        Exchange("""{"type":"error","error":{"type":"authentication_error","message":"fixture-private-detail: fixture-anthropic-only"}}""",
            response: Response.Unauthorized).Rejected("HTTP 401", status: 401);
    }

    public static void ToolInputRejectedBeforeSend()
    {
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        var root = Directory.CreateTempSubdirectory("local-ai-anthropic-");
        try
        {
            var connection = OpenConnection(root, server.LocalEndpoint.ToString()!, custom: false);
            ChatMessage[] messages = [new("user", "问题"), new("tool", Private)];
            ChatApiClient.CompleteAsync(connection, messages, false, TimeSpan.FromSeconds(3), null, CancellationToken.None)
                .GetAwaiter().GetResult();
            throw new InvalidOperationException("A tool result was accepted for a text-only connection.");
        }
        catch (ChatApiRequestException error)
        {
            Check(!server.Pending(), "The client opened a connection before rejecting tool input.");
            new Outcome(null, error, "", false).Rejected("outgoing tool");
        }
        finally
        {
            root.Delete(recursive: true);
        }
    }

    public static void InvalidJsonReplies()
    {
        foreach (var reason in new[] { "tool_use", "pause_turn", "refusal", "unexpected" })
            Exchange(Message.Replace("max_tokens", reason), stream: false).Rejected(reason);
        const string visible = """{"type":"text","text":"雨"}""";
        foreach (var (name, invalid) in new[]
        {
            ("mixed tool and text", Message.Replace(visible, """{"type":"tool_use","id":"tool_1","name":"test","input":{}}""")),
            ("numeric text", Message.Replace(visible, """{"type":"text","text":42}""")),
            ("wrong role", Message.Replace("assistant", "user")),
            ("no stop reason", Message.Replace("stop_reason", "other")),
            ("error in message", Message.Replace("\"role\":", "\"error\":{},\"role\":")),
            ("duplicate block type", Message.Replace(visible, """{"type":"tool_use","type":"text","text":"雨"}""")),
            ("API error", """{"type":"error","error":{"type":"api_error","message":"fixture-private-detail"}}"""),
            ("no visible text", """{"type":"message","role":"assistant","content":[{"type":"thinking","thinking":"fixture-private-detail"}],"stop_reason":"end_turn"}""")
        })
            Exchange(invalid, stream: false).Rejected(name);
    }

    private static readonly string Begin = Event("""{"type":"message_start","message":{"id":"msg_a","type":"message","role":"assistant","content":[],"stop_reason":null,"usage":{"input_tokens":19,"output_tokens":1}}}""");
    private static readonly string Open = Event("""{"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}""");
    private static readonly string Word = Event("""{"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"青"}}""");
    private static readonly string Close = Event("""{"type":"content_block_stop","index":0}""");
    private static readonly string Finish = Event("""{"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},"usage":{"output_tokens":8}}""");
    private static readonly string End = Event("""{"type":"message_stop"}""");
    private static readonly string Ping = Event("""{"type":"ping"}""");

    public static void ContextLimit()
    {
        const string reason = "model_context_window_exceeded";
        var json = Exchange(Message.Replace("max_tokens", reason), stream: false);
        Check(json.Success() is { Content: "雨过天晴", FinishReason: reason, PromptTokens: 23, CompletionTokens: 7 },
            "Claude's context limit is a partial result, not a protocol failure or an output cap.");

        var incoming = Begin + Open + Word + Close + Finish.Replace("end_turn", reason);
        var streamed = Exchange(incoming + End);
        Check(streamed.Success() is { Content: "青", FinishReason: reason, PromptTokens: 19, CompletionTokens: 8 }
            && streamed.Preview == "青", "The complete event sequence must retain exactly the visible text and final usage.");
        var dropped = Exchange(incoming);
        dropped.Rejected("missing message_stop after a context limit", "青");
        Check(dropped.Error is { IsTransportInterruption: true } && dropped.Preview == "青"
            && dropped.ContextFull && streamed.ContextFull,
            "Losing the final event cannot make a full context safe to continue or count as a received reply.");
        Check(!Exchange(Begin + Open + Word + Close + Finish).ContextFull
            && !Exchange(incoming.Replace(reason, "max_tokens")).ContextFull,
            "An ordinary disconnect and an output cap must still allow explicit continuation.");

        var full = Finish.Replace("end_turn", reason);
        var empty = Exchange(Begin + Open + Close + full + End);
        var noBlock = Exchange(Begin + full);
        var emptyJson = Exchange("""{"type":"message","role":"assistant","content":[],"stop_reason":"model_context_window_exceeded"}""", stream: false);
        Console.WriteLine($"EMPTY context signal: closed block={empty.ContextFull} no block before EOF={noBlock.ContextFull} JSON={emptyJson.ContextFull}");
        empty.Rejected("empty text block at context limit");
        noBlock.Rejected("no content block before context limit and EOF");
        emptyJson.Rejected("empty JSON message at context limit");
        Check(empty.ContextFull && noBlock.ContextFull && emptyJson.ContextFull
            && noBlock.Error is { IsTransportInterruption: true },
            "A context limit without text must reach the caller without accepting an empty answer.");

        var quoted = Exchange(Begin + Open + Word.Replace("青", reason) + Close + Finish + End);
        Check(quoted.Success() is { Content: reason, FinishReason: "stop" } && !quoted.ContextFull,
            "An answer explaining the stop code was cut off.");
        var wrongId = Exchange(Begin + full.Replace("\"delta\":", "\"message_id\":\"msg_b\",\"delta\":"));
        var error = Exchange(Begin + Event("""{"type":"error","error":{"type":"api_error","message":"model_context_window_exceeded"}}"""));
        wrongId.Rejected("limit for a different message");
        error.Rejected("stop code inside error text");
        Check(!wrongId.ContextFull && !error.ContextFull, "Foreign or unstructured data changed continuation eligibility.");
        Console.WriteLine($"PARTIAL before EOF={dropped.Preview} complete={streamed.Success().Content} quoted code={quoted.Success().FinishReason} foreign/error=ignored");

        var reply = ChatApiHistory.RecordReply(new ChatMessage("assistant", "青") { TurnId = "t" }, "a", reason);
        ChatMessage[] history = [new("user", "写下去") { TurnId = "t", ApiScopeId = "a" }, reply];
        Check(reply.ApiInterrupted && ChatApiHistory.Build(history, "a", "另一段", 4) is [{ Content: "另一段" }]
            && !ConversationExport.CanContinue(history, reason),
            "Do not silently reuse the cut-off text or suggest resending a full context.");
    }

    public static void StreamingReply()
    {
        var first = Begin + Ping + Open + Word;
        var tail = Word + Close +
            Event("""{"type":"content_block_start","index":1,"content_block":{"type":"thinking","thinking":""}}""") +
            Event("""{"type":"content_block_delta","index":1,"delta":{"type":"thinking_delta","thinking":"fixture-private-detail"}}""") +
            Event("""{"type":"content_block_delta","index":1,"delta":{"type":"signature_delta","signature":"opaque"}}""") +
            Event("""{"type":"content_block_stop","index":1}""") +
            Event("""{"type":"content_block_start","index":2,"content_block":{"type":"redacted_thinking","data":"opaque"}}""") +
            Event("""{"type":"content_block_stop","index":2}""") +
            Event("""{"type":"content_block_start","index":3,"content_block":{"type":"text","text":"石"}}""") +
            Event("""{"type":"content_block_delta","index":3,"delta":{"type":"text_delta","text":"桥"}}""") +
            Event("""{"type":"content_block_stop","index":3}""") + Finish + Ping + End;
        var reply = Exchange(first, custom: true, afterFirst: tail);
        Check(reply.Success() is { Content: "青青石桥", FinishReason: "stop", PromptTokens: 19, CompletionTokens: 8 }
            && reply.Preview == "青青石桥", "Stream output, visibility or cumulative usage was wrong.");

        var capped = Exchange(first + Close + Finish.Replace("end_turn", "max_tokens") + End + Ping);
        Check(capped.Success() is { Content: "青", FinishReason: "length" }, "The stream lost a valid token limit.");
        var usageOnly = Event("""{"type":"message_delta","delta":{},"usage":{"output_tokens":4}}""");
        var updated = Exchange(first + Close + usageOnly + Finish + End);
        Check(updated.Success() is { Content: "青", FinishReason: "stop", PromptTokens: 19, CompletionTokens: 8 },
            "An intermediate usage update was mistaken for completion or added twice.");
    }

    public static void TerminalEvents()
    {
        var block = Begin + Open + Word + Close;
        foreach (var (name, tail) in new[]
        {
            ("EOF after reason", Finish), ("missing reason", End), ("foreign sentinel", Finish + "data: [DONE]\n\n"),
            ("missing stop reason", Event("""{"type":"message_delta","delta":{}}""") + End),
            ("duplicate reason", Finish + Finish + End), ("duplicate stop", Finish + End + End),
            ("text before stop", Finish + Word + End), ("text after stop", Finish + End + Word),
            ("wrong terminal payload", Finish + Event("""{"type":"message_stop","delta":{"stop_reason":"tool_use"}}""")),
            ("text in stop", Finish + Event("""{"type":"message_stop","text":"fixture-private-detail"}""")),
            ("hidden error", Event("""{"type":"ping","error":{"type":"api_error"}}""") + Finish + End),
            ("mixed message delta", Event("""{"type":"message_delta","delta":{"stop_reason":"end_turn","type":"text_delta","text":"fixture-private-detail"}}""") + End),
            ("error type", "data: {\"type\":\"error\"}\n\n" + Finish + End),
            ("provider error", "data: {\"type\":\"error\",\"error\":{\"message\":\"fixture-private-detail\"}}\n\n" + Finish + End),
            ("SSE error", "event: error\ndata: {\"type\":\"ping\"}\n\n" + Finish + End)
        })
            Exchange(block + tail).Rejected(name, "青");
        foreach (var reason in new[] { "tool_use", "refusal", "pause_turn", "other" })
            Exchange(block + Finish.Replace("end_turn", reason) + End).Rejected(reason, "青");
    }

    public static void BlockIsolation()
    {
        var first = Begin + Open + Word;
        var tail = Close + Finish + End;
        var foreign = Word.Replace("青", Private);
        const string index = "\"index\":0";
        const string next = "\"index\":1";
        foreach (var (name, body) in new[]
        {
            ("no message", Open + Word + tail),
            ("foreign role", Begin.Replace("assistant", "user") + Open + Word + tail),
            ("ambiguous start", Begin.Replace("\"message\":", "\"message_id\":\"msg_b\",\"message\":") + Open + Word + tail),
            ("pre-filled start", Begin.Replace("[]", "[{\"type\":\"text\",\"text\":\"other\"}]") + Open + Word + tail),
            ("missing block", Begin + Word + tail)
        })
            Exchange(body).Rejected(name);

        foreach (var (name, body) in new[]
        {
            ("second message", first + Begin.Replace("msg_a", "msg_b") + tail),
            ("wrong message id", first + foreign.Replace(index, "\"message_id\":\"msg_b\"," + index) + tail),
            ("unclosed block", first + Finish + End),
            ("reopened block", first + Close + Open + foreign + tail),
            ("overlap", first + Open + tail),
            ("wrong delta index", first + foreign.Replace(index, next) + tail),
            ("wrong stop index", first + tail.Replace(index, next)),
            ("bad index type", first + foreign.Replace(index, "\"index\":\"0\"") + tail),
            ("ambiguous delta index", first + foreign.Replace(index, next + "," + index) + tail),
            ("unknown event", first + Event("""{"type":"foreign_message","text":"fixture-private-detail"}""") + tail),
            ("malformed delta", first + Event("""{"type":"content_block_delta","index":0,"delta":[]}""") + tail),
            ("misplaced thinking", first + Event("""{"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"fixture-private-detail"}}""") + tail),
            ("bad text", first + Event("""{"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":false}}""") + tail),
            ("malformed Unicode", first + Word.Replace("青", @"\uD800") + tail),
            ("tool input", first + Event("""{"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{}"}}""") + tail),
            ("tool block", first + Close + Event("""{"type":"content_block_start","index":1,"content_block":{"type":"tool_use","name":"test","id":"tool_1","input":{}}}""") +
                Event("""{"type":"content_block_stop","index":1}""") + Finish + End),
            ("visible delta in thinking", first + Close + Event("""{"type":"content_block_start","index":1,"content_block":{"type":"thinking","thinking":""}}""") +
                foreign.Replace(index, next) + Event("""{"type":"content_block_stop","index":1}""") + Finish + End)
        })
            Exchange(body).Rejected(name, "青");
    }

    public static void SplitKeyEcho()
    {
        var echo = Begin + Open + Word + Word.Replace("青", "fixture-anthropic-") +
            Word.Replace("青", "only") + Close + Finish + End;
        Exchange(echo).Rejected("split key echo", "青");
    }

    private static string Event(string json)
    {
        using var data = JsonDocument.Parse(json);
        return $"event: {data.RootElement.GetProperty("type").GetString()}\ndata: {json}\n\n";
    }

    private static void Check(bool ok, string description)
    {
        if (!ok) throw new InvalidOperationException(description);
    }

    private sealed record Outcome(ChatCompletionResult? Answer, ChatApiRequestException? Error, string Preview, bool ContextFull)
    {
        internal ChatCompletionResult Success() => Answer ?? throw new InvalidOperationException("Expected a Messages reply.", Error);

        internal void Rejected(string name, string allowed = "", int? status = null)
        {
            var error = Error ?? throw new InvalidOperationException($"Accepted invalid Anthropic response ({name}).");
            var details = error + "\n" + error.EnglishMessage;
            Check(error.StatusCode == status && !details.Contains("timed out", StringComparison.OrdinalIgnoreCase)
                && !details.Contains("connection failed", StringComparison.OrdinalIgnoreCase)
                && !details.Contains(Key, StringComparison.Ordinal) && !details.Contains(OtherKey, StringComparison.Ordinal)
                && !details.Contains(Private, StringComparison.Ordinal),
                $"Unexpected transport error or disclosure ({name}).");
            Check(allowed.StartsWith(Preview, StringComparison.Ordinal), $"Unsafe live preview ({name}).");
        }
    }

    private static Outcome Exchange(string body, bool stream = true, bool custom = false, string? afterFirst = null,
        Response response = Response.AsRequested)
        => ExchangeAsync(body, stream, custom, afterFirst, response).GetAwaiter().GetResult();

    private static ChatApiConnection OpenConnection(DirectoryInfo root, string authority, bool custom)
    {
        var store = new ChatApiStore(root.FullName);
        var url = "http://" + authority + (custom ? "/relay/v1/messages" : "/v1/");
        var profile = store.SaveModel(null, false, custom ? "B" : "A", ChatApiProtocol.Anthropic, url,
            "fixture-claude", custom ? OtherKey : Key, custom ? new ChatApiOptions(731, 0.25, true) : new ChatApiOptions());
        return store.Open(profile);
    }

    private static async Task<Outcome> ExchangeAsync(string body, bool stream, bool custom, string? afterFirst, Response response)
    {
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var token = limit.Token;
        var authority = server.LocalEndpoint.ToString()!;
        var root = Directory.CreateTempSubdirectory("local-ai-anthropic-");
        try
        {
            var connection = OpenConnection(root, authority, custom);
            ChatMessage[] messages =
            [
                new("user", "天色？") { TurnId = "private-turn", ApiScopeId = connection.Profile.ScopeId },
                new("assistant", "晴。"), new("user", custom ? "乙岸呢？" : "去哪？")
            ];
            var preview = new StringBuilder();
            var visible = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var contextFull = false;
            var call = ChatApiClient.CompleteAsync(connection, messages, stream, TimeSpan.FromSeconds(10),
                text => { preview.Append(text); visible.TrySetResult(); }, token, onContextFull: () => contextFull = true);
            var incoming = server.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(incoming, call) == call)
            {
                await call;
                throw new InvalidOperationException("The Messages request bypassed the loopback listener.");
            }
            using var peer = await incoming;
            using var socket = peer.GetStream();
            await CheckRequestAsync(socket, authority, stream, custom, token);
            var kind = stream && response == Response.AsRequested ? "text/event-stream" : "application/json";
            var status = response == Response.Unauthorized ? "401 Unauthorized" : "200 OK";
            var length = Encoding.UTF8.GetByteCount(body + afterFirst);
            var headers = $"HTTP/1.1 {status}\r\nContent-Type: {kind}; charset=utf-8\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n";
            await socket.WriteAsync(Encoding.UTF8.GetBytes(headers + body), token);
            if (afterFirst is not null)
            {
                // Hold back the rest until the public callback has delivered the first event.
                await visible.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
                Check(preview.ToString() == "青", "Expected a visible increment before message_stop.");
                await socket.WriteAsync(Encoding.UTF8.GetBytes(afterFirst), token);
            }
            Outcome result;
            try
            {
                var answer = await call.WaitAsync(token);
                result = new(answer, null, preview.ToString(), contextFull);
            }
            catch (ChatApiRequestException error)
            {
                result = new(null, error, preview.ToString(), contextFull);
            }
            Check(!server.Pending(), "A Messages exchange caused an unexpected second request.");
            return result;
        }
        finally
        {
            limit.Cancel();
            root.Delete(recursive: true);
        }
    }

    private static async Task CheckRequestAsync(NetworkStream socket, string authority, bool stream, bool custom, CancellationToken token)
    {
        // Latin-1 preserves the length of each byte on the wire, including UTF-8 payloads.
        using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        var path = custom ? "/relay/v1/messages" : "/v1/messages";
        Check((await Line()).StartsWith($"POST {path} HTTP/", StringComparison.Ordinal), "Wrong Anthropic request target.");
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        while (await Line() is { Length: > 0 } line)
        {
            var values = line.Split(':', 2);
            headers.Add(values[0], values[1].Trim());
        }
        Check(headers["Host"] == authority && headers["x-api-key"] == (custom ? OtherKey : Key)
            && headers["anthropic-version"] == "2023-06-01",
            "Expected the configured service, x-api-key and Messages API version.");
        Check(!headers.ContainsKey("Authorization") && !headers.ContainsKey("api-key") && !headers.ContainsKey("x-goog-api-key")
            && !headers.ContainsKey("Proxy-Authorization")
            && headers.Values.Count(value => value.Contains(Key, StringComparison.Ordinal)
                || value.Contains(OtherKey, StringComparison.Ordinal)) == 1, "Mixed authentication headers.");
        Check(headers["Content-Type"].Split(';')[0].Trim().Equals("application/json", StringComparison.OrdinalIgnoreCase),
            "A Messages request must be JSON.");

        var body = new StringBuilder();
        async Task Read(int count)
        {
            Check(count is >= 0 and <= 16384, "Invalid fixture request length.");
            var buffer = new char[count];
            Check(await reader.ReadBlockAsync(buffer.AsMemory(), token) == count, "Incomplete request body.");
            body.Append(buffer);
        }
        if (headers.TryGetValue("Content-Length", out var size))
            await Read(int.Parse(size, CultureInfo.InvariantCulture));
        else
        {
            Check(headers["Transfer-Encoding"].Equals("chunked", StringComparison.OrdinalIgnoreCase), "Unknown HTTP framing.");
            while (true)
            {
                var count = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                if (count == 0) break;
                await Read(count);
                Check(await Line() == "", "Invalid HTTP chunk delimiter.");
            }
            Check(await Line() == "", "Unexpected request trailers.");
        }
        var options = custom ? "\"max_tokens\":731,\"temperature\":0.25" : "\"max_tokens\":4096";
        using var expected = JsonDocument.Parse($$"""
            {"model":"fixture-claude",{{options}},"stream":{{(stream ? "true" : "false")}},"messages":[
              {"role":"user","content":"天色？"},{"role":"assistant","content":"晴。"},{"role":"user","content":"{{(custom ? "乙岸呢？" : "去哪？")}}"}]}
            """);
        using var actual = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
        Check(JsonElement.DeepEquals(expected.RootElement, actual.RootElement),
            "Unexpected Messages model, roles, content, stream, parameters or private fields.");
    }
}
