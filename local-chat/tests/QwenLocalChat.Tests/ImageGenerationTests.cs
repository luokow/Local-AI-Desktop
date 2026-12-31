using System.Text.Json;
using QwenLocalChat.Core;

internal static class ImageGenerationTests
{
    private static void Check(bool ok, string reason)
    {
        if (!ok) throw new Exception(reason);
    }

    public static void Receipts()
    {
        var output = Path.GetFullPath("生图 临时.png");
        string Done(string path, long seed = 0) => JsonSerializer.Serialize(new { type = "done", output = path, seed, elapsed = 2.25 });
        var reply = new ImageGenerationReply(output);
        Check(reply.Read("""{"type":"progress","message":"第 1 步"}""") == "第 1 步", "progress lost");
        reply.Read(Done(output));
        Check(reply.Complete(0) is { Seed: 0, Elapsed: 2.25 }, "seed zero or time lost");
        var maximum = new ImageGenerationReply(output);
        maximum.Read(Done(output, int.MaxValue));
        Check(maximum.Complete(0).Seed == int.MaxValue, "maximum seed rejected");

        void Reject(int code, params string[] lines)
        {
            var result = new ImageGenerationReply(output);
            try
            {
                foreach (var line in lines) result.Read(line);
                result.Complete(code);
            }
            catch (InvalidDataException) { return; }
            throw new Exception("accepted invalid receipt " + string.Join(" ", lines));
        }
        Reject(0);
        Reject(1, Done(output));
        Reject(0, Done(output + ".png"));
        Reject(0, Done(Path.GetFileName(output)));
        Reject(0, Done(output, -1));
        Reject(0, Done(output, 2147483648L));
        Reject(0, Done(output), Done(output));
        Reject(0, """{"type":"error","message":"不可用"}""", Done(output));
        Reject(0, "bad json", Done(output));

        var requested = new ImageGenerationSettings(768, 1024, 8, 6.5, 73);
        string ConfiguredDone(int width = 768, int height = 1024, int steps = 8, double cfg = 6.5,
            string adapter = "turbo8", int seed = 73) => JsonSerializer.Serialize(new
            {
                type = "done", output, seed, elapsed = 2.25, width, height, steps, cfg, adapter
            });
        var configured = new ImageGenerationReply(output, requested);
        configured.Read(ConfiguredDone());
        Check(configured.Complete(0).Seed == 73, "configured receipt lost its seed");

        void RejectConfigured(string line)
        {
            var result = new ImageGenerationReply(output, requested);
            try
            {
                result.Read(line);
                result.Complete(0);
            }
            catch (InvalidDataException) { return; }
            throw new Exception("accepted mismatched configured receipt " + line);
        }
        RejectConfigured(Done(output, 73));
        RejectConfigured(ConfiguredDone(width: 784));
        RejectConfigured(ConfiguredDone(steps: 4, adapter: "turbo4"));
        RejectConfigured(ConfiguredDone(cfg: 6.6));
        RejectConfigured(ConfiguredDone(adapter: "none"));
        RejectConfigured(ConfiguredDone(seed: 74));
        var random = new ImageGenerationReply(output, new(1024, 1024, 4, 1, -1));
        random.Read(JsonSerializer.Serialize(new
        {
            type = "done", output, seed = int.MaxValue, elapsed = 2.25, width = 1024, height = 1024,
            steps = 4, cfg = 1, adapter = "turbo4"
        }));
        Check(random.Complete(0).Seed == int.MaxValue, "random configured receipt rejected its actual seed");
    }

