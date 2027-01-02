using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class DocumentTranslationTests
{
    private static async Task<string> ReadBody(NetworkStream socket, CancellationToken token)
    {
        using var reader = new StreamReader(socket, Encoding.Latin1, false, 1024, leaveOpen: true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        Check((await Line()).StartsWith("POST /v1/chat/completions HTTP/"), "wrong route");
        var length = -1;
        while (await Line() is { Length: > 0 } header)
        {
            Check(!header.Contains("authorization", StringComparison.OrdinalIgnoreCase) &&
                  !header.Contains("api-key", StringComparison.OrdinalIgnoreCase), "credentials in local request");
            if (header.StartsWith("Content-Length:", StringComparison.OrdinalIgnoreCase)) length = int.Parse(header.Split(':')[1]);
        }
        var body = new StringBuilder();
        async Task Read(int n)
        {
            var chars = new char[n];
            Check(await reader.ReadBlockAsync(chars.AsMemory(), token) == n, "bad frame length");
            body.Append(chars);
        }
        if (length >= 0) await Read(length);
        else while (true)
        {
            var n = int.Parse(await Line(), NumberStyles.HexNumber);
            if (n == 0) break;
            await Read(n);
            Check(await Line() == "", "bad frame");
        }
        using var doc = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
        var root = doc.RootElement;
        Check(root.GetProperty("model").GetString() == "sakura-fixture" && !root.GetProperty("stream").GetBoolean(), "wrong profile");
        var messages = root.GetProperty("messages");
        Check(messages.GetArrayLength() == 2 && !messages[0].GetProperty("content").GetString()!.Contains("LINE"), "unexpected context");
        return messages[1].GetProperty("content").GetString()!.Split('\n').Last();
    }

    public static void Local()
    {
        var root = Directory.CreateDirectory(Path.Combine(Environment.CurrentDirectory, "data", "docmt-loop-" + Guid.NewGuid().ToString("N")));
        try { RoundTrip(root.FullName).GetAwaiter().GetResult(); }
        finally { root.Delete(true); }
    }

    private static async Task RoundTrip(string root)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        var model = new ModelServiceConfig { Port = ((IPEndPoint)listener.LocalEndpoint).Port, BindHost = "127.0.0.1", ModelAlias = "sakura-fixture" };
        var store = new DocumentTranslationStore(root);
        var path = Path.Combine(root, "routes.txt");
        File.WriteAllLines(path, Enumerable.Range(1, 10).Select(n => $"LINE-{n}"));
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(24));
        var token = limit.Token;
        var wire = new List<string>();

        async Task Receive(int line, string? answer, CancellationTokenSource? stop = null, bool redirect = false)
        {
            using var client = await listener.AcceptTcpClientAsync(token);
            using var socket = client.GetStream();
            var content = await ReadBody(socket, token);
            wire.Add(content);
            Check(content == $"LINE-{line}", $"wrong line {line} got {content}");
            if (stop != null) { stop.Cancel(); return; }
            var body = JsonSerializer.SerializeToUtf8Bytes(new { choices = new[] { new { finish_reason="stop",message=new {content=answer} } } });
            var status = redirect ? $"307 Temporary Redirect\r\nLocation: http://127.0.0.1:{model.Port}/redirect" : "200 OK";
            await socket.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {body.Length}\r\nConnection: close\r\n\r\n"), token);
            await socket.WriteAsync(body, token);
        }

        string id;
        using (var job = store.Import(path))
        {
            id = job.Info.Id;
            using var stop = CancellationTokenSource.CreateLinkedTokenSource(token);
            var run = job.TranslateAsync(model, null, null, stop.Token);
            for (int i=1; i<=6; i++) await Receive(i,"译文"+i);
            await Receive(7, null, stop);
            try { await run; } catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
            Check(job.Counts is { Received: 6, Saved: 6, Unknown: 1, Unsent: 3, Accepted: 0 }, "bad interrupted counts");
            job.Save(1, "手改", true);
            Console.WriteLine("At request 7: 6 received / 6 saved / 1 unknown / 3 unsent. Accepted edit #2.");
        }
        File.WriteAllText(path, "other version");
        using (var other = store.Import(path))
        {
            Check(other.Info.Id != id && other.Parts.Single().Source == "other version" && other[0].Eligible, "same-name collision");
        }
        using (var reopened = store.Open(id))
        {
            var run = reopened.TranslateAsync(model, null, null, token);
            for (int i=8; i<=10; i++) await Receive(i,"译文"+i);
            await run;
            Check(wire.SequenceEqual(Enumerable.Range(1,10).Select(n => $"LINE-{n}")) && !listener.Pending(), "duplicate or omitted");
            Check(reopened.Counts is { Received: 9, Saved: 9, Unknown: 1, Unsent: 0, Accepted: 1 } && reopened[1].Draft == "手改", "resume");
            reopened.Export(Path.Combine(root,"copy.txt"));
            Check(File.ReadAllLines(Path.Combine(root,"copy.txt")).SequenceEqual(["LINE-1","手改","LINE-3","LINE-4","LINE-5","LINE-6","LINE-7","LINE-8","LINE-9","LINE-10"]), "unaccepted proposal exported");
            Console.WriteLine("After reopen, receiver: " + string.Join(", ", wire) + ". Only #2 exported. No key.");
        }
        File.WriteAllLines(path, Enumerable.Range(1, 10).Select(n => $"LINE-{n}"));
        using (var job = store.Import(path))
        {
            id = job.Info.Id;
            using var after = CancellationTokenSource.CreateLinkedTokenSource(token);
            var run = job.TranslateAsync(model, null, i => { if (i == 6 && job[6].Delivery == DocumentDelivery.Received) after.Cancel(); }, after.Token);
            for (int i = 1; i <= 7; i++) await Receive(i,"译文"+i);
            try { await run; } catch (OperationCanceledException) when (after.IsCancellationRequested) { }
            Check(job.Counts is { Received: 7, Saved: 7, Unknown: 0, Unsent: 3 }, "7th already delivered");
        }
        using (var job = store.Open(id))
        {
            job.Save(8, "草稿", false);
            var run = job.TranslateAsync(model, null, null, token);
            await Receive(8, "两段\n错误");
            await Receive(10, "译文十");
            await run;
            Check(job[7].Delivery == DocumentDelivery.Invalid && job[7].Draft == "" && job[8].Draft == "草稿" && job[9].Draft == "译文十", "invalid or shifted");
            Check(!listener.Pending(), "unexpected retry");
            Console.WriteLine("After reply 7: 7 saved, 0 unknown, 3 unsent. Resume 8,10 only. Multiline #8 rejected, #9 draft kept.");
        }
        using (var job = store.Import(path))
        {
            foreach (var host in new[]{"other.invalid","127.0.0.1@other.invalid","0.0.0.0"})
                Reject(() => job.TranslateAsync(model with {BindHost=host}, 2, null, token).GetAwaiter().GetResult(), "external target");
            Check(job.Counts.Unsent == 10 && !listener.Pending(), "invalid host had side effect");
            var run = job.TranslateAsync(model, 2, null, token);
            await Receive(3, "译文三");
            await run;
            Check(job.Counts.Unsent == 9 && !listener.Pending(), "selection scope");
            run = job.TranslateAsync(model, 0, null, token);
            await Receive(1, null, redirect: true);
            try { await run; } catch (IOException) { }
            Check(job[0].Delivery == DocumentDelivery.Unknown && !listener.Pending(), "followed redirect or cleared unknown");
            Console.WriteLine("Single selection #3, 9 unsent. 3 non-local hosts blocked, 307 not followed.");
        }
        if (OperatingSystem.IsWindows())
        {
            using (var job = store.Import(path))
            {
                id = job.Info.Id;
                var state = Path.Combine(root,"data","document-translations",id,"state-0.json");
                var run = job.TranslateAsync(model, 0, null, token);
                using (var blocker = File.Open(state,FileMode.Open,FileAccess.Read,FileShare.Read))
                {
                    await Receive(1,"锁定时到达");
                    try { await run; }
                    catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
                    Check(job.Counts is { Received:1, Saved:0, Unknown:0, Unsent:9 } && job.UnsavedIndex == 0 &&
                        job[0].Draft == "锁定时到达", "lost response during write failure");
                }
                job.FlushReceipt();
                Check(job.Counts.Saved == 1 && job.UnsavedIndex == null && !listener.Pending(), "save retry resent text");
            }
            using var restored = store.Open(id);
            Check(restored[0].Draft == "锁定时到达" && !restored[0].Eligible, "retry not durable");
            Console.WriteLine("Locked on reply: 1 received, 0 saved, 0 unknown. Unlock and save only, 1 restored.");
        }
    }
}
