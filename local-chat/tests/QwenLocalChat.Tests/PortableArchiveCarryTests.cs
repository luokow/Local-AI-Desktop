using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class PortableArchiveCarryTests
{
    // A 320 x 256 indexed PNG with a 160 x 128 rectangle in the middle.
    // Only the two palette colors and their CRC differ between test frames.
    private static byte[] Frame(string palette) => Convert.FromHexString(
        "89504E470D0A1A0A0000000D4948445200000140000001000103000000F8063D8500000006504C5445" + palette +
        "000000334944415478DAEDCAB10900000803B0FEFFB43E2008E298CC490000E0A406A2288AA2288AA2288AA2288AA2288A1F110000560D20B1F68852AC81D40000000049454E44AE426082");
    private static readonly byte[][] Frames = [Frame("20355443566C555CF7C2"), Frame("20355433CC77006634EE"),
        Frame("203554F63B302447C30C"), Frame("203554FFD438FCAB9F92"), Frame("203554B054DD6C8EDBD3")];
    private static string Hash(byte[] data) => Convert.ToHexStringLower(SHA256.HashData(data));
    private static void Check(bool ok, string why)
    {
        if (!ok) throw new InvalidDataException(why);
    }

    private static string Index(string path)
    {
        using var zip = ZipFile.OpenRead(path);
        using var reader = new StreamReader(zip.Entries[0].Open());
        return reader.ReadToEnd();
    }

    public static void Run()
    {
        var home = Directory.CreateDirectory(Path.GetFullPath(Path.Combine("..", "evidence",
            "carry-" + Guid.NewGuid().ToString("N")))).FullName;
        Console.WriteLine("fixture=" + home);
        var errors = new List<string>();
        foreach (var state in new[] { "not-started", "fourth-saved", "fourth-unknown", "continued",
            "third-interrupted", "duplicate-slot", "different-batch", "third-archived", "already-drafted" })
            CheckBatch(Path.Combine(home, state), state, errors);
        SingleDispatch(Path.Combine(home, "singles"), errors);
        ParkedCanvas(Path.Combine(home, "parked"), errors);
        EditedContinuation(Path.Combine(home, "edited"), errors);
        LegacyNoLabel(Path.Combine(home, "legacy"), errors);
        Receipts(Path.Combine(home, "receipts"), errors);
        Journey(Path.Combine(home, "journey"));
        Check(errors.Count == 0, "wrong batch state after restore: " + string.Join(", ", errors));
    }

    // Check the same saved picture through each export. A missing fourth row
    // in the copy does not prove that the fourth request was never submitted.
    private static void CheckBatch(string home, string state, List<string> errors)
    {
        var root = Path.Combine(home, "local-chat");
        var store = new ImageSessionStore(root);
        var images = store.Load();
        images.Active.SelectTarget("PRIVATE_A");
        images.Active.DraftSettings = new(320, 256);
        images.Active.DraftCount = 4;
        var task = images.Begin("灯塔");
        void SavePicture(ImageSession row, byte marker)
        {
            row.ApiReceipt = "API PRIVATE_HOST";
            row.ApiSubmissionStartedAt = row.ApiResponseReceivedAt = DateTimeOffset.UtcNow;
            var bytes = Frames[marker];
            var path = store.Output(row.Id);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllBytes(path, bytes);
            images.Finish(row.Id, ImageState.Completed, new(-1, 1, Hash(bytes), bytes.Length, File.GetLastWriteTimeUtc(path).Ticks));
        }
        byte selected = state is "third-interrupted" or "third-archived" ? (byte)2 : (byte)3;
        for (byte i = 1; i <= selected; i++)
        {
            if (i > 1) task = images.BeginNext(task)!;
            SavePicture(task, i);
        }
        images.Adopt(task);
        task.Draft = "只改灯色";
        ImageSession? interrupted = null;
        if (state == "third-interrupted")
        {
            interrupted = images.BeginNext(task)!;
            interrupted.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
            images.Finish(interrupted.Id, ImageState.Interrupted);
            Check(images.ApiBatchProgress(interrupted) == (2, 0, 0, 1, 1), "third unknown, fourth not started");
        }
        if (state is "continued" or "third-interrupted" or "already-drafted")
        {
            var next = images.ContinueUnsent(interrupted ?? task);
            Check(next is { DraftCount: 1 }, "expected one unsent image in source");
            if (state == "already-drafted") next!.Draft = "SEPARATE_DRAFT";
            else SavePicture(images.Begin("SEPARATE_FOURTH"), 4);
        }
        else if (state != "not-started")
        {
            var peer = images.BeginNext(task)!;
            if (state == "fourth-saved") SavePicture(peer, 4);
            else
            {
                peer.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
                images.Finish(peer.Id, ImageState.Interrupted);
            }
            peer.Draft = "SEPARATE_EDIT";
            if (state == "duplicate-slot") peer.BatchIndex = task.BatchIndex;
            if (state == "different-batch") peer.BatchId = peer.Id;
            if (state == "third-archived") peer.BatchId = peer.BatchId!.ToUpperInvariant();
            Check(images.ShelveActive(peer.Id, state == "fourth-saved", () => true), "shelve peer");
        }
        Check(images.Select(task.Id), "select completed image");
        store.Save(images);
        var book = new CreativeStudio();
        var work = book.NewWork("灯塔");
        book.Keep(work.Id, StudioKind.Picture, "灯塔", new(StudioArea.Image, task.Frame, task.Id,
            task.PictureHash!, task.Title, Picture: store.KeepAsset(Frames[selected])));
        new CreativeStudioStore(root).Save(book);
        int wanted = state is "not-started" or "different-batch" or "third-archived" ? 1 : 0;
        var baseline = store.Load();
        var prior = baseline.ApiBatchProgress(baseline.Active).Unsent;
        Check(prior == (state == "already-drafted" ? 1 : wanted) &&
            baseline.CanContinueUnsent(baseline.Active) == (prior > 0), "source continuation count");
        if (state == "already-drafted")
            Check(baseline.ContinueUnsent(baseline.Active)?.Draft == "SEPARATE_DRAFT", "source returned another draft");
        var exports = new[] { ("work.laipack", PortableArchive.ForWork(root, work.Id)),
            ("all.laibackup", PortableArchive.ForLibrary(root)),
            ("selected.lairecipe", PortableArchive.ForImage(root, task.Id, "API")) };
        foreach (var (name, archive) in exports)
        {
            var path = Path.Combine(home, name);
            archive.Write(path);
            var saved = PortableArchive.Read(path);
            var index = Index(path);
            Check(!index.Contains("PRIVATE_") &&
                (saved.Kind == ArchiveKind.Library || !index.Contains("SEPARATE_")),
                "unexpected identity or detached image");
            var target = new ImageSessionStore(saved.Restore(home));
            var view = target.Load();
            if (state == "already-drafted" && saved.Kind == ArchiveKind.Library)
                Check(view.Sessions.Single(s => s.State == ImageState.Draft) is
                    { Draft: "SEPARATE_DRAFT", DraftCount: 1, ApiScopeId: null }, "lost existing continuation draft");
            Check(view.Select(task.Id) && view.Active.Draft == "只改灯色" &&
                view.Active is { ApiScopeId: null, UnsentContinuationId: null } &&
                !view.CanContinueUnsent(view.Active) && target.ReadOriginalAsync(view.Active).GetAwaiter().GetResult()!
                    .SequenceEqual(Frames[selected]), "lost image, draft or connection boundary");
            if (interrupted != null && saved.Kind != ArchiveKind.Picture)
            {
                Check(view.Select(interrupted.Id), "interrupted third not restored");
                view.Active.SelectTarget("fixture-B");
                target.Save(view);
                view = target.Load();
                var progress = view.ApiBatchProgress(view.Active);
                var duplicate = view.ContinueUnsent(view.Active)?.DraftCount ?? 0;
                Console.WriteLine($"third-card/{saved.Kind} saved={progress.Saved} unknown={progress.Unknown} unsent={progress.Unsent} prepared={duplicate}");
                if (progress != (2, 0, 0, 1, 0) || duplicate != 0)
                    errors.Add("third-card/" + saved.Kind);
                Check(view.Select(task.Id), "return to second");
            }
            view.Active.SelectTarget("fixture-B");
            target.Save(view);
            view = target.Load();
            var count = view.ApiBatchProgress(view.Active).Unsent;
            var offered = view.CanContinueUnsent(view.Active);
            var prepared = view.ContinueUnsent(view.Active)?.DraftCount ?? 0;
            Console.WriteLine($"{state}/{saved.Kind} source={prior} copy={count} offered={offered} prepared={prepared}");
            if (count != wanted || offered != (wanted > 0) || prepared != wanted) errors.Add(state + "/" + saved.Kind);
        }
    }

    // A crash can leave the only evidence of a reply in the local usage journal.
    // Compare the exported card with a fresh read, without saving that read first.
    // The editor doesn't create a BatchId for a single request. After a
    // continuation, detaching the link must not create another unused slot.
    private static void SingleDispatch(string home, List<string> errors)
    {
        var root = Path.Combine(home, "local-chat");
        var store = new ImageSessionStore(root);
        var work = store.Load();
        var expected = new Dictionary<string, int>();
        foreach (var state in new[] { "unsent", "moved", "submitted", "without-receipt" })
        {
            var draft = work.NewDraft();
            draft.SelectTarget("fixture-A");
            var row = work.Begin(state);
            if (state != "without-receipt")
            {
                row.ApiReceipt = "API  fixture-A";
                row.MarkApiDispatchBlocked();
            }
            work.Finish(row.Id, ImageState.Failed);
            Check(row.BatchId == null && work.ApiBatchProgress(row).Unsent == 1, "first unsent single");
            if (state != "unsent")
            {
                var next = work.ContinueUnsent(row)!;
                next.Draft = "keep this separate edit";
                if (state != "moved")
                {
                    var sent = work.Begin(next.Draft);
                    sent.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
                    work.Finish(sent.Id, ImageState.Interrupted);
                    Check(!work.CanContinueUnsent(row), "submitted continuation reoffered in original");
                }
            }
            expected[row.Id] = state == "unsent" ? 1 : 0;
        }
        store.Save(work);
        var path = Path.Combine(home, "singles.laibackup");
        PortableArchive.ForLibrary(root).Write(path);
        var target = new ImageSessionStore(PortableArchive.Read(path).Restore(home));
        var view = target.Load();
        Check(view.Sessions.Any(s => s.State == ImageState.Draft && s.Draft == "keep this separate edit"),
            "separate hand edit lost in library");
        foreach (var (id, available) in expected)
        {
            Check(view.Select(id) && view.Active.ApiScopeId == null, "single not detached");
            view.Active.SelectTarget("fixture-B");
            target.Save(view);
            view = target.Load();
            var row = view.Active;
            var count = view.ApiBatchProgress(row).Unsent;
            var prepared = view.ContinueUnsent(row)?.DraftCount ?? 0;
            Console.WriteLine($"single/{row.Prompt} expected={available} shown={count} prepared={prepared}");
            if (count != available || prepared != available) errors.Add("single/" + row.Prompt);
        }
    }

    private static void RemoveLimits(System.Text.Json.Nodes.JsonNode images, bool detachParent = false)
    {
        images.AsObject().Remove("portableBatchLimitsRecorded");
        foreach (var node in images["sessions"]!.AsArray())
        {
            node!.AsObject().Remove("portableUnsentLimit");
            if (detachParent) node.AsObject().Remove("parentId");
        }
    }

    // A user can reopen a directory restored by the earlier application without reimporting a file.
    private static void SimulateOldRestore(string copy)
    {
        var path = Path.Combine(copy, "data", "image-sessions.json");
        var images = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllBytes(path))!;
        RemoveLimits(images);
        File.WriteAllText(path, images.ToJsonString());
        Check(Directory.Exists(PortableArchive.CopyParent(copy)), "restored copy lost marker");
    }

    private static void LegacyNoLabel(string home, List<string> errors)
    {
        var root = Path.Combine(home, "local-chat");
        var store = new ImageSessionStore(root);
        var work = store.Load();
        work.Active.SelectTarget("fixture-A");
        work.Active.DraftCount = 4;
        var failed = work.Begin("before receipt");
        work.Finish(failed.Id, ImageState.Failed);
        Check(work.ContinueUnsent(failed)?.DraftCount == 4, "bad legacy continuation fixture");
        var replaced = work.Begin("already sent separately");
        replaced.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        work.Finish(replaced.Id, ImageState.Interrupted);
        work.Select(failed.Id);
        store.Save(work);
        var path = Path.Combine(home, "full.laibackup");
        PortableArchive.ForLibrary(root).Write(path);
        var direct = PortableArchive.Read(path).Restore(home);
        SimulateOldRestore(direct);
        var reopened = new ImageSessionStore(direct).Load();
        reopened.Active.SelectTarget("fixture-B");
        if (reopened.ApiBatchProgress(reopened.Active).Unsent != 0 || reopened.CanContinueUnsent(reopened.Active))
            errors.Add("old directory without receipt");
        // The old application could create a new link in this restored directory.
        // That local link cannot recover progress discarded from the original library.
        var directStore = new ImageSessionStore(direct);
        var legacy = JsonSerializer.Deserialize<ImageWorkspace>(
            File.ReadAllBytes(Path.Combine(direct, "data", "image-sessions.json")), new JsonSerializerOptions(JsonSerializerDefaults.Web))!;
        legacy.Active.SelectTarget("fixture-B");
        var linked = legacy.ContinueUnsent(legacy.Active)!;
        Check(linked.DraftCount == 4, "legacy setup must reproduce the earlier estimate");
        linked.DraftCount = 2;
        linked.Draft = "still editing the old draft";
        directStore.Save(legacy);
        var reexport = Path.Combine(home, "reopened.laibackup");
        PortableArchive.ForLibrary(direct).Write(reexport);
        var migrated = new ImageSessionStore(PortableArchive.Read(reexport).Restore(home));
        foreach (var reopenedStore in new[] { directStore, migrated })
        {
            var check = reopenedStore.Load();
            check.Active.SelectTarget("fixture-C");
            reopenedStore.Save(check);
            check = reopenedStore.Load();
            Check(check.Active.Id == linked.Id && check.Active.Draft == linked.Draft && check.Active.DraftCount == 2,
                "restored draft or hand edit lost");
            var blocked = false;
            try { check.ValidateApiContinuation(check.Active); }
            catch (InvalidDataException) { blocked = true; }
            var isDirect = reopenedStore == directStore;
            Console.WriteLine($"relinked direct={isDirect} separate={check.Active.NeedsNewImageRequest} blocked={blocked} count={check.Active.DraftCount}");
            if (!blocked || !check.Active.NeedsNewImageRequest)
                errors.Add("old link treated as proof "+(isDirect?"direct":"re-export"));
            else
            {
                Check(check.BeginAndSave(check.Active.Draft, () => false, asNewRequest:true) == null
                    && check.Active.NeedsNewImageRequest, "rollback lost protection");
                Check(check.Begin(check.Active.Draft, asNewRequest:true).BatchSize == 2, "reviewed new request refused");
            }
        }
        var old = PortableArchiveShelfTests.Rewrite(path, "legacy", m =>
            RemoveLimits(m["documents"]!["image-sessions.json"]!));
        var target = new ImageSessionStore(PortableArchive.Read(old).Restore(home));
        var view = target.Load();
        Check(view.Active.ApiReceipt == null && view.Active.ApiDispatchBlocked &&
            view.Active.UnsentContinuationId == null && view.Active.Id == failed.Id, "wrong legacy case");
        view.Active.SelectTarget("fixture-B");
        target.Save(view);
        view = target.Load();
        if (view.ApiBatchProgress(view.Active).Unsent != 0 || !view.ApiBatchNotice(view.Active, true).Contains("原记录") ||
            view.ContinueUnsent(view.Active) != null) errors.Add("legacy without receipt");
    }

    private static void ParkedCanvas(string home, List<string> errors)
    {
        var root = Path.Combine(home, "local-chat");
        var store = new ImageSessionStore(root);
        var work = store.Load();
        var size = new ImageGenerationSettings(3840, 2160);
        work.Active.SelectTarget("fixture-A");
        work.ApplyParameters(size, 1, false);
        var failed = work.Begin("before reference opened");
        work.Finish(failed.Id, ImageState.Failed);
        store.Save(work);
        var path = Path.Combine(home, "parked.laibackup");
        PortableArchive.ForLibrary(root).Write(path);
        var target = new ImageSessionStore(PortableArchive.Read(path).Restore(home));
        var view = target.Load();
        var row = view.Active;
        Check(row.ApiScopeId == null && row.ApiReceipt == null && row.DraftSettings.IsValid,
            "invented a receipt or selected a connection");
        row.SelectTarget("fixture-B");
        var fork = view.Fork(row, false);
        fork.SelectTarget("fixture-B");
        if (fork.DraftSettings != size) errors.Add("reused parameters without receipt");
        var resumed = view.ContinueUnsent(row);
        Console.WriteLine($"parked selected={row.DraftSettings.Width} original={row.Settings.Width} resumed={resumed?.DraftSettings.Width}");
        if (resumed?.DraftSettings != size || row.Settings != size) errors.Add("parked size");
    }

    private static void EditedContinuation(string home, List<string> errors)
    {
        var root = Path.Combine(home, "local-chat");
        var store = new ImageSessionStore(root);
        var work = store.Load();
        work.Active.SelectTarget("fixture-A");
        work.Active.DraftCount = 2;
        var source = work.Begin("two shots");
        source.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        work.Finish(source.Id, ImageState.Interrupted);
        var edited = work.ContinueUnsent(source)!;
        Check(edited.DraftCount == 1, "bad continuation fixture");
        edited.Draft = "hand edit for the second shot";
        edited.DraftCount = 2;
        store.Save(work);
        static bool Blocked(ImageWorkspace work)
        {
            try { work.ValidateApiContinuation(work.Active); return false; }
            catch (InvalidDataException) { return true; }
        }
        Check(Blocked(work), "original allowed an oversized continuation");
        var path = Path.Combine(home, "edited.laibackup");
        PortableArchive.ForLibrary(root).Write(path);
        foreach (var kind in new[] { "legacy-parent", "legacy-standalone", "directory" })
        {
            var old = kind == "directory" ? path : PortableArchiveShelfTests.Rewrite(path, kind, m =>
                RemoveLimits(m["documents"]!["image-sessions.json"]!, kind == "legacy-standalone"));
            var copy = PortableArchive.Read(old).Restore(home);
            if (kind == "directory") SimulateOldRestore(copy);
            var restored = new ImageSessionStore(copy);
            var editor = restored.Load();
            editor.Active.SelectTarget("fixture-B");
            restored.Save(editor);
            editor = restored.Load();
            Check(editor.Active.Draft == edited.Draft && editor.Active.DraftCount == 2, kind+" lost edit");
            if (!Blocked(editor)) errors.Add("unreviewed "+kind);
            Console.WriteLine($"legacy {kind} parent={editor.Active.ParentId != null} count={editor.Active.DraftCount} blocked={Blocked(editor)}");
            Check(editor.Active.NeedsNewImageRequest &&
                editor.BeginAndSave(edited.Draft, () => false, asNewRequest:true) == null && Blocked(editor),
                "failed save lost the separate request warning");
            Check(editor.Begin(edited.Draft, asNewRequest:true).BatchSize == 2, "new request refused");
            editor.Finish(editor.ActiveId, ImageState.Failed);
            var normal = editor.NewDraft();
            normal.Draft = "separate draft";
            normal.SelectTarget("fixture-B");
            restored.Save(editor);
            editor = restored.Load();
            Check(!Blocked(editor) && !editor.Active.NeedsNewImageRequest, "normal draft relabeled after reopen");
        }
        var target = new ImageSessionStore(PortableArchive.Read(path).Restore(home));
        var view = target.Load();
        Check(view.Active.Id == edited.Id && view.Active.ApiScopeId == null, "wrong editor after restore");
        view.Active.SelectTarget("fixture-B");
        target.Save(view);
        view = target.Load();
        Check(view.Active.Draft == edited.Draft && view.Active.DraftCount == 2, "must not silently rescale or drop an edit");
        if (!Blocked(view)) errors.Add("oversized continuation");
        try { view.ValidateApiContinuation(view.Active, asNewRequest:true); errors.Add("bypassed known limit"); }
        catch (InvalidDataException) { }
        view.Active.DraftCount = 1;
        Check(view.BeginAndSave(edited.Draft, () => false) == null, "failed save accepted");
        view.Active.DraftCount = 2;
        if (!Blocked(view)) errors.Add("oversized after rollback");
        view.Active.DraftCount = 1;
        Check(view.Begin(edited.Draft).Prompt == edited.Draft, "corrected count refused");
    }

    private static void Receipts(string home, List<string> errors)
    {
        var root = Path.Combine(home, "local-chat");
        var folder = Directory.CreateDirectory(Path.Combine(root, "data", "api-usage")).FullName;
        var store = new ImageSessionStore(root);
        var images = store.Load();
        var studio = new CreativeStudio();
        var work = studio.NewWork("灯塔");
        var source = studio.WriteNote(work.Id, StudioKind.Passage, "灯塔", "停电").Source;
        var scope = Guid.NewGuid().ToString("N");
        var expected = new Dictionary<string, ImageApiOutcome>();
        foreach (var state in new[] { "received", "rejected", "wrong-scope", "ambiguous", "obsolete" })
        {
            var start = images.NewDraft();
            studio.Send(source, StudioArea.Image, start.Frame, work.Id);
            start.SelectTarget(scope);
            var task = images.Begin(state);
            var now = DateTimeOffset.UtcNow;
            task.ApiSubmissionStartedAt = now;
            images.Finish(task.Id, ImageState.Interrupted);
            var entry = new ApiUsageEntry(WorkspaceKind.Image, state == "wrong-scope" ? Guid.NewGuid().ToString("N") : scope,
                null, task.Id, now, 1, 1, 0);
            if (state == "rejected") entry = entry with { Received = 0, Rejected = 1, HttpStatus = 403 };
            if (state == "obsolete") entry = entry with { StartedUtc = now.AddMinutes(-1) };
            var json = JsonSerializer.Serialize(entry);
            File.WriteAllText(Path.Combine(folder, state + ".json"), json);
            if (state == "ambiguous") File.WriteAllText(Path.Combine(folder, "duplicate.json"), json);
            expected.Add(task.Id, state == "received" ? ImageApiOutcome.Received :
                state == "rejected" ? ImageApiOutcome.Rejected : ImageApiOutcome.Unknown);
        }
        store.Save(images);
        new CreativeStudioStore(root).Save(studio);
        var input = Path.Combine(root, "data", "image-sessions.json");
        var original = File.ReadAllBytes(input);
        Check(store.Load().Sessions.All(s => s.ApiOutcome == expected[s.Id]), "source evidence");
        foreach (var (name, archive) in new[] { ("work.laipack", PortableArchive.ForWork(root, work.Id)),
            ("all.laibackup", PortableArchive.ForLibrary(root)) })
        {
            var path = Path.Combine(home, name);
            archive.Write(path);
            var copy = PortableArchive.Read(path).Restore(home);
            var view = new ImageSessionStore(copy).Load();
            Check(view.Sessions.Count == expected.Count && !Index(path).Contains(scope) && view.Sessions.All(s => s.ApiScopeId == null) &&
                !Directory.Exists(Path.Combine(copy, "data", "api-usage")), "private usage journal migrated");
            foreach (var item in view.Sessions)
            {
                item.SelectTarget("fixture-B");
                Console.WriteLine($"receipt/{archive.Kind}/{item.Prompt} source={expected[item.Id]} copy={item.ApiOutcome}");
                if (item.ApiOutcome != expected[item.Id] || item.Result != null || item.ApiResponseReceivedAt != null ||
                    view.CanContinueUnsent(item)) errors.Add("receipt/" + archive.Kind + "/" + item.Prompt);
            }
        }
        Check(File.ReadAllBytes(input).SequenceEqual(original), "export rewrote the source");
    }
}
