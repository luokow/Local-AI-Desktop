using System.Net;
using System.Net.Sockets;
using System.Text;
using QwenLocalChat.Core;

internal static class LocalSetupTests
{
    private static void Require(bool value, string message)
    {
        if (!value) throw new Exception(message);
    }

    private static SetupDraft Fixture(string dir)
    {
        var paths = new AppPaths(Path.Combine(dir, "local-chat"), dir, Path.Combine(dir, "runtime"),
            "", "", "", "", "", "", "", "", "", Path.Combine(dir, "scripts", "mcp-server.mjs"),
            "", "", Path.Combine(dir, "runtime", "video.json"), Path.Combine(dir, "runtime", "config.yaml"));
        var service = new ModelServiceConfig
        {
            SchemaVersion = 1, BindHost = "127.0.0.1", Port = 18135, ModelAlias = "private-alias",
            ModelPath = "中文 模型-00002-of-00002.gguf", ServerExecutable = "engine.exe",
            ContextSize = 8192, ParallelSlots = 4, StartupTimeoutSeconds = 30
        };
        var video = new VideoModelProfile("a", "fixture", "comfyui-workflow",
            new("127.0.0.1", 8188, dir, Path.Combine(dir, "output")), "graph.json", ["DemoNode"], null!, null!);
        return new(paths, service, service with { ModelPath = Path.Combine(dir, "fill.gguf") },
            video, dir, Path.Combine(dir, "py.exe"), Path.Combine(dir, "mit"), false);
    }

    private static string Write(string root, string path, string body = "fixture")
    {
        var full = Path.Combine(root, path);
        Directory.CreateDirectory(Path.GetDirectoryName(full)!);
        File.WriteAllText(full, body);
        return full;
    }

    private static SetupImagePaths Unused() => throw new Exception("other task accessed the image engine");

    public static void Dependencies()
    {
        var root = Directory.CreateTempSubdirectory("setup-").FullName;
        try
        {
            var draft = Fixture(root);
            LocalSetupReport Inspect(SetupTask task) => LocalSetup.Inspect(draft, task, Unused, default);
            Write(root, "engine.exe");
            var second = Write(root, draft.Text.ModelPath);
            var partial = Inspect(SetupTask.Chat);
            Require(partial.Items[0].State == SetupState.Present && partial.Items[1].State == SetupState.Missing
                && partial.Items[1].Name.EndsWith("-00001-of-00002.gguf") && partial.Items[2].State == SetupState.Present
                && partial.ModelBytes is null, "selected shard must not stand in for the set");
            try { TextModelProfileImport.ResolveSelectedGguf(second); throw new Exception("broken import passed"); }
            catch (InvalidOperationException ex) when (ex.Message.Contains("00001-of-00002")) { }
            var first = Write(root, "中文 模型-00001-of-00002.gguf");
            Require(Inspect(SetupTask.Client).ModelBytes == 14 && TextModelProfileImport.ResolveSelectedGguf(second) == first,
                "complete shard size and manual import");
            Write(root, "engine.exe", "");
            Require(Inspect(SetupTask.Chat).Items[0].State == SetupState.Empty, "empty engine");
            var remote = draft with { Text = draft.Text with { ModelPath = @"\\invalid.example\share\foreign.gguf" } };
            Require(LocalSetup.Inspect(remote, SetupTask.Chat, Unused, default).Items.Last().State == SetupState.Unknown,
                "remote drive must stay unknown");
            var other = draft with { Text = draft.Text with { ModelPath = Path.Combine(root, "other-pc", "moved.gguf") } };
            Require(LocalSetup.Inspect(other, SetupTask.Chat, Unused, default).Items.Last().State == SetupState.Missing,
                "moved local drive");
            Require(Inspect(SetupTask.Game).Items.Any(i => i.Name.EndsWith("fill.gguf") && i.State == SetupState.Missing),
                "separate translation profile");
            foreach (var path in new[] { "engine.exe", "py.exe", "fill.gguf", "tools/one_click_rm.py", "tools/one_click_unity.py" })
                Write(root, path);
            Require(Inspect(SetupTask.Game).Items.All(i => i.State == SetupState.Present), "game tools");
            Require(Inspect(SetupTask.Page).Items.Count(i => i.State == SetupState.Missing) == 7, "image translation extra dependencies");
            var selected = draft with { UseBundledEditors = true };
            foreach (var task in new[] { SetupTask.Page, SetupTask.Game })
            {
                var scripts = LocalSetup.Inspect(selected, task, Unused, default).Items
                    .Where(i => i.Part == SetupPart.Script).ToArray();
                Require(scripts.Length > 0 && scripts.All(i => i.State == SetupState.Missing),
                    "A script present in the unselected folder must not satisfy the selected source.");
            }
            var image = LocalSetup.Inspect(draft, SetupTask.Image, () => new(draft.Python, "", first), default);
            Require(image.Items[1].State == SetupState.Unset && image.Items[2].State == SetupState.Present, "runtime pointer absent");
            Write(root, "graph.json", """{"prompt":{"1":{"inputs":{"unet_name":"weights.gguf","vae_name":"missing.pt","clip_name":"../secret"}}}}""");
            Write(root, "models/unet/weights.gguf");
            var weights = Inspect(SetupTask.Video).Items.Where(i => i.Part == SetupPart.Weight).ToArray();
            Require(weights.Length == 3 && weights[0].State == SetupState.Present && weights[1].State == SetupState.Missing
                && weights[2].State == SetupState.Invalid && weights[2].Name.Length == 0, "workflow weights and escape");
            Write(root, "graph.json", "{");
            Require(Inspect(SetupTask.Video).Items.Last().State == SetupState.Invalid, "broken workflow");
            var pathEnv = Environment.GetEnvironmentVariable("PATH");
            try
            {
                Environment.SetEnvironmentVariable("PATH", root);
                Require(Inspect(SetupTask.Memory).Items.Last().State == SetupState.Unknown, "unverified Node");
                Write(root, "node.exe");
                Require(Inspect(SetupTask.Memory).Items.Last().State == SetupState.Present && !draft.MemoryEnabled,
                    "checking optional memory must not enable it");
            }
            finally { Environment.SetEnvironmentVariable("PATH", pathEnv); }
            Require(File.ReadAllText(second) == "fixture" && draft.Text.ModelPath.EndsWith("00002-of-00002.gguf"), "hand selection");
            Console.WriteLine("shards 1/2 -> 2/2 (14 bytes), moved and UNC paths, fill profile, game/page, image, video and memory checked");
        }
        finally { Directory.Delete(root, true); }
    }