    public static void Variations()
    {
        var root = Directory.CreateTempSubdirectory("image-variations-").FullName;
        try
        {
            var store = new ImageSessionStore(root);
            Directory.CreateDirectory(Path.Combine(root, "data"));
            File.WriteAllText(Path.Combine(root, "data", "image-sessions.json"), """
                {"sessions":[{"id":"aaaaaaaabbbbccccdddd111111111111","draft":" A ","draftCount":3,
                  "draftSettings":{"width":1280,"height":720,"steps":8,"cfg":1,"seed":2147483647}}],
                  "activeId":"aaaaaaaabbbbccccdddd111111111111"}
                """);
            var work = store.Load();
            var originalDefaults = work.Preferences;
            var first = work.Begin(work.Active.Draft);
            store.Save(work);
            var saved = JsonSerializer.SerializeToElement(first, JsonSerializerOptions.Web);
            Check(saved.TryGetProperty("batchSize", out var count) && count.GetInt32() == 3,
                "the selected three variations were lost on submission");
            Check(first.Settings.Seed == int.MaxValue && first.Settings.Width == 1280
                && first.Prompt == " A ", "the first variation changed the submitted settings or text");
            var parked = work.NewDraft();
            parked.Draft = "正在改写的另一稿";
            work.Finish(first.Id, ImageState.Completed, new(int.MaxValue, 1.5));
            var second = work.BeginNext(first);
            Check(second is { BatchIndex: 2, BatchSize: 3, Settings.Seed: 0 }
                && second.Id != first.Id && second.BatchId == first.Id && second.Prompt == " A "
                && work.Active == parked && work.Preferences == originalDefaults,
                "lost a seed at wraparound, stole focus or changed defaults");
            work.Finish(second!.Id, ImageState.Cancelled);
            Check(work.BeginNext(second) == null && work.BeginNext(first) == null && work.Sessions.Count == 3,
                "continued a cancelled batch or sent a duplicate");
            work.Select(first.Id);
            first.Draft = "不要动这段草稿";
            first.DraftSettings = new(768,1024,8,1,93);
            var fork = work.Fork(first, reuseSeed: true);
            Check(fork.Draft == " A " && fork.DraftSettings == first.Settings && fork.ParentId == first.Id
                && fork.DraftCount == 1 && fork.State == ImageState.Draft && fork.Id != first.Id,
                "a fork must use the actual original and create a single unsent draft");
            fork.DraftCount = 2;
            fork.DraftSettings = fork.DraftSettings with { Seed = -1 };
            var random = work.Begin("另起一组");
            work.Finish(random.Id, ImageState.Completed, new(0, 1));
            var last = work.BeginNext(random)!;
            Check(last.Settings.Seed == -1 && last.BatchIndex == 2 && last.ParentId == first.Id
                && last.BatchId == random.Id && work.Active == last, "random variations or lineage were lost");
            work.Finish(last.Id, ImageState.Completed, new(77, 2));
            Check(work.BeginNext(last) == null && work.Fork(last, reuseSeed: true).DraftSettings.Seed == 77,
                "the completed actual random seed wasn't available");
            store.Save(work);
            var reopened = store.Load();
            Check(reopened.Active.ParentId == last.Id && reopened.Active.DraftSettings.Seed == 77
                && reopened.Select(first.Id) && reopened.Active.Draft == "不要动这段草稿"
                && reopened.Active.DraftSettings.Seed == 93 && reopened.Active.Result?.Seed == int.MaxValue
                && reopened.Select(parked.Id) && reopened.Active.Draft == "正在改写的另一稿",
                "changing versions lost a draft or crossed sessions after restart");
            var series = reopened.Sessions.Single(s => s.Id == last.Id);
            Check(reopened.Fork(series, reuseSeed: false).DraftSettings.Seed == -1,
                "a new variation did not randomize the seed");
            var blank = reopened.NewDraft();
            blank.DraftCount = 3;
            Check(WorkspaceHistoryPolicy.HasImageWork(blank) && reopened.NewDraft() != blank,
                "a prepared batch was silently reused or hidden");
            var local = reopened.Active;
            var prefs = reopened.Preferences;
            local.LocalSettings = true;
            local.DraftSettings = new(720,1280,4,1,-1);
            store.Save(reopened);
            reopened = store.Load();
            Check(WorkspaceHistoryPolicy.HasImageWork(reopened.Active)
                  && reopened.Begin("竖幅").Settings.Width == 720 && reopened.Preferences == prefs,
                "a one-off canvas must not replace the default size on submit");
            reopened.Finish(local.Id, ImageState.Completed, new(123, 3));
            Check(reopened.NewDraft().DraftSettings == prefs, "a local change affected a new blank draft");
            var history = new InputHistoryNavigator();
            history.Record("已经提交的文字");
            Check(history.Browse("A", "A稿单行未发", true) == "已经提交的文字"
                  && history.IsPreview("A","已经提交的文字")
                  && history.Browse("B", "B稿单行未发", false) == "B稿单行未发",
                "Down in another image draft must not paste A's unsent input into B");
            Check(history.Browse("B", "B稿单行未发", true) == "已经提交的文字"
                  && history.Browse("B", "已经提交的文字", false) == "B稿单行未发",
                "recalling the latest prompt and restoring this draft must still work");
            history.Browse("C", "手写", true);
            Check(history.Browse("C", "回取后继续改写", false) == "回取后继续改写",
                "Down replaced the words edited after recall");
            var protectedFile = store.Output(first.Id);
            Directory.CreateDirectory(Path.GetDirectoryName(protectedFile)!);
            Check(store.IsOriginalPath(protectedFile.ToUpperInvariant()) && !store.IsOriginalPath(Path.Combine(root,first.Id+".png"))
                  && !store.IsOriginalPath(Path.Combine(Path.GetDirectoryName(protectedFile)!,"custom.png")),
                "original protection must respect reserved image paths and allow external copies");
        }
        finally { Directory.Delete(root, true); }
    }

