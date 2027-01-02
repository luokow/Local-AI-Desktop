using System.Text.Json;
using QwenLocalChat.Core;

internal static class ApiUsageTests
{
    public static void Restored()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-counts-");
        const string scope = "11111111222233334444555555555555";
        const string owner = "ab12ab12ab12";
        try
        {
            var history = root.CreateSubdirectory("data/api-usage");
            var good = new ApiUsageEntry(WorkspaceKind.Chat, scope, scope, owner, DateTimeOffset.UtcNow,
                1, 1, 0, PromptTokens: 101, CompletionTokens: 4, ProviderCost: 0);
            void Append(ApiUsageEntry e) => File.WriteAllText(Path.Combine(history.FullName,
                Guid.NewGuid().ToString("N") + ".json"), JsonSerializer.Serialize(e));
            Check(!JsonSerializer.Serialize(good).Contains("\"Interim\"", StringComparison.Ordinal),
                "Complete usage changed the format of ordinary historical rows.");
            Append(good);
            var rolling = good with { SessionId = "ccaabbddaabb", Interim = new(true, true) };
            Append(rolling);
            Append(rolling with { CompletionTokens = null });
            Append(rolling with { ProviderCost = null });
            Append(rolling with { Credits = true, PriceListedUtc = good.StartedUtc, EstimatedUsd = 0.001m });
            Append(good with { SessionId = "dd12dd12dd12", ProviderCost = 0.2m });
            Append(good with { Received = 0, Unknown = 1, PromptTokens = null, CompletionTokens = null, ProviderCost = null });
            Append(good with { Workspace = WorkspaceKind.Video, Query = true });
            Append(good with { Unknown = 1 });
            File.WriteAllText(Path.Combine(history.FullName, Guid.NewGuid().ToString("N") + ".json"), "{");
            var mt = root.CreateSubdirectory("data/hanhua-api-batches");
            const string job = "1234567890abcdef";
            File.WriteAllText(Path.Combine(mt.FullName, job + ".json"), JsonSerializer.Serialize(new
            {
                version = 1, scope_id = scope, job_id = job, session_id = owner, updated_utc = DateTimeOffset.UtcNow,
                sent = 7, received = 6, saved = 5, unknown = 1, limit = 10
            }));
            var all = ApiUsageSnapshot.Load(root.FullName);
            Check(all.Unreadable == 5 && all.Entries.Count == 6 && all.Entries.Contains(rolling), "Discarded or corrupt rows were counted as valid.");
            var mine = all.Entries.Where(e => e.Workspace == WorkspaceKind.Chat && e.SessionId == owner).ToArray();
            Check(mine.Length == 2 && mine.Single(e => e.Received == 1).ProviderCost == 0
                && mine.Single(e => e.Unknown == 1).ProviderCost is null, "Missing usage became free or leaked across drafts.");
            Check(all.Entries.Single(e => e.Workspace == WorkspaceKind.Hanhua) is
                { Attempted: 7, Received: 6, Saved: 5, Unknown: 1, Limit: 10, Rejected: 0, ProviderCost: null },
                "Translation accounting confused receipt, save or unknown.");
            Check(all.Entries.Count(e => e.Query) == 1, "A lookup was counted as a new request.");
        }
        finally { root.Delete(true); }
    }

    public static void ContextLimits()
    {
        static ChatApiProfile Profile(ChatApiProtocol protocol, string host = "api.example")
            => new(new Uri($"https://{host}/v1"), "fixture", "scope") { Protocol = protocol, ContextWindowTokens = 8192 };
        var unknown = Profile(ChatApiProtocol.OpenAIChat);
        Check(ApiContextBudget.For(unknown, ["four"]) is { OutputLimit: null, EstimatedTextTokens: 1, EstimatedSpare: null },
            "An unsent output limit was taken from local settings.");
        var limited = unknown with { Options = new(2000) };
        Check(ApiContextBudget.For(limited, ["four"]) is { OutputLimit: 2000, EstimatedSpare: 6191 } &&
            ApiContextBudget.For(limited, ["four"], true).EstimatedSpare == null, "The text estimate hid image uncertainty.");
        var claude = Profile(ChatApiProtocol.Anthropic) with { Evidence = new(new(8192, "max_input_tokens", null,
            null, null, null, null, null, DateTimeOffset.UtcNow)) };
        Check(ApiContextBudget.For(claude, ["four"]) is { OutputLimit: 4096, InputLimitOnly: true, EstimatedSpare: 8191 },
            "Claude's default disappeared, or the output limit was charged against the input-only limit.");
        Check(ApiContextBudget.For(claude with { Options = new(55) }, ["four"]).OutputLimit == 55,
            "Claude's default replaced a configured limit.");
        var deep = Profile(ChatApiProtocol.ChatCompletions, "api.deepseek.com");
        Check(ApiContextBudget.For(deep, ["北岸多云。", "abcde"]) is { Characters: 10, EstimatedTextTokens: 5 } &&
            ApiContextBudget.For(unknown, ["北岸多云。"]).EstimatedTextTokens is null &&
            ApiContextBudget.For(deep, ["🦋"]) is { Characters: 1, EstimatedTextTokens: null },
            "Unsupported languages, emoji or endpoints were miscounted.");
    }

    public static void Prices()
    {
        var open = new Uri("https://openrouter.ai/api/v1/chat/completions");
        static ApiTextTariff? Parse(Uri endpoint, string model)
        {
            using var json = JsonDocument.Parse(model);
            return ApiTextTariff.Read(endpoint, json.RootElement);
        }
        const string priced = """{"pricing":{"prompt":"0.000002","completion":"0.00001","request":"0.0004"}}""";
        Check(Parse(open, priced)?.Estimate(123, 7) == 0.000716m, "Prices are per token, with a per-request fee.");
        Check(Parse(open, priced)?.Estimate(123, null) == null, "Missing output count became zero.");
        Check(Parse(open, """{"pricing":{"prompt":"0","completion":"0"}}""")?.Estimate(9, 4) == 0m, "Explicit free rates lost.");
        foreach (var url in new[] { "https://openrouter.ai.example/api/v1", "http://openrouter.ai/api/v1",
                   "https://models.example/api", "https://openrouter.ai:444/api/v1" })
            Check(Parse(new Uri(url), priced) is null, "An unrelated endpoint was assigned a USD quote.");
        foreach (string row in new[] {
            """{"pricing":{"prompt":"-1","completion":"-1"}}""",
            """{"pricing":{"prompt":"0.01","completion":"0.01","overrides":[{}]}}""",
            """{"pricing":{"prompt":"0.01"}}""",
            """{"pricing":{"prompt":"0.01","completion":"0.01","request":"??"}}""",
            """{"pricing":{"prompt":"1e309","completion":"1"}}""",
            """{"pricing":{"prompt":"0.000000000000000000000000000000001","completion":"0"}}""",
            """{"pricing":{"prompt":"0.01","completion":"0.01","input_cache_read":"0.00001"}}""",
            """{"pricing":{"prompt":1,"completion":1}}""", "{}" })
            Check(Parse(open, row) is null, "Unknown rates or conditional prices were represented as a fixed quote.");
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
