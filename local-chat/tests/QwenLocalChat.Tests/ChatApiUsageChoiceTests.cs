using QwenLocalChat.Core;

internal static partial class ChatApiWireTests
{
    public static void UsageTailIdentity() => UsageTailIdentityAsync().GetAwaiter().GetResult();

    private static async Task UsageTailIdentityAsync()
    {
        const string start = """data: {"id":"gen-A","choices":[{"index":0,"delta":{"content":"河"}}]}""";
        const string end = """data: {"choices":[{"index":0,"delta":{"content":"岸"},"finish_reason":"length"}]}""";
        const string echo = """data: {"id":"gen-A","choices":[{"index":0,"delta":{},"finish_reason":"length"}],"usage":{"completion_tokens":7,"cost":0}}""";
        const string standard = """data: {"id":"gen-B","choices":[],"usage":{"completion_tokens":23,"cost":0.29}}""";
        var prefix = start + "\n\n" + end + "\n\n";
        foreach (var bad in new[] { standard, echo.Replace("gen-A", "gen-B") })
        {
            var other = await Metered(ChatApiProtocol.OpenAIChat, prefix + bad + "\n\n" + Done);
            Console.WriteLine($"CHAT foreign usage received={other.Row.Received} output={other.Row.CompletionTokens} cost={other.Row.ProviderCost}");
            Check(other.Error is ChatApiRequestException && other.Preview == "河岸"
                && other.Row is { Received: 0, Unknown: 1, CompletionTokens: null, ProviderCost: null },
                "Another completion supplied usage for this answer.");
            Check(other.Error is ChatApiRequestException error && error.Message.Contains("答复编号") &&
                error.EnglishMessage.Contains("completion IDs") && !error.Message.Contains("gen-") &&
                !error.EnglishMessage.Contains("gen-"), "Mixed completion IDs must explain the failure without displaying either ID.");
        }
        var same = await Metered(ChatApiProtocol.OpenAIChat, prefix + echo + "\n\n" + Done, holdOpen: true);
        Check(same.Answer is { Content: "河岸", FinishReason: "length", CompletionTokens: 7, ApiCost: 0m }
            && same.Row is { Received: 1, CompletionTokens: 7, ProviderCost: 0m }, "A missing ID on a compatible frame changed the response.");
        var invalid = await Metered(ChatApiProtocol.OpenAIChat, prefix + standard.Replace("\"gen-B\"", "123") + "\n\n" + Done);
        Check(invalid.Error is ChatApiRequestException && invalid.Row is { Unknown: 1, Received: 0, CompletionTokens: null, ProviderCost: null },
            "An invalid ID on a usage-only frame was treated as a missing ID.");
        var mixed = await Metered(ChatApiProtocol.ChatCompletions, start + "\n\n" +
            "data: {\"id\":\"gen-B\",\"choices\":[{\"delta\":{\"content\":\"另一稿\"},\"finish_reason\":\"stop\"}]}\n\n" + Done);
        Check(mixed.Error is ChatApiRequestException { IsTransportInterruption: false } && mixed.Preview == "河"
            && mixed.Row is { Unknown: 1, Received: 0 }, "Text from a different completion leaked into the preview.");
    }

    public static void UsageTailGuards() => UsageTailGuardsAsync().GetAwaiter().GetResult();

    private static async Task UsageTailGuardsAsync()
    {
        const string terminal = """data: {"choices":[{"index":0,"delta":{"content":"岸"},"finish_reason":"stop","native_finish_reason":"end_turn"}]}""";
        const string valid = """data: {"choices":[{"index":0,"delta":{"content":""},"finish_reason":"stop","native_finish_reason":"end_turn"}],"usage":{"completion_tokens":9}}""";
        const string bill = ""","usage":{"completion_tokens":9}""";
        var failed = new List<string>();
        foreach (var (label, tail) in new (string, string)[]
        {
            ("no usage", valid.Replace(bill, "")),
            ("empty usage", valid.Replace(bill, ""","usage":{}""")),
            ("negative count", valid.Replace("tokens\":9", "tokens\":-9")),
            ("different reason", valid.Replace("\"stop\"", "\"length\"")),
            ("different native reason", valid.Replace("end_turn", "max_tokens")),
            ("different slot", valid.Replace("index\":0", "index\":1")),
            ("second answer", valid.Replace("content\":\"\"", "content\":\"extra\"")),
            ("second role", valid.Replace("content\":\"\"", "role\":\"user\"")),
            ("tool", valid.Replace("content\":\"\"", "tool_calls\":[{}]")),
            ("reasoning", valid.Replace("content\":\"\"", "reasoning_content\":\"private-service-error\"")),
            ("message", valid.Replace("\"delta\":", "\"message\":{\"content\":\"other\"},\"delta\":")),
            ("provider error", valid.Replace(bill, bill + ""","error":{"message":"private-service-error"}""")),
            ("bad content type", valid.Replace("content\":\"\"", "content\":[]")),
            ("bad reason type", valid.Replace("\"stop\"", "1")),
            ("bad role type", valid.Replace("content\":\"\"", "role\":123")),
            ("duplicate", valid + "\n\n" + valid.Replace("tokens\":9", "tokens\":37")),
        })
        {
            var check = await Metered(ChatApiProtocol.ChatCompletions, terminal + "\n\n" + tail + "\n\n" + Done);
            if (check.Error is not ChatApiRequestException { IsTransportInterruption: false } || check.Preview != "岸"
                || check.Row is not { Received: 0, Unknown: 1 } || check.Row.CompletionTokens != (label == "duplicate" ? 9 : (int?)null))
                failed.Add(label);
        }
        Check(failed.Count == 0, "Not a usage-only footer: " + string.Join(", ", failed));
    }

