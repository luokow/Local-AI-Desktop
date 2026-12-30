using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class MediaApiTests
{
    public static void Run() => WireAsync().GetAwaiter().GetResult();

    private static void Check(bool value, string where)
    {
        if (!value) throw new Exception("Unexpected API " + where);
    }

    private const string Credential = "fixture-not-a-provider-key";

    private static async Task WireAsync()
    {
        foreach (var (w,h,resolution,ratio) in new[] {
            (512,288,"480P","16:9"), (480,480,"480P","1:1"), (544,960,"720P","9:16"),
            (960,720,"720P","4:3"), (768,1024,"1080P","3:4"), (1920,816,"1080P","21:9") })
        {
            var frame = VideoApiPlan.Frame(w,h);
            var actual = VideoApiPlan.For(new() { Width = w, Height = h, DurationSeconds = 6 }, "test");
            Check(frame == (resolution,ratio) && frame == (actual.Resolution,actual.Ratio), "preview / submission mismatch");
        }
        using var service = new TcpListener(IPAddress.Loopback, 0);
        var pair = new VideoMediaInputs(VideoConditioningMode.FirstLastFrame, "start.png", "end.jpg",
            ReferenceImagePaths: ["inactive.png"]);
        Check(VideoApiPlan.ActivePictures(pair).SequenceEqual([("first_frame", "start.png"), ("last_frame", "end.jpg")]),
            "only active first and last frames, in order");
        var refs = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage,
            ReferenceImagePaths: ["subject.jpg", "scene.png"]);
        Check(VideoApiPlan.ActivePictures(refs).SequenceEqual([("reference_image", "subject.jpg"), ("reference_image", "scene.png")]),
            "reference images, in order");
        service.Start();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(18));
        var token = timeout.Token;
        var root = Directory.CreateTempSubdirectory("media-api-");
        var host = "http://127.0.0.1:" + ((IPEndPoint)service.LocalEndpoint).Port;
        var requests = new List<string>();
        async Task<string> Reply(Task operation, string path, string payload, bool auth = true, string status = "200 OK")
        {
            var waiting = service.AcceptTcpClientAsync(token).AsTask();
            if (await Task.WhenAny(operation, waiting) == operation)
            {
                await operation;
                throw new Exception("No request for " + path);
            }
            using var client = await waiting;
            using var stream = client.GetStream();
            using var reader = new StreamReader(stream, Encoding.Latin1);
            var line = await reader.ReadLineAsync(token);
            requests.Add(line ?? "");
            Check(line == path + " HTTP/1.1", "endpoint " + line);
            int length = 0;
            bool matched = false, asyncJob = false;
            while (await reader.ReadLineAsync(token) is { Length: > 0 } header)
            {
                if (header.StartsWith("Content-Length: ")) length = int.Parse(header[16..]);
                if (header.StartsWith("Authorization: ")) matched = header == "Authorization: Bearer " + Credential;
                if (header == "X-DashScope-Async: enable") asyncJob = true;
                if (!auth) Check(!header.Contains(Credential) && !header.StartsWith("Authorization:"), "secret on media");
            }
            Check(matched == auth && (path.EndsWith("video-synthesis") == asyncJob), "authorization");
            char[] bytes = new char[length];
            // A zero-body GET has no further bytes before the response. In
            // particular, do not ask StreamReader to fill its buffer again.
            if (length > 0) Check(await reader.ReadBlockAsync(bytes.AsMemory(), token) == length, "truncated request");
            var body = Encoding.UTF8.GetString(Encoding.Latin1.GetBytes(bytes));
            Check(!body.Contains(Credential), "secret in body");
            await stream.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: {payload.Length}\r\n\r\n" + payload),token);
            return body;
        }
        try
        {
            ChatApiConnection Connect(WorkspaceKind area, ChatApiProtocol protocol, string model)
            {
                var store = new ChatApiStore(root.FullName,area);
                var profile = store.SaveModel(null,false,"Example",protocol,host + "/gateway/v1",model,Credential,new());
                return store.Open(profile);
            }
            var images = Connect(WorkspaceKind.Image, ChatApiProtocol.OpenAIImages, "paint");
            const string one = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO++XK0AAAAASUVORK5CYII=";
            string imageReply = JsonSerializer.Serialize(new { data = new[] { new { b64_json = one } } });
            var paint = MediaApiClient.ImageAsync(images,"星图",new(),[],token);
            using var body = JsonDocument.Parse(await Reply(paint,"POST /gateway/v1/images/generations",imageReply));
            Check(body.RootElement.GetProperty("prompt").GetString()=="星图" &&
                body.RootElement.GetProperty("size").GetString()=="1024x1024" &&
                body.RootElement.GetProperty("n").GetInt32()==1 && body.RootElement.GetProperty("model").GetString()=="paint","image body");
            var png = await paint;
            Check(Convert.ToBase64String(png) == one,"image bytes");
            var edit = MediaApiClient.ImageAsync(images,"新稿",new(),[png],token);
            var form = await Reply(edit,"POST /gateway/v1/images/edits",imageReply);
            Check(form.Contains("reference-1.png") && form.Contains("新稿") && form.Contains("image/png"),"image multipart");
            await edit;
            var rejected = MediaApiClient.ImageAsync(images,"拒绝",new(),[],token);
            await Reply(rejected,"POST /gateway/v1/images/generations",Credential,true,"401 Unauthorized");
            try { await rejected; throw new Exception("accepted 401"); }
            catch (HttpRequestException ex) { Check(!ex.Message.Contains(Credential),"echo"); }

            var videos = Connect(WorkspaceKind.Video, ChatApiProtocol.DashScopeVideo,"wan3.0-video");
            var request = new VideoQueuedJob("owner","船",new() { DurationSeconds = 6 }, new(VideoConditioningMode.FirstFrame, "picture.png",
                ReferenceImagePaths:["not-active.png"]));
            var entry = new VideoApiPending(videos.Profile,request,VideoApiPlan.For(request.Settings,request.Prompt));
            // A generated image may carry alpha. Only the opaque transport copy belongs on the video wire.
            const string frame = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQgFBQQEBQoHBwYIDAoMDAsKCwsNDhIQDQ4RDgsLEBYQERMUFRUVDA8XGBYUGBIUFRT/2wBDAQMEBAUEBQkFBQkUDQsNFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBT/wAARCADwAUADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFgEBAQEAAAAAAAAAAAAAAAAAAAYH/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AuAFaywAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB/9k=";
            var jpeg = Convert.FromBase64String(frame);
            try { await MediaApiClient.SubmitVideoAsync(videos,entry,[png],token); throw new Exception("accepted unconverted PNG"); }
            catch (InvalidDataException) { }
            Check(!service.Pending(), "invalid frame contacted service");
            var send = MediaApiClient.SubmitVideoAsync(videos,entry,[jpeg],token);
            static string Job(string task, string state, string? result = null)
                => JsonSerializer.Serialize(new { output = new {task_id=task, task_status=state, video_url=result} });
            using var sent = JsonDocument.Parse(await Reply(send,"POST /gateway/v1/services/aigc/video-generation/video-synthesis",Job("abc-12","PENDING")));
            var media = sent.RootElement.GetProperty("input").GetProperty("media");
            Check(media.GetArrayLength()==1 && media[0].GetProperty("url").GetString()=="data:image/jpeg;base64,"+frame &&
                  media[0].GetProperty("type").GetString()=="first_frame" &&
                  sent.RootElement.GetProperty("parameters").GetProperty("duration").GetInt32()==6,"video input");
            var sessions = new VideoSessionWorkspace();
            var owner = sessions.EnsureBootstrap();
            owner.ApiPending = entry with { TaskId = await send, Request=request with {SessionId=owner.Id} };
            owner.ApiScopeId = videos.Profile.ScopeId;
            var store = new VideoSessionStore(Path.Combine(root.FullName,"video.json"));
            store.Save(sessions);
            sessions = new VideoSessionWorkspace();
            store.LoadInto(sessions);
            var resumed = sessions.Active.ApiPending!;
            Check(resumed.TaskId == "abc-12" && !File.ReadAllText(store.Path).Contains(Credential),"resume identity");
            var file = Path.Combine(root.FullName,"clip.mp4");
            const string route = "GET /gateway/v1/tasks/abc-12";
            foreach (var invalid in new[] {Job("other","SUCCEEDED", host+"/leak"),Job("abc-12","SUCCEEDED","http://localhost:7/nothing")})
            {
                var bad = MediaApiClient.PollVideoAsync(videos,resumed,file,token);
                await Reply(bad,route,invalid);
                try { await bad; throw new Exception("foreign media"); }
                catch (InvalidDataException) { }
                Check(!File.Exists(file),"foreign download");
            }
            var query = MediaApiClient.PollVideoAsync(videos,resumed,file,token);
            await Reply(query,route,Job("abc-12","RUNNING"));
            Check(await query == VideoPollStatus.Running,"poll");
            var fetch = MediaApiClient.PollVideoAsync(videos,resumed,file,token);
            await Reply(fetch,route,Job("abc-12","SUCCEEDED",host+"/content?token=fixture"));
            await Reply(fetch,"GET /content?token=fixture",new string('X',45),auth:false);
            Check(await fetch == VideoPollStatus.Completed && new FileInfo(file).Length == 45,"download");
            Check(requests.Count(s=>s.Contains("video-synthesis"))==1 && requests.Count(s=>s.StartsWith(route))==4, "duplicate submission");
            try { await MediaApiClient.SubmitVideoAsync(videos,resumed,[jpeg],token); throw new Exception("resubmitted"); }
            catch (InvalidDataException) { }
            var echoed = MediaApiClient.SubmitVideoAsync(videos,entry,[jpeg],token);
            await Reply(echoed,"POST /gateway/v1/services/aigc/video-generation/video-synthesis",
                Job("prefix-"+Credential+"-suffix","PENDING"));
            try { await echoed; throw new Exception("provider text escaped into a task ID"); }
            catch (InvalidDataException ex) { Check(!ex.Message.Contains(Credential),"error text"); }
            // A result URL is not trusted to carry the authorization credential.
            var untrusted = MediaApiClient.PollVideoAsync(videos,resumed,file,token);
            await Reply(untrusted,route,Job("abc-12","SUCCEEDED",host+"/asset?signature="+Credential));
            try { await untrusted; throw new Exception("private value in media URL"); }
            catch (InvalidDataException ex) { Check(!ex.Message.Contains(Credential),"download error"); }
            Check(!service.Pending(), "unexpected media request");
        }
        finally
        {
            Console.WriteLine("Fixture received " + string.Join(", ",requests.Select(r => r.Split('?')[0])));
            root.Delete(true);
        }
    }
}