    public static void Resources()
    {
        var root = Directory.CreateTempSubdirectory("setup-").FullName;
        try
        {
            var f = Fixture(root);
            var draft = f with { Text = f.Text with { ModelPath = "model.gguf" } };
            using (var writer = new BinaryWriter(File.Create(Path.Combine(root, "model.gguf"))))
            {
                void Str(string s) { writer.Write((ulong)s.Length); writer.Write(Encoding.UTF8.GetBytes(s)); }
                void Field(string key, uint n) { Str("llama." + key); writer.Write(4u); writer.Write(n); }
                writer.Write("GGUF"u8); writer.Write(3u); writer.Write(1UL); writer.Write(5UL);
                Str("general.architecture"); writer.Write(8u); Str("llama");
                Field("block_count", 16); Field("embedding_length", 4096); Field("attention.head_count", 32);
                Field("attention.head_count_kv", 8);
            }
            var result = LocalSetup.Inspect(draft, SetupTask.Chat, Unused, default);
            Require(result.Cache is { BytesPerToken: 65536 }, "GQA metadata");
            var budget = result.Cache!;
            Require(budget.Estimate(8192, 4) == (536870912L, 2048, 2147483648L), "4 slots must share the pool");
            Require(budget.Estimate(8192, 1) == (536870912L, 8192, 536870912L), "single slot");
            Require(budget.Estimate(4096, 4).SharedBytes == 268435456L, "shorter window");
            var args = ModelLaunchCommand.BuildArguments(draft.Text.ToLocalModelOptions(root, "unused"));
            Require(args.Contains("--kv-unified") && args.Contains("8192") && args.Contains("4"), "actual launch contract");
            var custom = draft with { Text = draft.Text with { RuntimeFlags = ["--cache-type-k", "q8_0"] } };
            Require(LocalSetup.Inspect(custom, SetupTask.Chat, Unused, default).Cache == null, "unknown overrides");
            Write(root, "model.gguf", "GGUF");
            Require(LocalSetup.Inspect(draft, SetupTask.Chat, Unused, default).Cache == null, "truncated header");
            Require(Capacity.Valid(0, 0) == null && Capacity.Valid(1, 2) == null && Capacity.Valid(16, 6)?.Used == 10, "unknown hardware");
            var unknown = new LocalResources(new(16, 6), [], "Z:", null);
            Require(unknown.Gpus.Count == 0 && unknown.Storage is null, "no GPU or disk sample");
            var en = new LocalSetupText(true);
            var zh = new LocalSetupText(false);
            Require(en.Resources(unknown).Contains("VRAM unknown") && zh.Resources(unknown).Contains("显存未知")
                && !en.Resources(unknown).Contains("0 GiB,"), "missing readings must not appear as zero");
            Require(en.Estimate(draft.Text, result).Contains("2048 tokens") && zh.Estimate(draft.Text, result).Contains("2048 token")
                && en.Estimate(custom.Text, result with { Cache = null }).Contains("Example only"),
                "localized shared pool and explicit fallback");
            foreach (var task in Enum.GetValues<SetupTask>())
            {
                var guide = en.Guide(task, draft);
                Require(guide.Length > 40 && !guide.Any(c => c is >= '一' and <= '鿿') && zh.Guide(task, draft) != guide,
                    "guide must match selected language");
            }
            var actual = LocalResources.Capture(root);
            Console.WriteLine($"8192/4 => 2048 each; 512 MiB shared; 2048 MiB for four full windows. System sample available: RAM={actual.Ram != null}, disk={actual.Storage != null}, NVML devices={actual.Gpus.Count}");
            if (OperatingSystem.IsWindows()) Require(actual.Ram != null && actual.Storage != null, "local RAM and disk APIs");
        }
        finally { Directory.Delete(root, true); }
    }

