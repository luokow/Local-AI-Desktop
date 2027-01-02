using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Captions;
using QwenLocalChat.Core;

internal static class SubtitleReviewTests
{
    private const string Sample = "  \r\n004\r\n00:00:00,000 --> 00:00:05,601\r\n  阿明\n二楼\r\n\r\n" +
        "004\n00:00:00,000 --> 00:00:05,601\n另一句\n\n" +
        "7\r00:00:06,000 --> 00:00:06,001\r鸟🪶\r\r" +
        "9\r00:00:03,000 --> 00:00:04,301\r<i>汽笛声</i>";
    private static readonly Encoding Bom = new UTF8Encoding(true,true);
    private static byte[] Encode(string text, Encoding encoding) => [..encoding.Preamble,..encoding.GetBytes(text)];

    private static void Check(bool ok, string reason)
    {
        if (!ok) throw new Exception(reason);
    }

    private static void Reject<T>(Action action) where T : Exception
    {
        try { action(); }
        catch (T) { return; }
        throw new Exception($"Missing {typeof(T).Name}");
    }

    public static void ArchiveScope()
    {
        using var f = new Fixture();
        var source = Encode(Sample, Bom);
        var review = SubtitleReview.Import(f.Store, "同名.srt", source, "English");
        review.EditAndLock(2, "私人校稿");
        var book = f.Store.Load();
        var owner = book.NewWork("同名");
        owner.Chapters.Add(new("chapter-a", 1, "第一章", "正文甲", "甲.md", 0) { Final = true });
        book.NewWork("同名").Chapters.Add(new("chapter-b", 1, "第一章", "正文乙", "乙.md", 0));
        f.Store.Save(book);
        var root = f.Root.FullName;
        var partial = PortableArchive.ForWork(root, owner.Id);
        var small = Path.Combine(root,"small.laipack");
        partial.Write(small);
        var restored = new CreativeStudioStore(PortableArchive.Read(small).Restore(root)).Load();
        Check(restored.SubtitleTracks.Count == 0, "unrelated track included in a single work");
        Check(restored.Works.Single().Chapters.Single() is { Text: "正文甲", Final: true }, "wrong book");
        var backup = PortableArchive.ForLibrary(root);
        Check(backup.Rows().Single(r => r.Area == "subtitle").Id == review.Id, "subtitle missing in preview");
        var full = Path.Combine(root,"all.laibackup");
        backup.Write(full);
        var copy = new CreativeStudioStore(PortableArchive.Read(full).Restore(root));
        var again = SubtitleReview.Open(copy, review.Id);
        Check(again.Choice(2) is { Accepted:"私人校稿", Locked:true } &&
            again.Export().SequenceEqual(review.Export()) && copy.Load().Works.Count == 2, "lost locked line or book");
    }

    public static void Document()
    {
        using var f = new Fixture();
        foreach (var encoding in new[] { Bom, new UTF8Encoding(false), Encoding.Unicode, Encoding.BigEndianUnicode })
        {
            var bytes = Encode(Sample,encoding);
            var review = SubtitleReview.Import(f.Store, "渡船.SRT", bytes,"English");
            Check(review.Cues.Count == 4 && review.Cues[0].Number == "004" && review.Cues[1].Original == "另一句" &&
                review.Cues[2].EndMs == 6001 && review.Cues[3].StartMs == 3000, "Original order or millisecond changed");
            Check(review.Cues.Select(c=>c.Overlaps).SequenceEqual([true,true,false,true]),"Nested overlaps");
            Check(review.Export().SequenceEqual(bytes), "Original bytes, BOM, blank lines or final newline changed");
            Check(review.Beyond(6000).SequenceEqual([3]) && !review.Beyond(6001).Any(), "Movie boundary or unordered cues");
            Check(!review.CheckLayout().Any(),"Short matching cues marked as crowded");
            review.EditAndLock(2,new string('字',33));
            Check(review.CheckLayout().SequenceEqual([2]),"Edited long line did not prompt a visual check");
            review.EditAndLock(1,"  Ming\r楼上");
            review.EditAndLock(2,"Other");
            Check(review.Export().SequenceEqual(Encode(Sample.Replace("  阿明\n二楼","  Ming\n楼上").Replace("另一句","Other"),encoding)),
                "Same time, label, mixed newline or another line changed");
        }
        var valid = "1\n00:00:01,000 --> 00:00:02,000\nx";
        var before = File.ReadAllBytes(f.File);
        foreach (var bad in new[] { "", " ", valid + "\n\n3\nbad", valid.Replace("02,000","01,000"),
            valid.Replace("01,000","63,000"), valid.Replace("02,000","02,00"), valid.Replace("\nx","\n  "),
            valid.Replace("-->","->"), valid + "\n" + valid, valid + "\0", valid.Replace("1\n","-\n") })
            Reject<InvalidDataException>(() => SubtitleReview.Import(f.Store,"bad.srt", Encoding.UTF8.GetBytes(bad),"fr"));
        Reject<InvalidDataException>(()=>SubtitleReview.Import(f.Store,"bad.srt",[0x81,0x80],"fr"));
        Check(File.ReadAllBytes(f.File).SequenceEqual(before),"Bad import changed the saved book");
        var adjacent = SubRipDocument.Parse(Encoding.UTF8.GetBytes(valid + "\n\n" + valid.Replace("02,000","03,000").Replace("01,000","02,000")));
        Check(!adjacent.Cues.Any(c=>c.Overlaps),"Touching endpoints are allowed");
    }