    public static void UsageTailChat() => UsageTailChatAsync().GetAwaiter().GetResult();

    private static async Task UsageTailChatAsync()
    {
        // OpenRouter's final usage choice repeats the same finish_reason with no more text.
        const string first = """
            data: {"id":"gen-fixture","choices":[{"index":0,"delta":{"role":"assistant","content":"渡口"},"finish_reason":null}],"usage":{"prompt_tokens":17,"completion_tokens":2,"cost":0.01}}

            """;
        const string end = """data: {"id":"gen-fixture","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":"stop","native_finish_reason":"stop"}]}""";
        const string report = """data: {"id":"gen-fixture","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":"stop","native_finish_reason":"stop"}],"usage":{"prompt_tokens":17,"completion_tokens":9,"cost":0.04}}""";
        const string standard = """data: {"id":"gen-fixture","choices":[],"usage":{"prompt_tokens":17,"completion_tokens":9,"cost":0.04}}""";
        foreach (var protocol in new[] { ChatApiProtocol.ChatCompletions, ChatApiProtocol.AzureOpenAI, ChatApiProtocol.XApiKeyChat })
        foreach (var tail in new[] { standard, report, report.Replace("\"content\":\"\"", "\"content\":\"\",\"tool_calls\":[]") })
        {
            var read = await Metered(protocol, first + "\n" + end + "\n\n" + tail + "\n\n" + Done);
            Console.WriteLine($"CHAT usage repeated={tail != standard} preview={read.Preview} received={read.Row.Received} unknown={read.Row.Unknown} output={read.Row.CompletionTokens} cost={read.Row.ProviderCost} protocol={protocol} error={read.Error?.Message}");
            Check(read.Preview == "渡口" && read.Answer is { Content: "渡口", FinishReason: "stop",
                    PromptTokens: 17, CompletionTokens: 9, ApiCost: 0.04m } && read.Answer.Interim == default
                && read.Row is { Received: 1, Unknown: 0, PromptTokens: 17, CompletionTokens: 9, ProviderCost: 0.04m }
                && read.Row.Interim == default, "A final Chat usage choice discarded the answer or left the early counters.");
        }
    }

    public static void UsageTailComparison() => UsageTailComparisonAsync().GetAwaiter().GetResult();

    private static async Task UsageTailComparisonAsync()
    {
        using var a = Listen();
        using var b = Listen();
        using var guard = new CancellationTokenSource(Deadline);
        var root = Directory.CreateTempSubdirectory("usage-choice-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var first = store.SaveModel(null, false, "A", ChatApiProtocol.ChatCompletions, Address(a), "shared", KeyA, new());
            var second = store.SaveModel(null, false, "B", ChatApiProtocol.ChatCompletions, Address(b), "shared", KeyB, new());
            var pair = new ChatApiComparison(store, "C", null, first, second, true, Deadline);
            var send = pair.A.SendAsync(guard.Token);
            using var peer = await Receive(a, send, "Authorization", KeyA,
                """{"model":"shared","stream":true,"messages":[{"role":"user","content":"C"}]}""", guard.Token);
            var bill = """data: {"choices":[{"delta":{"content":null},"finish_reason":"length"}],"usage":{"cost":0.03}}""";
            await Respond(peer, "text/event-stream", First + Last + "\n" + bill + "\n\n" + Done, guard.Token);
            Check(await send is { Content: "江面", FinishReason: "length", ApiCost: 0.03m, CompletionTokens: null }
                && pair.A.State == ChatApiComparison.Status.Received && pair.B.State == ChatApiComparison.Status.Pending,
                "A cost-only footer discarded a comparison or changed the other target.");
            Check(ApiUsageSnapshot.Load(root.FullName).Entries is [{ Received: 1, Trial: false, ProviderCost: 0.03m } row]
                && row.SessionId == pair.A.SessionId && row.ScopeId == first.ScopeId && !a.Pending() && !b.Pending(),
                "A comparison was retried or charged to the wrong target.");
        }
        finally { guard.Cancel(); root.Delete(recursive: true); }
    }
}
