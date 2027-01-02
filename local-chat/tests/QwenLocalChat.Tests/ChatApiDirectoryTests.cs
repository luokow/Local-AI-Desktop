using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiDirectoryTests
{
    private const string Key = "synthetic-directory-alpha-109";
    private const string OtherKey = "synthetic-directory-bravo-109";
    private const string Private = "private-gateway-detail";
    private const int PageLimit = 8 * 1024 * 1024;
    private static readonly TimeSpan Deadline = TimeSpan.FromSeconds(15);

    // Hand-written wire expectations, independent of the endpoint and adapter helpers.
    private sealed record Route(ChatApiProtocol Protocol, string Endpoint, string Target, string Header,
        string Secret = Key);
    private static readonly Route Chat = new(ChatApiProtocol.ChatCompletions,
        "/gw/chat/completions/Team/V1/chat/completions", "/gw/chat/completions/Team/V1/models", "Authorization");
    private static readonly Route Gemini = new(ChatApiProtocol.Gemini,
        "/proxy/Team/v1beta", "/proxy/Team/v1beta/models", "x-goog-api-key");
    private sealed record Page(string Body, string Query = "", int Status = 200, int Bytes = 0, bool Chunked = false);

    public static async Task ProtocolRequests()
    {
        using var gateway = new Gateway();
        Route[] routes =
        [
            Chat,
            new(ChatApiProtocol.OpenAIChat, "/edge/v1/chat/completions", "/edge/v1/models", "Authorization"),
            new(ChatApiProtocol.AzureOpenAI, "/az/openai/v1/chat/completions", "/az/openai/v1/models", "api-key"),
            new(ChatApiProtocol.XApiKeyChat, "/tenant%2Fwest/v3/chat/completions", "/tenant%2Fwest/v3/models", "x-api-key"),
            new(ChatApiProtocol.Responses, "/responses/Proxy/v1/responses", "/responses/Proxy/v1/models", "Authorization"),
            new(ChatApiProtocol.Anthropic, "/messages/gw/v1/messages", "/messages/gw/v1/models", "x-api-key"),
            Gemini
        ];
        // The server also advertises a URL on this same listener. Only the opaque cursor may be used.
        const string first = """
            {"data":[{"id":"M1"},{"id":"M2"}],"has_more":true,"last_id":"Ab/+==&x=1",
             "next":"$origin/ignore","next_url":"$origin/ignore"}
            """;
        const string google = """
            {"models":[{"name":"models/M1"},{"name":"models/M2"}],"nextPageToken":"Ab/+==&x=1",
             "next":"$origin/ignore","next_url":"$origin/ignore"}
            """;
        foreach (var route in routes)
        {
            var query = route.Protocol switch
            {
                ChatApiProtocol.Anthropic => "?after_id=Ab%2F%2B%3D%3D%26x%3D1",
                ChatApiProtocol.Gemini => "?pageToken=Ab%2F%2B%3D%3D%26x%3D1",
                _ => "?after=Ab%2F%2B%3D%3D%26x%3D1"
            };
            var isGemini = route.Protocol == ChatApiProtocol.Gemini;
            var last = isGemini
                ? """{"models":[{"name":"models/M1"},{"name":"models/m2"}]}"""
                : """{"data":[{"id":"M1"},{"id":"m2"}],"has_more":false,"last_id":"never"}""";
            var result = await gateway.Fetch(route, [new(isGemini ? google : first), new(last, query)]);
            result.Complete("M1", "M2", "m2");
        }
        gateway.Unchanged();
    }

    public static async Task ProviderDirectories()
    {
        const ChatApiProtocol chat = ChatApiProtocol.ChatCompletions;
        const ChatApiProtocol responses = ChatApiProtocol.Responses;
        (string Address, ChatApiProtocol Protocol, string Expected)[] targets =
        [
            ("https://openrouter.ai/api/v1", chat, "https://openrouter.ai/api/v1/models/user"),
            ("https://api.grok.com/v1/responses", responses, "https://api.grok.com/v1/language-models"),
            ("https://dashscope.aliyuncs.com/compatible-mode/v1", chat,
                "https://dashscope.aliyuncs.com/api/v1/models?capabilities=TG"),
            ("https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions", chat,
                "https://ws-test.cn-beijing.maas.aliyuncs.com/api/v1/models?capabilities=TG"),
            ("https://openrouter.ai.invalid/api/v1", chat, "https://openrouter.ai.invalid/api/v1/models"),
            ("https://openrouter.ai:8443/api/v1", chat, "https://openrouter.ai:8443/api/v1/models"),
            ("https://api.grok.com/organizations/v1", responses, "https://api.grok.com/organizations/v1/models"),
            ("https://relay.invalid/compatible-mode/v1", chat, "https://relay.invalid/compatible-mode/v1/models"),
            ("https://dashscope.aliyuncs.com/compatible-mode/v1", ChatApiProtocol.XApiKeyChat,
                "https://dashscope.aliyuncs.com/compatible-mode/v1/models")
        ];
        foreach (var (address, protocol, expected) in targets)
            Check(ChatApiProtocolInfo.ModelDirectory(address, protocol).AbsoluteUri == expected,
                "Wrong directory for an official endpoint or a lookalike gateway.");

        using var gateway = new Gateway();
        const string router = """
            {"data":[{"id":"vendor/one","architecture":{"output_modalities":["text","image"]}},
                     {"id":"vendor/two","architecture":{"output_modalities":["image"]}}]}
            """;
        (await gateway.Fetch(Chat, [new(router)])).Complete("vendor/one");
        var grok = new Route(responses, "/v1/responses", "/v1/models", "Authorization");
        const string native = """
            {"models":[{"id":"chat-one","output_modalities":["text"],"aliases":["chat-alias"]},
                       {"id":"img-one","output_modalities":["image"]}]}
            """;
        (await gateway.Fetch(grok, [new(native)])).Complete("chat-one");
        const string first = """
            {"success":true,"output":{"total":3,"page_no":1,"page_size":2,"models":[
              {"model":"M1","name":"first","capabilities":["Reasoning","TG"]},{"model":"embed","capabilities":["TR"]}]}}
            """;
        const string second = """
            {"success":true,"output":{"total":3,"page_no":2,"page_size":2,"models":[{"model":"M2","capabilities":["TG"]}]}}
            """;
        (await gateway.Fetch(Chat, [new(first),new(second,"?page_no=2")])).Complete("M1", "M2");
        (await gateway.Fetch(Chat, [new(first),new(first,"?page_no=2")])).PartialOrFailure("M1");
        (await gateway.Fetch(Chat, [new(second)])).Failure();
        (await gateway.Fetch(Chat, [new(first.Replace("true", "false"))])).Failure();
        (await gateway.Fetch(Chat, [new(first.Replace("\"page_size\":2", "\"page_size\":0"))])).Failure();
        gateway.Unchanged();
    }

    public static async Task StoredKeyAndSelection()
    {
        using var gateway = new Gateway();
        var store = gateway.Store();
        var address = gateway.Origin + Chat.Endpoint;
        var a = store.SaveModel(null, false, "A", Chat.Protocol, address, "M1", Key, new());
        var before = gateway.Ciphertext();
        Page[] catalog = [new("""{"data":[{"id":"M1"},{"id":"M2"}]}""")];
        // Fetch supplies an empty key for a saved profile. Discard the choice without saving.
        var first = await gateway.Fetch(Chat, catalog, a);
        first.Complete("M1", "M2");
        Check(gateway.Store().Load() == a && before.SequenceEqual(gateway.Ciphertext()),
            "Listing A changed the saved M1 or rewrote the protected file.");

        // Hold a new A request on the same listener while B finishes. Neither result owns the other's IDs.
        var b = new Route(ChatApiProtocol.XApiKeyChat, "/B/v1/chat/completions", "/B/v1/models", "x-api-key", OtherKey);
        using (var guard = new CancellationTokenSource(Deadline))
        {
            var late = ChatApiClient.ListModelsAsync(gateway.Preview(Chat, a), Deadline, guard.Token);
            try
            {
                using var pending = await gateway.Receive(late, Chat, "", guard.Token);
                var seenB = await gateway.Fetch(b, [new("""{"data":[{"id":"M1"},{"id":"B-only"}]}""")]);
                seenB.Complete("M1", "B-only");
                Check(!late.IsCompleted && before.SequenceEqual(gateway.Ciphertext()),
                    "Previewing B finished A or wrote to the protected file.");
                await gateway.Send(pending, catalog[0], guard.Token);
                var seenA = await late.WaitAsync(guard.Token);
                Check(!seenA.Incomplete && seenA.Models is ["M1", "M2"], "A received the wrong directory.");
                seenB.Complete("M1", "B-only");
                gateway.NoMoreRequests();
            }
            finally { guard.Cancel(); }
        }
        Check(gateway.Store().Load() == a && before.SequenceEqual(gateway.Ciphertext()),
            "Previewing B changed A or persisted another service.");

        var again = await gateway.Fetch(Chat, catalog, a);
        again.Complete("M1", "M2");
        Check(before.SequenceEqual(gateway.Ciphertext()), "Returning to A rewrote the catalog before Save.");
        var added = store.SaveModel(a, true, "A", Chat.Protocol, address, again.List!.Models[1], "", new());
        var models = gateway.Store().LoadAll();
        Check(models.Count == 2 && models[0].Model == "M1" && models[0].ScopeId == a.ScopeId
            && models[1] == added && added.Model == "M2" && added.ServiceId == a.ServiceId && added.ScopeId != a.ScopeId,
            "Explicitly adding the selected ID lost M1 or created an incorrect sibling.");
    }

    public static async Task NamesAndCapabilities()
    {
        using var gateway = new Gateway();
        const string ids = """
            {"data":[{"id":"org/Chat:Q4","name":"not-the-id"},{"id":"team-image-embed"},
                     {"id":"org/Chat:Q4"},{"id":"org/chat:Q4"}]}
            """;
        (await gateway.Fetch(Chat, [new(ids)])).Complete("org/Chat:Q4", "team-image-embed", "org/chat:Q4");
        const string google = """
            {"models":[
              {"name":"models/Alpha-1.5","supportedGenerationMethods":["countTokens","generateContent"]},
              {"name":"models/skip","supportedGenerationMethods":["embedContent","countTokens"]},
              {"name":"models/unknown_embed"},{"name":"models/Alpha-1.5"},
              {"name":"models/none","supportedGenerationMethods":[]}]}
            """;
        (await gateway.Fetch(Gemini, [new(google)])).Complete("Alpha-1.5", "unknown_embed");
        (await gateway.Fetch(Chat, [new("""{"data":[]}""")])).Complete();
        (await gateway.Fetch(Gemini, [new("""{"models":[]}""")])).Complete();
        (await gateway.Fetch(Gemini, [
            new("""{"models":[{"name":"models/skip","supportedGenerationMethods":["embedContent"]}],"nextPageToken":"N"}"""),
            new("""{"models":[{"name":"models/Available"}]}""", "?pageToken=N")
        ])).Complete("Available");
    }

    public static async Task InvalidIds()
    {
        using var gateway = new Gateway();
        foreach (var id in new[] { "bad\nrow", "fake\u202Ename", "zero\u200Bwidth" })
        {
            var body = JsonSerializer.Serialize(new { data = new[] { new { id = "safe" }, new { id } } });
            (await gateway.Fetch(Chat, [new(body)])).OnlySafeId();
        }
        foreach (var name in new[] { "models/a/b", "models/..", "models/a?key=x", "models/a%2Fb" })
        {
            var body = JsonSerializer.Serialize(new { models = new[] { new { name = "models/safe" }, new { name } } });
            (await gateway.Fetch(Gemini, [new(body)])).OnlySafeId();
        }
    }

    public static async Task FixedErrorsAndRedirects()
    {
        using var gateway = new Gateway();
        const string body = """{"error":{"message":"private-gateway-detail: synthetic-directory-alpha-109"}}""";
        foreach (var status in new[] { 302, 307, 401, 403, 404, 429, 500 })
        {
            var first = (await gateway.Fetch(Chat, [new(body, Status: status)])).Failure(status);
            var other = (await gateway.Fetch(Chat, [new("""{"data":[{"id":"M1"}]}""", Status: status)])).Failure(status);
            Check(first.Message == other.Message && first.EnglishMessage == other.EnglishMessage,
                "The HTTP error depended on the untrusted response body.");
        }
        foreach (var malformed in new[]
        {
            """{"error":{"message":"private-gateway-detail"},"data":[{"id":"not-a-model"}]}""",
            """{"data":{"id":"private-gateway-detail"}}""",
            """{"models":[]}""", """{"data":[""", """<html>private-gateway-detail</html>"""
        })
            (await gateway.Fetch(Chat, [new(malformed)])).Failure();
        (await gateway.Fetch(Gemini, [new("""{"data":[]}""")])).Failure();
        (await gateway.Fetch(Chat, [new("""{"data":[{"id":"M1"}]}""")])).Complete("M1");
        gateway.Unchanged();
    }

    public static async Task SecretEcho()
    {
        using var gateway = new Gateway();
        foreach (var body in new[]
        {
            """{"data":[{"id":"ok"},{"id":"prefix-synthetic-directory-alpha-109-tail"}]}""",
            """{"data":[{"id":"synthetic-directory-alpha-\u003109"}]}""",
            """{"data":[{"id":"ok"}],"meta":{"description":"synthetic-directory-alpha-109"}}""",
            """{"data":[{"id":"ok"}],"has_more":true,"last_id":"next-synthetic-directory-alpha-109"}"""
        })
            (await gateway.Fetch(Chat, [new(body)])).Failure();
        (await gateway.Fetch(Gemini, [
            new("""{"models":[{"name":"models/ok"}],"nextPageToken":"synthetic-directory-alpha-109"}""")
        ])).Failure();
        (await gateway.Fetch(Chat, [new("""{"data":[{"id":"synthetic-directory-alpha-108"}]}""")]))
            .Complete("synthetic-directory-alpha-108");
    }

    public static async Task BrokenPagination()
    {
        using var gateway = new Gateway();
        var first = new Page("""{"data":[{"id":"M1"}],"has_more":true,"last_id":"p2"}""");
        foreach (var last in new[]
        {
            new Page("""{"data":[{"id":"untrusted"}]}""", "?after=p2", 401),
            new Page("""{"data":[{"id":"untrusted"}],"error":{"message":"private-gateway-detail"}}""", "?after=p2"),
            new Page("""{"data":[""", "?after=p2")
        })
            (await gateway.Fetch(Chat, [first, last])).PartialOrFailure("M1");

        foreach (var body in new[]
        {
            """{"data":[{"id":"M1"}],"has_more":true}""",
            """{"data":[{"id":"M1"}],"has_more":true,"last_id":"p\n2"}"""
        })
            (await gateway.Fetch(Chat, [new(body)])).PartialOrFailure("M1");

        // Non-adjacent repetitions catch implementations remembering only the last cursor.
        (await gateway.Fetch(Chat, [
            first,
            new("""{"data":[{"id":"M2"}],"has_more":true,"last_id":"p3"}""", "?after=p2"),
            new("""{"data":[{"id":"M3"}],"has_more":true,"last_id":"p2"}""", "?after=p3")
        ])).PartialOrFailure("M1", "M2", "M3");
        (await gateway.Fetch(Gemini, [
            new("""{"models":[{"name":"models/M1"}],"nextPageToken":"X"}"""),
            new("""{"models":[{"name":"models/M2"}],"nextPageToken":"X"}""", "?pageToken=X")
        ])).PartialOrFailure("M1", "M2");
    }

    public static async Task PageAndIdLimits()
    {
        using var gateway = new Gateway();
        var pages = Enumerable.Range(1, 20).Select(i => new Page(
            JsonSerializer.Serialize(new { data = new[] { new { id = $"id-{i}" } }, has_more = true, last_id = $"p{i}" }),
            i == 1 ? "" : $"?after=p{i - 1}")).ToArray();
        (await gateway.Fetch(Chat, pages)).PartialOrFailure(
            Enumerable.Range(1, 20).Select(i => $"id-{i}").ToArray());

        var ids = Enumerable.Range(1, 10001).Select(i => $"name-{i}").ToArray();
        // More than ten thousand rows, still only 9,999 distinct IDs. Count after deduplication.
        var prefix = ids.Take(9999).ToArray();
        var first = JsonSerializer.Serialize(new
        {
            data = prefix.Concat(prefix.Take(7)).Select(id => new { id }), has_more = true, last_id = "last"
        });
        (await gateway.Fetch(Chat, [new(first), new("""{"data":[{"id":"name-1"}]}""", "?after=last")]))
            .Complete(prefix);
        (await gateway.Fetch(Chat, [
            new(first),
            new("""{"data":[{"id":"name-9999"},{"id":"name-10000"},{"id":"name-10001"}]}""", "?after=last")
        ])).PartialOrFailure(ids[..10000]);
    }

    public static async Task ResponseBytes()
    {
        using var gateway = new Gateway();
        // UTF-8 byte count crosses the cap while the character count remains below it.
        const string body = """{"note":"目录","data":[{"id":"valid"}]}""";
        (await gateway.Fetch(Chat, [new(body, Bytes: PageLimit - 1, Chunked: true)])).Complete("valid");
        (await gateway.Fetch(Chat, [new(body, Bytes: PageLimit + 1, Chunked: true)])).PartialOrFailure();

        // The first three bodies total 24 MiB minus three bytes. No single page is oversized.
        (await gateway.Fetch(Chat, [
            new("""{"data":[{"id":"M1"}],"has_more":true,"last_id":"two"}""", Bytes: PageLimit - 1),
            new("""{"data":[{"id":"M2"}],"has_more":true,"last_id":"three"}""", "?after=two", Bytes: PageLimit - 1),
            new("""{"data":[{"id":"M3"}],"has_more":true,"last_id":"four"}""", "?after=three", Bytes: PageLimit - 1),
            new("""{"data":[{"id":"over-budget"}]}""", "?after=four", Chunked: true)
        ])).PartialOrFailure("M1", "M2", "M3");
    }

    public static async Task CallerCancellation()
    {
        using var gateway = new Gateway();
        using var guard = new CancellationTokenSource(Deadline);
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(guard.Token);
        var connection = gateway.Preview(Chat);
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        try
        {
            await ChatApiClient.ListModelsAsync(connection, Deadline, cancelled.Token).WaitAsync(guard.Token);
            throw new InvalidOperationException("A pre-cancelled request returned a directory.");
        }
        catch (OperationCanceledException) when (!guard.IsCancellationRequested) { }
        gateway.NoMoreRequests();

        var call = ChatApiClient.ListModelsAsync(connection, Deadline, stop.Token);
        try
        {
            using (var first = await gateway.Receive(call, Chat, "", guard.Token))
                await gateway.Send(first, new("""{"data":[{"id":"M1"}],"has_more":true,"last_id":"p2"}"""), guard.Token);
            using var second = await gateway.Receive(call, Chat, "?after=p2", guard.Token);
            await HoldBody(second, guard.Token);
            Check(!call.IsCompleted, "The client finished before the second body arrived.");
            stop.Cancel();
            try
            {
                await call.WaitAsync(TimeSpan.FromSeconds(3), guard.Token);
                throw new InvalidOperationException("Cancellation returned models from an earlier page.");
            }
            catch (OperationCanceledException) when (!guard.IsCancellationRequested) { }
            gateway.NoMoreRequests();
            gateway.Unchanged();
        }
        finally { stop.Cancel(); }
    }

    public static async Task ReadTimeout()
    {
        using var gateway = new Gateway();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(6));
        var call = ChatApiClient.ListModelsAsync(gateway.Preview(Chat), TimeSpan.FromSeconds(1), guard.Token);
        try
        {
            using var peer = await gateway.Receive(call, Chat, "", guard.Token);
            await HoldBody(peer, guard.Token);
            Check(!call.IsCompleted, "The response completed before the timeout probe.");
            try
            {
                await call.WaitAsync(guard.Token);
                throw new InvalidOperationException("A stalled directory returned success.");
            }
            catch (ChatApiRequestException error) when (!guard.IsCancellationRequested)
            {
                SafeError(error);
                Check(error.StatusCode is null, "A local timeout became an HTTP response.");
            }
            gateway.NoMoreRequests();
        }
        finally { guard.Cancel(); }
    }

    private static ValueTask HoldBody(TcpClient peer, CancellationToken token) =>
        peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 100\r\nConnection: close\r\n\r\n{\"data\":["),
            token);

    private sealed record Outcome(ChatApiModelList? List, ChatApiRequestException? Error)
    {
        internal void Complete(params string[] expected)
        {
            Check(List is { Incomplete: false } && List.Models.SequenceEqual(expected),
                "Expected the complete, ordered, case-sensitive list of valid model IDs.");
        }

        internal ChatApiRequestException Failure(int? status = null)
        {
            var error = Error ?? throw new InvalidOperationException("An unsafe or invalid directory was accepted.");
            Check(status is null || error.StatusCode == status, "The directory error lost its HTTP status.");
            return error;
        }

        internal void PartialOrFailure(params string[] allowed)
        {
            if (Error is not null) return;
            Check(List is { Incomplete: true } && List.Models.Count <= allowed.Length
                && List.Models.SequenceEqual(allowed.Take(List.Models.Count)),
                "An interrupted directory appeared complete or included unverified or out-of-order IDs.");
        }

        internal void OnlySafeId()
        {
            if (Error is not null) return;
            if (List is { Incomplete: true }) PartialOrFailure("safe");
            else Complete("safe");
        }
    }

    private static void SafeError(ChatApiRequestException error)
    {
        Check(error.InnerException is null && error.Message.Any(c => c is >= '\u4e00' and <= '\u9fff')
            && error.EnglishMessage.Any(char.IsAsciiLetter) && error.Message != error.EnglishMessage,
            "Expected a bilingual API error without a nested exception.");
        foreach (var marker in new[] { Key, OtherKey, Private })
            Check(!error.ToString().Contains(marker) && !error.EnglishMessage.Contains(marker),
                "An error exposed a credential or private server text.");
    }

    // As in ChatApiWireTests, accept one loopback peer per response and gate each step on real bytes.
    // Its private POST receiver expects a completion body. These GETs must not carry one.
    private sealed class Gateway : IDisposable
    {
        private readonly TcpListener _listener = new(IPAddress.Loopback, 0);
        private readonly DirectoryInfo _root;
        private readonly string _authority;
        internal string Origin => "http://" + _authority;

        internal Gateway()
        {
            _listener.Start();
            try
            {
                _authority = $"127.0.0.1:{((IPEndPoint)_listener.LocalEndpoint).Port}";
                _root = Directory.CreateTempSubdirectory("local-ai-directory-");
            }
            catch { _listener.Dispose(); throw; }
        }

        internal ChatApiStore Store(ChatApiProtocol protocol = ChatApiProtocol.ChatCompletions) =>
            new(_root.FullName, protocol switch
            {
                ChatApiProtocol.DashScopeVideo => WorkspaceKind.Video,
                ChatApiProtocol.QwenMt or ChatApiProtocol.TranslationChat => WorkspaceKind.Hanhua,
                _ => WorkspaceKind.Chat
            });
        internal byte[] Ciphertext() => File.ReadAllBytes(Path.Combine(_root.FullName, "data", "chat-api.bin"));
        internal void Unchanged() => Check(!_root.EnumerateFiles("*", SearchOption.AllDirectories).Any(),
            "An unsaved directory check wrote files to the isolated workspace.");
        internal void NoMoreRequests() => Check(!_listener.Pending(),
            "The client retried, followed a redirect, sent an extra page or fell back to another request.");

        internal ChatApiConnection Preview(Route route, ChatApiProfile? saved = null)
        {
            var connection = Store(route.Protocol).OpenPreview(saved, route.Protocol, Origin + route.Endpoint, saved is null ? route.Secret : "");
            Check(connection.Profile.Protocol == route.Protocol && connection.Profile.Endpoint.AbsoluteUri == Origin + route.Endpoint
                && connection.Profile.Model == "", "Incorrect or non-empty directory preview. Request withheld.");
            return connection;
        }

        internal async Task<Outcome> Fetch(Route route, Page[] pages, ChatApiProfile? saved = null)
        {
            using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            var call = ChatApiClient.ListModelsAsync(Preview(route, saved), Deadline, guard.Token);
            try
            {
                foreach (var page in pages)
                {
                    using var peer = await Receive(call, route, page.Query, guard.Token);
                    await Send(peer, page, guard.Token);
                }
                // A retry that waits for a response must fail here, never count as a safe rejection.
                try
                {
                    var list = await call.WaitAsync(TimeSpan.FromSeconds(5), guard.Token);
                    return new(list, null);
                }
                catch (ChatApiRequestException error) when (!guard.IsCancellationRequested)
                {
                    SafeError(error);
                    return new(null, error);
                }
                finally { NoMoreRequests(); }
            }
            finally { guard.Cancel(); }
        }

        internal async Task<TcpClient> Receive(Task<ChatApiModelList> call, Route route, string query, CancellationToken token)
        {
            var incoming = _listener.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(incoming, call) == call)
                throw new InvalidOperationException($"{route.Protocol} completed before the expected directory GET.");
            var peer = await incoming;
            try
            {
                using var reader = new StreamReader(peer.GetStream(), Encoding.Latin1, false, 1024, leaveOpen: true);
                async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
                Check((await Line()).StartsWith($"GET {route.Target}{query} HTTP/", StringComparison.Ordinal),
                    $"{route.Protocol} used the wrong verb, directory path or cursor.");
                var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                while (await Line() is { Length: > 0 } line)
                {
                    var fields = line.Split(':', 2);
                    Check(fields.Length == 2 && headers.TryAdd(fields[0], fields[1].Trim()),
                        "Malformed or duplicated directory header.");
                }
                Check(headers.GetValueOrDefault("Host") == _authority
                    && headers.GetValueOrDefault("Content-Length") is null or "0"
                    && !headers.ContainsKey("Transfer-Encoding"), "The GET changed authority or included a body.");
                var expected = (route.Header == "Authorization" ? "Bearer " : "") + route.Secret;
                Check(headers.GetValueOrDefault(route.Header) == expected, $"{route.Protocol} used incorrect authentication.");
                Check(headers.GetValueOrDefault("anthropic-version") ==
                    (route.Protocol == ChatApiProtocol.Anthropic ? "2023-06-01" : null), "Incorrect Claude version header.");
                foreach (var (name, value) in headers)
                {
                    if (name.Equals(route.Header, StringComparison.OrdinalIgnoreCase)) continue;
                    Check(!value.Contains(Key) && !value.Contains(OtherKey)
                        && name.ToLowerInvariant() is not ("authorization" or "proxy-authorization" or "api-key"
                            or "x-api-key" or "x-goog-api-key" or "cookie"),
                        "A credential or cookie leaked into another directory header.");
                }
                return peer;
            }
            catch { peer.Dispose(); throw; }
        }

        internal async Task Send(TcpClient peer, Page page, CancellationToken token)
        {
            var socket = peer.GetStream();
            var json = page.Body.Replace("$origin", Origin, StringComparison.Ordinal);
            var length = Encoding.UTF8.GetByteCount(json);
            int total = page.Bytes == 0 ? length : page.Bytes;
            Check(total >= length, "Invalid padded response fixture.");
            var redirect = page.Status is >= 300 and < 400 ? $"Location: {Origin}/{Private}\r\n" : "";
            var framing = page.Chunked ? "Transfer-Encoding: chunked" : $"Content-Length: {total}";
            var headers = $"HTTP/1.1 {page.Status} {Private}\r\n{redirect}Content-Type: application/json\r\n"
                + $"Set-Cookie: session={Private}; Path=/\r\n{framing}\r\nConnection: close\r\n\r\n";
            if (page.Chunked) headers += $"{total:X}\r\n";
            var tail = page.Chunked ? json + "\r\n0\r\n\r\n" : json;
            if (total == length)
            {
                await socket.WriteAsync(Encoding.UTF8.GetBytes(headers + tail), token);
                return;
            }
            // Stream leading JSON whitespace to avoid constructing large UTF-16 strings.
            await socket.WriteAsync(Encoding.ASCII.GetBytes(headers), token);
            var space = new byte[64 * 1024];
            Array.Fill(space, (byte)' ');
            for (var remaining = total - length; remaining > 0; remaining -= space.Length)
                await socket.WriteAsync(space.AsMemory(0, Math.Min(remaining, space.Length)), token);
            await socket.WriteAsync(Encoding.UTF8.GetBytes(tail), token);
        }

        public void Dispose()
        {
            _listener.Dispose();
            _root.Delete(recursive: true);
        }
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