    public static void Review()
    {
        using var f = new Fixture();
        var book = f.Store.Load();
        book.Translations.Add(new("existing",new(StudioArea.Chat,"A","p","v","title","untouched"),"fr","brouillon",DateTimeOffset.UtcNow));
        f.Store.Save(book);
        var original = Encode(Sample,Bom);
        var a = SubtitleReview.Import(f.Store,"ferry.srt",original,"en");
        var b = SubtitleReview.Import(f.Store,"ferry.srt",Encode(Sample.Replace("另一句","B ENDING"),Bom),"en");
        Reject<InvalidOperationException>(()=>a.EditAndLock(2,"stale"));
        a = SubtitleReview.Open(f.Store,a.Id);
        a.EditAndLock(2,"手改一");
        Reject<InvalidDataException>(()=>a.EditAndLock(1,"lost second line"));
        Reject<InvalidDataException>(()=>a.EditAndLock(1,"new\n\nline"));
        Reject<InvalidDataException>(()=>a.EditAndLock(2,"00:01:00,000 --> 00:10:00,000"));
        Reject<ArgumentOutOfRangeException>(()=>a.Count(new(0,1)));
        Reject<ArgumentOutOfRangeException>(()=>a.Count(new(2,1)));
        Reject<ArgumentOutOfRangeException>(()=>a.Count(new(3,5)));
        var saved = File.ReadAllBytes(f.File);
        using (File.OpenRead(f.File))
        {
            try { a.EditAndLock(2,"保存失败"); throw new Exception("Overwrote the held book"); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                Console.WriteLine($"D06 held studio book rejected with {ex.GetType().Name}");
            }
        }
        Check(File.ReadAllBytes(f.File).SequenceEqual(saved),"Failed save replaced the held book");
        var reopened = SubtitleReview.Open(f.Store,a.Id);
        Check(reopened.Choice(2) == a.Choice(2) && a.Choice(2) is { Accepted:"手改一", Locked:true },"Rejected write changed choice");
        var target = Path.Combine(f.Root.FullName,"new.srt");
        var renderer = new VideoCaptionRenderer(new("",f.Root.FullName));
        renderer.WriteTrackSrtAsync(reopened,target).GetAwaiter().GetResult();
        Check(File.ReadAllBytes(target).SequenceEqual(Encode(Sample.Replace("另一句","手改一"),Bom)),"Not the selected output");
        Reject<InvalidDataException>(()=>renderer.WriteTrackSrtAsync(reopened,target).GetAwaiter().GetResult());
        var cancelled = Path.Combine(f.Root.FullName,"cancelled.srt");
        Reject<OperationCanceledException>(()=>renderer.WriteTrackSrtAsync(reopened,cancelled,new(true)).GetAwaiter().GetResult());
        Check(!File.Exists(cancelled) && Directory.GetFiles(f.Root.FullName).Length == 1,"Unexpected files");
        var opened = DateTime.UtcNow.AddSeconds(-1);
        File.WriteAllBytes(cancelled, []);
        Reject<IOException>(()=>renderer.WriteTrackSrtAsync(reopened,cancelled,pickerOpenedUtc:DateTime.UtcNow.AddHours(1)).GetAwaiter().GetResult());
        renderer.WriteTrackSrtAsync(reopened,cancelled,pickerOpenedUtc:opened).GetAwaiter().GetResult();
        Reject<IOException>(()=>renderer.WriteTrackSrtAsync(reopened,cancelled,pickerOpenedUtc:opened).GetAwaiter().GetResult());
        Check(File.ReadAllBytes(cancelled).SequenceEqual(reopened.Export()),"Picker export changed track");
        reopened.RestoreOriginal(2);
        Check(SubtitleReview.Open(f.Store,a.Id).Export().SequenceEqual(original),"Restore lost source");
        Check(SubtitleReview.Open(f.Store,b.Id).Cues[1].Original == "B ENDING" &&
            f.Store.Load().Translations.Single().Text == "brouillon","Wrong version or single draft changed");
        var damaged = f.Store.Load();
        damaged.SubtitleTracks.Single(t=>t.Id==a.Id).Original[0] ^= 1;
        f.Store.Save(damaged);
        Reject<InvalidDataException>(() => SubtitleReview.Open(f.Store,a.Id));
        Check(SubtitleReview.Open(f.Store,b.Id).Cues[1].Original == "B ENDING","Damaged copy blocked its neighbour");
    }