    private static void PictureVersions(ImageSessionStore store, string root)
    {
        // Same name and dimensions, distinct red and blue PNG pixels.
        var red = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAAD0lEQVR4AQEEAPv/AP8AAAMBAQCNHeWCAAAAAElFTkSuQmCC");
        var blue = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAAD0lEQVR4AQEEAPv/AAAA/wEDAQB8wnTbAAAAAElFTkSuQmCC");
        var work = new ImageWorkspace();
        byte[]? Original(ImageSession picture) => store.ReadOriginalAsync(picture).GetAwaiter().GetResult();
        var first = store.Import(work, red, 1, 1, "同名.png", ImageOrigin.Disk);
        var source = Path.Combine(root, "同名.png");
        File.WriteAllBytes(source, blue);
        var second = store.Import(work, File.ReadAllBytes(source), 1, 1, Path.GetFileName(source), ImageOrigin.Disk, first);
        var other = store.Import(work, red, 1, 1, "同名.png", ImageOrigin.Disk);
        var next = work.CreateFrom(first, ImageDestination.Next);
        next.Draft = "下一幕";
        other.Draft = "乙独立稿";
        second.Draft = "甲手改稿";
        var attachment = new ImageMaterial(Guid.NewGuid().ToString("N"), "同名.png", MaterialKind.Scene, store.KeepAsset(red));
        second.ApplyMaterials(second.DraftPlan with { Materials = [attachment] });
        work.Select(second.Id);
        var saves = 0;
        bool Save() { saves++; store.Save(work); return true; }
        string[] order = [next.Frame, first.Frame];
        var unchanged = JsonSerializer.Serialize(work);
        try
        {
            work.SaveSequence(first.Series, order, second, true, () => throw new IOException("write refused"));
            throw new Exception("the write error was hidden");
        }
        catch (IOException) { }
        Check(JsonSerializer.Serialize(work) == unchanged, "failed adoption left a choice or undo where none existed");
        Check(work.SaveSequence(first.Series, order, second, true, Save) && saves == 1, "adoption was not a single save");
        work.Select(other.Id);
        store.Save(work);
        File.Move(source, Path.Combine(root, "external.png"));
        work = store.Load();
        Check(work.ActiveId == other.Id && work.Active.Draft == "乙独立稿" &&
            work.Sequence(first.Series).Select(x => x.Id).SequenceEqual([next.Id, second.Id]), "wrong neighbor or selected version");
        first = work.Sessions.Single(s => s.Id == first.Id);
        second = work.Sessions.Single(s => s.Id == second.Id);
        Check(Original(first)!.SequenceEqual(red) && Original(second)!.SequenceEqual(blue),
            "moving the external file affected its independent original");
        Check(work.SaveSequence(first.Series, order, first, false, Save) && saves == 2 &&
            work.Active == first && work.Chosen(first.Frame) == second, "opening a version adopted it");
        var saved = store.Load();
        Check(saved.ActiveId == first.Id && saved.Choice[first.Frame] == second.Id &&
            saved.PreviousChoice[first.Frame] == first.Id, "preview and selected version did not persist together");
        work.Select(second.Id);
        var before = JsonSerializer.Serialize(work);
        Check(!work.SaveSequence(first.Series, [first.Frame, next.Frame], first, true, () => false) &&
            JsonSerializer.Serialize(work) == before, "refused undo changed the open version, order, or choice");
        Check(work.SaveSequence(first.Series, order, first, true, Save) && saves == 3, "undo did not commit once");
        work = store.Load();
        Check(work.ActiveId == first.Id && work.Choice[first.Frame] == first.Id &&
            work.PreviousChoice[first.Frame] == second.Id, "reopened a different picture after undo");
        second = work.Sessions.Single(s => s.Id == second.Id);
        Check(work.SaveSequence(first.Series, order, second, true, Save), "could not reselect the second version");
        File.Move(store.Output(first.Id), Path.Combine(root, "moved.png"));
        work = store.Load();
        Check(work.ActiveId == second.Id && work.Chosen(first.Frame) == work.Active && work.Active.Draft == "甲手改稿" &&
            work.Active.DraftPlan.Prepare(work.Active.Draft).Input!.References.SequenceEqual([second.PictureHash!, attachment.Sha256]) &&
            Original(work.Active)!.SequenceEqual(blue) &&
            File.ReadAllBytes(store.AssetPath(attachment.Sha256)).SequenceEqual(red) &&
            Original(first) == null, "a moved original redirected an image or its reference");
        File.WriteAllBytes(store.Output(first.Id), blue);
        Check(Original(first) == null && Original(second)!.SequenceEqual(blue), "same-size replacement passed as the original");
        File.Move(store.Output(second.Id), Path.Combine(root, "selected.png"));
        work = store.Load();
        Check(work.ActiveId == second.Id && work.Chosen(first.Frame) == work.Active &&
            Original(work.Active) == null &&
            work.Select(other.Id) && work.Active.Draft == "乙独立稿" &&
            Original(work.Active)!.SequenceEqual(red), "missing selection silently fell back to another picture");

        // A retained file may back a fitted repair only for the draft which
        // still references it. A stale object with a live ID must not qualify.
        var retained = work.Active;
        var revision = work.CreateFrom(retained, ImageDestination.Revise);
        var copy = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAQAAAAEAAQAAAAB0CZXLAAAAH0lEQVR42u3BAQ0AAADCoPdPbQ43oAAAAAAAAAAAvg0hAAABYOSdlwAAAABJRU5ErkJggg==");
        void RejectParent(ImageSession parent, ImageOrigin origin = ImageOrigin.Resized, bool fitted = true)
        {
            var snapshot = JsonSerializer.Serialize(work);
            var directory = Path.GetDirectoryName(store.Output(parent.Id))!;
            var files = Directory.GetFiles(directory).Order().ToArray();
            try
            {
                int side = fitted ? 256 : 1;
                store.Import(work, fitted ? copy : red, side, side, "副本", origin, parent);
                throw new Exception("an unrelated, replaced or unfitted parent was accepted");
            }
            catch (InvalidOperationException) { }
            Check(JsonSerializer.Serialize(work) == snapshot && files.SequenceEqual(Directory.GetFiles(directory).Order()),
                "a rejected repair left a new history entry or file");
        }
        RejectParent(other);
        work.Sessions.Remove(retained);
        RejectParent(retained, ImageOrigin.Disk);
        RejectParent(retained, fitted:false);
        work.Select(second.Id);
        RejectParent(retained);
        work.Select(revision.Id);
        File.WriteAllBytes(store.Output(retained.Id),blue);
        RejectParent(retained);
        File.WriteAllBytes(store.Output(retained.Id),red);
        var fittedCopy = store.Import(work,copy,256,256,"副本",ImageOrigin.Resized,retained);
        Check(fittedCopy.ParentId == retained.Id && fittedCopy.Draft == "" &&
            work.Sessions.All(s => s.Id != retained.Id) && revision.DraftPlan.Canvas?.Id == retained.Id &&
            Original(retained)!.SequenceEqual(red) && Original(fittedCopy)!.SequenceEqual(copy),
            "fitting restored the deleted row, inherited its unsent text or replaced the retained file");
    }

