using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static class ResponsesAdapterTests
{
    private const string Key = "fixture-responses-secret";
    private const string OtherKey = "fixture-other-secret";
    private const string Private = "fixture-private-detail";
    private const string Message = """
        {"type":"message","role":"assistant","status":"completed","content":[{"type":"output_text","text":"青"}]}
        """;
    private const string Delta = """
        {"type":"response.output_text.delta","output_index":0,"content_index":0,"delta":"青"}
        """;
    private const string Completed = """
        {"type":"response.completed","response":{"status":"completed","output":[
            {"type":"message","role":"assistant","content":[{"type":"output_text","text":"青"}]}]}}
        """;

    public static void JsonHistoryAndOptions()
    {
        var result = Exchange(false, """
            {"object":"response","status":"completed","error":null,"output":[
              {"type":"reasoning","summary":[{"type":"summary_text","text":"fixture-private-detail"}]},
              {"type":"message","role":"assistant","status":"completed","content":[
                {"type":"output_text","text":"青","annotations":[]},{"type":"output_text","text":"石\n"}]},
              {"type":"message","role":"assistant","content":[{"type":"output_text","text":"桥"}]}],
             "usage":{"input_tokens":32,"output_tokens":9,"output_tokens_details":{"reasoning_tokens":5},"total_tokens":41}}
            """, new(128, 0, false));
        Check(result.Success() is { Content: "青石\n桥", FinishReason: "stop", PromptTokens: 32,
            CompletionTokens: 9, ReasoningChars: 0 } && result.Deltas.Count == 0,
            "Responses JSON lost part order, line breaks or usage, or displayed reasoning.");
    }

    public static void SameModelDifferentServices()
    {
        using var relay = new Relay();
        var a = relay.Add(First, new());
        var sibling = new Target("relay", "second-model", Key, "西岸");
        var second = relay.Add(sibling, new(), a);
        var b = new Target("other", "shared-model", OtherKey, "南岸");
        var other = relay.Add(b, new());
        foreach (var (selected, expected, foreign, answer) in new[]
        {
            (a, First, other, "北门"), (second, sibling, a, "西门"), (other, b, a, "南门"), (a, First, other, "北桥")
        })
        {
            var reply = Data(Completed.Replace("青", answer));
            var result = ExchangeAsync(relay, selected, expected, foreign.ScopeId, true, reply, new(), null, false)
                .GetAwaiter().GetResult();
            var response = result.Success();
            Check(response.FinishReason == "stop" && response.Content == answer && result.Deltas is [var preview] && preview == answer,
                "A prior request changed the selected Responses destination.");
        }
    }

    public static void StreamDeltas()
    {
        const string first = """
            {"type":"response.output_text.delta","item_id":"msg_1","output_index":1,"content_index":0,"delta":"青"}
            """;
        var result = Exchange(true,
            ": keep-alive\r\n\r\n" +
            Data("""{"type":"response.created","response":{"status":"in_progress","error":null,"output":[]}}""") +
            Data("""{"type":"response.reasoning_summary_text.delta","delta":"fixture-private-detail"}""") +
            Data("""{"type":"response.output_item.done","item":{"type":"reasoning","summary":[]}}""") +
            Data("""{"type":"response.output_item.added","item":{"type":"message","role":"assistant","status":"in_progress","content":[]}}""") +
            "event: response.output_text.delta\n" + Data(first),
            new(Temperature: 0.25, Stream: true),
            tail: Data(first) +
                Data("""{"type":"response.output_text.delta","output_index":1,"content_index":0,"delta":"石桥"}""") +
                Data("""{"type":"response.output_text.done","text":"青青石桥"}""") +
                Data("""{"type":"response.content_part.done","part":{"type":"output_text","text":"青青石桥"}}""") +
                Data("""{"type":"response.output_item.done","item":{"type":"message","role":"assistant","content":[{"type":"output_text","text":"青青石桥"}]}}""") +
                "event: response.completed\n" + Data("""
                    {"type":"response.completed","response":{"status":"completed","error":null,"output":[
                      {"type":"reasoning","content":[{"type":"reasoning_text","text":"fixture-private-detail"}]},
                      {"type":"message","role":"assistant","content":[{"type":"output_text","text":"青青石桥"}]}],
                      "usage":{"input_tokens":14,"output_tokens":8}}}
                    """));
        Check(result.Deltas is ["青", "青", "石桥"] && result.Success() is
            { Content: "青青石桥", FinishReason: "stop", PromptTokens: 14, CompletionTokens: 8, ReasoningChars: 0 },
            "Repeated live tokens were lost or a snapshot or reasoning was appended.");
    }

    public static void StreamFallbacks()
    {
        var finalWithTail = Completed.Replace("青", "青石桥", StringComparison.Ordinal);
        var repaired = Exchange(true, Data(Delta) + Data(finalWithTail));
        Check(repaired.Success().Content == "青石桥" && repaired.Deltas is ["青", "石桥"],
            "A terminal snapshot lost text after the last live token.");
        Exchange(true, Data(Delta) + Data(Completed.Replace("青", "石桥", StringComparison.Ordinal))).Reject("青");
        Exchange(true, Data(Delta) + Data(Completed.Replace("青", "青fixture-responses-secret", StringComparison.Ordinal)))
            .Reject("青");
        const string created = """{"type":"response.created","response":{"id":"r-A","status":"in_progress"}}""";
        var identified = Completed.Replace("\"status\"", "\"id\":\"r-A\",\"status\"", StringComparison.Ordinal);
        var first = Delta.Replace("\"delta\":", "\"item_id\":\"m-A\",\"delta\":", StringComparison.Ordinal);
        var last = identified.Replace("\"role\":", "\"id\":\"m-A\",\"role\":", StringComparison.Ordinal);
        Check(Exchange(true, Data(created) + Data(first) + Data(last)).Success().Content == "青",
            "Matching response and output identifiers were rejected.");
        Exchange(true, Data(created) + Data(first) + Data(last.Replace("r-A", "r-B", StringComparison.Ordinal))).Reject("青");
        Exchange(true, Data(created) + Data(first) + Data(last.Replace("m-A", "m-B", StringComparison.Ordinal))).Reject("青");
        var finalOnly = Exchange(true, Data(Completed));
        Check(finalOnly.Success() is { Content: "青", FinishReason: "stop" } && finalOnly.Deltas is ["青"],
            "A stream without deltas lost its final snapshot.");
        var usageOnly = Exchange(true, Data(Delta) + Data("""
            {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":12,"output_tokens":1}}}
            """));
        Check(usageOnly.Success() is { Content: "青", FinishReason: "stop", PromptTokens: 12, CompletionTokens: 1 },
            "A terminal event without a repeated output array lost earlier text or usage.");
        var whole = Exchange(true, """{"status":"completed","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"整包"}]}]}""",
            json: true);
        Check(whole.Success() is { Content: "整包", FinishReason: "stop" },
            "A JSON reply to a streaming request was interpreted as an SSE event.");
    }

    public static void OutputLimit()
    {
        const string partial = """
            {"status":"incomplete","incomplete_details":{"reason":"max_output_tokens"},"output":[
              {"type":"message","status":"incomplete","role":"assistant","content":[{"type":"output_text","text":"青"}]}],
             "usage":{"input_tokens":11,"output_tokens":96}}
            """;
        var whole = Exchange(false, partial, new(MaxTokens: 96));
        var stream = Exchange(true, Data(Delta) + Data("{\"type\":\"response.incomplete\",\"response\":" + partial + "}"));
        foreach (var result in new[] { whole, stream })
            Check(result.Success() is { Content: "青", FinishReason: "length", PromptTokens: 11, CompletionTokens: 96 },
                "The partial answer or the output limit was lost.");
        Check(stream.Deltas is ["青"], "The incomplete snapshot repeated the partial answer.");
    }

    public static void RejectInvalidOutput()
    {
        foreach (var item in new[]
        {
            """{"type":"message","role":"assistant","content":[{"type":"refusal","refusal":"fixture-private-detail"}]}""",
            """{"type":"function_call","name":"fixture-private-detail","arguments":"{}"}""",
            """{"type":"message","role":"user","content":[{"type":"output_text","text":"fixture-private-detail"}]}""",
            """{"type":"message","role":"assistant","content":[{"type":"output_text","text":123}]}"""
        })
        {
            var output = "{\"status\":\"completed\",\"output\":[" + Message + "," + item + "]}";
            Exchange(false, output).Reject();
            Exchange(true, Data(Delta) + Data("{\"type\":\"response.completed\",\"response\":" + output + "}")).Reject("青");
        }
        Exchange(false, """
            {"status":"completed","output":[{"type":"reasoning","summary":[{"type":"summary_text","text":"fixture-private-detail"}]}]}
            """).Reject();
        foreach (var invalid in new[]
        {
            """{"status":"failed","error":{"message":"fixture-private-detail"}}""",
            """{"status":"completed","error":{"message":"fixture-responses-secret"}}""",
            """{"status":"incomplete","incomplete_details":{"reason":"content_filter"}}""",
            """{"status":"incomplete","incomplete_details":null}""",
            """{"status":"in_progress"}"""
        })
        {
            var response = JsonNode.Parse(invalid)!.AsObject();
            response["output"] = new JsonArray(JsonNode.Parse(Message));
            Exchange(false, response.ToJsonString()).Reject();
        }
    }

    public static void RejectBrokenStreams()
    {
        var visible = Data(Delta);
        var end = Data(Completed);
        foreach (var suffix in new[]
        {
            "", Data("[DONE]"), Data("""{"type":"response.output_text.done","text":"青"}"""),
            end + end, end + visible,
            Data("""{"type":"response.completed","response":{"status":"failed"}}"""),
            Data("""{"type":"response.incomplete","response":{"status":"incomplete","incomplete_details":{"reason":"content_filter"}}}""")
        })
            Exchange(true, visible + suffix).Reject("青");

        foreach (var error in new[]
        {
            """{"type":"error","message":"fixture-private-detail"}""",
            """{"type":"response.failed","response":{"status":"failed","error":{"message":"fixture-private-detail"}}}""",
            """{"type":"response.created","response":{"status":"in_progress","error":{"message":"fixture-private-detail"}}}""",
            """{"type":"response.refusal.delta","delta":"fixture-private-detail"}""",
            """{"type":"response.content_part.added","part":{"type":"refusal","refusal":"fixture-private-detail"}}""",
            """{"type":"response.output_item.added","item":{"type":"function_call","name":"fixture-private-detail"}}""",
            """{"type":"response.function_call_arguments.delta","delta":"fixture-private-detail"}""",
            """{"type":"response.output_text.delta","delta":false}"""
        })
            Exchange(true, visible + Data(error) + end).Reject("青");
    }

    public static void RejectSecretEcho()
    {
        Exchange(true, Data(Delta) +
            Data("""{"type":"response.output_text.delta","delta":"fixture-responses-"}""") +
            Data("""{"type":"response.output_text.delta","delta":"secret"}""") + Data(Completed)).Reject("青");
        Exchange(true, Data("""
            {"type":"response.completed","response":{"status":"completed","output":[
              {"type":"message","role":"assistant","content":[{"type":"output_text","text":"fixture-responses-secret"}]}]}}
            """)).Reject();
    }

    private static string Data(string json) => "data: " + json.Replace("\r", "").Replace("\n", "") + "\n\n";

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private sealed record Outcome(ChatCompletionResult? Answer, ChatApiRequestException? Error, List<string> Deltas)
    {
        internal ChatCompletionResult Success() => Answer ?? throw new InvalidOperationException("Expected a Responses reply.", Error);

        internal void Reject(params string[] expected)
        {
            var error = Error ?? throw new InvalidOperationException("Unexpected success for an invalid Responses reply.");
            var detail = error.ToString() + error.EnglishMessage;
            Check(error.StatusCode is null && !detail.Contains(Key) && !detail.Contains(OtherKey) && !detail.Contains(Private) &&
                !detail.Contains("timed out", StringComparison.OrdinalIgnoreCase) &&
                !detail.Contains("connection failed", StringComparison.OrdinalIgnoreCase),
                "An unrelated transport error or unsafe service detail reached the caller.");
            Check(Deltas.SequenceEqual(expected), "Unexpected preview text before an invalid reply was rejected.");
        }
    }

    private sealed class Target(string prefix, string model, string key, string lastAnswer)
    {
        internal string Prefix => prefix;
        internal string Model => model;
        internal string Credential => key;
        internal string LastAnswer => lastAnswer;
    }

    private static readonly Target First = new("relay", "shared-model", Key, "北岸\n渡口");

    private sealed class Relay : IDisposable
    {
        private readonly DirectoryInfo _root = Directory.CreateTempSubdirectory("local-ai-responses-");
        internal readonly TcpListener Listener = new(IPAddress.Loopback, 0);
        internal readonly ChatApiStore Store;

        internal Relay()
        {
            Store = new ChatApiStore(_root.FullName);
            Listener.Start();
        }

        internal ChatApiProfile Add(Target target, ChatApiOptions options, ChatApiProfile? sibling = null)
        {
            var address = $"http://127.0.0.1:{((IPEndPoint)Listener.LocalEndpoint).Port}/{target.Prefix}/v1/";
            return Store.SaveModel(sibling, sibling is not null, target.Prefix, ChatApiProtocol.Responses,
                address, target.Model, sibling is null ? target.Credential : "", options);
        }

        public void Dispose()
        {
            Listener.Stop();
            _root.Delete(recursive: true);
        }
    }

    private static Outcome Exchange(bool stream, string body, ChatApiOptions? options = null, string? tail = null, bool json = false)
    {
        using var relay = new Relay();
        options ??= new();
        return ExchangeAsync(relay, relay.Add(First, options), First, "B", stream, body, options, tail, json)
            .GetAwaiter().GetResult();
    }

    private static async Task<Outcome> ExchangeAsync(Relay relay, ChatApiProfile profile, Target expected, string foreignScope,
        bool stream, string body, ChatApiOptions options, string? tail, bool json)
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var token = limit.Token;
        try
        {
            var scope = profile.ScopeId;
            var messages = ChatApiHistory.Build([
                new("user", "旧问") { TurnId = "1", ApiScopeId = scope },
                new("assistant", "旧答") { TurnId = "1", ApiScopeId = scope },
                new("user", "其他范围") { TurnId = "2", ApiScopeId = foreignScope },
                new("assistant", Private) { TurnId = "2", ApiScopeId = foreignScope },
                new("user", "从哪走？") { TurnId = "3", ApiScopeId = scope },
                new("assistant", expected.LastAnswer) { TurnId = "3", ApiScopeId = scope }
            ], scope, "下一站？", 6);
            var deltas = new List<string>();
            var first = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var call = ChatApiClient.CompleteAsync(relay.Store.Open(profile), messages, stream, TimeSpan.FromSeconds(10),
                text => { deltas.Add(text); if (text == "青") first.TrySetResult(); }, token);
            var incoming = relay.Listener.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(incoming, call) == call)
            {
                await call;
                throw new InvalidOperationException("The client bypassed the Responses listener.");
            }
            using var peer = await incoming;
            using var socket = peer.GetStream();
            await CheckRequestAsync(socket, expected, stream, options, token);
            var media = stream && !json ? "text/event-stream" : "application/json";
            var length = Encoding.UTF8.GetByteCount(body + tail);
            var headers = $"HTTP/1.1 200 OK\r\nContent-Type: {media}; charset=utf-8\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n";
            await socket.WriteAsync(Encoding.UTF8.GetBytes(headers + body), token);
            if (tail is not null)
            {
                // The client must publish the first delta while the completion event is still withheld.
                await first.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
                await socket.WriteAsync(Encoding.UTF8.GetBytes(tail), token);
            }
            socket.Close();
            try { return new(await call, null, deltas); }
            catch (ChatApiRequestException error) { return new(null, error, deltas); }
        }
        finally
        {
            limit.Cancel();
        }
    }

    private static async Task CheckRequestAsync(NetworkStream socket, Target target, bool stream, ChatApiOptions options, CancellationToken token)
    {
        // Latin-1 preserves one byte per character across header reads and HTTP chunk boundaries.
        using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        Check((await Line()).StartsWith($"POST /{target.Prefix}/v1/responses HTTP/", StringComparison.Ordinal),
            "The selected prefix or the Responses endpoint changed.");
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        while (await Line() is { Length: > 0 } header)
        {
            var fields = header.Split(':', 2);
            headers.Add(fields[0], fields[1].Trim());
        }
        Check(headers.GetValueOrDefault("Authorization") == "Bearer " + target.Credential &&
            !headers.ContainsKey("api-key") && !headers.ContainsKey("x-api-key") && !headers.ContainsKey("x-goog-api-key") &&
            !headers.Any(h => !h.Key.Equals("Authorization", StringComparison.OrdinalIgnoreCase) &&
                (h.Value.Contains(Key) || h.Value.Contains(OtherKey))),
            "Expected only the selected Responses Bearer credential.");
        Check(headers["Content-Type"].Split(';')[0].Trim().Equals("application/json", StringComparison.OrdinalIgnoreCase),
            "Expected a JSON request.");
        var payload = new StringBuilder();
        async Task Read(int size)
        {
            Check(size >= 0 && size <= 16384 - payload.Length, "Unexpected request length.");
            var buffer = new char[size];
            Check(await reader.ReadBlockAsync(buffer.AsMemory(), token) == size, "Truncated request.");
            payload.Append(buffer);
        }
        if (headers.TryGetValue("Content-Length", out var length))
            await Read(int.Parse(length, CultureInfo.InvariantCulture));
        else
        {
            Check(headers["Transfer-Encoding"].Equals("chunked", StringComparison.OrdinalIgnoreCase), "Unknown request framing.");
            while (true)
            {
                var size = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                if (size == 0) break;
                await Read(size);
                Check(await Line() == "", "Invalid HTTP chunk.");
            }
            Check(await Line() == "", "Unexpected trailers.");
        }
        var actual = JsonNode.Parse(Encoding.Latin1.GetBytes(payload.ToString()));
        var expected = JsonNode.Parse("""
            {"store":false,"input":[
              {"role":"user","content":"从哪走？"},{"role":"assistant"},{"role":"user","content":"下一站？"}]}
            """)!.AsObject();
        expected["model"] = target.Model;
        expected["input"]![1]!["content"] = target.LastAnswer;
        expected["stream"] = stream;
        if (options.MaxTokens is int maximum) expected["max_output_tokens"] = maximum;
        if (options.Temperature is double temperature) expected["temperature"] = temperature;
        Check(JsonNode.DeepEquals(expected, actual), "Incorrect Responses input, scope, parameters or extra private fields.");
    }
}