    private static string Source(int n) => n is 1 or 12 ? "PRIVATE" + n : $"ENTRY-{n:D2}";
    private static readonly ChatGenerationOptions Options = new("local-a",0.2,512,false,TimeSpan.FromSeconds(10),
        EnableThinking:false, CachePrompt:false);

    public static async Task LoopbackAsync()
    {
        using var f = new Fixture();
        var source = string.Join("\r\n\r\n",Enumerable.Range(1,12).Select(n=>
            $"{n}\r\n00:00:{n:D2},000 --> 00:00:{n+1:D2},000\r\n{Source(n)}"));
        var review = SubtitleReview.Import(f.Store,"private-title.srt",Encode(source,Bom),"en");
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        using var listener = new TcpListener(IPAddress.Loopback,0);
        listener.Start();
        using var client = new QwenChatClient(new($"http://{listener.LocalEndpoint}/v1/chat/completions"));
        using var forbidden = new QwenChatClient(new Uri("https://example.invalid/v1/chat/completions"),new HttpClient(new RejectNetwork()));
        var scope = new SubtitleRange(2,11,true,"captain=船长");
        Reject<InvalidOperationException>(()=>review.TranslateAsync(scope,forbidden,Options,4096,null,guard.Token).GetAwaiter().GetResult());
        using var cancel = CancellationTokenSource.CreateLinkedTokenSource(guard.Token);
        var call = review.TranslateAsync(scope, client, Options,4096,null,cancel.Token);
        for (int i=2;i<=8;i++)
        {
            var position = i;
            await Exchange(listener,position,true,true,"",guard.Token);
            await Exchange(listener,position,true,false,i==8 ? null : "T"+i,guard.Token);
        }
        cancel.Cancel();
        try { await call; throw new Exception("Stop ignored"); }
        catch (OperationCanceledException) when (cancel.IsCancellationRequested) { }
        catch (HttpRequestException) { /* The receiver deliberately closed after cue 7. */ }
        review = SubtitleReview.Open(f.Store,review.Id);
        var first = review.Count(scope);
        Check(first == new SubtitleCounts(6,6,1,3,0,0,3) && review.Choice(8).Delivery == SubtitleDelivery.Unknown,
            "Post-termination counts");
        Check(review.Export().SequenceEqual(Encode(source,Bom)),"Proposals auto-applied");
        Console.WriteLine($"D06 interrupted at 7/10. Receiver saw 7 completions and 7 counts. Reopened {first}");
        review.Adopt(2);
        review.EditAndLock(3,"locked");
        Reject<InvalidOperationException>(()=>review.Adopt(3));
        review = SubtitleReview.Open(f.Store,review.Id);
        var rest = new SubtitleRange(2,11);
        var resume = review.TranslateAsync(rest,client,Options,4096,null,guard.Token);
        for (int i=9;i<=11;i++)
        {
            await Exchange(listener,i,false,true,"",guard.Token);
            await Exchange(listener,i,false,false,i==10?"invalid\nextra":"T"+i,guard.Token);
        }
        await resume;
        review = SubtitleReview.Open(f.Store,review.Id);
        var second = review.Count(rest);
        Check(second == new SubtitleCounts(9,8,1,0,2,1,0) && !listener.Pending(),"Unexpected replay, malformed output, or counts");
        await review.TranslateAsync(rest,client,Options,4096,null,guard.Token);
        Check(!listener.Pending(),"Replayed unknown/received/locked cue");
        var output = Path.Combine(f.Root.FullName,"verified.srt");
        await new VideoCaptionRenderer(new("", f.Root.FullName)).WriteTrackSrtAsync(review,output);
        Check(File.ReadAllBytes(output).SequenceEqual(Encode(source.Replace(Source(2),"T2").Replace(Source(3),"locked"),Bom)) &&
            f.Store.Load().SubtitleTracks.Single().Original.SequenceEqual(Encode(source,Bom)), "Wrong exported content or source");
        Console.WriteLine($"D06 resumed only 8,9,10/10 without terms or context. Reopened {second}. Output byte check passed.");
    }