    private static void LegacyPictureDrafts(string root)
    {
        var id = Guid.NewGuid().ToString("N");
        var other = Guid.NewGuid().ToString("N");
        var generated = Guid.NewGuid().ToString("N");
        var blank = Guid.NewGuid().ToString("N");
        var size = new ImageGenerationSettings(1279, 719);
        var photo = new ImageLocalSource(ImageOrigin.Frame, new string('a', 64), 87, 1234);
        var prefs = new ImageGenerationSettings(512, 768, 8, 1, 57);
        var old = new ImageGenerationSettings(768, 512, 4, 2, 46);
        var store = new ImageSessionStore(root);
        var path = Path.Combine(root, "data", "image-sessions.json");
        File.WriteAllText(path, JsonSerializer.Serialize(new
        {
            activeId = id, preferences = prefs, sessions = new object[]
            {
                new { id, state = "Completed", draft = "甲保留原画", settings = size, local = photo },
                new { id = other, state = "Completed", prompt = "取帧", draft = "乙不带原画", settings = size,
                    local = photo with { Sha256 = new string('b', 64) }, draftPlan = new ImagePlan(), draftSettings = new ImageGenerationSettings() },
                new { id = generated, state = "Completed", settings = old, result = new ImageResult(46, 1) },
                new { id = blank, draft = "尚未提交" }
            }
        }, JsonSerializerOptions.Web));
        var work = store.Load();
        var input = work.Active.DraftPlan.Prepare(work.Active.Draft).Input;
        Check(work.Active.Settings == size && work.Active.DraftSettings == new ImageGenerationSettings(1264, 704) &&
            input?.SourceId == id && input.References.SequenceEqual([photo.Sha256]),
            "legacy frame lost its own original or used the default square draft");
        Check(work.Active.Prompt == "" && work.Select(generated) && WorkspaceHistoryPolicy.HasImageWork(work.Active) &&
            work.Active.Prompt == "" && work.Active.Draft == "",
            "an untitled completed image was hidden from history");
        Check(work.Active.DraftSettings == old &&
            work.Select(blank) && work.Active.DraftSettings == prefs, "omitted draft parameters ignored the stored settings");
        Check(work.Select(other) && work.Active.Title == "取帧" && work.Active.DraftPlan.Prepare(work.Active.Draft).Input == null &&
            work.Active.DraftSettings == new ImageGenerationSettings(), "explicit removal or an explicit square was undone");
        store.Save(work);
        work = store.Load();
        Check(work.ActiveId == other && work.Active.Draft == "乙不带原画" && work.Active.DraftPlan.Canvas == null &&
            work.Select(id) && work.Active.Draft == "甲保留原画" && work.Active.Plan.Canvas == new ImageBase(id, photo.Sha256) &&
            work.Active.DraftPlan.Canvas == work.Active.Plan.Canvas, "legacy recovery did not survive the next save");
        var broken = JsonSerializer.Serialize(new { activeId = id, sessions = new[] { new
            { id, state = "Completed", settings = size, local = photo, draftPlan = (ImagePlan?)null } } }, JsonSerializerOptions.Web);
        File.WriteAllText(path, broken);
        try { store.Load(); throw new Exception("a corrupt plan was mistaken for a missing legacy field"); }
        catch (InvalidDataException) { }
        Check(File.ReadAllText(path) == broken, "recovery overwrote an invalid plan");
    }

