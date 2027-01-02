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
        var area = new ImageArea([[new(0,0),new(.5,0),new(.5,1),new(0,1)]]);
        var (uploadMask, proofMask) = ImageProtectedEdit.Masks(area, 2, 1);
        Check(uploadMask[3] == 0 && uploadMask[7] == 255 && proofMask[0] == 255 && proofMask[4] == 0,
            "editable alpha mask and proof mask agree");
        byte[] original = [1,2,3,255, 4,5,6,255], candidate = [7,8,9,255, 10,11,12,255];
        var composed = ImageProtectedEdit.Compose(original,candidate,proofMask,2,1);
        Check(composed.SequenceEqual(new byte[] {7,8,9,255, 4,5,6,255}) &&
            ImageProof.Inspect(original,composed,proofMask,2,1).OutsideChanged == 0, "protected pixel composition");
        var wrong = (byte[])composed.Clone(); wrong[4]++;
        Check(ImageProof.Inspect(original,wrong,proofMask,2,1).OutsideChanged == 1, "protected pixel fault detected");
        var (largeUpload, largeMask) = ImageProtectedEdit.Masks(area, 10, 10);
        var before = Enumerable.Repeat((byte)0,400).ToArray();
        var after = Enumerable.Repeat((byte)200,400).ToArray();
        var soft = ImageProtectedEdit.Compose(before,after,largeMask,10,10,1);
        Check(soft[4*4] is > 0 and < 200 && soft[5*4] == 0 && soft[0] == 200 &&
            ImageProof.Inspect(before,soft,largeMask,10,10).OutsideChanged == 0, "inward feather preserves boundary");
        using var service = new TcpListener(IPAddress.Loopback, 0);
        var official = new ChatApiProfile(new Uri("https://api.openai.com/v1/images/generations"),"gpt-image-2.6-flare","fixture");
        Check(ImageApiSizeRules.Validate(official,new(512,512),null) == "size" &&
            ImageApiSizeRules.Validate(official,new(1024,1024),"max") == null &&
            ImageApiSizeRules.Validate(official with { Model = "gpt-image-1.5" },new(1024,1024),"max") == "quality" &&
            ImageApiSizeRules.Validate(official with { Endpoint = new Uri("https://gateway.example.org/v1/images/generations") },new(512,512),"max") == null,
            "official limits do not constrain independent gateway");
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
        async Task<string> Reply(Task operation, string path, string payload, bool auth = true, string status = "200 OK",
            Func<Task>? beforeBody = null)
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
            await stream.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: {payload.Length + (beforeBody == null ? 0 : 1)}\r\n\r\n" + payload),token);
            if (beforeBody != null) await beforeBody();
            return body;
        }
        try
        {
            var imageStore = new ImageSessionStore(Path.Combine(root.FullName, "images"));
            var imageWork = imageStore.Load();
            var imageDraft = imageWork.Active;
            imageDraft.ApiScopeId = "fixture-scope";
            imageDraft.DraftCount = 4;
            var firstImage = imageWork.Begin("fixture image");
            var started = DateTimeOffset.UtcNow;
            firstImage.ApiSubmissionStartedAt = started;
            imageStore.Save(imageWork);
            var restoredImage = imageStore.Load().Active;
            Check(restoredImage.State == ImageState.Interrupted && restoredImage.ApiSubmissionStartedAt == started &&
                restoredImage.BatchSize == 4 && restoredImage.BatchIndex == 1, "image dispatch marker survives interruption");
            firstImage.ApiResponseReceivedAt = started.AddSeconds(1);
            imageStore.Save(imageWork);
            Check(imageStore.Load().Active.ApiResponseReceivedAt == started.AddSeconds(1), "received response survives before image save");
            var largeWork = new ImageWorkspace();
            var largeDraft = largeWork.NewDraft();
            largeDraft.SelectTarget("fixture-scope");
            var largeSize = new ImageGenerationSettings(3840,2160);
            Check(largeSize.IsApiValid && !largeSize.IsValid, "cloud size has separate bounds");
            largeWork.ApplyParameters(largeSize, 1, false);
            largeDraft.SelectTarget(null);
            Check(largeDraft.DraftSettings.IsValid && largeDraft.InactiveParameters?.Settings == largeSize,
                "local dimensions retained when parking cloud dimensions");
            imageStore.Save(largeWork);
            largeWork = imageStore.Load();
            largeDraft = largeWork.Active;
            largeDraft.SelectTarget("fixture-scope");
            Check(largeDraft.DraftSettings == largeSize && largeDraft.InactiveParameters?.Settings.IsValid == true,
                "large cloud dimensions restored after reopen");
            var largeTask = largeWork.Begin("large fixture");
            largeTask.ApiReceipt = "API fixture";
            largeWork.Finish(largeTask.Id,ImageState.Completed,new ImageResult(-1,1,new string('C',64),100,1));
            largeTask.SelectTarget(null);
            imageStore.Save(largeWork);
            largeWork = imageStore.Load();
            largeTask = largeWork.Active;
            Check(largeTask.Settings == largeSize && largeTask.DraftSettings.IsValid, "local switch preserves completed cloud dimensions");
            var fork = largeWork.Fork(largeTask,false);
            Check(fork.DraftSettings.IsValid && fork.InactiveParameters?.Settings == largeSize, "local fork parks cloud dimensions");
            fork.SelectTarget("fixture-scope");
            Check(fork.DraftSettings == largeSize, "cloud fork restores original dimensions");
            var batch = new ImageWorkspace();
            var origin = batch.NewDraft();
            origin.ApiScopeId = "fixture-scope";
            origin.DraftApiQuality = "low";
            origin.DraftCount = 4;
            var first = batch.Begin("fixture batch");
            batch.Finish(first.Id, ImageState.Completed, new ImageResult(1, 1, new string('A',64), 100, 1));
            var paused = batch.ContinueUnsent(first);
            Check(paused?.DraftCount == 3, "completed image can prepare only its unsent tail");
            batch.Sessions.Remove(paused!);
            batch.Select(first.Id);
            first.UnsentContinuationId = null;
            var second = batch.BeginNext(first)!;
            Check(batch.ContinueUnsent(first) == null, "in-flight next image prevents a duplicate continuation");
            batch.Finish(second.Id, ImageState.Completed, new ImageResult(2, 1, new string('B',64), 100, 1));
            var third = batch.BeginNext(second)!;
            third.ApiSubmissionStartedAt = started;
            batch.Finish(third.Id, ImageState.Failed, error: "interrupted");
            var rest = batch.ContinueUnsent(third);
            Check(rest is { State: ImageState.Draft, DraftCount: 1, DraftApiQuality: "low" } &&
                batch.ContinueUnsent(third) == rest, "third unknown leaves only fourth unsent and a single continuation");
            batch.Sessions.Remove(rest!);
            Check(batch.ContinueUnsent(third) == null, "deleted continuation cannot be recreated and resent");
            third.UnsentContinuationId = null;
            batch.Sessions.Remove(first);
            rest = batch.ContinueUnsent(third);
            Check(rest?.DraftCount == 1, "deleted earlier record does not make a sent image unsent");
            ChatApiConnection Connect(WorkspaceKind area, ChatApiProtocol protocol, string model)
            {
                var store = new ChatApiStore(root.FullName,area);
                var profile = store.SaveModel(null,false,"Example",protocol,host + "/gateway/v1",model,Credential,new());
                return store.Open(profile);
            }
            var images = Connect(WorkspaceKind.Image, ChatApiProtocol.OpenAIImages, "paint");
            const string one = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO++XK0AAAAASUVORK5CYII=";
            string imageReply = JsonSerializer.Serialize(new { data = new[] { new { b64_json = one } }, usage = new { input_tokens = 11, output_tokens = 200, cost = 0.035m } });
            var paint = MediaApiClient.ImageAsync(images,"星图",new(),[],token);
            using var body = JsonDocument.Parse(await Reply(paint,"POST /gateway/v1/images/generations",imageReply));
            Check(body.RootElement.GetProperty("prompt").GetString()=="星图" &&
                body.RootElement.GetProperty("size").GetString()=="1024x1024" &&
                body.RootElement.GetProperty("n").GetInt32()==1 && body.RootElement.GetProperty("model").GetString()=="paint","image body");
            var png = await paint;
            Check(Convert.ToBase64String(png) == one,"image bytes");
            var quality = MediaApiClient.ImageAsync(images,"draft",new(),[],token,"low");
            using var qualityBody = JsonDocument.Parse(await Reply(quality,"POST /gateway/v1/images/generations",imageReply));
            Check(qualityBody.RootElement.GetProperty("quality").GetString() == "low", "quality on generation wire");
            await quality;
            try { await MediaApiClient.ImageAsync(images,"draft",new(),[],token,"unsupported"); throw new Exception("accepted invalid quality"); }
            catch (InvalidDataException) { }
            Check(!service.Pending(), "invalid quality contacted service");
            var edit = MediaApiClient.ImageAsync(images,"新稿",new(),[png],token);
            var form = await Reply(edit,"POST /gateway/v1/images/edits",imageReply);
            Check(form.Contains("reference-1.png") && form.Contains("新稿") && form.Contains("image/png"),"image multipart");
            await edit;
            var masked = MediaApiClient.ImageAsync(images,"局部",new(),[png],token,"high",png);
            var maskedForm = await Reply(masked,"POST /gateway/v1/images/edits",imageReply);
            Check(maskedForm.Contains("name=mask") && maskedForm.Contains("mask.png") && maskedForm.Contains("high"),"mask and quality multipart");
            await masked;
            try { await MediaApiClient.ImageAsync(images,"局部",new(),[],token,"high",png); throw new Exception("accepted mask without source"); }
            catch (InvalidDataException) { }
            try { await MediaApiClient.ImageAsync(images,"局部",new(),[png],token,"high",new byte[50]); throw new Exception("accepted invalid mask"); }
            catch (InvalidDataException) { }
            Check(!service.Pending(), "invalid masks must not contact service");
            var rejected = MediaApiClient.ImageAsync(images,"拒绝",new(),[],token);
            await Reply(rejected,"POST /gateway/v1/images/generations",Credential,true,"401 Unauthorized");
            try { await rejected; throw new Exception("accepted 401"); }
            catch (HttpRequestException ex) { Check(!ex.Message.Contains(Credential),"echo"); }

            var limited = MediaApiClient.ImageAsync(images,"限流",new(),[],token);
            await Reply(limited,"POST /gateway/v1/images/generations",
                """{"error":{"code":"project_spend_limit_exceeded","message":"fixture-not-a-provider-key"}}""",true,"429 Too Many Requests");
            try { await limited; throw new Exception("accepted 429"); }
            catch (HttpRequestException ex)
            {
                Check(!ex.Message.Contains(Credential) && (ex.Message.Contains("项目") || ex.Message.Contains("project")),
                    "unsafe or unclear media spend limit");
            }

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
            var submittedAt = DateTimeOffset.UtcNow.AddMinutes(-2);
            var checkedAt = DateTimeOffset.UtcNow.AddMinutes(-1);
            var apiOrigin = new VideoApiOrigin(new VideoDraftText("fixture"), new Dictionary<string,string>())
            { ScopeId = videos.Profile.ScopeId, AdaptiveRatio = true, SmartDuration = true, HadAudioReference = true };
            owner.ApiPending = entry with { TaskId = await send, Request=request with {SessionId=owner.Id, ApiOrigin = apiOrigin},
                SubmittedAt = submittedAt, LastCheckedAt = checkedAt };
            owner.ApiScopeId = videos.Profile.ScopeId;
            var store = new VideoSessionStore(Path.Combine(root.FullName,"video.json"));
            store.Save(sessions);
            sessions = new VideoSessionWorkspace();
            store.LoadInto(sessions);
            var resumed = sessions.Active.ApiPending!;
            Check(WorkspaceHistoryPolicy.HasVideoWork(sessions.Active), "pending-lookup-lost-from-history");
            sessions.Active.ApiPending = resumed with { TaskId = null };
            Check(WorkspaceHistoryPolicy.HasVideoWork(sessions.Active), "unconfirmed-submit-lost-from-history");
            sessions.Active.ApiPending = null;
            Check(!WorkspaceHistoryPolicy.HasVideoWork(sessions.Active), "connection-only-is-not-a-task");
            sessions.Active.ApiPending = resumed;
            Check(resumed.TaskId == "abc-12" && resumed.SubmittedAt == submittedAt && resumed.LastCheckedAt == checkedAt &&
                resumed.Request.ApiOrigin is { AdaptiveRatio: true, SmartDuration: true, HadAudioReference: true } &&
                !File.ReadAllText(store.Path).Contains(Credential),"resume identity, options and observation times");
            var legacy = JsonSerializer.Deserialize<VideoApiPending>(JsonSerializer.Serialize(entry));
            Check(legacy?.SubmittedAt == null && legacy?.LastCheckedAt == null, "legacy observation times unknown");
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
            await Reply(query, route, """{"output":{"task_id":"abc-12","task_status":"RUNNING"},"usage":{"cost":12}}""");
            Check(await query == VideoPollStatus.Running,"poll");
            var fetch = MediaApiClient.PollVideoAsync(videos,resumed,file,token);
            await Reply(fetch, route, JsonSerializer.Serialize(new
            {
                output = new { task_id="abc-12", task_status="SUCCEEDED", video_url=host+"/content?token=fixture" },
                usage = new { served_model="wan3.0-video", duration=6.25m, output_video_duration=6.25m,
                    input_video_duration=0, cost=0.08m, SR=720, video_count=1 }
            }));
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
            await Reply(untrusted, route, JsonSerializer.Serialize(new
            {
                output = new { task_id="abc-12", task_status="SUCCEEDED", video_url=host+"/asset?signature="+Credential },
                usage = new { served_model=Credential, duration=-6, cost=0.08m }
            }));
            try { await untrusted; throw new Exception("private value in media URL"); }
            catch (InvalidDataException ex) { Check(!ex.Message.Contains(Credential),"download error"); }
            var textEntry = entry with { Request = request with { Media = VideoMediaInputs.TextOnly } };
            const string videoReference = "https://media.example.org/clip.mp4?token=fixture-only";
            var extend = MediaApiClient.SubmitVideoAsync(videos,textEntry,[],token,videoReference,4);
            using var extendBody = JsonDocument.Parse(await Reply(extend,"POST /gateway/v1/services/aigc/video-generation/video-synthesis",Job("next-1","PENDING")));
            var refMedia = extendBody.RootElement.GetProperty("input").GetProperty("media");
            Check(refMedia.GetArrayLength() == 1 && refMedia[0].GetProperty("type").GetString() == "reference_video" &&
                refMedia[0].GetProperty("url").GetString() == videoReference, "extension reference wire");
            Check(await extend == "next-1", "extension task id");
            var smartEntry = textEntry with { Plan = textEntry.Plan with { Duration = -1, Ratio = "adaptive" } };
            var audioReference = "https://media.example.org/voice.wav?token=fixture-audio";
            var multimodal = MediaApiClient.SubmitVideoAsync(videos,smartEntry,[],token,videoReference,4,audioReference,5);
            using var multimodalBody = JsonDocument.Parse(await Reply(multimodal,"POST /gateway/v1/services/aigc/video-generation/video-synthesis",Job("multi-1","PENDING")));
            var multiInput = multimodalBody.RootElement.GetProperty("input").GetProperty("media");
            Check(multiInput.GetArrayLength() == 2 && multiInput[1].GetProperty("type").GetString() == "reference_audio" &&
                multiInput[1].GetProperty("url").GetString() == audioReference &&
                multimodalBody.RootElement.GetProperty("parameters").GetProperty("duration").GetInt32() == -1 &&
                multimodalBody.RootElement.GetProperty("parameters").GetProperty("ratio").GetString() == "adaptive", "video audio smart settings");
            await multimodal;
            try { await MediaApiClient.SubmitVideoAsync(videos,entry,[jpeg],token,null,null,audioReference,5); throw new Exception("accepted audio with first frame"); }
            catch (InvalidDataException) { }
            try { await MediaApiClient.SubmitVideoAsync(videos,textEntry,[],token,null,null,audioReference,16); throw new Exception("accepted long audio"); }
            catch (InvalidDataException) { }
            foreach (var unsafeUrl in new[] { "http://media.example.org/a.mp4", "https://127.0.0.1/a.mp4", "https://user@media.example.org/a.mp4" })
            {
                try { await MediaApiClient.SubmitVideoAsync(videos,textEntry,[],token,unsafeUrl,4); throw new Exception("accepted unsafe reference"); }
                catch (InvalidDataException) { }
            }
            try { await MediaApiClient.SubmitVideoAsync(videos,textEntry,[],token,videoReference,16); throw new Exception("accepted long reference"); }
            catch (InvalidDataException) { }
            Check(!service.Pending(), "unexpected media request");
            var usageFolder = Path.Combine(root.FullName, "data", "api-usage");
            Check(Directory.Exists(usageFolder), "media calls have no usage history");
            var receipts = Directory.GetFiles(usageFolder, "*.json").Select(File.ReadAllText).ToArray();
            Check(receipts.All(text => !new[] { Credential, "token=fixture", "abc-12", "127.0.0.1", "星图", "data:image" }
                .Any(text.Contains)), "credentials or prompts in usage history");
            var entries = receipts.Select(text => JsonSerializer.Deserialize<ApiUsageEntry>(text)!).ToArray();
            var videoBill = ApiUsageSnapshot.Load(root.FullName).Entries.Where(e => e.Workspace == WorkspaceKind.Video).ToArray();
            Check(videoBill.Count(e => e.ProviderCost != null) == 1 && videoBill.Count(e => !e.Query && e.ProviderCost == 0.08m) == 1,
                "Final video charge was lost, duplicated, or billed as a query.");
            Check(videoBill.Single(e => e.ProviderCost != null).Video is
                { TotalSeconds: 6.25m, InputSeconds: 0, OutputSeconds: 6.25m, ServedModel: "wan3.0-video" },
                "Missing duration, actual served model or invalid overwrite.");
            var paid = entries.Where(item => item.Workspace == WorkspaceKind.Image).ToArray();
            // Generation, low-quality draft, ordinary edit and masked edit returned usage. The 401 and 429 did not.
            Check(paid.Length == 6 && requests.Count(r => r.StartsWith("POST /gateway/v1/images/")) == paid.Length
                && paid.Count(item => item.Rejected == 1) == 2 &&
                paid.Count(item => item is { Received: 1, PromptTokens: 11, CompletionTokens: 200, ProviderCost: 0.035m }) == 4,
                "image costs, counts and rejected calls");
            Check(paid.Single(e => e.HttpStatus == 429).Limits is [{ Reason: ApiLimitReason.Project, Count: 1, RetryAtUtc: null }]
                && paid.Where(e => e.HttpStatus != 429).All(e => e.Limits == null),
                "An image refusal was lost or applied to a different request.");
            var tracked = entries.Where(item => item.Workspace == WorkspaceKind.Video).ToArray();
            // Two more independent jobs use a video reference and a video plus audio reference.
            Check(tracked.Count(item => item.Query) == 5 && tracked.Count(item => !item.Query) == 4 &&
                requests.Count(r => r.Contains("video-synthesis")) == tracked.Count(item => !item.Query) &&
                requests.Count(r => r.StartsWith(route)) == tracked.Count(item => item.Query) &&
                tracked.Count(item => !item.Query && item.Unknown == 1) == 1, "video queries counted as new submissions");
            var queryLimited = MediaApiClient.PollVideoAsync(videos, resumed, file, token);
            await Reply(queryLimited, route, """{"error":{"code":"credit_balance_exhausted"}}""", true, "429 Too Many Requests");
            try { await queryLimited; throw new Exception("Accepted a limited video query."); }
            catch (HttpRequestException error) { Check((int?)error.StatusCode == 429, "Missing video query status."); }
            var afterRefusal = ApiUsageSnapshot.Load(root.FullName).Entries.Where(e => e.Workspace == WorkspaceKind.Video).ToArray();
            Check(afterRefusal.Count(e => e.Query) == 6 && afterRefusal.Count(e => !e.Query) == 4
                && afterRefusal.Single(e => e.HttpStatus == 429) is { Query: true, Rejected: 1, Unknown: 0,
                    Limits: [{ Reason: ApiLimitReason.Balance, Count: 1 }] }
                && afterRefusal.Count(e => e.ProviderCost != null) == 1 && requests.Count(r => r.StartsWith(route)) == 6,
                "A refused lookup changed paid totals or was resubmitted.");

            // Images can return a documented dated snapshot for an alias. A
            // pinned snapshot, sibling model and unrelated gateway ID stay exact.
            const string sun = "gpt-image-2.5-sunburst", flare = "gpt-image-2.5-flare";
            const string dated = sun + "-2026-09-08";
            var mismatches = new List<string>();
            const string resultPng = "iVBORw0KGgoAAAANSUhEUgAABAAAAAQAAQMAAABF07nAAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8YQUAAAAGUExURQAAAP///6XZn90AAAAJcEhZcwAADsMAAA7DAcdvqGQAAACWSURBVHja7cEBAQAAAIIg/69uSEABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAO8GBB4AAQ3eOGQAAAAASUVORK5CYII=";
            foreach (var (model, actual, editing, accept) in new[] {
                (sun, dated, false, true), (flare, flare + "-2026-09-08", true, true),
                ("gpt-image-2", "gpt-image-2-2026-04-21", false, true), (dated, dated, true, true),
                (sun, flare + "-2026-09-08", true, false), (dated, sun, false, false),
                (sun, sun + "-2026-09-09", false, false), ("paint", "paint-2026-09-08", false, false) })
            {
                var serviceModel = Connect(WorkspaceKind.Image, ChatApiProtocol.OpenAIImages, model);
                int previousCount = requests.Count;
                var call = MediaApiClient.ImageAsync(serviceModel, "selected ending", new(), editing ? [png] : [], token);
                var sentBody = await Reply(call, "POST /gateway/v1/images/" + (editing ? "edits" : "generations"),
                    JsonSerializer.Serialize(new { model = actual, data = new[] { new { b64_json = resultPng } } }));
                using var json = editing ? null : JsonDocument.Parse(sentBody);
                Check(editing ? sentBody.Contains("\r\n\r\n" + model + "\r\n") && sentBody.Contains("\r\n\r\nselected ending\r\n")
                    : json!.RootElement.GetProperty("model").GetString() == model &&
                      json.RootElement.GetProperty("prompt").GetString() == "selected ending", "changed model or prompt on request");
                byte[]? returned = null;
                try { returned = await call; }
                catch (InvalidDataException) { }
                Console.WriteLine($"image {model} -> {actual}, edit={editing}, PNG={returned != null}, POST={requests.Count - previousCount}");
                Check(requests.Count == previousCount + 1 && !service.Pending(), "image model check retried a request");
                if (accept ? returned == null || Convert.ToBase64String(returned) != resultPng : returned != null)
                    mismatches.Add($"{model} -> {actual}");
            }
            if (ImageApiSizeRules.Validate(official with { Model = dated }, new(512,512), "max") != "size")
                mismatches.Add("official snapshot size");
            Check(mismatches.Count == 0, "image response or size: " + string.Join(", ", mismatches));
            Check(
                ImageApiSizeRules.Validate(official with { Model = dated }, new(1024,1024), "max") == null &&
                ImageApiSizeRules.Validate(official with { Model = dated, Endpoint = images.Profile.Endpoint }, new(512,512), "max") == null,
                "dated official image dimensions or independent gateway");

            // Stop while reading a 429 explanation. The headers have already
            // established a refusal, independently of how much body arrived.
            using var stop = CancellationTokenSource.CreateLinkedTokenSource(token);
            var pending = new ImageWorkspace();
            pending.NewDraft().SelectTarget(images.Profile.ScopeId);
            var rejectedImage = pending.Begin("cancel after status");
            rejectedImage.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
            var scoped = new ChatApiStore(root.FullName,WorkspaceKind.Image).Open(images.Profile, rejectedImage.Id);
            var stopped = MediaApiClient.ImageAsync(scoped, rejectedImage.Prompt, new(), [], stop.Token);
            await Reply(stopped,"POST /gateway/v1/images/generations","",true,"429 Too Many Requests",async () =>
            {
                while (!ApiUsageSnapshot.Load(root.FullName).Entries.Any(e =>
                    e.SessionId == rejectedImage.Id && e is { HttpStatus: 429, Rejected: 1 }))
                    await Task.Delay(10, token);
                stop.Cancel();
                try { await stopped; throw new Exception("accepted limited image"); }
                catch (Exception e) when (e is HttpRequestException or OperationCanceledException) { rejectedImage.RecordApiFailure(e); }
            });
            pending.Finish(rejectedImage.Id, ImageState.Cancelled);
            rejectedImage.SelectTarget("different-connection");
            var canceledStore = new ImageSessionStore(root.FullName);
            canceledStore.Save(pending);
            var reopened = canceledStore.Load().Active;
            Check(reopened.ApiOutcome == ImageApiOutcome.Rejected && reopened.ApiRejectionStatus == 429,
                $"image refusal lost on cancel and target change: {reopened.ApiOutcome}");
        }
        finally
        {
            Console.WriteLine("Fixture received " + string.Join(", ",requests.Select(r => r.Split('?')[0])));
            root.Delete(true);
        }
    }
}