    private static async Task Exchange(TcpListener listener,int position,bool context,bool count,string? answer,CancellationToken token)
    {
        using var peer = await listener.AcceptTcpClientAsync(token);
        using var socket = peer.GetStream();
        using var reader = new StreamReader(socket,Encoding.Latin1, false, 1024,leaveOpen:true);
        async Task<string> Line() => await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
        var route = count ? "/v1/chat/completions/input_tokens" : "/v1/chat/completions";
        Check((await Line()).StartsWith("POST " + route + " HTTP/"),"Unexpected call");
        var headers = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        while (await Line() is { Length: > 0 } line)
        {
            var pair = line.Split(':',2);
            headers.Add(pair[0],pair[1].Trim());
        }
        Check(!headers.Keys.Any(k=>k.ToLowerInvariant() is "authorization" or "x-api-key" or "cookie"),"Credential leaked");
        var body = new StringBuilder();
        async Task Read(int n)
        {
            Check(n > 0 && n < 16384,"Bad frame");
            var chars = new char[n];
            Check(await reader.ReadBlockAsync(chars,token)==n,"Truncated frame");
            body.Append(chars);
        }
        if (headers.TryGetValue("Content-Length",out var length)) await Read(int.Parse(length));
        else
        {
            while (true)
            {
                int size = Convert.ToInt32(await Line(),16);
                if (size == 0) break;
                await Read(size);
                Check(await Line() == "","Bad framing");
            }
        }
        using var json = JsonDocument.Parse(Encoding.Latin1.GetBytes(body.ToString()));
        var messages = json.RootElement.GetProperty("messages");
        Check(messages.GetArrayLength()==2 && messages[0].GetProperty("role").GetString()=="system" &&
            messages[1].GetProperty("role").GetString()=="user","Unexpected history");
        using var data = JsonDocument.Parse(messages[1].GetProperty("content").GetString()!);
        var fields = data.RootElement;
        string? Field(string key) => fields.GetProperty(key).GetString();
        Check(fields.EnumerateObject().Count()==5 && Field("subtitle")==Source(position) && Field("targetLanguage")=="en" &&
            Field("terminology")== (context ? "captain=船长" : "") &&
            Field("previous")== (context && position>2 ? Source(position-1) : null) &&
            Field("next")== (context && position<11 ? Source(position+1) : null) &&
            !messages.ToString().Contains("PRIVATE") && !messages.ToString().Contains("private-title"),"Out-of-scope request");
        if (!count) Check(json.RootElement.GetProperty("model").GetString()=="local-a" &&
            !json.RootElement.GetProperty("stream").GetBoolean(),"Wrong local model");
        if (answer == null) return;
        var response = count ? """{"input_tokens":100}""" : JsonSerializer.Serialize(new
            { choices=new[] { new { finish_reason="stop", message=new { content=answer } } } });
        await socket.WriteAsync(Encoding.UTF8.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "+
            Encoding.UTF8.GetByteCount(response)+"\r\n\r\n"+response),token);
    }

    private sealed class RejectNetwork : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
            => throw new Exception("Remote client was called");
    }

    private sealed class Fixture : IDisposable
    {
        public DirectoryInfo Root { get; } = Directory.CreateTempSubdirectory("studio-srt-");
        public CreativeStudioStore Store => new(Root.FullName);
        public string File => Path.Combine(Root.FullName,"data","creative-studio.json");
        public void Dispose() => Root.Delete(true);
    }
}
