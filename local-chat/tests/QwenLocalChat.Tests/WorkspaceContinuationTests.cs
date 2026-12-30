using QwenLocalChat.Core;

internal static class WorkspaceContinuationTests
{
    public static void TranslationPathHints()
    {
        const string prefix = @"D:\projects\translations\backups\archive\";
        const string a = prefix + @"第一版\release\游戏";
        const string b = prefix + "第二版/release/游戏/";
        const string c = prefix + @"体验版\游戏";
        const string original = @"D:\fixtures\游戏";
        var labels = WorkspaceHistoryPolicy.TranslationPathHints([a, b, c, original, a, null, ""]);
        if (labels.Count != 4 || labels[a] != @"…\第一版\release\游戏" || labels[b] != @"…\第二版\release\游戏"
            || labels[c] != @"…\体验版\游戏" || labels[original] != original)
            throw new InvalidOperationException("Translation labels must expose the distinguishing folder.");
        var repeated = WorkspaceHistoryPolicy.TranslationPathHints([a, a]);
        if (repeated.Count != 1 || repeated[a] != @"…\release\游戏")
            throw new InvalidOperationException("Identical sources share the cue before time and ID tie breaking.");
    }

    public static void Run()
    {
        static void Check(bool value) { if (!value) throw new InvalidOperationException("Continuation leaked state."); }
        var chats = new ConversationSessionWorkspace();
        var original = chats.EnsureBootstrap();
        original.Title = "book";
        original.ApiScopeId = "private";
        original.History.Add(new("user","old"));
        original.DraftInput = "unsent";
        original.DraftAttachmentPaths.Add("draft.png");
        original.TaskProgress = new(Goal:"Book", Origins:[]);
        var current = chats.CreateAndActivate(_ => { });
        try
        {
            chats.CreateContinuation(original.Id, "book 2", s => s.DraftInput = "unrelated",
                () => throw new IOException("full"));
            throw new Exception("Unexpected commit");
        }
        catch (IOException) { }
        Check(chats.Sessions.Count == 2 && current == chats.Active && current.DraftInput == "unrelated");
        var next = chats.CreateContinuation(original.Id, "book 2", _ => { }, () => Check(chats.Active.Title == "book 2"));
        Check(next.Id != original.Id && next.MemosSessionId != original.MemosSessionId && next.ApiScopeId is null);
        Check(next.History.Single().Content == "old" && next.DraftInput == "unsent" && next.DraftAttachmentPaths.Single() == "draft.png");
        next.DraftAttachmentPaths.Clear();
        next.History.Clear();
        Check(original.History.Count == 1 && original.DraftAttachmentPaths.Count == 1);
        Check(next.TaskProgress?.Goal == "Book" && next.TaskProgress.Origins != original.TaskProgress.Origins);

        var videos = new VideoSessionWorkspace();
        var first = videos.EnsureBootstrap();
        first.DraftPrompt = "scene";
        first.SetTransferredImages([("frame-a", new string('a', 64))], firstFrame:false);
        first.LastStatus = "error";
        first.LastPrompt = "stale";
        var second = videos.CreateTransferredDraft(v => v.UseDraftFrom(first), () => { }, null);
        Check(second.DraftPrompt == "scene" && second.LastPrompt == null && second.LastStatus == null && second.LastOutputPath == null);
        Check(second.TransferredImages!.References!["frame-a"] == new string('a', 64));
        second.ReferenceImagePaths.Clear();
        Check(first.ReferenceImagePaths.Single() == "frame-a");

        // Without a local workflow the API receipt is still authoritative.
        var take = new VideoQueuedJob(first.Id, "shot", new() { RandomSeed=true },
            new VideoMediaInputs(VideoConditioningMode.FirstFrame, FirstFramePath:"one.png"))
            { ApiReceipt="API  Film", ApiOrigin=new(new("shot"),new Dictionary<string,string>{{"one.png",new string('B',64)}}) };
        var saved = first.RecordOutput(take,"remote-id","scene.mp4",new string('1',64));
        Check(first.AttachRecoveredRequest(saved.Id, saved.OutputSha256!, take with {
            ApiOrigin=null, ApiReceipt=null, Origin=new(new("untrusted"),null,"unverified",null,
                new Dictionary<string,string>(),Recovered:true) })==null);
        first.DraftPrompt="changes";
        Check(first.ReuseVersion(saved.Id) && first.DraftPrompt=="shot" && first.FirstFramePath=="one.png");
        Check(first.TransferredImages?.FirstFrame == new string('B',64) && first.ApiScopeId == null);
        Check(first.PreviousDraft?.Editor.Text=="changes" && saved.Request!.Origin==null);
        Check(first.ReuseVersion(saved.Id,null,out var identical) && identical);
        Check(first.PreviousDraft?.Editor.Text=="changes");

        var translations = new HanhuaSessionWorkspace();
        var old = translations.NewSession(HanhuaEngine.Aliyun, HanhuaKind.Image) with
        {
            SourcePath = "cover.png", Glossary = "cover=封面", JobId = "old-result", ResultOutputPath = "out.png",
        };
        translations.Restore(old);
        var fresh = translations.CreateContinuation(old.Id);
        Check(fresh != old && fresh.Id != old.Id && fresh.Kind == HanhuaKind.Image && fresh.SourcePath == old.SourcePath
            && fresh.Engine == HanhuaEngine.LocalQwen && fresh.Glossary == old.Glossary && fresh.JobId == null &&
            fresh.ResultOutputPath == null && fresh.IsUnsubmittedDraft && translations.Sessions.Contains(old));
    }
}
