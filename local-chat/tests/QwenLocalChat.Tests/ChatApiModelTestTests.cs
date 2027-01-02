using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatApiModelTestTests
{
    private const string Key = "synthetic-model-test-52";
    private const string Detail = "private-fixture-detail";
    private const string Answer = """{"choices":[{"message":{"role":"assistant","content":"received"},"finish_reason":"stop"}]}""";
    private sealed record Probe(ChatApiProtocol Protocol, string Model, ChatApiOptions Options, bool Stream, string Expected);

    private static readonly Probe Plain = new(ChatApiProtocol.ChatCompletions, "M2", new(), false,
        """{"model":"M2","stream":false,"max_tokens":128,"messages":[{"role":"user","content":"Reply only with OK."}]}""");
    private static readonly Probe Streaming = new(ChatApiProtocol.AzureOpenAI, "deployment-A", new(37, 0.25, true), true,
        """{"model":"deployment-A","stream":true,"max_completion_tokens":37,"temperature":0.25,"messages":[{"role":"user","content":"Reply only with OK."}]}""");

    public static async Task FixedMessageAndLimit()
    {
        // Any valid visible answer works. No exact match against "OK" is required.
        await Exchange(Plain, Answer);
        await Exchange(new Probe(ChatApiProtocol.ChatCompletions, "M3", new(4096, 0, false), false,
            """{"model":"M3","stream":false,"max_tokens":128,"temperature":0,"messages":[{"role":"user","content":"Reply only with OK."}]}"""), Answer);
    }

    public static async Task StreamingSmallerLimit()
    {
        const string events = "data: {\"choices\":[{\"delta\":{\"content\":\"received\"},\"finish_reason\":\"stop\"}]}\n\ndata: [DONE]\n\n";
        await Exchange(Streaming, events);
        const string usage = """data: {"choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":"stop"}],"usage":{"prompt_tokens":7,"completion_tokens":1}}""";
        await Exchange(Streaming, events.Replace("data: [DONE]", usage + "\n\ndata: [DONE]"));
        await Exchange(Streaming with { Options = Streaming.Options with { Stream = null } }, events);
    }

    public static async Task RejectUnsafeReplies()
    {
        const string error = """{"error":{"message":"private-fixture-detail synthetic-model-test-52"}}""";
        await Reject(Exchange(Plain, error, "401 private-fixture-detail"), "401", 401);
        await Reject(Exchange(Plain, error), "invalid");
        await Reject(Exchange(Plain, """{"choices":[{"message":{"content":"   "},"finish_reason":"stop"}]}"""),
            "no visible text");
        await Reject(Exchange(Streaming, "data: {\"choices\":[{\"delta\":{\"content\":\"private-fixture-detail\"}}]}\n\n"),
            "before the reply was complete");
    }

    public static async Task BlockKeyEcho()
    {
        await Reject(Exchange(Plain,
            """{"choices":[{"message":{"content":"private-fixture-detail synthetic-model-test-52"},"finish_reason":"stop"}]}"""),
            "echoed the key");
        await Reject(Exchange(Streaming,
            "data: {\"choices\":[{\"delta\":{\"content\":\"private-fixture-detail synthetic-model-\"}}]}\n\n" +
            "data: {\"choices\":[{\"delta\":{\"content\":\"test-52\"},\"finish_reason\":\"stop\"}]}\n\ndata: [DONE]\n\n"),
            "echoed the key");
    }

    public static async Task CancelAndTimeout()
    {
        await Reject(Exchange(Plain, null, timeout: TimeSpan.FromSeconds(2)), "timed out");
        await Exchange(Streaming, null, cancel: true);
    }

    private static async Task Reject(Task pending, string classification, int? status = null)
    {
        try { await pending; }
        catch (ChatApiRequestException error)
        {
            var report = error.ToString() + error.EnglishMessage;
            Check(error.InnerException is null && !report.Contains(Key, StringComparison.Ordinal)
                && !report.Contains(Detail, StringComparison.Ordinal), "A service detail or credential escaped.");
            Check(error.StatusCode == status && !string.IsNullOrWhiteSpace(error.Message)
                && error.EnglishMessage.Contains(classification, StringComparison.OrdinalIgnoreCase),
                "Unexpected API error classification.");
            return;
        }
        throw new InvalidOperationException("The invalid reply was accepted.");
    }

    private static async Task Exchange(Probe probe, string? body, string status = "200 OK",
        TimeSpan? timeout = null, bool cancel = false)
    {
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(guard.Token);
        var token = guard.Token;
        var root = Directory.CreateTempSubdirectory("local-ai-model-test-");
        try
        {
            // Use the existing public connection factory, independent of directory and preview changes.
            var address = $"http://127.0.0.1:{((IPEndPoint)server.LocalEndpoint).Port}/gateway/v1";
            var store = new ChatApiStore(root.FullName);
            var profile = store.SaveModel(null, false, "A", probe.Protocol, address, probe.Model, Key, probe.Options);
            var connection = store.Open(profile);
            var file = Path.Combine(root.FullName, "data", "chat-api.bin");
            var before = File.ReadAllBytes(file);

            var call = ChatApiClient.TestModelAsync(connection, probe.Stream, timeout ?? TimeSpan.FromSeconds(10), stop.Token);
            Check(call is not Task<ChatCompletionResult>, "The test exposed a recoverable reply.");
            var incoming = server.AcceptTcpClientAsync(token).AsTask();
            Check(await Task.WhenAny(incoming, call) == incoming, "The test ended before sending the request.");
            using var peer = await incoming;
            using var socket = peer.GetStream();
            await CheckRequest(socket, probe, token);

            if (body is not null)
            {
                var media = probe.Stream ? "text/event-stream" : "application/json";
                var headers = $"HTTP/1.1 {status}\r\nContent-Type: {media}\r\nContent-Length: {Encoding.UTF8.GetByteCount(body)}\r\nConnection: close\r\n\r\n";
                await socket.WriteAsync(Encoding.UTF8.GetBytes(headers + body), token);
                socket.Close();
            }
            // A silent peer keeps the request pending until the caller or its deadline stops it.
            if (cancel) stop.Cancel();
            try
            {
                await call.WaitAsync(TimeSpan.FromSeconds(body is null ? 5 : 12), token);
                Check(!cancel, "The pending model test ignored cancellation.");
            }
            catch (OperationCanceledException error) when (cancel)
            {
                Check(call.IsCanceled && error.CancellationToken == stop.Token && !guard.IsCancellationRequested,
                    "The caller's cancellation was lost or the fixture timed out.");
            }
            finally
            {
                Check(!server.Pending(), "The test sent a second request.");
                Check(connection.Profile == profile && before.SequenceEqual(File.ReadAllBytes(file)),
                    "Testing changed the connection or rewrote the encrypted catalog.");
            }
        }
        finally
        {
            stop.Cancel();
            guard.Cancel();
            root.Delete(recursive: true);
        }
    }

    private static async Task CheckRequest(NetworkStream socket, Probe probe, CancellationToken token)
    {
        using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        Check((await Line()).StartsWith("POST /gateway/v1/chat/completions HTTP/", StringComparison.Ordinal),
            "Expected only a model POST on the selected route.");
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        while (await Line() is { Length: > 0 } line)
        {
            var fields = line.Split(':', 2);
            Check(fields.Length == 2 && headers.TryAdd(fields[0], fields[1].Trim()), "Invalid or duplicate header.");
        }
        bool azure = probe.Protocol == ChatApiProtocol.AzureOpenAI;
        Check(headers.Remove(azure ? "api-key" : "Authorization", out var credential)
            && credential == (azure ? Key : "Bearer " + Key)
            && !headers.Values.Any(value => value.Contains(Key, StringComparison.Ordinal)),
            "Incorrect credential or key outside its own header.");

        // Latin-1 preserves each byte for both fixed and chunked HTTP framing.
        var body = new StringBuilder();
        async Task Read(int size)
        {
            Check(size > 0 && size <= 16384 - body.Length, "Unexpected request length.");
            var chars = new char[size];
            Check(await reader.ReadBlockAsync(chars.AsMemory(), token) == size, "Incomplete request body.");
            body.Append(chars);
        }
        if (headers.TryGetValue("Content-Length", out var length))
            await Read(int.Parse(length, CultureInfo.InvariantCulture));
        else
        {
            Check(headers["Transfer-Encoding"].Equals("chunked", StringComparison.OrdinalIgnoreCase), "Unexpected framing.");
            while (true)
            {
                int size = int.Parse((await Line()).Split(';')[0], NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                if (size == 0) break;
                await Read(size);
                Check(await Line() == "", "Bad chunk terminator.");
            }
            Check(await Line() == "", "Unexpected trailers.");
        }
        using var actual = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
        using var expected = JsonDocument.Parse(probe.Expected);
        Check(JsonElement.DeepEquals(actual.RootElement, expected.RootElement),
            "The model, single fixed user message, stream flag, limit, temperature or extra fields were wrong.");
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
