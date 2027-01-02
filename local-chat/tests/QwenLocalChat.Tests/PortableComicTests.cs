using System.Diagnostics;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using QwenLocalChat.Core;

internal static partial class PortableComicTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new Exception(message);
    }

    private static void SetAside(string home, string path)
    {
        var root = Path.GetFullPath(home) + Path.DirectorySeparatorChar;
        var folder = Path.GetFullPath(path);
        Check(folder.StartsWith(root, StringComparison.OrdinalIgnoreCase)
            && !File.GetAttributes(folder).HasFlag(FileAttributes.ReparsePoint), "unexpected sample location");
        Directory.Move(folder, folder + ".offline");
    }

    private static string Hash(string path) => Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(path)));

    // CI starts at the repository root. Local runs often start in local-chat.
    private const string ComicProbe = "local-chat/tests/WorkspaceWindowProbe/portable_comics.py";
    private static string RepositoryRoot()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
            if (File.Exists(Path.Combine(dir.FullName, ComicProbe))) return dir.FullName;
        throw new FileNotFoundException($"Cannot find {ComicProbe} above {AppContext.BaseDirectory}");
    }

    private static ProcessStartInfo ReviewPython()
    {
        var python = Environment.GetEnvironmentVariable("LOCAL_AI_REVIEW_TEST_PYTHON");
        var useDefault = string.IsNullOrWhiteSpace(python);
        if (useDefault) python = OperatingSystem.IsWindows() ? "py" : "python3";
        var start = new ProcessStartInfo(python!)
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        if (useDefault && OperatingSystem.IsWindows()) start.ArgumentList.Add("-3");
        foreach (var option in new[] { "-B", "-X", "utf8" }) start.ArgumentList.Add(option);
        return start;
    }

    // Run the actual review and proof code on generated pages. No Tk root or model is started.
    private static void Python(params string[] args)
    {
        var start = ReviewPython();
        start.ArgumentList.Add(Path.Combine(RepositoryRoot(), ComicProbe));
        foreach (var a in args)
            start.ArgumentList.Add(a);
        using var p = Process.Start(start)!;
        var output = p.StandardOutput.ReadToEndAsync();
        var errors = p.StandardError.ReadToEndAsync();
        if (!p.WaitForExit(45000)) { p.Kill(true); throw new TimeoutException("comic review"); }
        Console.Write(output.Result);
        Check(p.ExitCode == 0, errors.Result);
    }

    private static void HostedPositions(string home, HanhuaJob job)
    {
        var probe = ReviewPython();
        probe.ArgumentList.Add("-c");
        probe.ArgumentList.Add("import sys; print(sys.executable)");
        using var python = Process.Start(probe)!;
        var interpreter = python.StandardOutput.ReadToEndAsync();
        var diagnostic = python.StandardError.ReadToEndAsync();
        if (!python.WaitForExit(10000)) { python.Kill(true); throw new TimeoutException("local interpreter"); }
        var exe = interpreter.Result.Trim();
        Check(python.ExitCode == 0 && File.Exists(exe), "local interpreter: " + diagnostic.Result);
        var settings = new LocalChatSettings { HanhuaPackRoot = Path.Combine(RepositoryRoot(), "hanhua"), HanhuaPythonExe = exe };
        var work = job.WorkPath!;
        var fingerprint = Hash(Path.Combine(work, "图片复核.json"));
        var read = HanhuaCommand.ReviewImageLocations(settings, work);
        var start = HanhuaProcessHost.CreateStartInfo(read, redirect: true);
        using var child = Process.Start(start)!;
        var stdout = child.StandardOutput.ReadToEndAsync();
        var errors = child.StandardError.ReadToEndAsync();
        if (!child.WaitForExit(15000)) { child.Kill(true); throw new TimeoutException("review locations"); }
        Check(child.ExitCode == 0, errors.Result);
        var locations = JsonNode.Parse(stdout.Result)!.AsArray();
        var expected = JsonNode.Parse(File.ReadAllBytes(Path.Combine(home, "expected.json")))!["keys"]!;
        Check(locations.Count == 4 && locations.Select(r => r!["id"]!.GetValue<string>())
            .SequenceEqual(expected.AsArray().Select(v => v!.GetValue<string>())), "real host received wrong order");
        var target = locations[3]!;
        Check(target["file"]!.GetValue<string>() == "02.png" && target["ordinal"]!.GetValue<int>() == 7
            && target["translation"]!.GetValue<string>() == "第二页校对"
            && target["box"]!.ToJsonString() == "[25,135,145,205]"
            && fingerprint == Hash(Path.Combine(work,"图片复核.json")), "host preview changed the record");
        var focus = target["id"]!.GetValue<string>();
        var launch = HanhuaCommand.ReviewImage(settings, work, null, focusPage: "02.png", focusId: focus);
        var editor = HanhuaProcessHost.CreateStartInfo(launch, redirect: true);
        Check(launch.Arguments.SequenceEqual(new[] { "-u", Path.Combine(settings.HanhuaPackRoot, "tools", "image_text_review.py"),
            "--work", work, "--focus-page", "02.png", "--focus-id", focus }), "host parameters");
        foreach (var item in new[] { start, editor })
            Check(item.WorkingDirectory == settings.HanhuaPackRoot && item.FileName == exe
                && !item.Environment.ContainsKey(HanhuaCommand.ApiScopeEnv)
                && !item.Environment.ContainsKey(HanhuaCommand.CloudConfigEnv)
                && !item.Environment.ContainsKey("HANHUA_API_BATCH") && !item.Environment.ContainsKey("HANHUA_ENGINE"),
                "replayed cloud environment");
        Console.WriteLine($"host preview: 02.png #7 {focus}, 25,135,145,205, review command is local and detached");
    }

    private static void SingleImage(string home, HanhuaJob template)
    {
        var sample = Path.Combine(home, "single");
        var root = Path.Combine(sample, "local-chat");
        var data = Directory.CreateDirectory(Path.Combine(root, "data")).FullName;
        Python("single", sample);
        var work = Path.Combine(sample, "hanhua-work", "_local_ai", "b1b2c3d4e5f6");
        var source = Path.Combine(sample, "source", "page.png");
        var job = template with { Id = "single", SourcePath = source, WorkPath = work, OutputPath = Path.Combine(work, "out") };
        var forms = new HanhuaSessionStore(Path.Combine(data, "hanhua-sessions.json"));
        forms.Save(HanhuaSessionWorkspace.FromJobs([job]), []);
        var archive = PortableArchive.ForLibrary(root);
        Console.WriteLine($"pruned single: {archive.ComicReviews} review, {archive.ComicsWithoutReview} unavailable, {archive.Assets.Count} assets");
        Check(archive.ComicReviews == 1 && archive.Assets.All(a => a.Name != "unselected.png"),
            "single-page review or unselected neighbor in a pruned session");
        var path = Path.Combine(sample, "one.laibackup");
        archive.Write(path);
        SetAside(sample, work);
        SetAside(sample, Path.GetDirectoryName(source)!);
        var copy = PortableArchive.Read(path).Restore(sample);
        var active = new HanhuaSessionStore(Path.Combine(copy, "data", "hanhua-sessions.json")).Load([]).Workspace.Active;
        var received = HanhuaSessionWorkspace.RestoredResult(active)!;
        Check(received.HistoryOnly && File.Exists(received.SourcePath) && PortableArchive.CanReviewComic(copy, received),
            "pruned job, true single image");
        Python("receive_single", sample, received.WorkPath!);
        Check(PortableArchive.CanReviewComic(copy, received) && PortableArchive.ForLibrary(copy).ComicReviews == 1,
            "single image after first proof export");
    }

    private static void Relay(string home, string key, PortableArchive original)
    {
        var parent = Directory.CreateDirectory(Path.Combine(home, "relay")).FullName;
        var first = original.Restore(parent);
        var draft = new HanhuaJobStore(HanhuaJobStore.DefaultPath(first)).Load().Jobs.Single();
        Python("relay_edit", home, draft.WorkPath!);
        var package = Path.Combine(parent, "return.laipack");
        PortableArchive.ForWork(first, key).Write(package);
        var second = PortableArchive.Read(package).Restore(parent);
        var returned = new HanhuaJobStore(HanhuaJobStore.DefaultPath(second)).Load().Jobs.Single();
        Check(PortableArchive.CanReviewComic(second, returned) && returned.WorkPath != draft.WorkPath
            && returned.HistoryOnly && !returned.CanResume && !returned.CanRestartInPlace(null), "second transfer");
        Python("relay_check", home, returned.WorkPath!);
    }

    private static void InterruptedProof(string home, HanhuaJob template)
    {
        var sample = Path.Combine(home, "return-7-of-10");
        var root = Path.Combine(sample, "local-chat");
        Directory.CreateDirectory(Path.Combine(root, "data"));
        Python("interrupted", sample);
        var work = Path.Combine(sample, "hanhua-work", "_local_ai", "c1b2c3d4e5f6");
        var job = template with { Id = "ten", SourcePath = Path.Combine(sample,"source"), WorkPath = work,
            OutputPath = Path.Combine(work,"out"), Done = 5, Total = 5 };
        new HanhuaJobStore(HanhuaJobStore.DefaultPath(root)).Upsert(job);
        var archive = PortableArchive.ForLibrary(root);
        Check(archive.ComicReviews == 1, "a proven empty page blocked ten located bubbles");
        var path = Path.Combine(sample, "ten.laibackup");
        archive.Write(path);
        SetAside(sample, work);
        SetAside(sample, job.SourcePath);
        var copy = PortableArchive.Read(path).Restore(sample);
        var receipt = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs.Single();
        Check(receipt.HistoryOnly && !receipt.CanResume && PortableArchive.CanReviewComic(copy, receipt), "interrupted proof");
        Python("resume", sample, receipt.WorkPath!);
        Check(PortableArchive.CanReviewComic(copy, receipt), "review lost after receiving the seventh decision");
    }

    public static void Run() => WithComicSample("comics", RunSample);

    private static void WithComicSample(string name, Action<string> check)
    {
        void Start(string home)
        {
            Directory.CreateDirectory(Path.Combine(home, "local-chat", "data"));
            Console.WriteLine("Synthetic copy: " + home);
            Python("sample", home);
            check(home);
        }

        var evidence = Environment.GetEnvironmentVariable("LOCAL_AI_COMIC_EVIDENCE");
        if (!string.IsNullOrWhiteSpace(evidence))
        {
            Check(Path.IsPathFullyQualified(evidence), "evidence root must be absolute");
            Start(Path.Combine(Path.GetFullPath(evidence), name + "-" + Guid.NewGuid().ToString("N")[..12]));
            return;
        }
        var temp = Directory.CreateTempSubdirectory("local-ai-comics-");
        try { Start(temp.FullName); }
        finally { temp.Delete(recursive: true); }
    }

    private static void RunSample(string home)
    {
        var root = Path.Combine(home, "local-chat");
        var data = Path.Combine(root, "data");
        var work = Path.Combine(home, "hanhua-work", "_local_ai", "a1b2c3d4e5f6");
        var source = Path.Combine(home, "source");
        var output = Path.Combine(work, "out");
        var originals = new[] { "图片复核.json", "图片出图索引.json", "translations.json", ".image-proof-id",
            "ocr_sidecars/01_translations.txt", "ocr_sidecars/02_translations.txt", "typeset_in/01.png",
            "typeset_in/02.png", "out/01.png", "out/02.png",
            Path.GetRelativePath(work, Directory.GetFiles(Path.Combine(work, "图片复核原版")).Single()) }
            .ToDictionary(path => path, path => Hash(Path.Combine(work, path)));
        var firstSource = Hash(Path.Combine(source, "01.png"));
        var returned = Hash(Path.Combine(home, "returned.csv"));
        var second = Hash(Path.Combine(output, "02.png"));
        var savedSource = Hash(Path.Combine(source, "02.png"));
        var now = DateTimeOffset.UtcNow;
        var job = new HanhuaJob("review-a", HanhuaKind.Image, HanhuaEngine.Aliyun, HanhuaPhase.Typeset,
            HanhuaJobStatus.Succeeded, source, work, output, 2, 2, "NEVER_IN_PACKAGE", null, now, now)
            { ApiScopeId = "NEVER_IN_PACKAGE" };
        SingleImage(home, job);
        InterruptedProof(home, job);
        var other = Directory.CreateDirectory(Path.Combine(home, "other")).FullName;
        var otherSource = Path.Combine(other, "02.png");
        File.Copy(Path.Combine(source, "01.png"), otherSource);
        var otherOut = Directory.CreateDirectory(Path.Combine(other, "out")).FullName;
        File.Copy(Path.Combine(output, "01.png"), Path.Combine(otherOut, "02.png"));
        var neighbor = job with { Id = "review-b", SourcePath = otherSource, WorkPath = null, OutputPath = otherOut };
        Legacy(home, neighbor);
        var jobs = new HanhuaJobStore(HanhuaJobStore.DefaultPath(root));
        jobs.Upsert(neighbor);
        jobs.Upsert(job);
        var editors = HanhuaSessionWorkspace.FromJobs([job, neighbor]);
        var forms = Path.Combine(data, "hanhua-sessions.json");
        new HanhuaSessionStore(forms).Save(editors, []);
        var studio = new CreativeStudio();
        var one = studio.NewWork("同名");
        var two = studio.NewWork("同名");
        var part = new CreativePiece(StudioArea.Chat, "chat", "excerpt", "v1", "河岸", "已选段落");
        studio.Send(part, StudioArea.Translation, job.Id, one.Id);
        studio.Send(part with { Text = "ONLY_SECOND_WORK" }, StudioArea.Translation, neighbor.Id, two.Id);
        new CreativeStudioStore(root).Save(studio);
        Check(HanhuaCommand.ImageReviewWork(output, work) == work, "original was not reviewable");
        var pack = Path.Combine(home, "work.laipack");
        var library = Path.Combine(home, "full.laibackup");
        Lettering(home, root, job, one.Id);
        BrokenFiles(home, root, job);
        PortableArchive.ForWork(root, one.Id).Write(pack);
        PortableArchive.ForLibrary(root).Write(library);
        Untrusted(home, pack);
        SetAside(home, work);
        SetAside(home, source);
        foreach (var path in new[] { library, pack })
        {
            var opened = PortableArchive.Read(path);
            Check(opened.ComicReviews == 1 && opened.ComicsWithoutReview == (path == library ? 1 : 0), "preview counts");
            Check(opened.Assets.All(a => a.Name is not ("unselected.png" or "unlisted.png")), "unselected source or stray output");
            var copy = opened.Restore(home);
            var received = new HanhuaJobStore(HanhuaJobStore.DefaultPath(copy)).Load().Jobs;
            var sessions = new HanhuaSessionStore(Path.Combine(copy, "data", "hanhua-sessions.json")).Load(received);
            var original = received.Single(j => j.Id == job.Id);
            Check(original.HistoryOnly && !original.CanResume && !HanhuaCatchUp.CanCatchUp(original)
                && !original.CanRestartInPlace(null) && original.ApiScopeId == null && sessions.Queue.Count == 0, "history became executable");
            Check(original.OutputPath!.StartsWith(copy) && Hash(Path.Combine(original.OutputPath, "02.png")) == second,
                "original result no longer available");
            if (path == library)
            {
                var legacy = received.Single(j => j.Id == neighbor.Id);
                Check(legacy.WorkPath == null && HanhuaCommand.ImageReviewWork(legacy.OutputPath, null) == null
                    && HanhuaImageFiles.FindResult(legacy.SourcePath, legacy.OutputPath) != null, "result-only neighbor changed");
                Console.WriteLine("CONTROL: same name, result-only page opens, history remains detached");
            }
            else Check(received.Count == 1 && sessions.Workspace.Sessions.Count == 1, "cross-work transfer");
            var album = HanhuaCommand.ImageReviewWork(original.OutputPath, original.WorkPath);
            Console.WriteLine($"copy={copy} verified result={second} work={original.WorkPath ?? "null"} album={album ?? "null"}");
            Check(album != null && album == original.WorkPath && album.StartsWith(copy), "review lost after moving originals");
            Check(PortableArchive.CanReviewComic(copy, original) && !PortableArchive.CanReviewComic(home, original)
                && !PortableArchive.CanReviewComic(copy, original with { Id = neighbor.Id })
                && !PortableArchive.CanReviewComic(copy, original with { WorkPath = null }),
                "copy binding or missing path check failed");
            var form = sessions.Workspace.Sessions.Single(s => s.JobId == job.Id);
            Check(form.ResultHistoryOnly && form.ResultProgress?.WorkPath == album &&
                HanhuaSessionWorkspace.RestoredResult(form) is {HistoryOnly:true} fallback && fallback.WorkPath == album,
                "pruned receipt lost the review");
            Check(Hash(Path.Combine(original.SourcePath, "02.png")) == savedSource, "wrong source");
            using (var zip = ZipFile.OpenRead(path))
            {
                foreach (var entry in zip.Entries)
                {
                    using var reader = new StreamReader(entry.Open());
                    var text = reader.ReadToEnd();
                    Check(!text.Contains("NOT_IN_THIS_BOOK") && !text.Contains("NEVER_IN_PACKAGE")
                        && !text.Contains(Path.GetFileName(home)) && (path == library || !text.Contains("ONLY_SECOND_WORK")),
                        "private or unrelated data in archive");
                }
            }
            if (path == pack) Relay(home, one.Id, opened);
            HostedPositions(home, original);
            if (path == pack) BrokenFiles(home, copy, original);
            Python("receive", home, album!);
            Check(PortableArchive.CanReviewComic(copy, original), "copy not editable after legitimate publication and undo");
            Check(originals.All(item => Hash(Path.Combine(work + ".offline", item.Key)) == item.Value)
                && Hash(Path.Combine(source + ".offline", "01.png")) == firstSource
                && Hash(Path.Combine(source + ".offline", "02.png")) == savedSource
                && Hash(Path.Combine(home, "returned.csv")) == returned
                && Hash(Path.Combine(original.SourcePath, "01.png")) == firstSource
                && Hash(Path.Combine(original.SourcePath, "02.png")) == savedSource, "original changed");
            Console.WriteLine("unchanged hashes: 2 original pages, 11 working files, returned CSV and 2 received sources");
        }
    }
}