    public static void Loopback() => CheckLoopback().GetAwaiter().GetResult();

    private static async Task CheckLoopback()
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        var port = ((IPEndPoint)listener.LocalEndpoint).Port;
        var f = Fixture(Environment.CurrentDirectory);
        var text = f.Text with { Port = port };
        var video = f.Video with { Service = f.Video.Service with { Port = port } };
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        async Task Reply(string path, string json, string status = "200 OK")
        {
            using var socket = await listener.AcceptTcpClientAsync(deadline.Token);
            var stream = socket.GetStream();
            using var reader = new StreamReader(stream, leaveOpen: true);
            var line = await reader.ReadLineAsync(deadline.Token);
            Require(line == $"GET /{path} HTTP/1.1", "unexpected method or target");
            while (await reader.ReadLineAsync(deadline.Token) is { Length: > 0 } header)
                Require(!header.StartsWith("Authorization", StringComparison.OrdinalIgnoreCase)
                    && !header.Contains("private-alias") && !header.StartsWith("Cookie", StringComparison.OrdinalIgnoreCase)
                    && !header.StartsWith("Content-", StringComparison.OrdinalIgnoreCase), "sent credentials or content");
            var bytes = Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nContent-Length: {json.Length}\r\nConnection: close\r\n\r\n{json}");
            await stream.WriteAsync(bytes, deadline.Token);
            Console.WriteLine($"{line} -> {status.Split('\r')[0]} (no auth, cookie or body)");
        }
        Require(LocalSetupProbe.BaseAddress("::1", port)?.IsLoopback == true
            && LocalSetupProbe.BaseAddress("127.0.0.1@external.invalid", port) == null, "local literals only");
        Require((await LocalSetupProbe.CheckAsync(text with { BindHost = "external.invalid" }, null, default)).Response
            == SetupResponse.Invalid && !listener.Pending(), "reject remote");
        var probe = LocalSetupProbe.CheckAsync(text, null, default);
        await Reply("health", """{"status":"ok"}""");
        await Reply("v1/models", """{"data":[{"id":"private-alias"}]}""");
        Require((await probe).Response == SetupResponse.AliasMatches, "alias");
        probe = LocalSetupProbe.CheckAsync(text, null, default);
        await Reply("health", """{"status":"ok"}""");
        await Reply("v1/models", """{"data":[{"id":"other"}]}""");
        Require((await probe).Response == SetupResponse.AliasMissing, "wrong service");
        probe = LocalSetupProbe.CheckAsync(text, null, default);
        await Reply("health", "", $"302 Found\r\nLocation: http://127.0.0.1:{port}/redirect");
        Require((await probe).Response == SetupResponse.Unknown && !listener.Pending(), "no redirect");
        foreach (var present in new[] { false, true })
        {
            probe = LocalSetupProbe.CheckAsync(text, video, default);
            await Reply("system_stats", """{"system":{}}""");
            await Reply("object_info/DemoNode", present ? """{"DemoNode":{}}""" : "{}");
            Require((await probe).Response == (present ? SetupResponse.NodesPresent : SetupResponse.NodeMissing), "video node");
        }
        using var cancel = new CancellationTokenSource();
        probe = LocalSetupProbe.CheckAsync(text, null, cancel.Token);
        using var pending = await listener.AcceptTcpClientAsync(deadline.Token);
        cancel.Cancel();
        try { await probe; throw new Exception("expected cancellation"); }
        catch (OperationCanceledException) when (cancel.IsCancellationRequested) { }
        Require(!listener.Pending(), "no resend");
    }
}
