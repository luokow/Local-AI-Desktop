using System.Text.Json;
using QwenLocalChat.Core;

internal static class VideoVersionRegression
{
    private static void Require(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static void InWorkspace(Action<string, VideoSessionStore, VideoSessionWorkspace> check)
    {
        var folder = Directory.CreateTempSubdirectory("video-versions-");
        try
        {
            var file = Path.Combine(folder.FullName, "sessions.json");
            check(file, new VideoSessionStore(file), new VideoSessionWorkspace());
        }
        finally { folder.Delete(true); }
    }

    public static void EditAndContinue() => InWorkspace((file, store, workspace) =>
    {
        CheckJoinOrigin();
        var session = workspace.EnsureBootstrap();
        session.DraftPrompt = "保留我";
        session.ConditioningMode = "first_last_frame";
        session.FirstFramePath = "start.png";
        session.LastFramePath = "finish.png";
        var request = new VideoQueuedJob(session.Id, "漂", new() { Seed = 92, RandomSeed = false },
            new VideoMediaInputs(VideoConditioningMode.Text)) { Origin = new(new("漂"), null, "h3", "workflow", new Dictionary<string,string>()) };
        var a = session.RecordOutput(request, "first", "a.mp4", "sha-a");
        var b = session.RecordEdit(a, "b.mp4", "sha-b", new(a.Id, new(Mute: true), 256, 256, 5.1667, false));
        Require(b is not null && session.SelectedVersion == b && b.Request is null && b.PromptId is null &&
                session.Versions.Count == 2 && session.DraftPrompt == "保留我", "Local edit replaced the generation or editor");
        var frame = new VideoContinuation("frame.png", "digest", 2.5, 60);
        Require(!session.ContinueFrom(a, frame) && session.DraftPrompt == "保留我", "stale selection used");
        Require(session.ContinueFrom(b!, frame) && session.FirstFramePath == "frame.png" && session.LastFramePath is null
                && session.DraftPrompt.Length == 0 && session.DraftSourceId == b!.Id && session.JobOverrides?.Seed == 92,
            "next shot not based on the selected edit or old template leaked");
        store.Save(workspace);
        Require(store.LoadInto(workspace).Restored, "reopen selected edit");
        var back = workspace.Active;
        Require(back.DraftContinuation == frame && back.RestoreDraft() && back.DraftContinuation is null
                && back.DraftPrompt == "保留我" && back.LastFramePath == "finish.png" && back.Versions[0].OutputPath == "a.mp4",
            "restoring changed old media or origin");
        Require(back.RestoreDraft() && back.DraftSourceId == b!.Id && back.DraftContinuation == frame, "lost paused source");
        back.ClearWindow();
        Require(back.DraftContinuation is null && back.Versions.Count == 0, "stale continuation after clearing");
        RepeatContinuationTests.Unchanged(file);
    });

    private static void CheckJoinOrigin() => InWorkspace((_, store, workspace) =>
    {
        var owner = workspace.EnsureBootstrap();
        owner.Title = "同名稿";
        owner.DraftPrompt = "甲手写";
        owner.ExtraSound = "甲录音";
        owner.ConditioningMode = "first_frame";
        owner.FirstFramePath = "甲.png";
        owner.JobOverrides = new() { Seed=77, RandomSeed=false };
        var other = VideoSession.Create(owner.Title);
        other.DraftPrompt = "乙手写";
        other.FirstFramePath = "乙.png";
        workspace.ReplaceAll([owner,other],owner.Id);

        VideoClipVersion Take(string name, string prompt, int seed) => owner.RecordOutput(
            new(owner.Id,prompt,new() { Seed=seed, RandomSeed=false },VideoMediaInputs.TextOnly)
            { Origin=new(new(prompt),null,"h3",null,new Dictionary<string,string>()) },
            name,name+".mp4",CreativePiece.Digest(name));
        VideoClipVersion Save(string name, VideoClipVersion parent, VideoFilmPlan? film)
        {
            Require(owner.SelectVersion(parent.Id),"Select a source before saving an edit.");
            return owner.RecordEdit(parent,name+".mp4",CreativePiece.Digest(name),
                new(parent.Id,new(Mute:film == null),640,360,film?.Duration ?? 4,film != null,film))!;
        }
        static VideoScene Scene(VideoClipVersion v) => new(v.OutputPath,v.OutputPath,2,v.Id,v.OutputSha256);
        var a = Take("a","海边白船",11);
        var b = Take("b","书房台灯",22);
        var captions = new VideoFilmPlan("title","",[Scene(a)],new(Captions:"手工字幕。"),0,a.Id);
        var c = Save("c",a,captions);
        var join = new VideoFilmPlan("join","",[Scene(a),Scene(c)],new(),0,b.Id);
        var d = Save("d",b,join);
        var post = Save("post",d,join.AddPass("pass",d.Id,new(Denoise:true),out var rebuilt));
        var muted = Save("muted",post,null);
        var old = Save("legacy",b,join with { Id="old", ParentId=null });
        var single = Save("single",c,captions.AddPass("extra",c.Id,new(Denoise:true),out var reprocessed));
        var recipe = new VideoFilmRecipe(new("整片原稿"),VideoMediaInputs.TextOnly,new Dictionary<string,string>(),"h3",null,true);
        var whole = Save("whole",b,new("original","整片原稿",[Scene(a),Scene(b)],new(),24,Recipe:recipe));
        var extended = Save("extend",b,new("prefix","接着走",[Scene(whole),Scene(b)],new(),24,whole.Id));
        Require(!rebuilt && !reprocessed && owner.SelectVersion(d.Id),"Select the join before reopening.");
        store.Save(workspace);
        var reopened = new VideoSessionWorkspace();
        Require(store.LoadInto(reopened).Restored,"Reopen edited movies.");
        var loaded = reopened.Active;
        VideoClipVersion Read(VideoClipVersion saved) => loaded.Versions.Single(v => v.Id == saved.Id);
        foreach (var saved in new[]{d,post,muted,old})
            Require(loaded.GenerationFor(Read(saved)) == null && loaded.OriginalFilm(Read(saved)) == null,
                "A manual join borrowed the unrelated preview's shooting instructions: "+saved.OutputPath);
        Require(loaded.GenerationFor(Read(c))?.Id == a.Id && loaded.GenerationFor(Read(single))?.Id == a.Id &&
            loaded.OriginalFilm(Read(extended))?.Id == "original" && loaded.GenerationFor(Read(whole))?.Id == b.Id &&
            loaded.PreviousVersion(Read(d))?.Id == b.Id, "Keep ordinary edits, whole scripts, prefix extensions and navigation.");
        Require(loaded.ContinueFrom(Read(d),new("pause.png","frame",1,24)) && loaded.DraftSourceId == d.Id &&
            loaded.FirstFramePath == "pause.png" && loaded.JobOverrides?.Seed == 77,
            "Continuation must use the joined picture without inheriting the preview's seed.");
        Require(loaded.RestoreDraft() && loaded.DraftPrompt == "甲手写" && loaded.ExtraSound == "甲录音" &&
            loaded.FirstFramePath == "甲.png" && Read(c).Edit?.Film?.Finish.Captions == "手工字幕。" &&
            reopened.Find(other.Id) is { DraftPrompt:"乙手写", FirstFramePath:"乙.png" },
            "Changing source resolution must preserve the other draft, original captions and manual inputs.");
    });

    public static void ContinueHistory() => InWorkspace((file, store, workspace) =>
    {
        File.WriteAllText(file, """
            {"version":1,"activeId":"s","sessions":[{"id":"s","lastOutputPath":"boat.mp4",
              "draftPrompt":"继续向左","selectedVersionId":"a","draftSourceId":"a",
              "conditioningMode":"first_frame","firstFramePath":"cut.png",
              "draftContinuation":{"framePath":"cut.png","sha256":"frame","frameSeconds":2.5,"frameIndex":60},
              "versions":[{"id":"a","outputPath":"boat.mp4"}],
              "previousDraft":{"editor":{"text":"晴天"},"media":{"mode":0}}}]}
            """);
        Require(store.LoadInto(workspace).Restored, "read in-progress continuation");
        var session = workspace.Active;
        Require(session.RestoreDraft() && session.DraftPrompt == "晴天", "recover earlier draft");
        store.Save(workspace);
        Require(store.LoadInto(workspace).Restored && workspace.Active.RestoreDraft(), "restore continuation");
        store.Save(workspace);
        using var doc = JsonDocument.Parse(File.ReadAllText(file));
        var saved = doc.RootElement.GetProperty("sessions")[0];
        Require(saved.TryGetProperty("draftContinuation", out var basis) && basis.GetProperty("frameIndex").GetInt32() == 60
                && basis.GetProperty("frameSeconds").GetDouble() == 2.5 && saved.GetProperty("firstFramePath").GetString() == "cut.png",
            "Lost paused frame when exchanging drafts");
        RepeatContinuationTests.Changed(file);
    });

    public static void EditHistory() => InWorkspace((file, store, workspace) =>
    {
        File.WriteAllText(file, """
            {"version":1,"activeId":"s","sessions":[{"id":"s","lastOutputPath":"quiet.mp4",
              "draftPrompt":"岸边停住","selectedVersionId":"b","versions":[
                {"id":"a","outputPath":"boat.mp4"},
                {"id":"b","outputPath":"quiet.mp4","edit":{"parentId":"a","width":256,"height":256,
                   "durationSeconds":5.17,"hasAudio":false,"changes":{"mute":true}}}]}]}
            """);
        Require(store.LoadInto(workspace).Restored, "read edited clip");
        var session = workspace.Active;
        Require(session.SelectVersion("a") && session.SelectVersion("b"), "switch edited and original");
        store.Save(workspace);
        using var doc = JsonDocument.Parse(File.ReadAllText(file));
        var saved = doc.RootElement.GetProperty("sessions")[0];
        var version = saved.GetProperty("versions")[1];
        Require(version.TryGetProperty("edit", out var edit) && edit.GetProperty("parentId").GetString() == "a"
                && edit.GetProperty("changes").GetProperty("mute").GetBoolean(), "Reload lost mute and its source version");
        Require(!version.TryGetProperty("promptId", out _) && saved.GetProperty("draftPrompt").GetString() == "岸边停住",
            "Local edit invented a model job or replaced a draft");
    });

    public static void RoundTrip() => InWorkspace((file, store, workspace) =>
    {
        // A failed third draft and the currently selected first clip have different instructions.
        File.WriteAllText(file, """
            {"version":1,"activeId":"s","sessions":[{"id":"s","lastOutputPath":"a.mp4",
              "draftPrompt":"岸边停住","lastPrompt":"错误草稿","selectedVersionId":"a",
              "versions":[{"id":"a","outputPath":"a.mp4"},{"id":"b","outputPath":"b.mp4"}]}]}
            """);
        Require(store.LoadInto(workspace).Restored, "could not open versions");
        var session = workspace.Active;
        session.DraftPrompt = "换个想法";
        session.LastError = "取消前一次尝试";
        store.Save(workspace);
        using var json = JsonDocument.Parse(File.ReadAllText(file));
        var saved = json.RootElement.GetProperty("sessions")[0];
        Require(saved.TryGetProperty("versions", out var versions) && versions.GetArrayLength() == 2,
            "Saving another draft discarded the two finished versions");
        Require(saved.GetProperty("selectedVersionId").GetString() == "a"
            && versions[1].GetProperty("outputPath").GetString() == "b.mp4"
            && saved.GetProperty("lastOutputPath").GetString() == "a.mp4", "wrong clip selected");
        session.ClearWindow();
        store.Save(workspace);
        using var empty = JsonDocument.Parse(File.ReadAllText(file));
        Require(!empty.RootElement.GetProperty("sessions")[0].TryGetProperty("versions", out var removed)
            || removed.GetArrayLength() == 0, "clear kept old versions in this session");
    });

    public static void Queue() => InWorkspace((file, _, _) =>
    {
        File.WriteAllText(file, """
            {"schema_version":1,"queue":[{"SessionId":"x","Prompt":"实际指令","Settings":{"seed":37,"random_seed":false},
            "Media":{"Mode":"Text"},"Origin":{"Editor":{"Text":"先起雾"},"ParentId":"take-a","ProfileId":"h3",
            "WorkflowSha256":"hash-a","MediaHashes":{}}}]}
            """);
        var runtime = new VideoJobRuntimeStore(file);
        var queued = runtime.Load();
        Require(queued.Queue.Count == 1 && queued.Queue[0].Settings.Seed == 37, "queue input missing");
        runtime.Save(queued);
        using var doc = JsonDocument.Parse(File.ReadAllText(file));
        var job = doc.RootElement.GetProperty("queue")[0];
        Require(job.TryGetProperty("Origin", out var origin), "Restart lost queued clip provenance");
        Require(origin.GetProperty("ParentId").GetString() == "take-a"
            && origin.GetProperty("Editor").GetProperty("Text").GetString() == "先起雾", "lost original words");
    });

    public static void TakeHistory() => InWorkspace((file, store, workspace) =>
    {
        var a = workspace.EnsureBootstrap();
        var first = Path.ChangeExtension(file, ".png");
        File.WriteAllText(first, "frame 1");
        var media = new VideoMediaInputs(VideoConditioningMode.SingleReferenceImage, ReferenceImagePaths: [first]);
        var hashes = VideoVersionFiles.InputsAsync(media).GetAwaiter().GetResult();
        var notes = new Dictionary<string, string> { ["<Picture 1>"] = first };
        var aJob = new VideoQueuedJob(a.Id, "工作流中的 A", new() { Seed = 71, RandomSeed = false, Steps = 10 }, media)
        {
            Origin = new(new("原话 A", "模板 A", Extras: new(Action:"原话 A"), TagSources:notes),
                null, "h3", "workflow", hashes)
        };
        var take = a.RecordOutput(aJob, "id-1", "a.mp4", "file-a");
        notes.Clear();
        hashes.Clear();
        a.DraftPrompt = "等待中编辑的 B";
        a.LastPrompt = "失败重试指令";
        a.LastError = "失败";
        store.Save(workspace);
        var loaded = new VideoSessionWorkspace();
        Require(store.LoadInto(loaded).Restored, "restore after failed job");
        a = loaded.Active;
        Require(a.ReuseVersion(take.Id) && a.DraftPrompt == "原话 A" && a.JobOverrides is { Seed: 71, RandomSeed: false }
                && a.ExtraAction == "原话 A" && a.ReferenceImagePaths.Single() == first, "wrong editor restored");
        Require(a.PromptTagSources?.GetValueOrDefault("<Picture 1>") == first, "reused the editor's mutable source tags");
        File.WriteAllText(first, "frame 2");
        var changed = VideoVersionFiles.InputsAsync(media).GetAwaiter().GetResult();
        Require(VideoVersionFiles.ChangedInput(a.SelectedVersion!.Request!.Origin!.MediaHashes, changed) == first,
            "same path replacement escaped original content check");
        var branch = aJob with { Prompt = "新镜头", Origin = aJob.Origin with { ParentId = a.DraftSourceId } };
        var second = a.RecordOutput(branch, "id-2", "b.mp4", "file-b");
        a.RecordOutput(branch, "id-2", "b.mp4", "file-b");
        Require(a.Versions.Count == 2 && second.Request?.Origin?.ParentId == take.Id, "duplicate completion or lost source");
        Require(a.SelectVersion(take.Id) && a.LastOutputPath == "a.mp4", "old version no longer selectable");
        Require(!a.RebindSelected(take.Id, "a.mp4", "bad.mp4", "file-b")
            && a.RebindSelected(take.Id, "a.mp4", "moved.mp4", "file-a")
            && a.Versions[1].OutputPath == "b.mp4", "relocation replaced another version");
        Require(a.RestoreDraft() && a.DraftPrompt == "等待中编辑的 B", "previous draft lost");
    });
}