    private static void SaveBeforeStarting(ImageSessionStore store)
    {
        var work = new ImageWorkspace();
        var draft = work.NewDraft();
        draft.Draft = "同名 · 甲的手改稿";
        var photo = new ImageMaterial(Guid.NewGuid().ToString("N"), "附件", MaterialKind.Scene, new string('a', 64));
        draft.ApplyMaterials(new() { Materials = [photo] });
        work.ApplyParameters(new(768, 1024, 8, 2, 21), 3, remember: false);
        var other = work.NewDraft();
        other.Draft = "同名 · 乙";
        work.Select(draft.Id);
        store.Save(work);
        bool Save() { store.Save(work); return true; }
        string Snapshot() => JsonSerializer.Serialize(work, JsonSerializerOptions.Web);
        var before = Snapshot();
        Check(work.BeginAndSave(draft.Draft, () => false) == null && work.Active == draft && Snapshot() == before,
            "a refused first save consumed the draft, references, or batch settings");
        var first = work.BeginAndSave(draft.Draft, Save)!;
        Check(first == draft && store.Load().Active.State == ImageState.Interrupted && first.BatchSize == 3,
            "retry must persist the same task before starting");
        work.Finish(first.Id, ImageState.Completed, new(21, 1, new string('b', 64)));
        before = Snapshot();
        Check(work.BeginNextAndSave(first, () => false) == null && Snapshot() == before && work.Active == first,
            "a refused batch save did not leave the completed picture open");
        work.Select(other.Id);
        store.Save(work);
        before = Snapshot();
        Check(work.BeginNextAndSave(first, () => false) == null && Snapshot() == before && work.Active == other,
            "a refused batch save added a phantom version or stole the other draft");
        var second = work.BeginNextAndSave(first, Save)!;
        Check(second.BatchIndex == 2 && second.Settings.Seed == 22 && work.Active == other,
            "retry skipped a version or changed the active draft");
        work.Finish(second.Id, ImageState.Completed, new(22, 1, new string('c', 64)));
        work.Select(second.Id);
        work.Adopt(second);
        second.Draft = "甲第二版只改天空";
        second.ApplyMaterials(new() { Materials = [photo with { Id = Guid.NewGuid().ToString("N"), Sha256 = new string('d', 64) }] });
        work.ApplyParameters(new(512, 768, 4, 1, 31), 2, remember: false);
        store.Save(work);
        before = Snapshot();
        Check(work.BeginAndSave(second.Draft, () => false) == null && Snapshot() == before && work.Active == second,
            "a refused resubmission reset the chosen version's next draft or left a failed child");
        store.Save(work);
        var again = store.Load();
        Check(again.ActiveId == second.Id && again.Chosen(first.Frame) == again.Active &&
            again.Active.Draft == "甲第二版只改天空" && again.Active.DraftCount == 2 &&
            again.Active.DraftPlan.Materials.Single().Sha256 == new string('d', 64) &&
            again.Active.Plan.Materials.Single() == photo && again.Active.DraftSettings.Seed == 31 &&
            again.Select(other.Id) && again.Active.Draft == "同名 · 乙" && again.Sessions.Count == 3,
            "a later save persisted the failed attempt over the chosen image or a neighboring draft");
    }

