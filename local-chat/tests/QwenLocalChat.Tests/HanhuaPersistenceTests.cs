using QwenLocalChat.Core;

internal static class HanhuaPersistenceTests
{
    private static HanhuaJob Sample() => new("play", HanhuaKind.Game, HanhuaEngine.LocalQwen,
        HanhuaPhase.Inject, HanhuaJobStatus.Running, @"D:\demo", null, @"D:\demo-cn", 1, 2,
        "ready", null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow) { GameReady = true };

    public static void BriefReader()
    {
        if (!OperatingSystem.IsWindows()) return;
        var root = Directory.CreateTempSubdirectory("hanhua-state-");
        try
        {
            var file = Path.Combine(root.FullName, "jobs.json");
            var store = new HanhuaJobStore(file);
            var job = Sample();
            store.Upsert(job);
            var other = job with { Id = "other", Status = HanhuaJobStatus.Succeeded };
            store.Upsert(other);
            var final = job with { Status = HanhuaJobStatus.Cancelled, Message = "scan stopped" };
            WithBriefReader(file, () => store.Upsert(final));
            var latest = store.Load().Jobs;
            if (latest.Count != 2 || !latest.Contains(other) || !latest.Contains(final))
                throw new Exception("A shared reader must not lose a completed result or an unrelated game.");
            var file2 = Path.Combine(root.FullName, "sessions.json");
            var sessions = new HanhuaSessionStore(file2);
            var workspace = HanhuaSessionWorkspace.FromJobs([job]);
            sessions.Save(workspace, []);
            WithBriefReader(file2, () => sessions.Save(HanhuaSessionWorkspace.FromJobs([final]), []));
            if (sessions.Load([]).Workspace.Active.ResultGameReady != true)
                throw new Exception("The private session receipt must survive a brief reader.");
            WithBriefReader(file, () => store.Upsert(final with { Message = "new" }), FileShare.Read | FileShare.Delete);
            if (store.Load().Jobs.First(x => x.Id == "play").Message != "new")
                throw new Exception("A short-lived delete-sharing reader should also be tolerated.");
        }
        finally { root.Delete(recursive: true); }
    }

    private static void WithBriefReader(string path, Action write, FileShare share = FileShare.Read)
    {
        using var reader = File.Open(path, FileMode.Open, FileAccess.Read, share);
        var release = Task.Run(async () => { await Task.Delay(42); reader.Dispose(); });
        try { write(); }
        finally { release.GetAwaiter().GetResult(); }
    }

    public static void ProtectHistory()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-busy-");
        try
        {
            var path = Path.Combine(root.FullName, "jobs.json");
            var store = new HanhuaJobStore(path);
            var job = Sample();
            store.Upsert(job);
            var other = job with { Id = "new job" };
            if (OperatingSystem.IsWindows())
            {
                foreach (var share in new[] { FileShare.None, FileShare.Read })
                {
                    using (File.Open(path, FileMode.Open, FileAccess.Read, share))
                    {
                        try { store.Upsert(other); throw new Exception("A locked history was overwritten."); }
                        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
                    }
                    if (store.Load().Jobs.Single() != job || Directory.EnumerateFiles(root.FullName, "*.tmp").Any())
                        throw new Exception("Busy history was lost or a temporary snapshot leaked.");
                }
            }
            store.Upsert(other);
            if (store.Load().Jobs.Count != 2) throw new Exception("The next update did not recover.");
            File.WriteAllText(path, "bad");
            try { store.Upsert(job); throw new Exception("Invalid history silently overwritten."); }
            catch (System.Text.Json.JsonException) { }
            if (File.ReadAllText(path) != "bad") throw new Exception("Invalid history was changed.");
            var sessions = new HanhuaSessionStore(path);
            var incomplete = sessions.Load([job]);
            try { sessions.Save(incomplete.Workspace, []); throw new Exception("Lost unreadable personal drafts."); }
            catch (IOException) { }
            if (File.ReadAllText(path) != "bad") throw new Exception("An incomplete view replaced sessions.");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void ReportConsumerErrors()
    {
        var host = new HanhuaProcessHost();
        var launch = new HanhuaLaunch(Environment.ProcessPath!, ["--hanhua-progress-helper"],
            AppContext.BaseDirectory, new Dictionary<string, string>());
        foreach (var channel in new[] { "progress", "stderr" })
        {
            var failure = new IOException(channel);
            try
            {
                host.RunAsync(launch, _ => { if (channel == "progress") throw failure; },
                    text => { if (channel == "stderr" && text.Contains("human log")) throw failure; },
                    CancellationToken.None).WaitAsync(TimeSpan.FromSeconds(10)).GetAwaiter().GetResult();
                throw new Exception("A failed progress consumer was silently ignored.");
            }
            catch (IOException error) when (ReferenceEquals(error, failure)) { }
        }
    }

    public static void RecoverEligibility()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-restore-");
        try
        {
            var store = new HanhuaSessionStore(Path.Combine(root.FullName, "sessions.json"));
            foreach (var ready in new[] { true, false })
            {
                var job = Sample();
                store.Save(HanhuaSessionWorkspace.FromJobs([job]), []);
                var final = job with { GameReady = ready,
                    Status = ready ? HanhuaJobStatus.Interrupted : HanhuaJobStatus.Succeeded };
                var first = store.Load([final]).Workspace;
                store.Save(first, []);
                var archived = HanhuaSessionWorkspace.RestoredResult(store.Load([]).Workspace.Active);
                if (archived?.GameReady != ready || archived.Status != final.Status)
                    throw new Exception("A merged job lost its verified or rejected state when the job history was pruned.");
            }
        }
        finally { root.Delete(recursive: true); }
    }
}
