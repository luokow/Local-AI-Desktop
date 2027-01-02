using System.Globalization;
using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiClientTests
{
    // Check the durable representation as well as the model the UI gets on reopening.
    private static JsonElement Restriction(string body, string? retry = "17")
    {
        JsonElement surface = default;
        var error = Exchange(false, body, "429 Too Many Requests", retryAfter: retry, inspect: root =>
        {
            var snapshot = ApiUsageSnapshot.Load(root);
            var row = snapshot.Entries.Single();
            Check(snapshot.Unreadable == 0 && row is { HttpStatus: 429, Attempted: 1, Rejected: 1, Unknown: 0, Received: 0 },
                "A provider rejection was lost or counted twice.");
            var file = Directory.GetFiles(Path.Combine(root, "data", "api-usage"), "*.json").Single();
            var raw = File.ReadAllText(file);
            Check(!raw.Contains(Key) && !raw.Contains(Hidden) && !raw.Contains("天色") && !raw.Contains("exceeded")
                && !raw.Contains("quota") && !raw.Contains("limit_error"), "Provider or prompt text reached the ledger.");
            var stored = JsonSerializer.Deserialize<JsonElement>(raw);
            var loaded = JsonSerializer.SerializeToElement(row);
            Check(stored.TryGetProperty("Limits", out var info)
                && loaded.TryGetProperty("Limits", out var view) && JsonElement.DeepEquals(view, info),
                "HTTP 429 lost its cause on reopen.");
            surface = info.EnumerateArray().Single();
            Check(surface.GetProperty("Count").GetInt32() == 1, "Repeated cost for one request.");
        }).Failure();
        Check(error is ChatApiRequestException { StatusCode: 429 }, "A malformed reason changed the HTTP result.");
        return surface;
    }

    public static void LimitHistory()
    {
        foreach (var (code, reason) in new[]
        {
            ("rate_limit_exceeded",1), ("Throttling.Concurrency",1), ("credit_balance_exhausted",2),
            ("project_spend_limit_exceeded",3), ("api_key_spend_limit_exceeded",4),
            ("organization_spend_limit_exceeded",5), ("organization_usage_limit_exceeded",6),
            ("insufficient_quota",7), ("Throttling.AllocationQuota",7), (Hidden,0)
        })
        {
            var row = Restriction(JsonSerializer.Serialize(new { error = new { code, message = Hidden, trace = Key } }));
            Check(row.GetProperty("Reason").GetInt32() == reason, "Wrong rejection category.");
            var time = row.TryGetProperty("RetryAtUtc", out var wait) && wait.ValueKind != JsonValueKind.Null;
            Check(time == (reason == 1), "An unverified quota reset time was shown.");
        }
        foreach (var status in new[] { "401 Unauthorized", "408 Request Timeout", "503 Service Unavailable" })
        {
            var result = Exchange(false, """{"error":{"code":"rate_limit_exceeded"}}""", status,
                retryAfter: "17", inspect: root =>
            {
                var row = ApiUsageSnapshot.Load(root).Entries.Single();
                Check(!JsonSerializer.SerializeToElement(row).TryGetProperty("Limits", out _)
                    && row.Rejected == (status.StartsWith("401") ? 1 : 0) && row.Unknown + row.Rejected == 1,
                    "A non-429 response inherited a restriction.");
            });
            Check(result.Error is ChatApiRequestException, "Expected failure.");
        }
    }

    public static void LimitTime()
    {
        const string body = """{"error":{"type":"rate_limit_error","message":"fixture-private-detail"}}""";
        var start = DateTimeOffset.UtcNow;
        var stamp = Restriction(body).GetProperty("RetryAtUtc").GetDateTimeOffset();
        Check(stamp.Offset == TimeSpan.Zero && stamp >= start.AddSeconds(17) && stamp <= DateTimeOffset.UtcNow.AddSeconds(18),
            "Retry-After seconds were not anchored to receipt time.");
        var header = start.AddHours(1).ToString("R", CultureInfo.InvariantCulture);
        Check(Restriction(body, header).GetProperty("RetryAtUtc").GetDateTimeOffset().ToString("R") == header,
            "HTTP-date was treated as a delay.");
        foreach (var value in new string?[] { null, "0", "-7", "86401", Hidden, start.AddDays(-1).ToString("R") })
        {
            var info = Restriction(body, value);
            Check(info.GetProperty("Reason").GetInt32() == 1 && (!info.TryGetProperty("RetryAtUtc", out var wait)
                || wait.ValueKind == JsonValueKind.Null), "Used a missing, invalid, excessive or expired wait.");
        }
        foreach (var bad in new[] { "{}", "malformed", """{"error":{"code":"\ud800"}}""",
            """{"message":"project_spend_limit_exceeded"}""", new string('x', 32768) })
            Check(Restriction(bad).GetProperty("Reason").GetInt32() == 0, "Guessed the cause from an unsafe value.");
    }

    public static void LimitWriteBoundary() => LimitWriteBoundaryAsync().GetAwaiter().GetResult();

    private static async Task LimitWriteBoundaryAsync()
    {
        foreach (var scenario in new[] { "cancel", "hold-status", "hold-cause" })
        {
            using var timer = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            using var stop = CancellationTokenSource.CreateLinkedTokenSource(timer.Token);
            using var endpoint = Listen();
            var root = Directory.CreateTempSubdirectory("local-ai-limits-");
            FileStream? held = null;
            try
            {
                var token = timer.Token;
                var api = new ChatApiStore(root.FullName);
                var profile = api.Save(Address(endpoint) + "/route/v1/", "fixture-model-X", Key);
                ChatMessage[] messages = [new("user", "天色？"), new("assistant", "晴。"), new("user", "去哪？")];
                var task = ChatApiClient.CompleteAsync(api.Open(profile), messages, false,
                    TimeSpan.FromSeconds(9), null, stop.Token);
                using var peer = await endpoint.AcceptTcpClientAsync(token);
                using var socket = peer.GetStream();
                await CheckRequestAsync(socket, false, token);
                var folder = Path.Combine(root.FullName, "data", "api-usage");
                FileStream Hold() => File.Open(Directory.GetFiles(folder, "*.json").Single(),
                    FileMode.Open, FileAccess.Read, FileShare.Read);
                if (scenario == "hold-status") held = Hold();
                const string body = """{"error":{"code":"credit_balance_exhausted"}}""";
                var headers = $"HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\nContent-Length: {body.Length}\r\nConnection: close\r\n\r\n";
                await socket.WriteAsync(System.Text.Encoding.ASCII.GetBytes(headers), token);
                if (scenario != "hold-status")
                {
                    // Hold the body open until the HTTP status itself has reached disk.
                    while (ApiUsageSnapshot.Load(root.FullName).Entries.Single().HttpStatus != 429)
                        await Task.Delay(15, token);
                    Check(!task.IsCompleted, "Client returned before reading the refusal.");
                    if (scenario == "hold-cause") held = Hold();
                }
                if (scenario == "cancel") stop.Cancel();
                else await socket.WriteAsync(System.Text.Encoding.ASCII.GetBytes(body), token);
                try
                {
                    await task;
                    throw new Exception("Accepted a refusal.");
                }
                catch (OperationCanceledException) when (scenario == "cancel" && !timer.IsCancellationRequested) { }
                catch (ChatApiRequestException error) when (scenario != "cancel")
                {
                    Check(error.StatusCode == 429 && error.Message.Contains("余额"), "Lost the visible 429 cause.");
                }
                held?.Dispose();
                var row = ApiUsageSnapshot.Load(root.FullName).Entries.Single();
                if (OperatingSystem.IsWindows() || scenario == "cancel")
                {
                    Check(row.Limits == null && (scenario == "hold-status"
                        ? row is { Unknown: 1, HttpStatus: null, Rejected: 0 }
                        : row is { Unknown: 0, HttpStatus: 429, Rejected: 1 }),
                        "Did not retain the last durable accounting state.");
                }
                Check(!endpoint.Pending() && !Directory.EnumerateFiles(folder, "*.tmp").Any(),
                    "A failed update triggered another POST or leaked a writer.");
            }
            finally
            {
                stop.Cancel();
                held?.Dispose();
                root.Delete(true);
            }
        }
    }

    public static void BatchLimitHistory()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-limit-");
        try
        {
            const string scope = "11111111222233334444555555555555";
            const string job = "111111112222";
            var folder = root.CreateSubdirectory("data/hanhua-api-batches");
            var path = Path.Combine(folder.FullName, job + ".json");
            JsonElement Load(object? counts)
            {
                var raw = new Dictionary<string, object> {
                    ["version"]=1,["job_id"]=job,["session_id"]="abc123def456",["scope_id"]=scope,
                    ["updated_utc"]=DateTimeOffset.UtcNow,["sent"]=8,["received"]=2,["saved"]=2,["unknown"]=1,["limit"]=10
                };
                if (counts != null) raw["rejected_429"] = counts;
                File.WriteAllText(path, JsonSerializer.Serialize(raw));
                var restored = ApiUsageSnapshot.Load(root.FullName);
                Check(restored.Unreadable == 0 && restored.Entries.Single() is
                    { Received: 2, Saved: 2, Attempted: 8, Unknown: 1, Rejected: 5, HttpStatus: null, Query: false },
                    "Optional batch notes overrode actual request counts.");
                return JsonSerializer.SerializeToElement(restored.Entries.Single());
            }
            var counts = new[] { 1, 1, 1, 1, 0, 0, 0, 0 };
            Check(Load(counts).TryGetProperty("Limits", out var detail), "Batch lost the individual 429 totals.");
            var items = detail.EnumerateArray().ToArray();
            Check(items.Select(x => x.GetProperty("Reason").GetInt32()).SequenceEqual(new[] { 0, 1, 2, 3 })
                && items.All(x => x.GetProperty("Count").GetInt32() == 1), "Mixed reasons or miscounted another rejection.");
            foreach (var wrong in new object?[] { null, new[] { 1 }, new[] { 0, 6, 0, 0, 0, 0, 0, 0 },
                new[] { 2, -1, 1, 1, 0, 0, 0, 0 }, new object[] { true, 0, 0, 0, 0, 0, 0, 0 },
                new[] { 0,int.MaxValue, int.MaxValue, 0, 0, 0, 0, 0 } })
                Check(!Load(wrong).TryGetProperty("Limits", out _), "Invalid batch metadata was accepted.");
            File.Delete(path);
            var history = root.CreateSubdirectory("data/api-usage");
            var old = new ApiUsageEntry(WorkspaceKind.Chat, scope, scope, null, DateTimeOffset.UtcNow,
                1, 0, 0, Rejected: 1, HttpStatus: 429);
            File.WriteAllText(Path.Combine(history.FullName, "old.json"), JsonSerializer.Serialize(old));
            Check(ApiUsageSnapshot.Load(root.FullName).Entries.Single() == old,
                "An old HTTP 429 was relabeled from unrelated batch data.");
        }
        finally { root.Delete(true); }
    }
}
