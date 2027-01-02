using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ApiSampleTests
{
    private static void Check(bool value, string label)
    {
        if (!value) throw new Exception("Trial " + label);
    }

    public static async Task Run()
    {
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        var root = Directory.CreateTempSubdirectory("samples-");
        var url = "http://127.0.0.1:" + ((IPEndPoint)server.LocalEndpoint).Port;
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var token = timeout.Token;
        int submissions = 0, queries = 0, downloads = 0;
        async Task<string> Reply(Task operation, string target, string data, bool credential = true, string expectedKey = "fixture-sample-only")
        {
            var accept = server.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(accept, operation) == operation) await operation;
            using var peer = await accept;
            using var stream = peer.GetStream();
            using var reader = new StreamReader(stream, Encoding.Latin1, leaveOpen: true);
            var verb = await reader.ReadLineAsync(token);
            Check(verb == target + " HTTP/1.1", "wrong path");
            if (verb!.StartsWith("POST")) submissions++; else if (credential) queries++; else downloads++;
            int length = 0, auth = 0;
            while (await reader.ReadLineAsync(token) is { Length: > 0 } line)
            {
                if (line.StartsWith("Content-Length: ")) length = int.Parse(line[16..]);
                if (line.StartsWith("Authorization: "))
                {
                    Check(line == "Authorization: Bearer " + expectedKey, "credential mismatch");
                    auth++;
                }
            }
            Check(auth == (credential ? 1 : 0), "download credential or missing key");
            var buffer = new char[length];
            if (length > 0) Check(await reader.ReadBlockAsync(buffer.AsMemory(), token) == length, "incomplete");
            var body = Encoding.UTF8.GetString(Encoding.Latin1.GetBytes(buffer));
            Check(!body.Contains("fixture-sample") && !body.Contains("private draft"), "echo");
            await stream.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: {data.Length}\r\n\r\n" + data), token);
            return body;
        }
        try
        {
            var chat = new ChatApiStore(root.FullName);
            var chatConnection = chat.OpenPreview(null, ChatApiProtocol.OpenAIChat, url + "/v1", "fixture-sample-only", "read");
            ChatApiClient.CheckImageSample(chatConnection, false);
            Check(!server.Pending(), "image chat preflight sent");
            var sample = ChatApiClient.TestModelAsync(chatConnection, false, TimeSpan.FromSeconds(10), token, includeImage: true);
            var sampleBody = await Reply(sample, "POST /v1/chat/completions",
                """{"choices":[{"message":{"role":"assistant","content":"black"},"finish_reason":"stop"}]}""");
            await sample;
            using var sampleData = JsonDocument.Parse(sampleBody);
            Check(sampleData.RootElement.GetProperty("messages")[0].GetProperty("content").ValueKind == JsonValueKind.Array,
                "image trial only sent text");
            var content = sampleData.RootElement.GetProperty("messages")[0].GetProperty("content");
            Check(content.GetArrayLength() == 2 && content[1].GetProperty("image_url").GetProperty("url")
                .GetString()!.StartsWith("data:image/png;base64,iVBOR"), "image payload");
            var responses = chat.OpenPreview(null, ChatApiProtocol.Responses, url + "/v1", "fixture-sample-only", "read");
            sample = ChatApiClient.TestModelAsync(responses, false, TimeSpan.FromSeconds(10), token, true);
            var responseBody = await Reply(sample, "POST /v1/responses",
                """{"status":"completed","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"black"}]}]}""");
            await sample;
            using var doc = JsonDocument.Parse(responseBody);
            Check(doc.RootElement.GetProperty("input")[0].GetProperty("content")[1].GetProperty("type").GetString() == "input_image" &&
                !doc.RootElement.GetProperty("store").GetBoolean(), "responses upload");
            var unsupported = chat.OpenPreview(null, ChatApiProtocol.Anthropic, url + "/v1", "fixture-sample-only", "read");
            try { await ChatApiClient.TestModelAsync(unsupported, false, TimeSpan.FromSeconds(10), token, true);
                throw new Exception("silent text fallback"); }
            catch (ChatApiRequestException) { }
            Check(submissions == 2 && !server.Pending(), "unsupported image protocol sent");
            Console.WriteLine("chat sample image: 1 Chat, 1 Responses, 0 unsupported fallback");
            submissions = 0;
            var video = new ChatApiStore(root.FullName, WorkspaceKind.Video);
            var profile = video.SaveModel(null, false, "private draft", ChatApiProtocol.DashScopeVideo,
                url + "/v1", "wan", "fixture-sample-only", new());
            MediaApiClient.CheckSample(video.Open(profile));
            Check(!server.Pending() && video.VideoTrial(profile) == VideoTrialState.None, "preflight side effect");
            Check(ApiUsageSnapshot.Load(root.FullName).Entries is [{ Trial: true, Received: 1 }, { Trial: true, Received: 1 }],
                "Preflight was billed, or an approved chat trial was lost.");
            var send = video.SubmitVideoTrialAsync(profile, token);
            var data = await Reply(send, "POST /v1/services/aigc/video-generation/video-synthesis",
                """{"output":{"task_id":"fixture-42"},"usage":{"cost":0.04}}""");
            using var job = JsonDocument.Parse(data);
            Check(job.RootElement.GetProperty("parameters").GetProperty("duration").GetInt32() == 2 &&
                !job.RootElement.GetProperty("input").TryGetProperty("media", out _), "not the synthetic task");
            await send;
            var reopened = new ChatApiStore(root.FullName, WorkspaceKind.Video);
            Check(reopened.VideoTrial(profile) == VideoTrialState.QueryOnly &&
                reopened.Load()!.Evidence.Received == ApiTrialReceipt.VideoId, "missing pending ID");
            try { await reopened.SubmitVideoTrialAsync(profile, token); throw new Exception("duplicate POST"); }
            catch (InvalidOperationException) { }
            try { reopened.RemoveService(profile); throw new Exception("lost trial on deletion"); }
            catch (InvalidOperationException) { }
            var get = reopened.QueryVideoTrialAsync(profile, token);
            await Reply(get, "GET /v1/tasks/fixture-42", """{"output":{"task_id":"fixture-42","task_status":"RUNNING"}}""");
            Check(await get == VideoPollStatus.Running, "running state");
            get = reopened.QueryVideoTrialAsync(profile, token);
            await Reply(get, "GET /v1/tasks/fixture-42", JsonSerializer.Serialize(new
                { output = new { task_id = "fixture-42", task_status = "SUCCEEDED", video_url = url + "/result" },
                  usage = new { cost = 0.04m, duration = 2.0m, output_video_duration = 2, input_video_duration = 0 } }));
            await Reply(get, "GET /result", "0000ftypisom" + new string('0', 42), false);
            Check(await get == VideoPollStatus.Completed && reopened.VideoTrial(profile) == VideoTrialState.None &&
                reopened.Load()!.Evidence.Received.HasFlag(ApiTrialReceipt.VideoDownload), "download stage");
            send = video.SubmitVideoTrialAsync(profile, token);
            await Reply(send, "POST /v1/services/aigc/video-generation/video-synthesis", """{"output":{}}""");
            try { await send; throw new Exception("missing ID considered successful"); } catch (InvalidDataException) { }
            Check(video.VideoTrial(profile) == VideoTrialState.Unconfirmed, "lost uncertain marker");
            try { await video.SubmitVideoTrialAsync(profile, token); throw new Exception("duplicate after uncertainty"); }
            catch (InvalidOperationException) { }
            video.EndVideoTrial(profile);
            Check(submissions == 2 && queries == 2 && downloads == 1 && !server.Pending(), "video counts");
            Console.WriteLine("video: 1 POST with ID, 2 GET status, 1 download, 1 separate POST with unknown outcome, 0 resubmits");

            foreach (var protocol in new[] { ChatApiProtocol.QwenMt, ChatApiProtocol.TranslationChat })
            {
                var connection = new ChatApiStore(root.FullName, WorkspaceKind.Hanhua)
                    .OpenPreview(null, protocol, url + "/v1", "fixture-sample-only", "mt");
                MediaApiClient.CheckSample(connection);
                Check(!server.Pending(), "translation preflight sent");
                var mt = MediaApiClient.SendSampleAsync(connection, false, token);
                var payload = await Reply(mt, "POST /v1/chat/completions",
                    """{"choices":[{"message":{"content":"[\"Morning\",\"Night\"]"}}]}""");
                using var parsed = JsonDocument.Parse(payload);
                Check(parsed.RootElement.TryGetProperty("translation_options", out _) == (protocol == ChatApiProtocol.QwenMt)
                    && parsed.RootElement.GetProperty("messages").GetArrayLength() == (protocol == ChatApiProtocol.QwenMt ? 1 : 2)
                    && await mt == ApiTrialReceipt.TranslationList, "translation contract");
                mt = MediaApiClient.SendSampleAsync(connection, false, token);
                await Reply(mt, "POST /v1/chat/completions", """{"choices":[{"message":{"content":"[\"One\"]"}}]}""");
                try { await mt; throw new Exception("short list accepted"); } catch (InvalidDataException) { }
            }
            var image = new ChatApiStore(root.FullName, WorkspaceKind.Image)
                .OpenPreview(null, ChatApiProtocol.OpenAIImages, url + "/v1", "fixture-sample-only", "paint");
            const string png = """{"data":[{"b64_json":"iVBORw0KGgoAAAANSUhEUgAAAQAAAAEAAQMAAABmvDolAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8YQUAAAAGUExURQAAAP///6XZn90AAAAJcEhZcwAADsMAAA7DAcdvqGQAAAAfSURBVGje7cEBDQAAAMKg909tDjegAAAAAAAAAAC+DSEAAAF/GZynAAAAAElFTkSuQmCC"}]}""";
            foreach (bool edit in new[] { false, true })
            {
                MediaApiClient.CheckSample(image, edit);
                Check(!server.Pending(), "image preflight sent");
                var paint = MediaApiClient.SendSampleAsync(image, edit, token);
                var body = await Reply(paint, edit ? "POST /v1/images/edits" : "POST /v1/images/generations", png);
                Check(body.Contains("reference-1.png") == edit && await paint == (edit ? ApiTrialReceipt.Edit : ApiTrialReceipt.Image),
                    "image operation");
            }
            Check(submissions == 8 && !server.Pending(), "unexpected request");
            var usage = ApiUsageSnapshot.Load(root.FullName);
            Check(usage.Unreadable == 0 && usage.Entries.Count == 12 &&
                usage.Entries.All(i => i.Trial && i.SessionId == null) && usage.Entries.Count(i => i.Query) == queries &&
                usage.Entries.Count(i => i is { Workspace: WorkspaceKind.Video, Query: false, Unknown: 1 }) == 1 &&
                usage.Entries.Count(i => i is { Workspace: WorkspaceKind.Hanhua, Received: 1 }) == 2 &&
                usage.Entries.Count(i => i is { Workspace: WorkspaceKind.Hanhua, Unknown: 1 }) == 2 &&
                usage.Entries.Count(i => i is { Workspace: WorkspaceKind.Image, Received: 1 }) == 2,
                "Trial requests, lookups, failures or project usage were mixed.");
            Check(usage.Entries.Count(e => e.ProviderCost.HasValue) == 1 &&
                usage.Entries.Single(e => e.ProviderCost == 0.04m) is { Trial: true, Workspace: WorkspaceKind.Video, Query: false },
                "Submission and lookup both billed the same video sample.");
            Console.WriteLine("translation: 2 list receipts, 2 short lists rejected; image: 1 generation, 1 edit; preflight: 0 requests");

            // Identical model names on two saved services. Preview traffic must not open a
            // conversation scope, but an exact saved target should be identifiable on the bill.
            var first = chat.SaveModel(null, false, "Cloud", ChatApiProtocol.OpenAIChat,
                url + "/v1", "read", "fixture-sample-only", new());
            var second = chat.SaveModel(null, false, "Cloud", first.Protocol,
                url + "/v1", "read", "fixture-sample-only", new());
            foreach (var target in new[] { first, second, first })
            {
                var preview = chat.OpenPreview(target, target.Protocol, url + "/v1", "", "read", new());
                Check(preview.Profile.ScopeId != target.ScopeId && preview.Profile.ServiceId != target.ServiceId,
                    "Preview reused the active identity.");
                var body = ChatApiClient.TestModelAsync(preview, false, TimeSpan.FromSeconds(8), token);
                await Reply(body, "POST /v1/chat/completions",
                    """{"choices":[{"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}],"usage":{"cost":0.02}}""");
                await body;
            }
            var grouped = ApiUsageSnapshot.Load(root.FullName).Entries.Where(e => e.Workspace == WorkspaceKind.Chat).ToArray();
            Check(grouped.Count(e => e.ScopeId == first.ScopeId && e.ServiceId == first.ServiceId) == 2 &&
                grouped.Count(e => e.ScopeId == second.ScopeId && e.ServiceId == second.ServiceId) == 1 &&
                grouped.All(e => e.Trial && e.SessionId == null) && grouped.Sum(e => e.ProviderCost) == 0.06m,
                "Cannot match repeated saved trials to the correct connection.");
            var draftIndex = 0;
            foreach (var draft in new[] {
                chat.OpenPreview(first, first.Protocol, url + "/v1", "", "read", new(70)),
                chat.OpenPreview(first, first.Protocol, url + "/v1", "", "other"),
                chat.OpenPreview(first, first.Protocol, url + "/v1", "draft-only-key", "read"),
                chat.OpenPreview(first, first.Protocol, url + "/other", "fixture-sample-only", "read"),
                chat.OpenPreview(first, ChatApiProtocol.ChatCompletions, url + "/v1", "fixture-sample-only", "read")
            })
            {
                var tx = ChatApiClient.TestModelAsync(draft, false, TimeSpan.FromSeconds(8), token);
                await Reply(tx, "POST " + draft.Profile.Endpoint.AbsolutePath,
                    """{"choices":[{"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]}""",
                    expectedKey: draftIndex++ == 2 ? "draft-only-key" : "fixture-sample-only");
                await tx;
            }
            grouped = ApiUsageSnapshot.Load(root.FullName).Entries.Where(e => e.Workspace == WorkspaceKind.Chat).ToArray();
            Check(grouped.Length == 10 && grouped.Count(e => e.ScopeId == first.ScopeId || e.ScopeId == second.ScopeId) == 3
                && grouped.All(e => e.Trial && e.SessionId == null), "A changed draft was attributed to the saved model.");
            foreach (var (area, protocol) in new[]{ (WorkspaceKind.Image, ChatApiProtocol.OpenAIImages),
                         (WorkspaceKind.Hanhua, ChatApiProtocol.QwenMt), (WorkspaceKind.Hanhua, ChatApiProtocol.TranslationChat) })
            {
                var store = new ChatApiStore(root.FullName, area);
                var saved = store.SaveModel(null, false, "Private label", protocol, url + "/v1", "same", "fixture-sample-only", new());
                var draft = store.OpenPreview(saved, protocol, url + "/v1", "", "same");
                var tx = MediaApiClient.SendSampleAsync(draft, false, token);
                if (area == WorkspaceKind.Image)
                    await Reply(tx, "POST /v1/images/generations", png);
                else
                    await Reply(tx, "POST /v1/chat/completions",
                        """{"choices":[{"message":{"content":"[\"Morning\",\"Night\"]"}}]}""");
                await tx;
                var row = ApiUsageSnapshot.Load(root.FullName).Entries.Single(e => e.ScopeId == saved.ScopeId);
                Check(row.Trial && row.SessionId == null && row.ServiceId == saved.ServiceId && row.Workspace == area,
                    "workspace trial ownership");
            }
            var all = string.Join("", Directory.GetFiles(Path.Combine(root.FullName, "data", "api-usage")).Select(File.ReadAllText));
            Check(!new[] { "Private label", "fixture-sample-only", "draft-only-key", "localhost", "/v1", "127.0.0.1" }
                .Any(all.Contains), "private fields in usage data");
            Console.WriteLine("saved chat trials 2+1, draft controls 5, image and translation models 3, no draft IDs inherited");
        }
        finally { root.Delete(true); }
    }
}
