using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static partial class PortableComicTests
{
    private static void Refuse(Action check, string name)
    {
        try { check(); }
        catch (Exception e) when (e is InvalidDataException or JsonException or OperationCanceledException or IOException) { return; }
        throw new Exception("accepted: " + name);
    }

    // The automatic page, the last published image and today's draft may all differ.
    // Supply the review writer's optional fields as data so older Python fixtures still run.
    private static void Lettering(string home, string root, HanhuaJob job, string selected)
    {
        var path = Path.Combine(job.WorkPath!, "图片复核.json");
        var before = File.ReadAllBytes(path);
        var state = JsonNode.Parse(before)!.AsObject();
        var keys = JsonNode.Parse(File.ReadAllBytes(Path.Combine(home, "expected.json")))!["keys"]!.Deserialize<string[]>()!;
        var (one, two) = (Hash(Path.Combine(job.SourcePath, "01.png")), Hash(Path.Combine(job.SourcePath, "02.png")));
        var result = Hash(Path.Combine(job.OutputPath!, "01.png"));
        var original = Hash(Directory.GetFiles(Path.Combine(job.WorkPath!, "图片复核原版")).Single());
        var saved = state["published"]![one]![keys[0]]!.GetValue<string>();
        var draft = state["overrides"]![keys[0]]!;
        draft["keep"] = false;
        draft["translation"] = "可以";
        draft["previous"] = "好啊";
        draft["decision"] = Guid.NewGuid().ToString("N");
        var proof = CreativePiece.Digest($"[\"{saved}\", \"{result}\", \"好啊\"]");
        state["published_ink"] = new JsonObject { [keys[0]] = proof };
        state["automatic_text"] = new JsonObject
        {
            [one] = new JsonObject { ["output"] = original, ["words"] = new JsonObject
                { [keys[0]] = "下一步呢？", [keys[1]] = "好" } },
            [two] = new JsonObject { ["output"] = Hash(Path.Combine(job.OutputPath!, "02.png")),
                ["words"] = new JsonObject { [keys[2]] = "下一步呢？", [keys[3]] = "可以" } }
        };
        state["initial_context"] = new JsonObject { [keys[3]] = new JsonObject { ["base"] = "可以", ["translation"] = "没事" } };
        state["initial_matches"] = new JsonObject { [keys[3]] = "没事" };
        var pack = Path.Combine(home, "lettering.laipack");
        var unmatched = Path.Combine(home, "unmatched.laibackup");
        try
        {
            File.WriteAllText(path, state.ToJsonString());
            PortableArchive.ForWork(root, selected).Write(pack);
            state["initial_matches"]![keys[3]] = null;
            File.WriteAllText(path, state.ToJsonString());
            PortableArchive.ForLibrary(root).Write(unmatched);

            // A locked neighbour protects this page while a formerly empty
            // translation is filled or the only corroborating draft is replaced.
            foreach (var old in new[] { "", "NOT_IN_THIS_BOOK" })
            {
                var edited = state.DeepClone();
                var attributed = edited["automatic_text"]![one]!["words"]!;
                attributed[keys[1]] = old;
                var input = edited.ToJsonString();
                File.WriteAllText(path, input);
                var name = old == "" ? "originally-blank" : "unconfirmed-default";
                var export = Path.Combine(home, name + ".laipack");
                var preview = PortableArchive.ForWork(root, selected);
                Check(preview.ComicReviews == 1 && preview.ComicsWithoutReview == 0, name + " dropped the review");
                preview.Write(export);
                var text = ManifestText(export);
                Check(!text.Contains("NOT_IN_THIS_BOOK") && File.ReadAllText(path) == input, "private text or source changed");
                var other = PortableArchive.Read(export).Restore(home);
                var imported = new HanhuaJobStore(HanhuaJobStore.DefaultPath(other)).Load().Jobs.Single(j => j.Id == job.Id);
                var localState = JsonNode.Parse(File.ReadAllBytes(Path.Combine(imported.WorkPath!, "图片复核.json")))!;
                var words = localState["automatic_text"]![one]!["words"]!.AsObject();
                Check(words.ContainsKey(keys[1]) && words[keys[1]]?.GetValue<string>() == (old == "" ? "" : null)
                    && words[keys[0]]!.GetValue<string>() == "下一步呢？" && Hash(Path.Combine(imported.OutputPath!, "01.png")) == result
                    && JsonNode.DeepEquals(localState["overrides"], edited["overrides"])
                    && JsonNode.DeepEquals(localState["automatic_text"]![two], edited["automatic_text"]![two])
                    && PortableArchive.CanReviewComic(other, imported), name + " moved the proof to another word or lost the edits");
                var nextPack = Path.Combine(home, name + "-again.laipack");
                PortableArchive.ForWork(other, selected).Write(nextPack);
                Check(PortableArchive.Read(nextPack).ComicReviews == 1
                    && !ManifestText(nextPack).Contains("NOT_IN_THIS_BOOK"), "unconfirmed words returned");
            }
        }
        finally { File.WriteAllBytes(path, before); }

        var found = JsonNode.Parse(ManifestText(pack))!["comics"]?[0]?["review"];
        var automatic = JsonNode.DeepEquals(found?["automatic_text"], state["automatic_text"]);
        var ink = JsonNode.DeepEquals(found?["published_ink"], state["published_ink"]);
        var pending = PortableArchive.Read(unmatched);
        Check(automatic && ink && pending.ComicReviews == 1,
            $"lettering lost: automatic={automatic}, published={ink}, unmatched reviews={pending.ComicReviews}");
        var copy = pending.Restore(home);
        var received = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single(j => j.Id == job.Id);
        var restored = JsonNode.Parse(File.ReadAllBytes(Path.Combine(received.WorkPath!, "图片复核.json")))!;
        var again = Path.Combine(home, "lettering-return.laipack");
        PortableArchive.ForWork(copy, selected).Write(again);
        var returned = JsonNode.Parse(ManifestText(again))!["comics"]![0]!["review"]!;
        foreach (var field in new[] { "automatic_text", "published_ink", "initial_matches", "overrides", "published" })
            Check(JsonNode.DeepEquals(restored[field], state[field]) && JsonNode.DeepEquals(returned[field], state[field]),
                "changed on transfer: " + field);
        Check(PortableArchive.CanReviewComic(copy, received) && Hash(Path.Combine(received.OutputPath!, "01.png")) == result
            && Hash(Directory.GetFiles(Path.Combine(received.WorkPath!, "图片复核原版")).Single()) == original,
            "draft lost the published or automatic image");

        // A second draft obscures the old text. Keep the edit, never treat "previous" as a receipt.
        restored["overrides"]![keys[0]]!["previous"] = "中间稿";
        var local = Path.Combine(received.WorkPath!, "图片复核.json");
        File.WriteAllText(local, restored.ToJsonString());
        var later = Path.Combine(home, "lettering-later.laipack");
        PortableArchive.ForWork(copy, selected).Write(later);
        var next = JsonNode.Parse(ManifestText(later))!["comics"]![0]!["review"]!;
        Check(next["published_ink"]?[keys[0]] == null && JsonNode.DeepEquals(next["overrides"], restored["overrides"])
            && JsonNode.DeepEquals(JsonNode.Parse(File.ReadAllBytes(local)), restored), "unverified ink or lost local draft");

        // An older editor restores the real backup but leaves the unknown optional stamp behind.
        File.Copy(Directory.GetFiles(Path.Combine(received.WorkPath!, "图片复核原版")).Single(),
            Path.Combine(received.OutputPath!, "01.png"), true);
        restored["baseline"]!["01.png"]!["output"] = original;
        restored["overrides"]!.AsObject().Remove(keys[0]);
        restored["published"]!.AsObject().Remove(one);
        restored["published_areas"]!.AsObject().Remove(one);
        File.WriteAllText(local, restored.ToJsonString());
        Check(PortableArchive.CanReviewComic(copy, received), "restoring automatic page disabled review in an older editor");

        void Reject(string name, Action<JsonNode> change)
        {
            var specimen = Path.Combine(home, "ink-" + name + ".laipack");
            Rewrite(pack, specimen, doc => change(doc["comics"]![0]!["review"]!));
            Refuse(() => PortableArchive.Read(specimen), name);
        }
        Reject("not-backup", r => r["automatic_text"]![one]!["output"] = result);
        Reject("wrong-page", r => r["automatic_text"]![two]!["output"] = original);
        Reject("unknown-field", r => r["automatic_text"]![two]!["extra"] = "private");
        Reject("unrelated", r => r["automatic_text"]![two]!["words"]!["unrelated"] = "private");
        Reject("missing-word", r => r["automatic_text"]![two]!["words"]!.AsObject().Remove(keys[3]));
        Reject("other-location", r =>
        {
            var words = r["automatic_text"]![two]!["words"]!.AsObject();
            words.Remove(keys[3]);
            words[keys[1]] = "可以";
        });
        Reject("matched-word-redacted", r => r["automatic_text"]![two]!["words"]![keys[3]] = null);
        Reject("private-word", r => r["automatic_text"]![two]!["words"]![keys[3]] = @"D:\private\file");
        Reject("unrelated-base", r => r["automatic_text"]![two]!["words"]![keys[3]] = "无关词");
        Reject("unselected-text", r => r["automatic_text"]![one]!["words"]![keys[1]] = "NOT_IN_THIS_BOOK");
        Reject("other-page-default", r => r["automatic_text"]![one]!["words"]![keys[1]] = "可以");
        Reject("wrong-stamp", r => r["published_ink"]![keys[0]] = new string('a', 64));
        Reject("wrong-decision", r => r["published"]![one]![keys[0]] = Guid.NewGuid().ToString("N"));
        Reject("prior-draft", r => r["overrides"]![keys[0]]!["previous"] = "别稿");
        Reject("no-area", r => r["published_areas"]![one]![keys[0]] = null);
        Reject("other-area", r => r["published_areas"]![one]![keys[0]] = new JsonArray(46, 152, 106, 191));
        Reject("other-key", r => r["published_ink"]![keys[2]] = proof);
        Reject("orphan-null", r => r["initial_matches"]![keys[1]] = null);
        Console.WriteLine("lettering: automatic and published pages, pending draft and unmatched context survived two transfers");
    }

    private static void BrokenFiles(string home, string root, HanhuaJob template)
    {
        // Immutable cases keep a failed check reproducible without moving a shared fixture.
        var work = template.WorkPath!;
        var backup = Directory.EnumerateFiles(Path.Combine(work, "图片复核原版"), "*.original").Single();
        var original = File.ReadAllBytes(Path.Combine(template.SourcePath, "01.png"));
        var sample = Path.Combine(home, template.HistoryOnly ? "recipient" : "sender");
        var cases = 0;
        void TryCase(string name, string? replace = null, byte[]? replacement = null)
        {
            var dir = Path.Combine(sample, name);
            var library = Path.Combine(dir, "local-chat");
            var source = template.HistoryOnly ? Path.Combine(library, Path.GetRelativePath(root, template.SourcePath))
                : Path.Combine(dir, "source");
            var album = template.HistoryOnly ? Path.Combine(library, Path.GetRelativePath(root, work))
                : Path.Combine(dir, "hanhua-work", "_local_ai", Path.GetFileName(work));
            var job = template with { SourcePath = source, WorkPath = album, OutputPath = Path.Combine(album, "out") };
            void Materialize(string key, string file, string target)
            {
                if (replace == key && replacement == null) return;
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                var data = replace == key ? replacement! : File.ReadAllBytes(file);
                if (key == "图片复核.json")
                {
                    var state = JsonNode.Parse(data)!;
                    state["work"] = album;
                    data = JsonSerializer.SerializeToUtf8Bytes(state);
                }
                File.WriteAllBytes(target, data);
            }
            foreach (var page in new[] { "01.png", "02.png" })
                Materialize("source/" + page, Path.Combine(template.SourcePath, page), Path.Combine(source, page));
            foreach (var file in new[] { "图片出图索引.json", "图片复核.json", "translations.json", ".image-proof-id",
                "ocr_sidecars/01_translations.txt", "ocr_sidecars/02_translations.txt", "typeset_in/01.png",
                "typeset_in/02.png", "out/01.png", "out/02.png", Path.GetRelativePath(work, backup) })
                Materialize(file, Path.Combine(work, file), Path.Combine(album, file));
            if (template.HistoryOnly)
                Materialize(".portable-comic", Path.Combine(work, ".portable-comic"), Path.Combine(album, ".portable-comic"));
            Directory.CreateDirectory(Path.Combine(library, "data"));
            new HanhuaJobStore(HanhuaJobStore.DefaultPath(library)).Upsert(job);
            var archive = PortableArchive.ForLibrary(library);
            Check(archive.ComicReviews == (replace == null ? 1 : 0), "eligibility " + dir);
            if (template.HistoryOnly)
                Check(PortableArchive.CanReviewComic(library, job) == (replace == null), "live check " + name);
            if (name == "replaced-source")
                Check(!archive.Assets.Any(a => a.Name == "02.png" && a.Sha256 == Hash(Path.Combine(source,"01.png")) && a.Available),
                    "replacement imported as original");
            if (name == "normal" && !template.HistoryOnly)
            {
                var statePath = Path.Combine(album, "图片复核.json");
                var latest = JsonNode.Parse(File.ReadAllBytes(statePath))!;
                latest["overrides"]!.AsObject().First(p => p.Value!["style"] != null).Value!["note"] = "预览后手改";
                File.WriteAllBytes(statePath, JsonSerializer.SerializeToUtf8Bytes(latest));
                var destination = Path.Combine(dir, "stale.laibackup");
                Refuse(() => archive.Write(destination), "stale edit after preview");
                Refuse(() => archive.Restore(dir), "direct copy of stale review");
                Check(!File.Exists(destination) && !Directory.EnumerateFiles(dir, "*.partial").Any()
                    && Directory.GetDirectories(dir).All(d => !Path.GetFileName(d).StartsWith(".restoring-")),
                    "stale copy left an output");
                var refreshed = PortableArchive.ForLibrary(library);
                var freshCopy = refreshed.Restore(dir);
                var freshJob = new HanhuaJobStore(HanhuaJobStore.DefaultPath(freshCopy)).Load().Jobs.Single();
                Check(PortableArchive.CanReviewComic(freshCopy, freshJob)
                    && JsonNode.Parse(File.ReadAllBytes(Path.Combine(freshJob.WorkPath!, "图片复核.json")))!
                        ["overrides"]!.AsObject().Any(p => p.Value!["note"]?.GetValue<string>() == "预览后手改"),
                    "fresh copy did not contain later edit");
                Console.WriteLine("stale export and direct restore blocked, refreshed direct copy retained the edit");
            }
            if (name == "missing-layout")
            {
                var saved = Path.Combine(dir, "results.laibackup");
                archive.Write(saved);
                var opened = PortableArchive.Read(saved);
                var copy = opened.Restore(dir);
                var received = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
                Check(opened.ComicsWithoutReview == 1 && received.WorkPath == null && received.HistoryOnly &&
                    HanhuaImageFiles.FindResult(received.SourcePath, received.OutputPath) != null &&
                    !PortableArchive.CanReviewComic(copy, received), "result fallback");
            }
            Console.WriteLine((template.HistoryOnly ? "receiver " : "sender ") + name);
            if (replace != null) cases++;
        }
        TryCase("normal");
        TryCase("missing-manifest", "图片出图索引.json");
        TryCase("missing-review", "图片复核.json");
        TryCase("missing-table", "translations.json");
        TryCase("missing-proof-id", ".image-proof-id");
        TryCase("missing-layout", "ocr_sidecars/02_translations.txt");
        TryCase("missing-work-copy", "typeset_in/02.png");
        TryCase("missing-result", "out/02.png");
        TryCase("missing-backup", Path.GetRelativePath(work, backup));
        TryCase("replaced-backup", Path.GetRelativePath(work, backup), original);
        TryCase("missing-source", "source/02.png");
        TryCase("replaced-source", "source/02.png", original);
        TryCase("replaced-work", "typeset_in/02.png", original);
        TryCase("replaced-result", "out/02.png", original);
        var record = JsonNode.Parse(File.ReadAllBytes(Path.Combine(work, "图片复核.json")))!;
        var first = record["overrides"]!.AsObject().First(p => p.Value!["style"] != null).Value!;
        first["style"]!["size"] = 65535;
        TryCase("invalid-style", "图片复核.json", JsonSerializer.SerializeToUtf8Bytes(record));
        first["style"]!["size"] = 21;
        first["note"] = "api_key=NOT_IN_THIS_BOOK";
        TryCase("private-note", "图片复核.json", JsonSerializer.SerializeToUtf8Bytes(record));
        var ocr = File.ReadAllText(Path.Combine(work, "ocr_sidecars/02_translations.txt"));
        TryCase("changed-box", "ocr_sidecars/02_translations.txt", System.Text.Encoding.UTF8.GetBytes(
            ocr.Replace("25,135", "28,137").Replace("25,205", "28,205")));
        if (template.HistoryOnly)
        {
            var changed = JsonNode.Parse(File.ReadAllBytes(Path.Combine(work,"translations.json")))!;
            changed["いいよ"] = "被替换";
            TryCase("changed-table", "translations.json", JsonSerializer.SerializeToUtf8Bytes(changed));
            TryCase("changed-ordinal", "ocr_sidecars/02_translations.txt", System.Text.Encoding.UTF8.GetBytes(ocr.Replace("-- 7 --", "-- 8 --")));
            TryCase("missing-local-stamp", ".portable-comic");
            var unbound = JsonNode.Parse(File.ReadAllBytes(Path.Combine(work, "图片复核.json")))!;
            unbound.AsObject().Remove("portable");
            TryCase("missing-undo-mode", "图片复核.json", JsonSerializer.SerializeToUtf8Bytes(unbound));
        }
        Console.WriteLine($"{cases} damage cases blocked, matching files accepted");
    }

    // Build a fresh checksum-valid index so the comic rules, not just the ZIP digest, get exercised.
    private static void Rewrite(string saved, string path, Action<JsonObject> change, bool damageBlob = false)
    {
        using var zip = ZipFile.OpenRead(saved);
        using var stream = new FileStream(path, FileMode.Create, FileAccess.Write);
        using var edited = new ZipArchive(stream, ZipArchiveMode.Create);
        using var json = zip.Entries[0].Open();
        var obj = JsonNode.Parse(json)!.AsObject();
        change(obj);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(obj);
        var hash = Convert.ToHexStringLower(SHA256.HashData(bytes));
        using (var index = edited.CreateEntry("index/" + hash + ".json").Open()) index.Write(bytes);
        foreach (var item in zip.Entries.Skip(1))
        {
            using var input = item.Open();
            using var output = edited.CreateEntry(item.FullName).Open();
            if (damageBlob && item == zip.Entries.Last())
            {
                var first = input.ReadByte();
                output.WriteByte((byte)(first ^ 1));
            }
            input.CopyTo(output);
        }
    }

    private static void Legacy(string home, HanhuaJob neighbor)
    {
        var local = Path.Combine(home, "legacy", "local-chat");
        Directory.CreateDirectory(Path.Combine(local, "data"));
        var job = neighbor with { SourcePath = Path.Combine(home, "missing", "02.png") };
        new HanhuaJobStore(HanhuaJobStore.DefaultPath(local)).Upsert(job);
        new HanhuaSessionStore(Path.Combine(local, "data", "hanhua-sessions.json"))
            .Save(HanhuaSessionWorkspace.FromJobs([job]), []);
        var initial = Path.Combine(home, "no-review.laibackup");
        PortableArchive.ForLibrary(local).Write(initial);
        var legacy = Path.Combine(home, "legacy.laibackup");
        Rewrite(initial, legacy, d =>
        {
            Check(!d.ContainsKey("comics"), "legacy payload changed");
            var refs = d["assets"]!.AsArray();
            var slot = "ref:" + refs.Count;
            refs.Add(new JsonObject { ["name"] = "external", ["bytes"] = 0, ["state"] = "Excluded" });
            d["documents"]!["hanhua-jobs.json"]!["jobs"]![0]!["work_path"] = slot;
            d["documents"]!["hanhua-sessions.json"]!["sessions"]![0]!["ResultProgress"]!["WorkPath"] = slot;
        });
        var old = PortableArchive.Read(legacy);
        var copy = old.Restore(home);
        var item = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
        var form = new HanhuaSessionStore(Path.Combine(copy,"data","hanhua-sessions.json")).Load([item]).Workspace.Active;
        Check(old.ComicsWithoutReview == 1 && old.ComicReviews == 0 && item.HistoryOnly && item.WorkPath == null
            && !File.Exists(item.SourcePath) && form.ResultProgress?.WorkPath == null && !PortableArchive.CanReviewComic(copy, item)
            && HanhuaImageFiles.FindResult(item.SourcePath, item.OutputPath) is { } found
            && Hash(found) == Hash(Path.Combine(neighbor.OutputPath!, "02.png")), "v1 results-only recovery");
        Console.WriteLine("legacy v1: excluded folder reference, absent original, exact result available with no review");
    }

    private static void Untrusted(string home, string pack, bool legacyOrigin = false)
    {
        var checks = 0;
        var bad = Path.Combine(home, "invalid.laipack");
        static JsonNode Album(JsonObject doc) => doc["comics"]![0]!;
        static JsonNode Page(JsonObject doc) => Album(doc)["pages"]![0]!;
        static JsonNode State(JsonObject doc) => Album(doc)["review"]!;
        static JsonNode Job(JsonObject doc) => doc["documents"]!["hanhua-jobs.json"]!["jobs"]![0]!;
        static JsonNode Form(JsonObject doc) => doc["documents"]!["hanhua-sessions.json"]!["sessions"]![0]!;
        void Reject(string name, Action<JsonObject> change)
        {
            Console.WriteLine("reject " + name);
            var specimen = Path.Combine(home, $"invalid-{checks}.laipack");
            Rewrite(pack, specimen, change);
            Refuse(() => PortableArchive.Read(specimen), name);
            checks++;
        }
        Reject("version", d => Album(d)["version"] = 2);
        Reject("missing source", d => Album(d).AsObject().Remove("source"));
        Reject("missing label", d => Page(d)["blocks"]![0]!.AsObject().Remove("number"));
        Reject("string slot", d => Album(d)["source"] = "0");
        Reject("job swap", d => Album(d)["job"] = "review-b");
        Reject("ambiguous output", d =>
        {
            var other = Job(d).DeepClone();
            other["id"] = "shadow-result";
            d["documents"]!["hanhua-jobs.json"]!["jobs"]!.AsArray().Add(other);
        });
        Reject("not history", d => Job(d)["history_only"] = false);
        Reject("other work folder", d => Job(d)["work_path"] = Path.Combine(home, "other"));
        Reject("relative work", d => Form(d)["ResultProgress"]!["WorkPath"] = "../work");
        Reject("directory injection", d => State(d)["work"] = home);
        Reject("restore marker", d => State(d)["portable"] = true);
        Reject("local preview state", d => Album(d)["localChecks"] = new JsonObject { [home] = new string('0',64) });
        Reject("duplicate", d => d["comics"]!.AsArray().Add(Album(d).DeepClone()));
        Reject("source for result", d => Album(d)["output"] = 0);
        Reject("alien proof", d => Album(d)["proofId"] = "../test.py");
        Reject("another page", d => Page(d)["source"] = Album(d)["pages"]![1]!["source"]!.DeepClone());
        Reject("dangling reference", d => Page(d)["result"] = int.MaxValue);
        Reject("bad layout", d => Page(d)["blocks"]![0]!["box"]![2] = 9);
        Reject("oversized", d => Page(d)["width"] = int.MaxValue);
        Reject("swapped bubble", d => Page(d)["blocks"]![0]!["source"] = "いいよ");
        Reject("forged note", d => State(d)["overrides"]!.AsObject().First().Value!["note"] = @"C:\Users\example\unrelated");
        Reject("tool path", d => Page(d)["script"] = "sample.py");
        Reject("unselected translation", d => Album(d)["translations"]!["secret"] = "unrelated");
        Reject("private value", d => Album(d)["translations"]!["いいよ"] = "Authorization: test");
        Reject("backup alias", d => Page(d)["backup"] = Page(d)["result"]!.DeepClone());
        static JsonNode Character(JsonObject d) => State(d)["characters"]!.AsObject().First().Value!;
        JsonNode Origin(JsonObject d)
        {
            var edits = State(d)["overrides"]!.AsObject();
            if (!legacyOrigin)
                return edits.First(p => p.Value!["example_origin"] != null).Value!["example_origin"]!;
            Check(edits.All(p => p.Value!["example_origin"] == null), "legacy sample unexpectedly gained an origin");
            // Legacy writers don't describe a source. Try injecting an invalid one.
            var origin = new JsonObject();
            edits.First().Value!["example_origin"] = origin;
            return origin;
        }
        Reject("private credit", d => Origin(d)["file"] = @"C:\Users\example\01.png");
        Reject("untrusted origin", d => Origin(d)["script"] = "ignored.py");
        Reject("untrusted cast", d => Character(d)["script"] = "ignored.py");
        Reject("bad alias", d => Character(d)["forms"] = "missing separator");
        Reject("control in role", d => Character(d)["target"] = "A\nB");
        Reject("shared speaker", d => State(d)["characters"]!.AsObject().Last().Value!["voices"] = Character(d)["voices"]!.DeepClone());
        Reject("invalid style", d => State(d)["overrides"]!.AsObject().First(p=>p.Value!["style"]!=null).Value!["style"]!["font"] = "external");
        Reject("misplaced decision", d => State(d)["overrides"]!.AsObject().First().Value!["evidence"]!["page"] = new string('1',64));
        Reject("review code", d => State(d)["overrides"]!.AsObject().First().Value!["tool"] = "ignored.py");
        Reject("backup traversal", d => d["assets"]![Page(d)["backup"]!.GetValue<int>()]!["name"] = "../02.png");
        Reject("chosen result changed to source", d => Form(d)["ResultOutputPath"] = "ref:0");
        Reject("raw work path", d => Job(d)["work_path"] = "ref:3");
        Console.WriteLine($"{checks} checksum-valid invalid archives rejected");

        var before = Directory.GetDirectories(home).Order().ToArray();
        var read = PortableArchive.Read(pack);
        Refuse(() => read.Restore(home, new CancellationToken(true)), "canceled restore");
        Rewrite(pack, bad, _ => { });
        var stale = PortableArchive.Read(bad);
        Rewrite(pack, bad, _ => { }, true);
        Refuse(() => stale.Restore(home), "changed blob during restore");
        Refuse(() => PortableArchive.Read(bad), "damaged original image");
        Rewrite(pack, bad, d => Page(d)["width"] = 321);
        Refuse(() => PortableArchive.Read(bad).Restore(home), "bad actual dimensions");
        Check(before.SequenceEqual(Directory.GetDirectories(home).Order()), "failed restore left a directory");
        Console.WriteLine("cancel, stale blob and dimensions: no staged or published files left");
    }
}
