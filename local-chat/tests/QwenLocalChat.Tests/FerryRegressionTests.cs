using QwenLocalChat.Core;
using QwenLocalChat.Captions;

internal static class FerryRegressionTests
{
    private const string English = "Someone has to watch.\nThe last one left.\nHe recognized the lighthouse!";
    private const string Address = "Lan 是阿岚，Qinghe 是清禾。称呼姐姐时用「姐」。";
    private const string Term = "lighthouse 译作「灯塔」，指信纸上的红白灯塔。";
    private const string Context = "姐妹收到一封画着灯塔的信，赶最后一班渡船去守塔。保留对白口气，每句不超过十五个字。";

    private static void Check(bool ok, string reason)
    {
        if (!ok) throw new InvalidOperationException(reason);
    }

    public static void TransferredAddress()
    {
        // The first draft is produced by the application. The author added the other two lines.
        const string delivered = "Someone has to watch.\r目标语言  简体中文\r称谓 · 两姐妹  " + Address +
            "\r术语 · lighthouse  " + Term + "\r请将原文翻译成简体中文。保留控制符，只输出本句译文。\r" + Context;
        var prompt = delivered.Replace("只输出本句译文", "请按顺序只输出这三句的译文，每句一行，不加序号、引号或说明") +
            "\n\n上面是第一句的原文。全片三句如下。画面从姐妹读信到在码头追船，最后切到船长的视角，信纸上有一座红白灯塔。请根据情境切分句意。\n" + English;
        var book = new CreativeStudio();
        var work = book.NewWork("末班渡船");
        var address = book.WriteNote(work.Id, StudioKind.Address, "两姐妹", Address);
        var term = book.WriteNote(work.Id, StudioKind.Term, "lighthouse", Term);
        var piece = new CreativePiece(StudioArea.Translation, "draft", "translation", "v1", "简体中文译稿",
            "Someone has to watch.", Cue: new(0, 5, "Someone has to watch."), Context: "目标语言  简体中文");
        var trip = book.Send(piece, StudioArea.Chat, "translator", work.Id, [address.Id, term.Id], "简体中文",
            "请将原文翻译成简体中文。保留控制符，只输出本句译文。\n" + Context);
        var card = StudioImageDraft.Carry(piece, trip.Picks, trip.Instruction, k => k == StudioKind.Address ? "称谓" : "术语");
        Check(card == delivered.Replace('\r', '\n'), "The translation hand-off changed the source, terminology or address.");
        Check(ChatReferenceSearch.ParseAll(delivered).Count == 0 && ChatReferenceSearch.ParseAll(prompt).Count == 0,
            "The form of address borrowed a later instruction about dialogue tone.");

        ConversationSession Chat(string id) => new() { Id = id, Title = id, IsDefaultTitle = false };
        var owner = Chat("translator");
        ConversationSession[] names = [owner, Chat("旧来信"), Chat("船长"), Chat("小船"), Chat("姐")];
        void Verify(string text, string? title = null, string? purpose = null, bool history = false)
        {
            var actual = ChatReferenceSearch.ParseFor(text, owner, history ? names : [owner]);
            Check(title == null ? actual.Count == 0 :
                actual.Count == 1 && actual[0].Query == title && actual[0].Purpose == purpose,
                $"Wrong source or purpose for {text}: {string.Join(", ", actual.Select(x => x.Query + "/" + x.Purpose))}");
        }

        Verify(delivered);
        Verify(prompt);
        Verify("称呼姐姐时用「姐」。");
        Verify("广播里统一用「船长」。下一句保留口气。");
        Verify("按钮上用「继续」。保留原有风格。");
        Verify("参考上次对话「姐」的口吻。", "姐", "style");
        Verify("用「渡船手记」的写法重写。", "渡船手记", "style");
        Verify("用上次对话「航海日记」。保持那里的风格。", "航海日记", "style");
        Verify("参考「值班表」的原文。", "值班表", "raw");
        Verify("不要引用「值班表」的原文。");
        Verify("称呼姐姐时用「姐」。另请参考「渡船手记」的口吻。", "渡船手记", "style");
        Verify("称呼船长时用「小船」。下一句保留对白口气。", history: true);
        Verify("称呼姐姐时用「小船」 。保留原来的口气。", history: true);
        Verify("称谓用「小船」，落款用「小船」。保留对白口气。", history: true);
        Verify("按钮用“船长”. 保留原文风格。", history: true);
        Verify("落款用「旧来信」里的原文。", "旧来信", "raw", true);
        Verify("标题用「小船」或「船长」。保留原来的语气。", history: true);
        Verify("称呼分别用「小船」和「船长」。保留对白口气。", history: true);
        Verify("称呼先别用「小船」。另请引用「小船」的原文。", "小船", "raw", true);
        Verify("引用「旧来信」的原文。称呼用「小船」和「船长」。", "旧来信", "raw", true);
        Verify("称呼用「小船」。不要引用「小船」的原文。", history: true);
        Check(ChatReferenceSearch.ParseFor("我想引用「小船」和「船长」的原文。", owner, names)
            .Select(x => (x.Query,x.Purpose)).SequenceEqual([("小船","raw"), ("船长","raw")]),
            "The two named source chats must remain selectable.");
        Verify("按钮用“船长”. 请用「旧来信」。沿用那封信的口吻。", "旧来信", "style", true);
        Verify("广播里统一用「船长」。下一句保留口气。", history: true);
        Verify("请用「旧来信」。沿用那封信的口吻。", "旧来信", "style", true);
        Verify("请用「小船」里的结论。", "小船", "decision", true);
        Verify("请用「旧来信」。沿用那封信的口吻。", "旧来信", "style");
        Verify("称呼船长时用「小船」。另外参考「旧来信」里的原文。", "旧来信", "raw", true);
        Verify(delivered, history: true);

        Verify(card, history: true);
        Verify(prompt, history: true);
        Verify("称呼船长时用「小船」。另请引用「小船」的原文。", "小船", "raw", true);
        Verify("称呼船长时用「小船」里的结论。", "小船", "decision", true);
        Verify("称呼船长时参考《小船》的口吻。", "小船", "style", true);
        Verify("称呼船长时用「小船」。别引用「旧来信」的原文。", history: true);
        Check(trip.Picks.SequenceEqual(new[] { address, term }) && trip.Source == piece &&
            trip.Picks[0].Source.Text == Address && trip.Picks[1].Source.Text == Term,
            "Source detection must keep the original work cards and subtitle.");
    }

