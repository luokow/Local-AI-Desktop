using System.Reflection;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiWireTests
{
    public static void UsageReceipts() => UsageReceiptsAsync().GetAwaiter().GetResult();

    private static async Task UsageReceiptsAsync()
    {
        using var server = Listen();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var root = Directory.CreateTempSubdirectory("chat-usage-receipts-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var profile = store.Save(Address(server), "shared", KeyA);
            var workspace = new ConversationSessionWorkspace();
            var owner = workspace.EnsureBootstrap();
            owner.ApiScopeId = profile.ScopeId;
            async Task<Result> Send(ConversationSession chat, string content)
            {
                var deltas = new List<string>();
                var call = ChatApiClient.CompleteAsync(store.OpenForChat(profile, chat),
                    [new("user", "fixture-question")], false, Deadline, deltas.Add, guard.Token);
                using var peer = await Receive(server, call, "Authorization", KeyA,
                    """{"model":"shared","stream":false,"messages":[{"role":"user","content":"fixture-question"}]}""", guard.Token);
                var body = """
                    {"choices":[{"message":{"role":"assistant","reasoning_content":"private-service-error","content":CONTENT},
                      "finish_reason":"length"}],"usage":{"prompt_tokens":17,"completion_tokens":8,"cost":0.04}}
                    """.Replace("CONTENT", content);
                await Respond(peer, "application/json", body, guard.Token);
                try { return new(await call, null, deltas); }
                catch (ChatApiRequestException error) { return new(null, error, deltas); }
            }

            var ok = await Send(owner, "\"答\"");
            Check(ok.Answer is { Content: "答", FinishReason: "length", PromptTokens: 17, CompletionTokens: 8, ApiCost: 0.04m }
                && ApiUsageSnapshot.Load(root.FullName).Entries is [{ Received: 1, Unknown: 0, ProviderCost: 0.04m }],
                "The normal length-limited reply or its receipt was lost.");
            var empty = await Send(owner, "null");
            Check(empty is { Answer: null, Error: { IsTransportInterruption: false } error, Deltas.Count: 0 }
                && error.Message.Contains("正文") && error.EnglishMessage.Contains("no visible text")
                && !error.ToString().Contains(Hidden), "Reasoning without text must still fail without a partial reply.");
            var report = ApiUsageSnapshot.Load(root.FullName);
            var rows = report.Entries;
            Console.WriteLine($"RECEIPT posts=2 visible=1 no-text=1 received={rows.Sum(r => r.Received)} unknown={rows.Sum(r => r.Unknown)} " +
                $"input={rows.Sum(r => r.PromptTokens)} output={rows.Sum(r => r.CompletionTokens)} reported={rows.Sum(r => r.ProviderCost)}");
            Check(report.Unreadable == 0 && rows.Count == 2 && rows.Sum(r => r.ProviderCost) == 0.08m
                && rows.All(r => r.ScopeId == profile.ScopeId && r.SessionId == owner.Id && r is
                    { Trial: false, Query: false, Attempted: 1, Rejected: 0, Saved: null, PromptTokens: 17,
                      CompletionTokens: 8, ProviderCost: 0.04m, EstimatedUsd: null })
                && rows.Count(r => r.Received == 1) == 1 && rows.Count(r => r.Unknown == 1) == 1,
                "The failed reply lost its reported usage or was counted as a complete answer.");
            var temp = workspace.OpenTemporary(_ => { });
            temp.ApiScopeId = profile.ScopeId;
            Check((await Send(temp, "null")).Error != null && ApiUsageSnapshot.Load(root.FullName).Entries.SequenceEqual(rows)
                && !server.Pending(), "A temporary failure added a receipt or retried the request.");
            foreach (var file in Directory.GetFiles(Path.Combine(root.FullName, "data", "api-usage")))
            {
                var raw = File.ReadAllText(file);
                Check(!new[] { KeyA, Hidden, "fixture-question", "127.0.0.1", "shared", "答", "\\u7B54" }.Any(raw.Contains),
                    "The accounting record contains credential, text or endpoint data.");
            }
        }
        finally { guard.Cancel(); root.Delete(recursive: true); }
    }

    public static void UsageStreams() => UsageStreamsAsync().GetAwaiter().GetResult();

    private static async Task UsageStreamsAsync()
    {
        const ChatApiProtocol chat = ChatApiProtocol.ChatCompletions;
        const string counts = """
            data: {"choices":[],"usage":{"prompt_tokens":17,"completion_tokens":3,"cost":0.01}}

            data: {"choices":[],"usage":{"completion_tokens":8,"cost":0.04}}

            """;
        const string hidden = "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"private-service-error\"},\"finish_reason\":\"length\"}]}\n\n";
        var complete = await Metered(chat, First + Last + counts + Done);
        Check(complete.Answer is { Content: "江面", FinishReason: "length", PromptTokens: 17, CompletionTokens: 8, ApiCost: 0.04m }
            && complete.Row is { Received: 1, Unknown: 0, PromptTokens: 17, CompletionTokens: 8, ProviderCost: 0.04m },
            "Split or repeated cumulative counters were lost or added twice.");
        var missing = await Metered(chat, First);
        Check(missing.Error is ChatApiRequestException { IsTransportInterruption: true }
            && missing.Row is { Unknown: 1, PromptTokens: null, CompletionTokens: null, ProviderCost: null },
            "An interruption without a report was counted as free.");
        var cut = await Metered(chat, First + counts);
        Check(cut.Error is ChatApiRequestException { IsTransportInterruption: true } && cut.Preview == "江"
            && cut.Row.Interim == new InterimApiUsage(true, true)
            && cut.Row is { Unknown: 1, Received: 0, PromptTokens: 17, CompletionTokens: 8, ProviderCost: 0.04m, EstimatedUsd: null },
            "A usage frame completed a broken stream or its reported figures were dropped.");
        var empty = await Metered(chat, hidden + counts + Done);
        Check(empty.Error is ChatApiRequestException { IsTransportInterruption: false } && empty.Preview == ""
            && empty.Row is { Unknown: 1, Received: 0, PromptTokens: 17, CompletionTokens: 8, ProviderCost: 0.04m },
            "Streamed reasoning was shown or separate terminal usage went missing.");
        if (OperatingSystem.IsWindows())
        {
            foreach (var body in new[] { hidden + counts + Done, First + counts })
            {
                var locked = await Metered(chat, body, lockReceipt: true);
                Check(locked.Error is ChatApiRequestException && locked.Row is
                    { Unknown: 1, Received: 0, PromptTokens: null, CompletionTokens: null, ProviderCost: null },
                    "When the receipt was locked, a failed response overwrote the initial reservation or invented figures.");
            }
        }
        var stopped = await Metered(chat, counts + First, cancelOnDelta: true);
        Check(stopped.Error is OperationCanceledException && stopped.Preview == "江"
            && stopped.Row is { Unknown: 1, Received: 0, ProviderCost: 0.04m, PromptTokens: 17, CompletionTokens: 8 },
            "Cancelling a displayed partial erased its report or committed the answer.");
        var free = await Metered(chat, hidden +
            "data: {\"usage\":{\"cost\":0,\"prompt_tokens\":-1,\"completion_tokens\":\"8\"}}\n\n" + Done);
        Check(free.Error is ChatApiRequestException && free.Row is
            { Unknown: 1, ProviderCost: 0m, PromptTokens: null, CompletionTokens: null }, "Zero and missing reports were conflated.");
        var inputOnly = await Metered(chat, "data: {\"usage\":{\"prompt_tokens\":11,\"cost\":-1}}\n\n");
        Check(inputOnly.Error is ChatApiRequestException { IsTransportInterruption: true }
            && inputOnly.Row is { Unknown: 1, PromptTokens: 11, CompletionTokens: null, ProviderCost: null },
            "Missing or invalid usage leaked into a partial count.");
        var unrepresentable = await Metered(chat, First + Last +
            "data: {\"choices\":[],\"usage\":{\"cost\":1e-60}}\n\n" + Done);
        Check(unrepresentable.Answer is { ApiCost: null } && unrepresentable.Row is { Received: 1, ProviderCost: null },
            "A nonzero charge below decimal precision was reported as free.");
        Console.WriteLine("STREAM cumulative=17/8 reported=0.04 on success, no-text, EOF and cancel; no report, zero cost and input-only distinct");
    }

    public static void UsageProtocols() => UsageProtocolsAsync().GetAwaiter().GetResult();

    private static async Task UsageProtocolsAsync()
    {
        const string response = """
            {"status":"incomplete","incomplete_details":{"reason":"max_output_tokens"},"output":[{"type":"reasoning"}],"usage":{"input_tokens":17,"output_tokens":8,"cost":0.04}}
            """;
        foreach (var stream in new[] { false, true })
        {
            var body = stream ? "data: {\"type\":\"response.incomplete\",\"response\":" + response + "}\n\n" : response;
            var result = await Metered(ChatApiProtocol.Responses, body, stream);
            Check(result.Error is ChatApiRequestException { IsTransportInterruption: false } && result.Preview == ""
                && result.Row is { Received: 0, Unknown: 1, PromptTokens: 17, CompletionTokens: 8, ProviderCost: 0.04m },
                "Responses lost terminal usage or accepted a reasoning item as text.");
        }
        const string pending = """
            data: {"type":"response.created","response":{"id":"r","status":"in_progress","usage":null}}

            data: {"type":"response.in_progress","response":{"id":"r","status":"in_progress","usage":{"input_tokens":17,"cost":0.01}}}

            data: {"type":"response.output_text.delta","delta":"半","response":{"id":"r","usage":{"input_tokens":999,"cost":9}}}

            """;
        var broken = await Metered(ChatApiProtocol.Responses, pending);
        Check(broken.Error is ChatApiRequestException { IsTransportInterruption: true } && broken.Preview == "半"
            && broken.Row is { Received: 0, Unknown: 1, PromptTokens: 17, CompletionTokens: null, ProviderCost: 0.01m },
            "Pending Responses usage was lost on EOF, or an unrelated delta supplied a charge.");
        var finished = await Metered(ChatApiProtocol.Responses, pending +
            "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r\",\"status\":\"completed\",\"usage\":{\"output_tokens\":8,\"cost\":0.04}}}\n\n");
        Check(finished.Answer is { Content: "半", PromptTokens: 17, CompletionTokens: 8, ApiCost: 0.04m }
            && finished.Row is { Received: 1, Unknown: 0, PromptTokens: 17, CompletionTokens: 8, ProviderCost: 0.04m },
            "A terminal report did not supersede the pending amount while retaining the separate input count.");
        var claude = await Metered(ChatApiProtocol.Anthropic, """
            data: {"type":"message_start","message":{"type":"message","role":"assistant","usage":{"input_tokens":13,"output_tokens":1}}}

            data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"private-service-error"}}

            data: {"type":"content_block_stop","index":0}

            data: {"type":"message_delta","delta":{"stop_reason":"max_tokens"},"usage":{"output_tokens":9,"cost":0.02}}

            data: {"type":"message_stop"}
            """);
        Check(claude.Error is ChatApiRequestException { IsTransportInterruption: false } && claude.Preview == ""
            && claude.Row is { Received: 0, Unknown: 1, PromptTokens: 13, CompletionTokens: 9, ProviderCost: 0.02m },
            "Messages lost split cumulative usage or exposed thinking.");
        var start = await Metered(ChatApiProtocol.Anthropic, """
            data: {"type":"message_start","message":{"type":"message","role":"assistant","usage":{"input_tokens":13,"cost":0.01}}}
            """);
        Check(start.Error is ChatApiRequestException { IsTransportInterruption: true }
            && start.Row is { Unknown: 1, PromptTokens: 13, CompletionTokens: null, ProviderCost: 0.01m },
            "The accepted message_start report did not survive an interruption.");
        var gemini = await Metered(ChatApiProtocol.Gemini, """
            data: {"candidates":[{"content":{"parts":[{"thought":true,"text":"private-service-error"}]},"finishReason":"MAX_TOKENS"}]}

            data: {"usageMetadata":{"promptTokenCount":21,"candidatesTokenCount":4}}
            """);
        Check(gemini.Error is ChatApiRequestException { IsTransportInterruption: false } && gemini.Preview == ""
            && gemini.Row is { Received: 0, Unknown: 1, PromptTokens: 21, CompletionTokens: 4, ProviderCost: null },
            "Gemini lost the separate usage event or turned thought into an answer.");
        var text = await Metered(ChatApiProtocol.Anthropic, """
            data: {"type":"message_start","message":{"type":"message","role":"assistant","usage":{"input_tokens":13,"output_tokens":1}}}

            data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":"好"}}

            data: {"type":"content_block_stop","index":0}

            data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":9,"cost":0.02}}

            data: {"type":"message_stop"}
            """);
        Check(text.Answer is { Content: "好", CompletionTokens: 9 } && text.Row is { Received: 1, PromptTokens: 13 }
            && text.Row.Interim == default && text.Answer.Interim == default,
            "Messages must accept message_delta as a cumulative report before message_stop.");
        Console.WriteLine("NO-TEXT Responses JSON/SSE=17/8, Messages=13/9, Gemini=21/4; no completed answer");
    }

    public static void UsageTailGemini() => UsageTailGeminiAsync().GetAwaiter().GetResult();

    private static async Task UsageTailGeminiAsync()
    {
        const string prefix = """
            data: {"candidates":[{"content":{"parts":[{"text":"南"}]}}],"usageMetadata":{"promptTokenCount":25,"candidatesTokenCount":2}}

            data: {"candidates":[{"content":{"parts":[{"text":"岸"}]},"finishReason":"STOP"}]}

            """;
        const string tail = """
            data: {"usageMetadata":{"promptTokenCount":25}}

            data: {"usageMetadata":{"candidatesTokenCount":9}}

            """;
        foreach (var open in new[] { false, true })
        {
            var read = await Metered(ChatApiProtocol.Gemini, prefix + "\n" + tail + "\n", holdOpen: open);
            Check(read.Answer is { Content: "南岸", PromptTokens: 25, CompletionTokens: 9 }
                && read.Row is { Received: 1, Unknown: 0, PromptTokens: 25, CompletionTokens: 9, Interim.OutputTokens: false },
                $"Gemini open={open} stored {read.Row.CompletionTokens} instead of the later output count 9.");
        }
        var only = await Metered(ChatApiProtocol.Gemini, prefix + "\n");
        Check(only.Answer is { Content: "南岸", CompletionTokens: 2, Interim.OutputTokens: true }
            && only.Row is { Received: 1, CompletionTokens: 2, Interim.OutputTokens: true },
            "Gemini without its later report discarded an answer or confirmed an early count.");
        Console.WriteLine("GEMINI final usage 25/9 supersedes 25/2 for fixed and open SSE.");
    }

    public static void UsageTailQuote() =>
        CheckCacheReceipt(new(0.000001m, 0.000002m, 0m) { FreeCacheRead = true }, null, interim: true);

    public static void UsageTailBoundary() => UsageTailBoundaryAsync().GetAwaiter().GetResult();

    private static async Task UsageTailBoundaryAsync()
    {
        const string early = """
            data: {"choices":[{"delta":{"content":"江"}}],"usage":{"prompt_tokens":25,"completion_tokens":2,"cost":0.01}}

            """;
        const ChatApiProtocol chat = ChatApiProtocol.ChatCompletions;
        var held = await Metered(chat, early + "\n" + Last + "\n", holdOpen: true);
        Check(held.Answer is { Content: "江面", FinishReason: "length" }
            && held.Row is { Received: 1, Unknown: 0, CompletionTokens: 2, ProviderCost: 0.01m },
            "An open connection after the final delta lost the accepted answer or the early figures.");
        Check(held.Answer!.Interim == new InterimApiUsage(true, true) && held.Row.Interim == held.Answer.Interim,
            "An idle tail converted a running count to a final report.");

        const string counts = "data: {\"choices\":[],\"usage\":{\"completion_tokens\":9}}\n\n";
        const string paid = "data: {\"choices\":[],\"usage\":{\"cost\":0.04}}\n\n";
        foreach (var (suffix, interim, number, price) in new[]
        {
            ("", new InterimApiUsage(true, true), 2, 0.01m),
            (Done, new InterimApiUsage(true, true), 2, 0.01m),
            (counts + Done, new InterimApiUsage(false, true), 9, 0.01m),
            (paid + Done, new InterimApiUsage(true, false), 2, 0.04m),
            (counts + paid, default(InterimApiUsage), 9, 0.04m),
        })
        {
            var result = await Metered(chat, early + "\n" + Last + "\n" + suffix);
            Check(result.Answer is { Content: "江面" } && result.Answer.Interim == interim
                && result.Row is { Received: 1, Unknown: 0, PromptTokens: 25 }
                && result.Row.CompletionTokens == number && result.Row.ProviderCost == price && result.Row.Interim == interim,
                "A late report confirmed an unrelated field, invented a second charge or lost the answer.");
        }
        var legacy = await Metered(chat, First + counts + paid + Done);
        Check(legacy.Answer is { Content: "江", FinishReason: null } && legacy.Row.Interim == default,
            "A standalone report before [DONE] no longer works without a finish reason.");
        var invalid = await Metered(chat, First + Last + "event: error\n\n", holdOpen: true);
        Check(invalid.Error is ChatApiRequestException && invalid.Row is { Unknown: 1, Received: 0 },
            "The tail allowance hid a provider error.");
        Console.WriteLine("CHAT EOF, held connection, partial fields, split usage, old [DONE] and explicit error checked.");
    }

    public static void UsageLateFrame() => UsageLateFrameAsync().GetAwaiter().GetResult();

    private static async Task UsageLateFrameAsync()
    {
        const ChatApiProtocol chat = ChatApiProtocol.ChatCompletions;
        const string half = "data: {\"choices\":[],\"usage\":\n";
        var cut = await Metered(chat, First + Last + "\n" + half, holdOpen: true);
        Check(cut.Answer is { Content: "江面", CompletionTokens: null } && cut.Row is { Received: 1, Unknown: 0 },
            "Waiting for a partial usage event invalidated an already accepted answer.");
        var split = await Metered(chat, First + Last + "\n" + half + "data: {\"completion_tokens\":9}}\n\n" + Done, holdOpen: true);
        Check(split.Answer is { Content: "江面", CompletionTokens: 9 } && split.Row is { Received: 1, CompletionTokens: 9 },
            "A complete multiline trailer was ignored.");
        var invalid = await Metered(chat, First + Last + "\n" + half + "\n", holdOpen: true);
        Check(invalid.Error is ChatApiRequestException && invalid.Row is { Unknown: 1, Received: 0 },
            "A malformed event with an explicit boundary was treated as an idle connection.");
        var fixedLength = await Metered(chat, First + Last + "\n" + half);
        Check(fixedLength.Error is ChatApiRequestException && fixedLength.Row is { Unknown: 1, Received: 0 },
            "A deadline exemption was applied to malformed, fixed-length data.");
    }

    public static void UsageLateDeadline() => UsageLateDeadlineAsync().GetAwaiter().GetResult();

    private static async Task UsageLateDeadlineAsync()
    {
        const ChatApiProtocol chat = ChatApiProtocol.ChatCompletions;
        var shortLimit = await Metered(chat, First + Last + "\n", holdOpen: true, deadline: TimeSpan.FromSeconds(1));
        Check(shortLimit.Answer is { Content: "江面" } && shortLimit.Row is { Received: 1, Unknown: 0 },
            "An earlier request deadline discarded a completed reply while waiting for optional usage.");
        var stop = await Metered(chat, First + Last + "\n", holdOpen: true, cancelDuringTail: true);
        Check(stop.Error is OperationCanceledException && stop.Row is { Unknown: 1, Received: 0 },
            "The optional tail wait ignored explicit cancellation.");
        const string gemini = "data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"岸\"}]},\"finishReason\":\"STOP\"}]}\n\n";
        var result = await Metered(ChatApiProtocol.Gemini, gemini, holdOpen: true, deadline: TimeSpan.FromSeconds(1));
        Check(result.Answer is { Content: "岸" } && result.Row is { Received: 1, Unknown: 0 },
            "A deadline at the Gemini usage boundary dropped the completed text.");
        var error = await Metered(ChatApiProtocol.Gemini, gemini + "event: error\n\n", holdOpen: true);
        Check(error.Error is ChatApiRequestException && error.Row is { Unknown: 1, Received: 0 },
            "Gemini accepted a provider error while waiting for a trailer.");
    }

    private static async Task<(ChatCompletionResult? Answer, Exception? Error, string Preview, ApiUsageEntry Row)>
        Metered(ChatApiProtocol protocol, string body, bool stream = true, bool cancelOnDelta = false,
            bool holdOpen = false, TimeSpan? deadline = null, bool cancelDuringTail = false, bool lockReceipt = false)
    {
        using var server = Listen();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(guard.Token);
        var root = Directory.CreateTempSubdirectory("chat-usage-wire-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var profile = store.SaveModel(null, false, "A", protocol, Address(server).Replace("/chat/completions", ""),
                "shared", KeyA, new());
            var preview = new StringBuilder();
            var call = ChatApiClient.CompleteAsync(store.Open(profile, "aabbcc112233"), [new("user", "fixture-question")],
                stream, deadline ?? Deadline, text =>
                {
                    preview.Append(text);
                    if (cancelOnDelta) stop.Cancel();
                    if (cancelDuringTail && text == "面") stop.CancelAfter(TimeSpan.FromMilliseconds(250));
                }, stop.Token);
            var accept = server.AcceptTcpClientAsync(guard.Token).AsTask();
            if (await Task.WhenAny(accept, call) == call) await call;
            using var peer = await accept;
            using var reader = new StreamReader(peer.GetStream(), Encoding.Latin1, leaveOpen: true);
            Check((await reader.ReadLineAsync(guard.Token))?.StartsWith("POST /openai/v1/") == true, "Missing request.");
            int length = 0;
            while (await reader.ReadLineAsync(guard.Token) is { Length: > 0 } line)
                if (line.StartsWith("Content-Length: ")) length = int.Parse(line[16..]);
            Check(length is > 0 and < 4096, "Unexpected request size.");
            var request = new char[length];
            Check(await reader.ReadBlockAsync(request.AsMemory(), guard.Token) == length && new string(request).Contains("fixture-question"),
                "The loopback server missed the prompt.");
            using var held = lockReceipt
                ? File.Open(Directory.GetFiles(Path.Combine(root.FullName, "data", "api-usage"), "*.json").Single(),
                    FileMode.Open, FileAccess.Read, FileShare.Read) : null;
            if (cancelOnDelta || holdOpen) await OpenEvents(peer, body, guard.Token);
            else await Respond(peer, stream ? "text/event-stream" : "application/json", body, guard.Token);
            ChatCompletionResult? answer = null;
            Exception? error = null;
            try { answer = await call; }
            catch (ChatApiRequestException e)
            {
                Check(!e.EnglishMessage.Contains("timed out") && !e.ToString().Contains(Hidden) && !e.ToString().Contains(KeyA),
                    "Unexpected timeout or sensitive failure.");
                error = e;
            }
            catch (OperationCanceledException e) when ((cancelOnDelta || cancelDuringTail) && !guard.IsCancellationRequested) { error = e; }
            var snapshot = ApiUsageSnapshot.Load(root.FullName);
            Check(snapshot.Unreadable == 0 && snapshot.Entries is [{ Attempted: 1, Saved: null, SessionId: "aabbcc112233" }]
                && !server.Pending(), "A request was lost, retried or counted as saved.");
            return (answer, error, preview.ToString(), snapshot.Entries[0]);
        }
        finally { guard.Cancel(); root.Delete(recursive: true); }
    }

    public static void UsageCachePrices()
    {
        var endpoint = new Uri("https://openrouter.ai/api/v1/chat/completions");
        ApiTextTariff? Quote(string extra)
        {
            using var doc = JsonDocument.Parse("""{"pricing":{"prompt":"0.000001","completion":"0.000002" """ + extra + "}}");
            return ApiTextTariff.Read(endpoint, doc.RootElement);
        }
        var plain = Quote("");
        var discounted = Quote(""","input_cache_read":"0" """);
        Check(plain?.Estimate(1000, 20) == 0.00104m && plain.Estimate(1000, 20, 600) == null,
            "Ordinary tokens lost their quote, or the missing rate for a cache hit became a known price.");
        Check(discounted != null && discounted.Estimate(1000, 20) == null,
            "The ordinary input price was assigned to an unknown number of free cache hits.");
        var restored = JsonSerializer.Deserialize<ApiTextTariff>(JsonSerializer.Serialize(discounted))!;
        var old = JsonSerializer.Deserialize<ApiTextTariff>("""{"Input":0.000001,"Output":0.000002,"Request":0}""")!;
        Check(restored.Estimate(1000, 20, 600) == 0.00044m && restored.Estimate(1000, 20, 0) == 0.00104m
            && restored.Estimate(1000, 20, 1000) == 0.00004m
            && Quote(""","input_cache_read":"0.00","request":"0.0003" """)?.Estimate(1000, 20, 600) == 0.00074m,
            "Free cache hits, ordinary tokens and a per-request charge were not distinguished.");
        Check(old.Estimate(1000, 20, 600) == null && old.Estimate(1000, 20) == null
            && old.Estimate(1000, 20, 0) == 0.00104m, "A legacy snapshot invented a cache rate or lost an ordinary quote.");
        Check(restored.Estimate(1000, 20, -1) == null && restored.Estimate(1000, 20, 1001) == null
            && restored.Estimate(1000, null, 600) == null && restored.Estimate(null, 20, 600) == null,
            "Impossible or incomplete token counts produced a quote.");
        foreach (var extra in new[]
        {
            "\"input_cache_read\":0", "\"input_cache_read\":\"0.000001\"", "\"input_cache_write\":\"0\"",
            "\"internal_reasoning\":\"0\"", "\"overrides\":[{}]", "\"overrides\":\"0\"",
            "\"other_rate\":\"0\"", "\"prompt\":\"0\"", "\"input_cache_read\":\"0\",\"input_cache_read\":\"0\""
        })
            Check(Quote("," + extra) == null, "An ambiguous or unsupported price became a fixed quote.");
        Check(Quote(""","overrides":[],"image":"0.2","web_search":"0.01" """)?.Estimate(1000, 20) == 0.00104m,
            "Unrelated non-text prices invalidated a plain text quote.");
        CheckCacheReceipt(restored, 0.00044m);
        CheckCacheReceipt(old, null);
        Console.WriteLine($"TARIFF cached=600/1000 quote={restored.Estimate(1000, 20, 600)} ordinary={plain?.Estimate(1000, 20)} old-cache=unknown");
    }

    // A loopback address must never qualify for a provider quote. Replay the reader offline
    // after reopening the catalog, without constructing an HTTP request or changing origin checks.
    private static void CheckCacheReceipt(ApiTextTariff rate, decimal? expected, bool interim = false)
    {
        var root = Directory.CreateTempSubdirectory("chat-usage-quote-");
        try
        {
            const ChatApiProtocol protocol = ChatApiProtocol.ChatCompletions;
            var declared = new ApiModelDeclaration(null, null, null, null, true, true, null, null, DateTimeOffset.UtcNow)
                { TextTariff = rate };
            var saved = new ChatApiStore(root.FullName).SaveModel(null, false, "A", protocol,
                "https://openrouter.ai/api/v1", "plain", KeyA, new(), new(declared));
            var store = new ChatApiStore(root.FullName);
            var connection = store.Open(store.Require(saved.ScopeId), "aabbcc112233");
            const BindingFlags methods = BindingFlags.Static | BindingFlags.NonPublic;
            const BindingFlags members = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
            var client = typeof(ChatApiClient);
            var journal = client.Assembly.GetType("QwenLocalChat.Core.ApiUsageAttempt", true)!;
            var attempt = journal.GetMethod("Begin", methods)!.Invoke(null, [connection, false, null, true]);
            var adapter = client.GetMethod("Adapter", methods)!.Invoke(null, [protocol]);
            var reader = client.GetNestedType("Reply", BindingFlags.NonPublic)!;
            var reply = reader.GetConstructors(members).Single().Invoke([adapter, KeyA, null, null, attempt, null]);
            using var first = JsonDocument.Parse(interim ? """
                {"choices":[{"delta":{"content":"答"}}],"usage":{"prompt_tokens":1000,"prompt_tokens_details":{"cached_tokens":600},"completion_tokens":20}}
                """ : """
                {"choices":[{"delta":{"content":"答"}}],"usage":{"prompt_tokens":1000,"prompt_tokens_details":{"cached_tokens":600}}}
                """);
            using var last = JsonDocument.Parse(interim ? """
                {"choices":[{"delta":{"content":"复"},"finish_reason":"stop"}]}
                """ : """
                {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"completion_tokens":20}}
                """);
            var read = reader.GetMethod("Read", members)!;
            read.Invoke(reply, [first.RootElement, true]);
            read.Invoke(reply, [last.RootElement, true]);
            Check(reader.GetMethod("Complete", members)!.Invoke(reply, null) is ChatCompletionResult answer
                && answer.Content == (interim ? "答复" : "答")
                && ApiUsageSnapshot.Load(root.FullName).Entries is [{ Received: 1, PromptTokens: 1000, CompletionTokens: 20,
                    ProviderCost: null, EstimatedUsd: var estimated, Credits: true, PriceListedUtc: var date }]
                && estimated == expected && date == declared.ListedAt && answer.Interim.OutputTokens == interim,
                "The persisted receipt lost the cache breakdown, changed the reported cost or used a stale quote.");
        }
        finally { root.Delete(recursive: true); }
    }
}