    private static void NewDraftDefaults()
    {
        var root = Directory.CreateTempSubdirectory("image-defaults-").FullName;
        try
        {
            var store = new ImageSessionStore(root);
            var work = store.Load();
            var first = work.Active;
            var next = new ImageGenerationSettings(768, 1024, 8, 1, 73);
            var defaults = new ImageGenerationSettings(720, 1280, 4, 1, 0);
            first.Draft = "保留续画草稿";
            work.ApplyParameters(next, 3, remember: false);
            work.ApplyNewDraftDefaults(defaults);
            try
            {
                work.ApplyNewDraftDefaults(defaults with { Width = 769 });
                throw new Exception("invalid width changed the defaults");
            }
            catch (ArgumentOutOfRangeException) { }
            store.Save(work);
            var restored = store.Load();
            Check(restored.ActiveId == first.Id && restored.Active.Draft == first.Draft &&
                restored.Active.DraftCount == 3 && restored.Active.DraftSettings == next &&
                restored.Active.LocalSettings && restored.Preferences == defaults,
                "editing defaults changed the active draft or lost its local settings");
            var blank = restored.NewDraft();
            Check(blank.Id != first.Id && blank.DraftCount == 1 && blank.DraftSettings == defaults &&
                !blank.LocalSettings && restored.Select(first.Id) && restored.Active.Draft == first.Draft,
                "new blank inherited a private count or lost the original");
            Check(restored.NewDraft() == blank, "existing matching empty draft should be reused");
            restored.ApplyNewDraftDefaults(next);
            var other = restored.NewDraft();
            Check(other != blank && other.DraftSettings == next && blank.DraftSettings == defaults &&
                WorkspaceHistoryPolicy.HasImageWork(blank, next), "an older empty canvas was overwritten or hidden");
            other.FromWorkspace = true;
            store.Save(restored);
            var reloaded = store.Load();
            var transfer = reloaded.Active;
            var newBlank = reloaded.NewDraft();
            Check(transfer.Id == other.Id && transfer != newBlank &&
                WorkspaceHistoryPolicy.HasImageWork(transfer, next) && !WorkspaceHistoryPolicy.HasImageWork(newBlank, next),
                "erasing a transferred draft hid its workspace link or exposed an unrelated empty draft");
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    private static void TargetParameters(ImageSessionStore store)
    {
        var work = new ImageWorkspace();
        var first = work.NewDraft();
        first.SelectTarget("service-a");
        var api = new ImageGenerationSettings(1280, 720);
        work.ApplyParameters(api, 2, remember: false);
        first.SelectTarget("service-b");
        Check(first.DraftCount == 2 && first.DraftSettings == api, "API selection discarded the current API draft");
        first.SelectTarget(null);
        Check(first.DraftCount == 1 && first.DraftSettings == work.Preferences &&
            WorkspaceHistoryPolicy.HasImageWork(first, work.Preferences),
            "a parked API draft hid from history or changed the local defaults");
        Check(work.NewDraft() != first && work.Select(first.Id), "a clean draft reused parked API parameters");
        store.Save(work);
        var restored = store.Load();
        restored.Active.SelectTarget("service-a");
        Check(restored.Active.Id == first.Id && restored.Active.DraftSettings == api && restored.Active.DraftCount == 2,
            "API draft parameters did not survive saving from the local target");
        restored.Active.SelectTarget(null);
        restored.Active.InactiveParameters = new(api with { Width = 1 }, true, 99);
        store.Save(restored);
        var valid = store.Load().Active;
        Check(valid.Id == first.Id && valid.InactiveParameters == null && valid.DraftSettings == work.Preferences,
            "a malformed optional parameter set damaged a valid draft");
    }

    public static void History()
    {
        NewDraftDefaults();
        var root = Directory.CreateTempSubdirectory("image-work-").FullName;
        try
        {
            var store = new ImageSessionStore(root);
            var work = store.Load();
            Check(work.Preferences == new ImageGenerationSettings() && work.Active.DraftSettings == work.Preferences,
                "new image workspace did not start from the documented defaults");
            const string prompt = "  水彩画\n松树与白雪  ";
            var settings = new ImageGenerationSettings(768, 1024, 8, 6.5, 73);
            work.ApplyParameters(settings, 1, remember: true);
            Check(work.Preferences == settings, "confirmed defaults must be available before submitting");
            var first = work.Begin(prompt);
            Check(first.Settings == settings && first.DraftSettings == settings && work.Preferences == settings,
                "submission did not freeze or remember image parameters");
            work.Finish(first.Id, ImageState.Completed, new(42, 0.5));
            var secondDraft = work.NewDraft();
            var parkedSettings = new ImageGenerationSettings(512, 768, 4, 1, -1);
            secondDraft.DraftSettings = parkedSettings;
            work.Select(first.Id);
            var historyDraftSettings = new ImageGenerationSettings(1024, 768, 8, 5, 91);
            work.ApplyParameters(historyDraftSettings, 1, remember: true);
            var second = work.Begin(prompt);
            Check(first.Id != second.Id && store.Output(first.Id) != store.Output(second.Id), "overwrote original");
            Check(second.Settings == historyDraftSettings && first.DraftSettings == first.Settings
                && secondDraft.DraftSettings == parkedSettings,
                "history submission reused or rewrote another draft's parameters");
            try
            {
                work.Begin("重复提交");
                throw new Exception("started a second job");
            }
            catch (InvalidOperationException) { }
            work.Select(first.Id);
            work.Active.Draft = "下一张";
            store.Save(work);
            var reopened = store.Load();
            Check(reopened.Active.Id == first.Id && reopened.Active.Draft == "下一张" && reopened.Active.Prompt == prompt
                && reopened.Active.Result?.Seed == 42 && reopened.Active.Settings == settings
                && reopened.Active.DraftSettings == first.Settings, "restored the wrong edit or original parameters");
            Check(reopened.Sessions.Single(x => x.Id == second.Id).State == ImageState.Interrupted, "stale running state");
            Check(!reopened.Select("missing") && reopened.Active.Id == first.Id, "stale jump changed task");
            var draft = reopened.NewDraft();
            Check(draft.Id != secondDraft.Id && draft.DraftSettings == historyDraftSettings
                && reopened.Sessions.Single(x => x.Id == secondDraft.Id).DraftSettings == parkedSettings,
                "new image reused an empty draft with different parameters");
            var parked = reopened.Sessions.Single(x => x.Id == secondDraft.Id);
            Check(WorkspaceHistoryPolicy.HasImageWork(parked, reopened.Preferences)
                && !WorkspaceHistoryPolicy.HasImageWork(draft, reopened.Preferences)
                && !WorkspaceHistoryPolicy.HasImageWork(parked, parkedSettings)
                && WorkspaceHistoryPolicy.HasImageWork(parked, parkedSettings with { Seed = 19 }),
                "history must offer a blank with its own settings but hide a reusable default blank");
            draft.Draft = "日落";
            store.Save(reopened);
            Check(store.Load().Active.Draft == "日落", "lost unsent draft");
            Check(store.Load().Sessions.Count == 4, "duplicated or dropped a session");
            var fresh = reopened.NewDraft();
            Check(fresh.Id != draft.Id && fresh.DraftSettings == historyDraftSettings,
                "a genuinely new draft did not use the last confirmed preferences");
            reopened.Select(first.Id);
            var next = reopened.Begin(reopened.Active.Draft);
            Check(next.Prompt == "下一张" && first.Id != next.Id && reopened.Select(first.Id)
                && reopened.Active.Draft == prompt && reopened.Active.DraftSettings == first.Settings,
                "a subsequent submission rewrote the first prompt or parameters");
            Check(next.Settings == settings && reopened.Preferences == historyDraftSettings,
                "submitting from an older task silently replaced the newer default canvas");
            reopened.Finish(next.Id, ImageState.Cancelled);
            Check(reopened.Select(secondDraft.Id), "lost the parked blank");
            var fromParked = reopened.Begin("使用已暂存的画幅");
            Check(fromParked.Settings == parkedSettings && reopened.Preferences == historyDraftSettings,
                "submitting from an older parked blank replaced the new default");
            reopened.Finish(fromParked.Id, ImageState.Cancelled);
            try
            {
                reopened.ApplyParameters(parkedSettings, ImageWorkspace.MaximumBatchSize + 1, remember: true);
                throw new Exception("an invalid count was accepted");
            }
            catch (ArgumentOutOfRangeException e) when (e.ParamName == "count") { }
            Check(reopened.Preferences == historyDraftSettings && reopened.Active.DraftCount == 1,
                "an invalid edit changed the current draft or defaults");
            reopened.ApplyParameters(parkedSettings, 3, remember: false);
            Check(reopened.Preferences == historyDraftSettings && reopened.Active.DraftCount == 3
                && reopened.NewDraft().DraftCount == 1, "local count or parameters leaked to a new draft");

            var legacyRoot = Directory.CreateTempSubdirectory("image-legacy-").FullName;
            try
            {
                Directory.CreateDirectory(Path.Combine(legacyRoot, "data"));
                File.WriteAllText(Path.Combine(legacyRoot, "data", "image-sessions.json"),
                    """{"sessions":[{"id":"11111111111111111111111111111111","draft":"旧草稿","prompt":"旧提示词","state":"Draft","updatedAt":"2026-01-01T00:00:00+00:00"}],"activeId":"11111111111111111111111111111111"}""");
                var legacy = new ImageSessionStore(legacyRoot).Load();
                Check(legacy.Preferences == new ImageGenerationSettings()
                    && legacy.Active.Settings == new ImageGenerationSettings()
                    && legacy.Active.DraftSettings == new ImageGenerationSettings(), "legacy image data did not receive defaults");
                LegacyPictureDrafts(legacyRoot);
            }
            finally { Directory.Delete(legacyRoot, true); }
            SaveBeforeStarting(store);
            PictureVersions(store, root);
            TargetParameters(store);
        }
        finally { Directory.Delete(root, true); }
    }
}