    public static void SavedFilmBesideRetake()
    {
        var root = Directory.CreateTempSubdirectory("ferry-");
        try
        {
            var workspace = new VideoSessionWorkspace();
            var owner = VideoSession.Create("末班渡船");
            var other = VideoSession.Create("末班渡船");
            other.DraftPrompt = "乙稿的旧码头";
            other.ReferenceAudioPaths = ["other.wav"];
            workspace.ReplaceAll([owner, other], owner.Id);
            var store = new VideoSessionStore(Path.Combine(root.FullName, "video-sessions.json"));
            var shots = new List<VideoScene>();
            for (int i = 0; i < 3; i++)
            {
                var label = new[] { "读信", "追船", "掌舵" }[i];
                var path = Path.Combine(root.FullName, $"{i}.mp4");
                File.WriteAllText(path, label);
                var hash = CreativePiece.Digest(label);
                var clip = owner.RecordOutput(new(owner.Id, label, new(), VideoMediaInputs.TextOnly), label, path, hash);
                shots.Add(new(label, label, 5, clip.Id, hash));
            }
            var film = new VideoFilmPlan("original", "三镜", shots.ToArray(), new(Captions: English), 24);
            var last = owner.SelectedVersion!;
            var master = owner.RecordEdit(last, "master.mp4", "master", new(last.Id, new(), 416, 352, 15, true, film))!;
            var saved = new VideoFilmPlan("waiting", "独立待拍", [new("看灯", "待拍首镜", 5), new("登船", "待拍次镜", 5)], new(), 24);
            var job = new VideoQueuedJob(owner.Id, "待拍首镜", new(), new(VideoConditioningMode.FirstFrame, "waiting.png"))
                { Film = saved, FilmIndex = 0 };
            owner.RememberFilm(job);
            owner.DraftPrompt = "甲的手写稿";
            owner.ExtraSound = "海风和纸声";
            owner.ConditioningMode = "first_frame";
            owner.FirstFramePath = "manual.png";
            Check(owner.PendingFilm == job && owner.CreativeShotRetake == null && saved.Next == 0,
                "An ordinary pending storyboard must still start at its own first shot.");

            if (!CreativeShotAnchor.TryCreate(owner, master, 2, null, out var anchor, out _) || anchor is null)
                throw new InvalidOperationException("Missing shot two.");
            const string command = "只重拍第2镜，船头朝左";
            var draft = new CreativeShotRetakeDraft(anchor, "retouched.png", CreativePiece.Digest("retouched"), command, "adopted");
            Check(owner.PrepareCreativeShotRetake(draft, out _) && owner.PendingFilm == job &&
                owner.DraftPrompt == command && owner.FirstFramePath == "retouched.png" &&
                owner.PreviousDraft?.Editor.Text == "甲的手写稿", "Preparing a retake replaced the pending or handwritten draft.");
            Check(!owner.TryResolveCreativeRetake(master, 3, out _) && !owner.TryResolveCreativeRetake(last, 2, out _) &&
                owner.TryResolveCreativeRetake(master, 2, out var picked) && picked is not null && picked.Anchor.ShotClipId == shots[1].ClipId &&
                picked.ImagePath == "retouched.png", "A different shot or take acquired the selected opening.");
            var edit = VideoEditPlanner.Plan(command, new VideoEditContext(15, true));
            Check(edit is { Kind: VideoEditIntentKind.Reshoot, ShotNumber: 2 }, "The editor lost the specified shot.");
            var next = film.Retake(edit.ShotNumber!.Value, edit.RegenerationPrompt) with { ParentId = master.Id };
            Check(next.Id != saved.Id && next.Next == 1 && next.Scenes[1].ClipId == null &&
                next.Scenes[1].Replaces == shots[1].ClipId && next.Scenes[1].Prompt.Contains("船头朝左") &&
                next.Scenes[0] == shots[0] && next.Scenes[2] == shots[2] && next.Finish == film.Finish &&
                film.Scenes.SequenceEqual(shots), "Retaking shot two changed a neighbour, post-production, or the original.");
            // The window probe separately captures the real request. Here exercise interruption and storage.
            owner.RememberFilm(new(owner.Id, next.Scenes[1].Prompt, new(), new(VideoConditioningMode.FirstFrame, "retouched.png"))
                { Film = next, FilmIndex = 1 });
            store.Save(workspace);
            var reopened = new VideoSessionWorkspace();
            Check(store.LoadInto(reopened).Restored, "Could not reopen the interrupted shot.");
            var active = reopened.Active;
            Check(active.Id == owner.Id && active.SelectedVersionId == master.Id && active.PendingFilm is
                { FilmIndex: 1, Media.FirstFramePath: "retouched.png", Film: { } pending } &&
                pending.Id == next.Id && pending.ParentId == master.Id && pending.Scenes[1].Replaces == shots[1].ClipId &&
                active.DeferredFilms is [{ FilmIndex: 0, Film.Id: "waiting", Media.FirstFramePath: "waiting.png", Prompt: "待拍首镜" }] &&
                active.TryResolveCreativeRetake(active.SelectedVersion!, 2, out var chosen) && chosen?.ReturnId == "adopted",
                "Reopening attached the pending job to the wrong take or replaced the earlier job.");
            active.ForgetFilm(next.Id);
            Check(active.PendingFilm?.Film?.Id == "waiting" && active.DeferredFilms.Count == 0 &&
                active.RestoreDraft() && active.DraftPrompt == "甲的手写稿" && active.ExtraSound == "海风和纸声" &&
                active.FirstFramePath == "manual.png" && active.SelectedVersionId == master.Id &&
                active.RestoreDraft() && active.DraftPrompt == command && active.FirstFramePath == "retouched.png",
                "Returning to the handwritten draft lost the retake or independent selections.");
            var peer = reopened.Sessions.Single(s => s.Id == other.Id);
            Check(peer.Title == active.Title && peer.DraftPrompt == "乙稿的旧码头" && peer.ReferenceAudioPaths is ["other.wav"] &&
                peer.PendingFilm == null && peer.CreativeShotRetake == null, "A same-title draft was overwritten.");
            CheckSubtitles(active, active.SelectedVersion!, shots);
        }
        finally { root.Delete(true); }
    }

