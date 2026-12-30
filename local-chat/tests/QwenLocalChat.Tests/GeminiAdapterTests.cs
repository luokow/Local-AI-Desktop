using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class GeminiAdapterTests
{
    private const string Key = "fixture-gemini-key";
    private const string Hidden = "fixture-private";
    private const string Partial = """{"candidates":[{"index":0,"content":{"role":"model","parts":[{"text":"东"}]}}]}""";
    private const string Complete = """{"candidates":[{"content":{"parts":[{"text":"东"}]},"finishReason":"STOP"}]}""";
    private const string Stop = """{"candidates":[{"finishReason":"STOP","index":0}]}""";

    private sealed class Target(string model, string key, string previous)
    {
        internal string Model => model;
        internal string ApiKey => key;
        internal string Previous => previous;
    }

    private static readonly Target Primary = new("gemini-2.5-flash", Key, "北岸。");

    public static void GenerateContent()
    {
        var result = Exchange("""
            {"candidates":[{"index":0,"content":{"role":"model","parts":[
                {"text":"南"},{"text":"fixture-private","thought":true},
                {"thought":false,"text":" 岸","thoughtSignature":"fixture-private"}]},
              "finishReason":"STOP","safetyRatings":[{"category":"HARM_CATEGORY_HARASSMENT","blocked":false}]}],
             "usageMetadata":{"promptTokenCount":21,"candidatesTokenCount":4,"thoughtsTokenCount":7,"totalTokenCount":32}}
            """);
        var answer = result.Success();
        Check(answer is { Content: "南 岸", FinishReason: "stop", PromptTokens: 21, CompletionTokens: 4 }
            && answer.ReasoningChars == Hidden.Length && result.Deltas.Count == 0,
            "The JSON answer lost visible parts, exposed hidden text, or used the wrong token counts.");
    }

    public static void StreamGenerateContent()
    {
        var result = Exchange(
            Event("""{"candidates":[{"content":{"parts":[{"thought":true,"text":"fixture-private"}]}}]}""") +
            Event(Partial), stream: true, options: new(MaxTokens: 512, Temperature: 0, Stream: true),
            expectedConfig: """{"maxOutputTokens":512,"temperature":0}""",
            afterDelta: Event("""{"candidates":[{"content":{"parts":[{"text":"东"},{"text":"岸"}]},"finishReason":"MAX_TOKENS"}]}""") +
                        Event("""{"usageMetadata":{"promptTokenCount":19,"candidatesTokenCount":5,"totalTokenCount":31}}"""));
        var answer = result.Success();
        Check(answer is { Content: "东东岸", FinishReason: "length", PromptTokens: 19, CompletionTokens: 5 }
            && answer.ReasoningChars == Hidden.Length && result.Deltas is ["东", "东岸"],
            "Gemini did not stream the visible parts in order or lost the limit and trailing usage.");
    }

    public static void OptionalParametersAndJsonFallback()
    {
        var fallback = Exchange(Complete, stream: true, options: new(Temperature: 0.25),
            expectedConfig: """{"temperature":0.25}""", json: true);
        Check(fallback.Success() is { Content: "东", FinishReason: "stop" } && fallback.Deltas is ["东"],
            "A JSON response to a streaming request was not delivered as one complete answer.");
        var limited = Exchange("""
            {"candidates":[{"content":{"parts":[{"text":"西"}]},"finishReason":"MAX_TOKENS"}],
             "usageMetadata":{"promptTokenCount":0,"candidatesTokenCount":2}}
            """, options: new(MaxTokens: 256), expectedConfig: """{"maxOutputTokens":256}""");
        Check(limited.Success() is { Content: "西", FinishReason: "length", PromptTokens: 0, CompletionTokens: 2 },
            "A token-limited JSON answer must preserve both visible text and zero usage.");
    }

    public static void SelectedModelAndKey()
    {
        // Start at the adapter boundary with an already selected connection and that chat's history.
        var sibling = new Target("gemini-2.5-pro", Key, "西岸。");
        var neighbor = new Target("gemini-2.5-flash", "fixture-other-service-key", "南岸。");
        foreach (var target in new[] { Primary, sibling, neighbor, Primary })
            Check(Exchange(Complete, target: target).Success().Content == "东",
                "A previous service, model or chat affected the next Gemini request.");
    }

    public static void ExplicitFinishRequired()
    {
        var feedback = Event("""{"promptFeedback":{"safetyRatings":[{"blocked":false}]},"candidates":[]}""");
        var finished = Exchange(feedback + Event(Partial) + Event(Stop), stream: true, options: new(Stream: true));
        Check(finished.Success() is { Content: "东", FinishReason: "stop" } && finished.Deltas is ["东"],
            "A separate Gemini stop event did not complete the answer.");
        Exchange(Partial).Reject("unfinished JSON");
        Exchange(Partial, stream: true, json: true).Reject("unfinished JSON fallback");
        Exchange(Event(Partial), stream: true).Reject("premature EOF", "东");
        Exchange(Event(Partial) + Event("[DONE]"), stream: true).Reject("foreign end marker", "东");
        Exchange(Event(Complete) + Event(Stop), stream: true).Reject("second finish", "东");
        Exchange(Event(Complete) + Event(Partial), stream: true).Reject("text after finish", "东");
    }

    public static void UnsafeResponses()
    {
        static string Identified(string json, string id) => "{\"responseId\":\"" + id + "\"," + json[1..];
        var initial = Event(Identified(Partial, "reply-a"));
        Check(Exchange(initial + Event(Identified(Stop, "reply-a")), stream: true).Success().Content == "东",
            "Matching Gemini response identifiers failed.");
        Exchange(initial + Event(Identified(Stop, "reply-b")), stream: true).Reject("Response id changed", "东");
        // A valid-looking answer in the same frame must never escape before the rejection is read.
        (string Case, string Body)[] invalid = [
            ("prompt blocked", """{"promptFeedback":{"blockReason":"SAFETY","blockReasonMessage":"fixture-private"},"candidates":[{"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"STOP"}]}"""),
            ("blocked rating", """{"candidates":[{"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"STOP","safetyRatings":[{"blocked":true}]}]}"""),
            ("safety finish", """{"candidates":[{"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"SAFETY","finishMessage":"fixture-private"}]}"""),
            ("unknown finish", """{"candidates":[{"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"fixture-private"}]}"""),
            ("provider error", """{"error":{"message":"fixture-private fixture-gemini-key"},"candidates":[{"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"STOP"}]}"""),
            ("function call", """{"candidates":[{"content":{"parts":[{"text":"fixture-private"},{"functionCall":{"name":"fixture-private","args":{}}}]},"finishReason":"STOP"}]}"""),
            ("thought only", """{"candidates":[{"content":{"parts":[{"thought":true,"text":"fixture-private"}]},"finishReason":"STOP"}]}"""),
            ("invalid thought flag", """{"candidates":[{"content":{"parts":[{"thought":"true","text":"fixture-private"}]},"finishReason":"STOP"}]}"""),
            ("echoed role", """{"candidates":[{"content":{"role":"user","parts":[{"text":"fixture-private"}]},"finishReason":"STOP"}]}"""),
            ("multiple candidates", """{"candidates":[{"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"STOP"},{"index":1,"finishReason":"STOP"}]}"""),
            ("wrong candidate", """{"candidates":[{"index":1,"content":{"parts":[{"text":"fixture-private"}]},"finishReason":"STOP"}]}""")
        ];
        foreach (var (scenario, body) in invalid)
            Exchange(Event(body), stream: true).Reject(scenario);

        Exchange("""{"promptFeedback":{"blockReason":"SAFETY","blockReasonMessage":"fixture-private"}}""")
            .Reject("blocked JSON without candidates");
        Exchange(Event(Partial) + Event("""{"candidates":[{"finishReason":"SAFETY","finishMessage":"fixture-private"}]}"""),
            stream: true).Reject("safety instead of a final stop", "东");
        Exchange(Event("""{"candidates":[{"content":{"parts":[{"text":"fixture-gemini-"}]}}]}""") +
                 Event("""{"candidates":[{"content":{"parts":[{"thought":true,"text":"fixture-private"},{"text":"key"}]},"finishReason":"STOP"}]}"""),
            stream: true).Reject("key split across Gemini parts and events");
    }

    private static string Event(string data) => "data: " + data + "\r\n\r\n";

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private sealed record Outcome(ChatCompletionResult? Answer, ChatApiRequestException? Error, List<string> Deltas)
    {
        internal ChatCompletionResult Success() => Answer ?? throw new InvalidOperationException("Expected a Gemini answer.", Error);

        internal void Reject(string scenario, params string[] allowed)
        {
            var error = Error ?? throw new InvalidOperationException(scenario + ": invalid Gemini response was accepted.");
            var description = error + "\n" + error.EnglishMessage;
            Check(error.StatusCode is null && !description.Contains("timed out", StringComparison.OrdinalIgnoreCase)
                && !description.Contains(Hidden, StringComparison.Ordinal) && !description.Contains(Key, StringComparison.Ordinal)
                && Deltas.SequenceEqual(allowed), scenario + ": wrong failure, unsafe diagnostics, or unexpected preview.");
        }
    }

    private static Outcome Exchange(string body, bool stream = false, ChatApiOptions? options = null,
        string? expectedConfig = null, bool json = false, string? afterDelta = null, Target? target = null)
        => ExchangeAsync(body, stream, options ?? new(), expectedConfig, json, afterDelta, target ?? Primary)
            .GetAwaiter().GetResult();

    private static async Task<Outcome> ExchangeAsync(string body, bool stream, ChatApiOptions options,
        string? expectedConfig, bool json, string? afterDelta, Target target)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var token = limit.Token;
        var root = Directory.CreateTempSubdirectory("local-ai-gemini-");
        try
        {
            var host = listener.LocalEndpoint.ToString()!;
            var store = new ChatApiStore(root.FullName);
            var profile = store.SaveModel(null, false, "Fixture", ChatApiProtocol.Gemini,
                $"http://{host}/gateway/v1beta/", target.Model, target.ApiKey, options);
            ChatMessage[] messages = [
                new("user", "哪一岸？") { TurnId = "local-turn", ApiScopeId = profile.ScopeId },
                new("assistant", target.Previous), new("user", "再选一次\n只给地名。")
            ];
            var deltas = new List<string>();
            var first = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var call = ChatApiClient.CompleteAsync(store.Open(profile), messages, stream, TimeSpan.FromSeconds(10),
                piece => { deltas.Add(piece); first.TrySetResult(); }, token);
            var incoming = listener.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(incoming, call) == call)
            {
                await call;
                throw new InvalidOperationException("Gemini request did not reach the selected listener.");
            }
            using var peer = await incoming;
            using var socket = peer.GetStream();
            await CheckRequestAsync(socket, host, stream, expectedConfig, target, token);
            var type = stream && !json ? "text/event-stream" : "application/json";
            var length = Encoding.UTF8.GetByteCount(body + afterDelta);
            var headers = $"HTTP/1.1 200 OK\r\nContent-Type: {type}; charset=utf-8\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n";
            await socket.WriteAsync(Encoding.UTF8.GetBytes(headers + body), token);
            if (afterDelta is not null)
            {
                // A buffered response cannot satisfy this before the server supplies the final event.
                await first.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
                await socket.WriteAsync(Encoding.UTF8.GetBytes(afterDelta), token);
            }
            socket.Close();
            Outcome outcome;
            try { outcome = new(await call.WaitAsync(token), null, deltas); }
            catch (ChatApiRequestException error) { outcome = new(null, error, deltas); }
            Check(!listener.Pending(), "A single Gemini call opened another connection.");
            return outcome;
        }
        finally
        {
            limit.Cancel();
            root.Delete(recursive: true);
        }
    }

    private static async Task CheckRequestAsync(NetworkStream socket, string host, bool stream,
        string? expectedConfig, Target target, CancellationToken token)
    {
        // HTTP lengths count bytes. Latin-1 keeps each byte intact until the JSON parser reads UTF-8.
        using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        var path = stream ? $"/gateway/v1beta/models/{target.Model}:streamGenerateContent?alt=sse"
                          : $"/gateway/v1beta/models/{target.Model}:generateContent";
        Check((await Line()).StartsWith($"POST {path} HTTP/", StringComparison.Ordinal), "Incorrect Gemini request target.");
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        while (await Line() is { Length: > 0 } line)
        {
            var fields = line.Split(':', 2);
            headers.Add(fields[0], fields[1].Trim());
        }
        Check(headers["Host"] == host && headers.GetValueOrDefault("x-goog-api-key") == target.ApiKey
            && !headers.ContainsKey("Authorization") && !headers.ContainsKey("api-key") && !headers.ContainsKey("x-api-key")
            && headers.Values.Count(value => value.Contains(target.ApiKey, StringComparison.Ordinal)) == 1,
            "The selected service must receive the key only in x-goog-api-key.");
        Check(headers["Content-Type"].Split(';')[0].Trim().Equals("application/json", StringComparison.OrdinalIgnoreCase),
            "Gemini requests must use JSON.");
        var body = new StringBuilder();
        async Task Read(int size)
        {
            Check(size is >= 0 and <= 16384, "Invalid fixture body length.");
            var block = new char[size];
            Check(await reader.ReadBlockAsync(block.AsMemory(), token) == size, "Incomplete fixture request.");
            body.Append(block);
        }
        if (headers.TryGetValue("Content-Length", out var length))
            await Read(int.Parse(length, CultureInfo.InvariantCulture));
        else
        {
            Check(headers["Transfer-Encoding"].Equals("chunked", StringComparison.OrdinalIgnoreCase), "Unknown HTTP framing.");
            while (true)
            {
                var size = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                if (size == 0) break;
                await Read(size);
                Check(await Line() == "", "Invalid chunk separator.");
            }
            Check(await Line() == "", "Unexpected request trailers.");
        }
        using var actual = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
        var contents = $$"""
            {"contents":[{"role":"user","parts":[{"text":"哪一岸？"}]},
                         {"role":"model","parts":[{"text":"{{target.Previous}}"}]},
                         {"role":"user","parts":[{"text":"再选一次\n只给地名。"}]}]
            """;
        using var expected = JsonDocument.Parse(contents +
            (expectedConfig is null ? "" : ",\"generationConfig\":" + expectedConfig) + "}");
        Check(JsonElement.DeepEquals(actual.RootElement, expected.RootElement),
            "Wrong Gemini history, local metadata, secret, or generation parameters in the request body.");
    }
}
