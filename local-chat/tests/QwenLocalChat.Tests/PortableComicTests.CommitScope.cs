using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static partial class PortableComicTests
{
    private static HanhuaSessionStore FormStore(string root) => new(Path.Combine(root, "data", "hanhua-sessions.json"));

    private static HashSet<string> Payloads(string path)
    {
        using var zip = ZipFile.OpenRead(path);
        var hashes = new HashSet<string>();
        foreach (var entry in zip.Entries.Skip(1))
        {
            using var file = entry.Open();
            hashes.Add(Convert.ToHexStringLower(SHA256.HashData(file)));
        }
        return hashes;
    }

    private static string ManifestText(string path)
    {
        using var zip = ZipFile.OpenRead(path);
        using var reader = new StreamReader(zip.Entries[0].Open());
        return reader.ReadToEnd();
    }

    // The proof undo stamp is the fingerprint of the full decision at save time.
    // Reproduce the v1 writer on the synthetic fixture only. Check both encodings
    // against the Python writer/reader, including the batch undo operation.
    private static void MakeV1Fixture(string home, string work)
    {
        var file = Path.Combine(work, "图片复核.json");
        File.Copy(file, Path.Combine(home, "current-review.json"));
        var review = JsonNode.Parse(File.ReadAllText(file))!.AsObject();
        var edits = review["overrides"]!.AsObject();
        var proof = review["last_proof"]?.AsObject() ?? new JsonObject();
        var json = new System.Text.Json.JsonSerializerOptions
            { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
        string Literal(JsonNode? value) => value switch
        {
            JsonObject fields => "{" + string.Join(", ", fields.OrderBy(p => p.Key, StringComparer.Ordinal)
                .Select(p => "\"" + p.Key + "\": " + Literal(p.Value))) + "}",
            JsonArray values => "[" + string.Join(", ", values.Select(Literal)) + "]",
            _ => value?.ToJsonString(json) ?? "null"
        };
        Check((proof.Count > 0 || review["manual_regions"] != null)
            && proof.All(p => CreativePiece.Digest(Literal(edits[p.Key])) == p.Value!.GetValue<string>()),
            "unexpected proof fingerprint on synthetic input");
        foreach (var decision in edits)
            decision.Value!.AsObject().Remove("example_origin");
        foreach (var key in proof.Select(p => p.Key).ToArray())
            proof[key] = CreativePiece.Digest(Literal(edits[key]));
        File.WriteAllText(file, review.ToJsonString());
    }

    public static void CatchUpScope() => WithComicSample("catchup-scope", home => RunCatchUpScope(home, legacy:true));
    public static void CatchUpCurrent() => WithComicSample("catchup-current", home => RunCatchUpScope(home, legacy:false));

    private static void RunCatchUpScope(string home, bool legacy)
    {
        var root = Path.Combine(home, "local-chat");
        var source = Path.Combine(home, "source");
        var work = Path.Combine(home, "hanhua-work", "_local_ai", "a1b2c3d4e5f6");
        var output = Path.Combine(work, "out");
        var now = DateTimeOffset.UtcNow;
        var success = new HanhuaJob("album", HanhuaKind.Image, HanhuaEngine.Aliyun, HanhuaPhase.Typeset,
            HanhuaJobStatus.Succeeded, source, work, output, 2, 2, "PRIVATE_LOG", null, now, now)
            { ApiScopeId = "PRIVATE_SCOPE" };
        var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        var forms = HanhuaSessionWorkspace.FromJobs([success]);
        var store = FormStore(root);
        jobs.Upsert(success);
        forms.Remember(forms.Active with { Glossary = "term=保留术语" });
        store.Save(forms, []);
        var book = new CreativeStudio();
        var selected = book.NewWork("同名");
        book.Send(book.WriteNote(selected.Id, StudioKind.Passage, "一", "校对").Source,
            StudioArea.Translation, forms.Active.Id, selected.Id);
        new CreativeStudioStore(root).Save(book);
        if (legacy) MakeV1Fixture(home, work);
        var before = new[] { Path.Combine(source, "01.png"), Path.Combine(source, "02.png"),
            Path.Combine(output, "01.png"), Path.Combine(output, "02.png"), Path.Combine(work, "图片复核.json") }
            .ToDictionary(path => path, Hash);
        var stray = new[] { source, output }.Select(dir => Hash(Path.Combine(dir, "unselected.png"))).ToHashSet();
        var issues = new List<string>();
        string? firstPack = null;
        void Inspect(string label, HanhuaJobStatus expected, bool library = false, bool pruned = false)
        {
            var preview = library ? PortableArchive.ForLibrary(root) : PortableArchive.ForWork(root, selected.Id);
            var path = Path.Combine(home, label + (library ? ".laibackup" : ".laipack"));
            preview.Write(path);
            firstPack ??= expected == HanhuaJobStatus.Interrupted && !library ? path : null;
            var saved = PortableArchive.Read(path);
            var copy = saved.Restore(home);
            var records = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
            var received = FormStore(copy).Load(records);
            var form = received.Workspace.Active;
            var item = pruned ? HanhuaSessionWorkspace.RestoredResult(form)! : records.Single();
            var review = PortableArchive.CanReviewComic(copy, item);
            var (image, editable) = PortableArchive.InspectComicCopy(copy, item);
            Check(image != null && !stray.Contains(Hash(image)) && editable == review, "history preview binding");
            var extra = Payloads(path).Overlaps(stray) || saved.Assets.Any(a => a.Name is "unselected.png" or "unlisted.png");
            var safe = item.Id == success.Id && item.HistoryOnly && item.Status == expected && !item.IsActive
                && item.ApiScopeId == null && !item.CanResume && !item.CanRestartInPlace(null)
                && !HanhuaCatchUp.CanCatchUp(item) && HanhuaCatchUp.ExecutionId(item,null,item.Id,null) == null
                && received.Queue.Count == 0 && !ManifestText(path).Contains("PRIVATE_") && form.Glossary == "term=保留术语";
            var valid = preview.ComicReviews == 1 && saved.ComicReviews == 1 && saved.ComicsWithoutReview == 0
                && !extra && safe && review && form.ResultHistoryOnly && form.ResultProgress?.WorkPath == item.WorkPath
                && form.ResultStatus == expected && (expected == HanhuaJobStatus.Succeeded || item is { Done:7, Total:10 })
                && !PortableArchive.CanReviewComic(copy, item with { HistoryOnly = false })
                && !PortableArchive.CanReviewComic(copy, item with { Id = "unrelated" })
                && Hash(Path.Combine(item.OutputPath!, "01.png")) == before[Path.Combine(output,"01.png")];
            Console.WriteLine($"{label} preview={preview.ComicReviews}/{preview.ComicsWithoutReview} " +
                $"received={saved.ComicReviews}/{saved.ComicsWithoutReview} extra={extra} " +
                $"status={item.Status} done={item.Done}/{item.Total} detached={safe} review={review} ok={valid}");
            if (!valid) issues.Add(label);
        }

        Inspect("success", HanhuaJobStatus.Succeeded);
        var running = HanhuaCatchUp.Begin(success) with { Phase = HanhuaPhase.Fill, Done = 7, Total = 10 };
        Check(HanhuaCatchUp.ExecutionId(success, success.ApiScopeId, forms.Active.JobId, null) == running.Id &&
            running.WorkPath == work && running.OutputPath == output, "not an in-place catch-up");
        jobs.Upsert(running);
        forms.Remember(forms.Active.WithJobReceipt(running));
        store.Save(forms, []);
        Check(jobs.Load().Jobs.Single() == running && forms.Active.ResultStatus == null, "old receipt survived the run");
        Inspect("running", HanhuaJobStatus.Interrupted);
        jobs.Upsert(running with { Status = HanhuaJobStatus.Cancelling });
        Inspect("cancelling", HanhuaJobStatus.Interrupted);
        var parked = jobs.MarkInterruptedIfRunning()!;
        var reopened = store.Load(jobs.Load().Jobs);
        store.Save(reopened.Workspace, []);
        Check(parked.CanResume && reopened.Workspace.Active.ResultStatus == HanhuaJobStatus.Interrupted,
            "original did not recover interruption");
        Inspect("stopped", HanhuaJobStatus.Interrupted);
        Inspect("full", HanhuaJobStatus.Interrupted, library:true);
        InspectIncomplete(home, parked, stray, issues);
        var waiting = new HanhuaQueuedStart(forms.Active.Id, source, success.Kind, success.Engine, true,
            forms.Active.Glossary, success.Id) { CatchUpWorkPath = work, ApiScopeId = success.ApiScopeId }.PrepareQueue(parked);
        Check(waiting.Job.Id == parked.Id && waiting.Job.OutputPath == output, "queued catch-up lost its owner");
        jobs.Upsert(waiting.Job);
        forms.Remember(forms.Active.WithJobReceipt(waiting.Job));
        store.Save(forms, [waiting.Request]);
        Inspect("waiting", HanhuaJobStatus.Interrupted);
        foreach (var status in new[] { HanhuaJobStatus.Cancelled, HanhuaJobStatus.Failed })
        {
            var end = parked with { Status = status };
            jobs.Upsert(end);
            forms.Remember(forms.Active.WithJobReceipt(end));
            store.Save(forms, []);
            Inspect(status.ToString(), status);
        }
        jobs.Remove(parked.Id);
        Inspect("pruned", HanhuaJobStatus.Failed, pruned:true);
        Check(issues.Count == 0, "lost review, wrong scope or unsafe replay: " + string.Join(", ", issues));
        var mismatch = Path.Combine(home, "incomplete-companion.laipack");
        Rewrite(Path.Combine(home, "stopped.laipack"), mismatch, d =>
            d["documents"]!["hanhua-sessions.json"]!["sessions"]![0]!.AsObject().Remove("ResultOutputPath"));
        Refuse(() => PortableArchive.Read(mismatch), "missing companion output accepted in preview");
        Console.WriteLine("incomplete companion rejected on read");
        Legacy(home, success with { WorkPath = null });
        SingleWork(home, success, legacy);

        BrokenFiles(home, root, parked);
        Untrusted(home, Path.Combine(home, "stopped.laipack"), legacyOrigin:legacy);
        SetAside(home, work);
        SetAside(home, source);
        var restored = PortableArchive.Read(firstPack!).Restore(home);
        var historical = new HanhuaJobStore(HanhuaJobStore.DefaultPath(restored)).Load().Jobs.Single();
        BrokenFiles(home, restored, historical);
        HostedPositions(home, historical);
        var again = Path.Combine(home, "second.laipack");
        PortableArchive.ForWork(restored, selected.Id).Write(again);
        var relay = PortableArchive.Read(again).Restore(home);
        var relayed = new HanhuaJobStore(HanhuaJobStore.DefaultPath(relay)).Load().Jobs.Single();
        Check(PortableArchive.CanReviewComic(relay, relayed) && relayed.WorkPath != historical.WorkPath
            && relayed.HistoryOnly && !relayed.CanResume && !relayed.CanRestartInPlace(null)
            && !Payloads(again).Overlaps(stray), "second transfer");
        var extraPage = Path.Combine(relayed.OutputPath!, "newest.png");
        File.Copy(Path.Combine(source + ".offline", "unselected.png"), extraPage);
        File.SetLastWriteTimeUtc(extraPage, DateTime.UtcNow.AddMinutes(1));
        Check(File.GetLastWriteTimeUtc(extraPage) > File.GetLastWriteTimeUtc(Path.Combine(relayed.OutputPath!, "02.png")),
            "late addition must be newer than credited pages");
        var (viewed, reviewable) = PortableArchive.InspectComicCopy(relay, relayed);
        Console.WriteLine($"receiver later addition: selected={Path.GetFileName(viewed)} reviewable={reviewable}");
        Check(!reviewable && viewed != null && !stray.Contains(Hash(viewed)), "unrelated receiver preview");
        Python(legacy ? "receive_legacy" : "receive", home, historical.WorkPath!);
        Check(PortableArchive.CanReviewComic(restored, historical) && before.All(p =>
            Hash(p.Key.Replace(work, work + ".offline").Replace(source, source + ".offline")) == p.Value),
            "receiver edits escaped or original changed");
    }

    private static void SingleWork(string home, HanhuaJob template, bool legacy)
    {
        var sample = Path.Combine(home, "single");
        var root = Path.Combine(sample, "local-chat");
        Directory.CreateDirectory(Path.Combine(root, "data"));
        Python("single", sample);
        var source = Path.Combine(sample, "source", "page.png");
        var work = Path.Combine(sample, "hanhua-work", "_local_ai", "b1b2c3d4e5f6");
        if (legacy) MakeV1Fixture(sample, work);
        var job = template with { Id = "single", SourcePath = source, WorkPath = work, OutputPath = Path.Combine(work, "out") };
        var picture = new ImageSessionStore(root).KeepAsset(File.ReadAllBytes(source));
        var other = Path.Combine(sample, "source", "unselected.png");
        var studio = new CreativeStudio();
        var selected = studio.NewWork("单张");
        studio.Keep(selected.Id, StudioKind.Line, "原画", new(StudioArea.Translation, job.Id, "art", picture,
            "原画 · page.png", Picture:picture));
        var resultWork = studio.NewWork("单张");
        var resultPicture = new ImageSessionStore(root).KeepAsset(File.ReadAllBytes(Path.Combine(work, "out", "page.png")));
        studio.Keep(resultWork.Id, StudioKind.Line, "译图", new(StudioArea.Translation, job.Id, "translated/" + job.Id,
            resultPicture, "译图", Picture:resultPicture));
        new CreativeStudioStore(root).Save(studio);
        var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        var running = HanhuaCatchUp.Begin(job) with { Done = 7, Total = 10 };
        var cases = new[] { ("success", job), ("stopped", running with { Status = HanhuaJobStatus.Interrupted }) };
        foreach (var (name, current) in cases)
        {
            jobs.Upsert(current);
            var forms = HanhuaSessionWorkspace.FromJobs([current]);
            // An older library can retain a new form over a different terminal receipt.
            if (name == "stopped") forms.Remember(forms.Active with { SourcePath = other, Glossary = "PRIVATE_B" });
            FormStore(root).Save(forms, []);
            var file = Path.Combine(sample, name + ".laipack");
            PortableArchive.ForWork(root, selected.Id).Write(file);
            var archive = PortableArchive.Read(file);
            var copy = archive.Restore(sample);
            var history = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
            var form = FormStore(copy).Load([history]).Workspace.Active;
            var (image, editable) = PortableArchive.InspectComicCopy(copy, history);
            Check(archive.ComicReviews == 1 && !Payloads(file).Contains(Hash(other)) && !ManifestText(file).Contains("PRIVATE_B")
                && editable && image != null && Hash(image) == Hash(Path.Combine(work, "out", "page.png"))
                && history.HistoryOnly && !history.CanResume && history.Status == current.Status
                && form.JobId == current.Id && Hash(form.SourcePath) == picture && form.SourcePath == history.SourcePath,
                "single checked source, result or task was replaced");
            var byResult = Path.Combine(sample, "result-" + name + ".laipack");
            PortableArchive.ForWork(root, resultWork.Id).Write(byResult);
            var resultBook = PortableArchive.Read(byResult);
            var linked = resultBook.Restore(sample);
            var original = new HanhuaJobStore(HanhuaJobStore.DefaultPath(linked)).Load().Jobs.Single();
            var otherIncluded = Payloads(byResult).Contains(Hash(other)) || ManifestText(byResult).Contains("PRIVATE_B");
            Console.WriteLine($"selected translated image {name} review={resultBook.ComicReviews} other={otherIncluded}");
            Check(!otherIncluded && PortableArchive.CanReviewComic(linked, original)
                && Hash(FormStore(linked).Load([original]).Workspace.Active.SourcePath) == picture, "wrong translated image editor");
            if (name != "stopped") continue;
            Python("receive_single", sample, history.WorkPath!);
            Check(PortableArchive.CanReviewComic(copy, history) && PortableArchive.ForWork(copy, selected.Id).ComicReviews == 1,
                "single image lost on second transfer");
        }
    }

    private static void InspectIncomplete(string home, HanhuaJob interrupted, HashSet<string> stray, List<string> issues)
    {
        void Inspect(string name, bool hasResult, params string[] skip)
        {
            var parent = Path.Combine(home, name);
            var root = Path.Combine(parent, "local-chat");
            var work = Path.Combine(parent, "hanhua-work", "_local_ai", Path.GetFileName(interrupted.WorkPath)!);
            var output = Path.Combine(work, "out");
            Directory.CreateDirectory(Path.Combine(root, "data"));
            Directory.CreateDirectory(output);
            foreach (var relative in new[] { "图片出图索引.json", "图片复核.json", "out/01.png", "out/02.png", "out/unselected.png" })
            {
                if (skip.Contains(relative)) continue;
                var from = Path.Combine(interrupted.WorkPath!, relative);
                var to = Path.Combine(work, relative);
                if (relative == "图片复核.json")
                {
                    var review = JsonNode.Parse(File.ReadAllText(from))!;
                    review["work"] = work;
                    File.WriteAllText(to, review.ToJsonString());
                }
                else File.Copy(from, to);
            }
            if (name == "replaced-output")
                File.Copy(Path.Combine(output, "unselected.png"), Path.Combine(output, "01.png"));
            if (name == "broken-index") File.WriteAllText(Path.Combine(work, "图片出图索引.json"), "{");
            var job = interrupted with { WorkPath = work, OutputPath = output };
            if (name == "unbound-source") job = job with { SourcePath = "relative-source" };
            if (name == "unbound-output") job = job with { OutputPath = "relative-output" };
            new HanhuaJobStore(HanhuaJobStore.DefaultPath(root)).Upsert(job);
            var preview = PortableArchive.ForLibrary(root);
            var path = Path.Combine(parent, "partial.laibackup");
            preview.Write(path);
            var saved = PortableArchive.Read(path);
            var copy = saved.Restore(parent);
            var history = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
            var (result, canEdit) = PortableArchive.InspectComicCopy(copy, history);
            Check(!canEdit && result == HanhuaImageFiles.FindResult(history.SourcePath, history.OutputPath),
                "UI and restored file no longer agree on availability");
            var extra = Payloads(path).Overlaps(stray);
            var omitted = saved.Assets.Count(a => !a.Folder && !a.Available);
            var relay = PortableArchive.ForLibrary(copy);
            var valid = preview.ComicReviews == 0 && saved.ComicReviews == 0 && !extra
                && relay.ComicReviews == 0 && relay.ComicsWithoutReview == saved.ComicsWithoutReview
                && (hasResult || omitted > 0 && relay.Assets.Any(a => !a.Folder && !a.Available))
                && preview.ComicsWithoutReview == (hasResult ? 1 : 0) && saved.ComicsWithoutReview == preview.ComicsWithoutReview
                && history is { WorkPath: null, HistoryOnly:true, CanResume:false, Status:HanhuaJobStatus.Interrupted }
                && !PortableArchive.CanReviewComic(copy, history)
                && (hasResult ? result != null && Hash(result) == Hash(Path.Combine(interrupted.OutputPath!, "02.png")) : result == null);
            Console.WriteLine($"{name} preview={preview.ComicReviews}/{preview.ComicsWithoutReview} " +
                $"found={result != null} omitted={omitted} extra={extra} ok={valid}");
            if (!valid) issues.Add(name);
        }

        Inspect("only-result", true, "out/01.png");
        Inspect("unbound-source", true, "out/01.png");
        Inspect("unbound-output", false);
        Inspect("only-neighbor", false, "out/01.png", "out/02.png");
        Inspect("replaced-output", false, "out/01.png", "out/02.png");
        Inspect("missing-index", true, "图片出图索引.json", "out/01.png");
        Inspect("broken-index", true, "图片出图索引.json", "out/01.png");
        Inspect("no-evidence", false, "图片出图索引.json", "图片复核.json");
    }

    public static void WorkDraftScope() => WithComicSample("draft-scope", InspectWorkDraftScope);

    private static void InspectWorkDraftScope(string home)
    {
        var root = Path.Combine(home, "local-chat");
        var a = Path.Combine(home, "source", "01.png");
        var b = Path.Combine(home, "hanhua-work", "_local_ai", "a1b2c3d4e5f6", "out", "01.png");
        var assets = new ImageSessionStore(root);
        var hashA = assets.KeepAsset(File.ReadAllBytes(a));
        var hashB = Hash(b);
        Check(hashA == Hash(a) && hashA != hashB, "two different 01.png inputs");
        var forms = HanhuaSessionWorkspace.FromJobs([], defaultKind: HanhuaKind.Image);
        var form = forms.Active with { SourcePath = a, Title = "01.png", Glossary = "SELECTED_A" };
        forms.Remember(form);
        var store = FormStore(root);
        store.Save(forms, []);
        var studio = new CreativeStudio();
        var work = studio.NewWork("同名");
        var other = studio.NewWork("同名");
        var ledger = new CreativeStudioStore(root);
        CreativePiece Art(string id, string sha) => new(StudioArea.Translation, id, "art", sha, "原画 · 01.png", Picture:sha);
        var pick = studio.Keep(work.Id, StudioKind.Picture, "封面", Art(form.Id, hashA));
        ledger.Save(studio);
        var issues = new List<string>();

        void Inspect(string label, bool both = false, bool original = false, string? workId = null)
        {
            var selected = workId ?? work.Id;
            var current = root;
            var statePath = Path.Combine(root, "data", "hanhua-sessions.json");
            var before = Hash(statePath);
            for (var round = 1; round <= 2; round++)
            {
                var name = label + "-" + round;
                var path = Path.Combine(home, name + ".laipack");
                PortableArchive.ForWork(current, selected).Write(path);
                var package = PortableArchive.Read(path);
                var content = Payloads(path);
                var received = package.Restore(home);
                var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(received)).Load().Jobs;
                var state = FormStore(received).Load(jobs);
                var kept = new CreativeStudioStore(received).Load();
                var expected = both ? new[] { hashA, hashB } : [hashA];
                var reopened = state.Workspace.Sessions.SingleOrDefault(s => s.Id == form.Id);
                var material = new ImageSessionStore(received);
                var actual = reopened != null && File.Exists(reopened.SourcePath) ? Hash(reopened.SourcePath) : "";
                var hidden = ManifestText(path).Contains("PRIVATE_B", StringComparison.Ordinal);
                var valid = kept.Works.Single().Id == selected && content.SetEquals(expected)
                    && expected.All(h => Hash(material.AssetPath(h)) == h)
                    && !state.Queue.Any() && !jobs.Any() && reopened is { JobId: null, ResultStatus: null, ApiScopeId: null }
                    && actual == (both ? hashB : hashA) && (!original || reopened.Glossary == "SELECTED_A")
                    && (both || !hidden && !Directory.EnumerateFiles(received, "*.png", SearchOption.AllDirectories)
                        .Any(file => Hash(file) == hashB));
                Console.WriteLine($"{name} zip A={content.Contains(hashA)} B={content.Contains(hashB)} " +
                    $"form={(actual == hashA ? "A" : actual == hashB ? "B" : "none")} B-private={hidden} ok={valid}");
                if (!valid) issues.Add(name);
                current = received;
            }
            Check(before == Hash(statePath), "packaging changed source forms");
        }

        Inspect("unchanged", original:true);
        var next = forms.CreateContinuation(form.Id) with { SourcePath = b, Glossary = "PRIVATE_B" };
        forms.Remember(next);
        store.Save(forms, []);
        Inspect("different-editor", original:true);
        forms.Select(form.Id);
        forms.Remember(form with { SourcePath = b, Glossary = "PRIVATE_B", ApiScopeId = "PRIVATE_B_SCOPE" });
        store.Save(forms, []);
        var originalForms = Hash(Path.Combine(root, "data", "hanhua-sessions.json"));
        Inspect("reselected");
        var incoming = studio.NewWork("同名");
        studio.Send(Art("external", hashA) with { Area = StudioArea.Image, Item = "external" },
            StudioArea.Translation, form.Id, incoming.Id);
        ledger.Save(studio);
        Inspect("studio-input", workId:incoming.Id);
        var book = Path.Combine(home, "all.laibackup");
        PortableArchive.ForLibrary(root).Write(book);
        var copy = PortableArchive.Read(book).Restore(home);
        var library = FormStore(copy).Load([]).Workspace;
        Check(library.Sessions.Count == 2 && library.Sessions.All(s => s.Glossary == "PRIVATE_B"
            && Hash(s.SourcePath) == hashB && s.ApiScopeId == null) && Payloads(book).SetEquals([hashA,hashB]),
            "library lost either the checked work material or the editable second draft");
        Check(Hash(Path.Combine(root, "data", "hanhua-sessions.json")) == originalForms, "backup changed source forms");
        Console.WriteLine("library: separate editors, current B and saved A, no live connection");
        assets.KeepAsset(File.ReadAllBytes(b));
        studio.Keep(other.Id, StudioKind.Picture, "封面", Art(form.Id, hashB));
        ledger.Save(studio);
        Inspect("other-work");
        // A kept manual return can outlive the trip in a different work. Its
        // revised artwork does not authorize the editor's current source.
        void NoClaim(string label, CreativePiece piece)
        {
            var owner = studio.NewWork(label);
            studio.Keep(owner.Id, StudioKind.Line, label, piece);
            ledger.Save(studio);
            var current = root;
            for (var n = 1; n <= 2; n++)
            {
                var path = Path.Combine(home, label + "-" + n + ".laipack");
                PortableArchive.ForWork(current, owner.Id).Write(path);
                current = PortableArchive.Read(path).Restore(home);
                var received = FormStore(current).Load([]).Workspace.Sessions.Single(s => s.Id == form.Id);
                var hashes = Payloads(path);
                var valid = hashes.SetEquals(piece.Picture == null ? [] : [hashA]) && received.SourcePath == ""
                    && received.JobId == null && !ManifestText(path).Contains("PRIVATE_B");
                Console.WriteLine($"{label}-{n} saved={hashes.Contains(hashA)} other={hashes.Contains(hashB)} ok={valid}");
                if (!valid) issues.Add(label);
            }
        }
        NoClaim("manual-only", Art(form.Id, hashA) with { Item = "manual/return" });
        NoClaim("metadata-only", Art(form.Id, hashA) with { Picture = null, Version = "v1" });
        var missing = studio.NewWork("缺件");
        var absent = Hash(Path.Combine(home, "source", "02.png"));
        studio.Keep(missing.Id, StudioKind.Line, "缺原图", Art(form.Id, absent));
        ledger.Save(studio);
        var noSource = Path.Combine(home, "missing.laipack");
        PortableArchive.ForWork(root, missing.Id).Write(noSource);
        var incomplete = PortableArchive.Read(noSource);
        var missingDraft = FormStore(incomplete.Restore(home)).Load([]).Workspace.Active;
        Check(incomplete.Assets.Any(x => x.Material && x.State == AssetState.Missing && x.Sha256 == absent)
            && Payloads(noSource).Count == 0 && !File.Exists(missingDraft.SourcePath)
            && !ManifestText(noSource).Contains("PRIVATE_B"), "missing material replaced by an unrelated draft");
        var bytes = File.ReadAllBytes(a);
        try
        {
            File.WriteAllBytes(a, File.ReadAllBytes(b));
            forms.Remember(form with { Glossary = "PRIVATE_B" });
            store.Save(forms, []);
            Inspect("replaced-in-place");
        }
        finally { File.WriteAllBytes(a, bytes); }
        var jobStore = new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        var now = DateTimeOffset.UtcNow;
        var unselected = new HanhuaJob("b", HanhuaKind.Image, HanhuaEngine.LocalQwen, HanhuaPhase.Ocr,
            HanhuaJobStatus.Running, b, null, null, 0, 1, null, null, now, now);
        jobStore.Upsert(unselected);
        var changed = form with { SourcePath = b, Glossary = "PRIVATE_B", ApiScopeId = "PRIVATE_B_SCOPE" };
        forms.Remember(changed.WithJobReceipt(unselected));
        store.Save(forms, []);
        Inspect("submitted-after-change");
        var owner = unselected with { Status = HanhuaJobStatus.Queued };
        jobStore.Upsert(owner);
        forms.Remember(next.WithJobReceipt(owner));
        forms.Remember(form.WithJobReceipt(unselected with { Status = HanhuaJobStatus.Succeeded, OutputPath = b }));
        var request = new HanhuaQueuedStart(next.Id, b, owner.Kind, owner.Engine, false, "PRIVATE_B");
        Check(forms.JobIdFor(form with { JobId = owner.Id }, [request]) == null, "waiting job has another owner");
        store.Save(forms, [request]);
        Inspect("disowned-receipt", original:true);
        jobStore.Remove(unselected.Id);
        forms.Remember(next);
        forms.Remember(changed);
        store.Save(forms, []);
        studio.Keep(work.Id, StudioKind.Picture, "封面", Art(form.Id, hashB), itemId:pick.Id);
        ledger.Save(studio);
        Inspect("both-revisions", both:true);
        Check(Hash(a) == hashA && Hash(b) == hashB, "source images changed");
        Check(issues.Count == 0, "unselected draft or missing checked source: " + string.Join(", ", issues));
    }
}