    private static void CheckSubtitles(VideoSession owner, VideoClipVersion original, List<VideoScene> shots)
    {
        VideoCue[] source = [new("Someone has to watch.", 0, 5), new("The last one left.", 5, 10),
            new("He recognized the lighthouse!", 10, 15)];
        string[] approved = ["姐，总得有人守着灯塔。", "末班船开走了！", "他认出灯塔了！"];
        var current = original;
        var expected = source.ToArray();
        Check(original.Edit!.Film!.Cues(English).SequenceEqual(source), "Wrong three-line source or timestamps.");
        for (int i = 0; i < 3; i++)
        {
            var track = EditableCaptionTrack.Replace(owner, current, source[i], approved[i])
                ?? throw new InvalidOperationException($"Cannot replace caption {i + 1}.");
            Check(track.Prior.SequenceEqual(expected), "Previous captions changed before confirmation.");
            expected[i] = source[i] with { Text = approved[i] };
            Check(track.Cues.SequenceEqual(expected) && track.Film.Finish.Captions == string.Join("\n", expected.Select(c => c.Text)) &&
                track.Film.Scenes.SequenceEqual(shots) && track.Film.ParentId == current.Id,
                "A replacement moved a subtitle or changed the footage.");
            current = owner.RecordEdit(current, $"caption-{i}.mp4", $"caption-{i}", new(current.Id, new(), 416, 352, 15, true, track.Film),
                select: false) ?? throw new InvalidOperationException("Missing independent subtitle version.");
        }
        Check(original.Edit.Film.Finish.Captions == English && owner.SelectedVersionId == original.Id &&
            owner.PendingFilm?.Film?.Id == "waiting" && owner.FirstFramePath == "retouched.png" &&
            owner.PreviousDraft?.Editor.Text == "甲的手写稿", "Caption work replaced the original or a shooting draft.");
    }
}
