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
            var scratch = incomplete.Workspace.NewSession();
            incomplete.Workspace.Remember(scratch with { Glossary = "港長 = 港务长" });
            try { sessions.SaveWindowDraft(incomplete.Workspace, incomplete.Queue); throw new Exception("Invalid sessions were replaced."); }
            catch (IOException) { }
            if (File.ReadAllText(path) != "bad") throw new Exception("A retry overwrote malformed history.");
            ProtectUnrecognizedSessions(path, job with { Status = HanhuaJobStatus.Queued });
            if (OperatingSystem.IsWindows())
            {
                ProtectLegacyQueueDuringJobLock(root.FullName);
                RecoverNewDraft(path);
                RecoverEditedForm(path, queued: false);
                RecoverEditedForm(path, queued: true);
                RecoverRefusedResult(root.FullName);
            }
        }
        finally { root.Delete(recursive: true); }
    }

    private static void ProtectLegacyQueueDuringJobLock(string root)
    {
        var path = Path.Combine(root,"legacy-sessions.json");
        var jobs = new HanhuaJobStore(Path.Combine(root,"legacy-jobs.json"));
        if (!jobs.TryLoad(out var empty) || empty.Jobs.Count != 0)
            throw new Exception("A new task library should not be treated as locked.");
        var job = Sample() with { Id="queued-a", Status=HanhuaJobStatus.Queued, SourcePath=@"D:\A\same" };
        jobs.Upsert(job);
        var a = new HanhuaSession("editor-a","same",job.SourcePath,job.Kind,job.Engine,job.Id,Glossary:"港 = 已提交");
        var b = new HanhuaSession("editor-b","same",@"D:\B\same",job.Kind,HanhuaEngine.Aliyun,null,Glossary:"港 = 乙");
        var workspace = new HanhuaSessionWorkspace();
        workspace.ReplaceAll([a,b],b.Id);
        var store = new HanhuaSessionStore(path);
        store.Save(workspace,[]);
        var document = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(path))!.AsObject();
        document.Remove("queue");
        var original = document.ToJsonString();
        File.WriteAllText(path,original);
        var expected = store.Load(jobs.Load().Jobs).Queue.Single();
        if (expected != new HanhuaQueuedStart(a.Id, job.SourcePath, job.Kind, job.Engine, false, a.Glossary))
            throw new Exception("The unlocked legacy queue must retain its submitted owner and glossary.");

        RejectAmbiguousJobs(root, original, job, a, b);
        CheckQueuedOwners(root, jobs, job, expected, a, b);
        RecoverBothLocked(root, original, jobs, expected, a, b);

        HanhuaSessionState partial;
        using (File.Open(jobs.FilePath,FileMode.Open,FileAccess.Read,FileShare.None))
        {
            var readable = jobs.TryLoad(out var blocked);
            partial = store.Load(blocked.Jobs,jobsReadable:readable);
            if (readable || !store.JobsReadPending || partial.Queue.Count!=0 || partial.Workspace.Active!=b)
                throw new Exception("A failed job read was mistaken for an empty queue.");
            try { store.Save(partial.Workspace,partial.Queue); throw new Exception("Opening published a guessed empty queue."); }
            catch (IOException) { }
            partial.Workspace.Select(a.Id);
            partial.Workspace.Remember(a with { Glossary="港 = 手改",SourcePath=@"D:\next\same",Engine=HanhuaEngine.Aliyun });
            partial.Workspace.Select(b.Id);
            try { store.SaveAfterJobRead(partial.Workspace,jobs); throw new Exception("A locked queue was rewritten on close."); }
            catch (IOException) { }
            if (File.ReadAllText(path)!=original) throw new Exception("Locked migration changed the original document.");
        }
        try
        {
            store.SaveAfterJobRead(partial.Workspace,new HanhuaJobStore(Path.Combine(root,"absent-jobs.json")));
            throw new Exception("A temporarily missing file was accepted as the previously unreadable history.");
        }
        catch (IOException) { }
        using (File.Open(path,FileMode.Open,FileAccess.Read,FileShare.Read))
        {
            try { store.SaveAfterJobRead(partial.Workspace,jobs); throw new Exception("A blocked session replacement succeeded."); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
        if (!store.JobsReadPending || File.ReadAllText(path)!=original)
            throw new Exception("Failed publication consumed the migration or its retry.");
        var saved = store.SaveAfterJobRead(partial.Workspace,jobs);
        if (store.JobsReadPending || saved.Queue.Single()!=expected || saved.Workspace.Active.Id!=b.Id)
            throw new Exception("Retry lost the queue or changed the active task.");
        var reopened = new HanhuaSessionStore(path).Load(jobs.Load().Jobs);
        var edited = reopened.Workspace.Sessions.Single(s=>s.Id==a.Id);
        if (reopened.Queue.Single()!=expected || reopened.UnconfirmedJobs.Count!=0 || reopened.Workspace.Sessions.Count!=2 ||
            reopened.Workspace.Active.Id!=b.Id || reopened.Workspace.Active.Glossary!=b.Glossary ||
            edited.SourcePath!=@"D:\next\same" || edited.Glossary!="港 = 手改" || edited.Engine!=HanhuaEngine.Aliyun ||
            !expected.HasEdits(edited) || jobs.Load().Jobs.Single()!=job)
            throw new Exception("Recovery submitted an unsent edit or altered the neighboring task.");

        var explicitQueue = store.Load([],jobsReadable:false);
        if (store.JobsReadPending || explicitQueue.Queue.Single()!=expected)
            throw new Exception("An explicit queue is authoritative without a readable task library.");
        store.Save(explicitQueue.Workspace,[]);
        var cancelled = store.Load([],jobsReadable:false);
        if (store.JobsReadPending || cancelled.Queue.Count!=0 || store.Load([job]).UnconfirmedJobs.Single().Id!=job.Id)
            throw new Exception("An explicit empty queue must not be re-created from a stale task.");

        var migrating = new HanhuaSessionStore(Path.Combine(root,"jobs-only-sessions.json"));
        var start = migrating.Load([],jobsReadable:false);
        var draft = start.Workspace.Active with { Glossary="港 = 新稿" };
        start.Workspace.Remember(draft);
        var imported = migrating.SaveAfterJobRead(start.Workspace,jobs);
        if (imported.Queue.Single().SessionId!=job.Id || imported.Queue.Single().Glossary!="" ||
            imported.Workspace.Active.Id!=draft.Id || imported.Workspace.Active.Glossary!=draft.Glossary ||
            imported.Workspace.Sessions.Count!=2)
            throw new Exception("A jobs-only migration borrowed a new draft or lost the original queued job.");
    }

    private static void CheckQueuedOwners(string root, HanhuaJobStore jobs, HanhuaJob job,
        HanhuaQueuedStart expected, HanhuaSession a, HanhuaSession b)
    {
        var path = Path.Combine(root, "queue-owners.json");
        var receipts = File.ReadAllBytes(jobs.FilePath);
        var peer = b with { JobId = job.Id };
        var draft = b with { Id = "draft", Glossary = "港 = 独立稿" };
        static string Legacy(string active, params HanhuaSession[] sessions) =>
            System.Text.Json.JsonSerializer.Serialize(new { version = 1, active_id = active, sessions });

        foreach (var rows in new[] { new[] { peer, a, draft }, new[] { a, peer, draft } })
        {
            var original = Legacy(a.Id, rows);
            File.WriteAllText(path, original);
            var store = new HanhuaSessionStore(path);
            HanhuaSessionWorkspace view;
            using (File.Open(jobs.FilePath, FileMode.Open, FileAccess.Read, FileShare.None))
            {
                var readable = jobs.TryLoad(out var blocked);
                view = store.Load(blocked.Jobs, jobsReadable: readable).Workspace;
                if (readable || !store.JobsReadPending || view.Active != a)
                    throw new Exception("The locked job library lost the selected editor.");
                view.Remember(a with { Glossary = "港 = 甲手改" });
                view.Select(peer.Id);
            }
            var edits = view.Sessions.ToArray();
            try { store.SaveAfterJobRead(view, jobs); throw new Exception("Picked a queued owner by file order."); }
            catch (HistoryIdentityException) { }
            try { store.SaveWindowDraft(view, [], jobs); throw new Exception("Closing published an ambiguous queue."); }
            catch (HistoryIdentityException) { }
            if (!store.JobsReadPending || view.Active.Id != peer.Id || !edits.SequenceEqual(view.Sessions) ||
                File.ReadAllText(path) != original || !receipts.SequenceEqual(File.ReadAllBytes(jobs.FilePath)))
                throw new Exception("A refused queue retry changed a draft, selection or original file.");

            var cold = new HanhuaSessionStore(path);
            var blockedView = cold.Load([job]);
            if (!cold.HasIdentityConflict || blockedView.HasSavedSessions || blockedView.Queue.Count != 0 ||
                blockedView.UnconfirmedJobs.Count != 0 || blockedView.RecoveredResults.Count != 0)
                throw new Exception("Opening ambiguous editors started or changed their shared job.");
            try { cold.Save(blockedView.Workspace, []); throw new Exception("Opening replaced ambiguous editors."); }
            catch (HistoryIdentityException) { }
            if (File.ReadAllText(path) != original) throw new Exception("Opening changed the original editors.");

            // Finished receipts can be shared by a later catch-up. Only a waiting submission needs one owner.
            var ended = cold.Load([job with { Status = HanhuaJobStatus.Succeeded }]);
            if (cold.HasIdentityConflict || !ended.HasSavedSessions || ended.Queue.Count != 0 ||
                ended.Workspace.Sessions.Count(s => s.JobId == job.Id) != 2 || !ended.Workspace.Sessions.Contains(draft))
                throw new Exception("A completed receipt shared by a catch-up blocked the saved forms.");

            var forms = new HanhuaSessionWorkspace();
            forms.ReplaceAll(rows, peer.Id);
            var second = expected with { SessionId = peer.Id, SourcePath = peer.SourcePath, Glossary = peer.Glossary };
            try { cold.Save(forms, [expected, second]); throw new Exception("Published two submissions for one job."); }
            catch (HistoryIdentityException) { }
            if (File.ReadAllText(path) != original) throw new Exception("A rejected queue changed the saved forms.");
            cold.Save(forms, []);
            var cancelled = cold.Load([job]);
            if (!cancelled.HasSavedSessions || cancelled.Queue.Count != 0 || cancelled.UnconfirmedJobs.Single().Id != job.Id ||
                !cancelled.Workspace.Sessions.SequenceEqual(rows))
                throw new Exception("An explicit cancellation was replayed or pinned to an arbitrary editor.");
            cold.Save(forms, [expected]);
            var advanced = cold.Load([job with { Status = HanhuaJobStatus.Succeeded }]);
            if (advanced.Queue.Count != 0 || advanced.Workspace.Active != peer || !advanced.Workspace.Sessions.Contains(draft)
                || advanced.Workspace.Sessions.Single(s => s.Id == a.Id).ResultStatus != HanhuaJobStatus.Succeeded)
                throw new Exception("The receipt of a finished submission was applied to the wrong editor.");
            var submitted = cold.Load([job]);
            var work = submitted.Workspace;
            if (submitted.Queue.Single() != expected || submitted.UnconfirmedJobs.Count != 0 ||
                work.Active != peer || !work.Sessions.Contains(draft) ||
                work.JobIdFor(peer, submitted.Queue) is not null || work.JobIdFor(a, submitted.Queue) != job.Id)
                throw new Exception("A neighboring editor took ownership of an explicitly queued job.");
            if (work.JobIdFor(work.Active, submitted.Queue) is { } remove) jobs.Remove(remove);
            if (!work.Delete(peer.Id)) throw new Exception("The neighboring form was not removed.");
            cold.Save(work, submitted.Queue);
            var reopened = new HanhuaSessionStore(path).Load(jobs.Load().Jobs);
            if (reopened.Queue.Single() != expected || reopened.UnconfirmedJobs.Count != 0 ||
                !reopened.Workspace.Sessions.Contains(draft) || !receipts.SequenceEqual(File.ReadAllBytes(jobs.FilePath)))
                throw new Exception("Removing a neighboring form changed the submission or another draft.");
        }

        // A locked session file can hide the same collision until close. Keep the temporary draft for retry.
        var ambiguous = Legacy(a.Id, peer, a);
        File.WriteAllText(path, ambiguous);
        var retry = new HanhuaSessionStore(path);
        HanhuaSessionWorkspace partial;
        using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
            partial = retry.Load([job]).Workspace;
        var edit = partial.Active with { Glossary = "港 = 临时稿" };
        partial.Restore(edit);
        try { retry.SaveWindowDraft(partial, [], jobs); throw new Exception("Merged a draft into ambiguous history."); }
        catch (HistoryIdentityException) { }
        if (partial.Active != edit || File.ReadAllText(path) != ambiguous)
            throw new Exception("Refusing the merge lost the temporary edit or changed the saved forms.");
        File.WriteAllText(path, Legacy(b.Id, draft, b, a with { SourcePath = @"D:\next\same" }));
        var merged = retry.SaveWindowDraft(partial, [], jobs) ?? throw new Exception("The repaired queue did not recover.");
        retry.Save(merged.Workspace, merged.Queue);
        var valid = new HanhuaSessionStore(path).Load(jobs.Load().Jobs);
        if (valid.Queue.Single() != expected || valid.Workspace.Active.Glossary != edit.Glossary ||
            valid.Workspace.Active.JobId is not null || valid.Workspace.Sessions.Count != 4 ||
            !valid.Workspace.Sessions.Contains(b) || !valid.Workspace.Sessions.Contains(draft) ||
            valid.Workspace.Sessions.Single(s => s.Id == a.Id).SourcePath != @"D:\next\same" ||
            !receipts.SequenceEqual(File.ReadAllBytes(jobs.FilePath)))
            throw new Exception("Recovery changed the queued submission, its edited path or the independent drafts.");
    }

    private static void RecoverBothLocked(string root, string original, HanhuaJobStore jobs,
        HanhuaQueuedStart expected, HanhuaSession a, HanhuaSession b)
    {
        var path = Path.Combine(root, "both-locked-sessions.json");
        var tasks = File.ReadAllBytes(jobs.FilePath);
        foreach (var explicitEmpty in new[] { false, true })
        {
            var document = System.Text.Json.Nodes.JsonNode.Parse(original)!.AsObject();
            if (explicitEmpty) document["queue"] = new System.Text.Json.Nodes.JsonArray();
            var raw = document.ToJsonString();
            File.WriteAllText(path, raw);
            var store = new HanhuaSessionStore(path);
            HanhuaSessionWorkspace view;
            HanhuaSession draft;
            HanhuaSessionState? merged;
            using (File.Open(jobs.FilePath, FileMode.Open, FileAccess.Read, FileShare.None))
            {
                using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
                {
                    var readable = jobs.TryLoad(out var blocked);
                    view = store.Load(blocked.Jobs, jobsReadable: readable).Workspace;
                    if (readable || !store.JobsReadPending || store.SaveWindowDraft(view, []) is not null)
                        throw new Exception("An untouched fallback required saving or lost the failed task read.");
                    draft = view.Active with { SourcePath = @"D:\C\same", Glossary = "港 = 锁中手改", Engine = HanhuaEngine.Aliyun };
                    view.Restore(draft);
                }
                if (explicitEmpty)
                {
                    merged = store.SaveWindowDraft(view, [], jobs);
                    if (merged is null || store.JobsReadPending || merged.Queue.Count != 0)
                        throw new Exception("An explicit cancellation required the still-locked job history.");
                }
                else
                {
                    try { store.SaveWindowDraft(view, [], jobs); throw new Exception("A partial unlock published a guessed queue."); }
                    catch (IOException) { }
                    if (!store.JobsReadPending || File.ReadAllText(path) != raw || view.Active != draft)
                        throw new Exception("A refused merge consumed the retry, changed the original or lost the edit.");
                    merged = null;
                }
            }
            if (!explicitEmpty)
            {
                using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
                {
                    try { store.SaveWindowDraft(view, [], jobs); throw new Exception("A job-only unlock replaced the session file."); }
                    catch (IOException) { }
                }
                if (!store.JobsReadPending || File.ReadAllText(path) != raw || view.Active != draft)
                    throw new Exception("A failed session retry changed the original document or the pending draft.");
            }
            merged ??= store.SaveWindowDraft(view, [], jobs);
            if (merged is null || store.JobsReadPending || merged.Workspace.Active != draft ||
                (explicitEmpty ? merged.Queue.Count != 0 : merged.Queue.Single() != expected))
                throw new Exception("The window did not recover the original queue and the independent draft.");
            var firstSave = new HanhuaSessionStore(path).Load(jobs.Load().Jobs);
            if (firstSave.Workspace.Active != draft || firstSave.Workspace.Sessions.Count != 3 ||
                !firstSave.Workspace.Sessions.Contains(b) || firstSave.Workspace.Sessions.Single(s => s.Id == a.Id).Glossary != a.Glossary ||
                (explicitEmpty ? firstSave.Queue.Count != 0 : firstSave.Queue.Single() != expected))
                throw new Exception("The first close changed a saved form or lost the original submission.");
            // A later workspace can veto this close. Switching and saving again must not clear the old queue.
            merged.Workspace.Select(b.Id);
            store.Save(merged.Workspace, merged.Queue);
            var reopened = new HanhuaSessionStore(path).Load(jobs.Load().Jobs);
            if (reopened.Workspace.Sessions.Count != 3 || reopened.Workspace.Active.Id != b.Id ||
                reopened.Workspace.Active.Glossary != b.Glossary || !reopened.Workspace.Sessions.Contains(draft) ||
                reopened.Workspace.Sessions.Single(s => s.Id == a.Id).Glossary != a.Glossary ||
                (explicitEmpty ? reopened.Queue.Count != 0 || reopened.UnconfirmedJobs.Single().Id != a.JobId
                    : reopened.Queue.Single() != expected || reopened.UnconfirmedJobs.Count != 0) ||
                !tasks.SequenceEqual(File.ReadAllBytes(jobs.FilePath)))
                throw new Exception("Reopening lost a submission, replayed a cancellation or changed another task.");
        }
    }

    private static void RejectAmbiguousJobs(string root, string original, HanhuaJob job, HanhuaSession a, HanhuaSession b)
    {
        var path = Path.Combine(root, "ambiguous-sessions.json");
        File.WriteAllText(path, original);
        var store = new HanhuaSessionStore(path);
        var jobs = new HanhuaJobStore(Path.Combine(root, "ambiguous-jobs.json"));
        var other = job with { SourcePath = b.SourcePath, Engine = b.Engine };
        static string Snapshot(params HanhuaJob[] entries) =>
            System.Text.Json.JsonSerializer.Serialize(new HanhuaSnapshot(HanhuaSnapshot.CurrentSchemaVersion, entries));

        var view = store.Load([], jobsReadable: false).Workspace;
        var draft = a with { Glossary = "港 = 甲手改" };
        view.Restore(draft);
        foreach (var collision in new[]
        {
            Snapshot(job, other), Snapshot(other, job),
            Snapshot(job, other with { Status = HanhuaJobStatus.Running }),
            Snapshot(job, other with { Id = " " + job.Id })
        })
        {
            File.WriteAllText(jobs.FilePath, collision);
            try { store.SaveAfterJobRead(view, jobs); throw new Exception("Selected one of two jobs with the same ID."); }
            catch (IOException) { }
            if (!store.JobsReadPending || jobs.TryLoad(out _) || jobs.MarkInterruptedIfRunning() is not null)
                throw new Exception("Ambiguous jobs authorized a queue or an interruption.");
            try { jobs.Remove(job.Id); throw new Exception("Deleted both jobs under one ID."); }
            catch (HistoryIdentityException) { }
            try { jobs.Upsert(job); throw new Exception("Updated only the first of two jobs with the same ID."); }
            catch (HistoryIdentityException) { }
            if (File.ReadAllText(jobs.FilePath) != collision || File.ReadAllText(path) != original ||
                view.Active != b || !view.Sessions.Contains(draft))
                throw new Exception("A conflicting retry changed the originals, the edit or the selected peer.");
        }

        var peer = other with { Id = "other" };
        var valid = Snapshot(peer, job);
        File.WriteAllText(jobs.FilePath, valid);
        var recovered = store.SaveAfterJobRead(view, jobs);
        store.Save(recovered.Workspace, recovered.Queue);
        var reopened = new HanhuaSessionStore(path).Load(jobs.Load().Jobs);
        if (store.JobsReadPending || reopened.Workspace.Active != b || reopened.Queue.Count != 2 ||
            reopened.Queue.Single(q => q.SessionId == a.Id) != new HanhuaQueuedStart(a.Id, a.SourcePath, a.Kind, a.Engine, false, a.Glossary) ||
            reopened.Queue.Single(q => q.SessionId == peer.Id).SourcePath != b.SourcePath ||
            reopened.Workspace.Sessions.Single(s => s.Id == a.Id).Glossary != draft.Glossary ||
            File.ReadAllText(jobs.FilePath) != valid)
            throw new Exception("The repaired same-name jobs did not restore their own submissions and drafts.");
    }

    private static void ProtectUnrecognizedSessions(string path, HanhuaJob job)
    {
        foreach (var json in new[]
        {
            "null", "{}", """{"version":1,"sessions":[],"queue":[{"SessionId":"lost"}]}""",
            """{"version":2,"sessions":[{"Id":"future","SourcePath":"A","Glossary":"手改稿","newField":1}]}"""
        })
        {
            File.WriteAllText(path, json);
            var store = new HanhuaSessionStore(path);
            var partial = store.Load([job]);
            if (partial.HasSavedSessions || partial.Queue.Count != 0 || partial.UnconfirmedJobs.Count != 0)
                throw new Exception("An unrecognized document supplied a queue or authorized a job update.");
            try { store.Save(partial.Workspace, partial.Queue); throw new Exception("Opening replaced an unknown history."); }
            catch (IOException) { }
            partial.Workspace.NewSession();
            try { store.SaveWindowDraft(partial.Workspace, []); throw new Exception("Closing replaced an unknown history."); }
            catch (IOException) { }
            if (File.ReadAllText(path) != json) throw new Exception("An unknown translation history changed.");
        }
        File.Delete(path);
        var fresh = new HanhuaSessionStore(path).Load([job]);
        if (fresh.Queue.Single().SessionId != job.Id || fresh.HasSavedSessions)
            throw new Exception("A missing document must still allow jobs-only migration.");
    }

    private static void RecoverNewDraft(string path)
    {
        var job = Sample() with { Status = HanhuaJobStatus.Queued };
        var old = new HanhuaSession("editor", "demo", @"D:\private", HanhuaKind.Image, HanhuaEngine.Aliyun,
            job.Id, DateTimeOffset.UnixEpoch, "港長 = 港务长");
        var frozen = new HanhuaQueuedStart(old.Id, job.SourcePath, job.Kind, job.Engine, false, "港長 = 港长");
        var original = new HanhuaSessionWorkspace();
        original.ReplaceAll([old], old.Id);
        new HanhuaSessionStore(path).Save(original, [frozen]);
        var legacy = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(path))!.AsObject();
        legacy.Remove("version");
        File.WriteAllText(path, legacy.ToJsonString());
        var bytes = File.ReadAllBytes(path);
        var store = new HanhuaSessionStore(path);
        if (store.Load([]).Workspace.Active != old)
            throw new Exception("An unversioned editor must remain readable.");
        HanhuaSessionState partial;
        HanhuaSession draft;
        using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
        {
            partial = store.Load([job]);
            if (partial.HasSavedSessions || store.SaveWindowDraft(partial.Workspace, partial.Queue) != null)
                throw new Exception("The untouched jobs view must not need a save.");
            draft = partial.Workspace.NewSession() with { SourcePath = @"D:\new", Glossary = "试航员 = 领航员\n梧桐港 = 鹤港" };
            partial.Workspace.Restore(draft);
            try { store.SaveWindowDraft(partial.Workspace, partial.Queue); throw new Exception("Locked editor accepted a partial view."); }
            catch (IOException) { }
        }
        if (!bytes.SequenceEqual(File.ReadAllBytes(path))) throw new Exception("Initial lock changed the saved editor.");
        var conflict = draft with { Id = old.Id };
        partial.Workspace.ReplaceAll([HanhuaSessionWorkspace.FromJob(job), conflict], conflict.Id);
        try { store.SaveWindowDraft(partial.Workspace, partial.Queue); throw new Exception("A duplicate draft ID overwrote the editor."); }
        catch (IOException) { }
        if (!bytes.SequenceEqual(File.ReadAllBytes(path))) throw new Exception("A conflicting retry changed the old editor.");
        partial.Workspace.ReplaceAll([HanhuaSessionWorkspace.FromJob(job), draft], draft.Id);
        var merged = store.SaveWindowDraft(partial.Workspace, partial.Queue)
            ?? throw new Exception("The recovered editor was not returned to the window.");
        void CheckSaved()
        {
            var opened = new HanhuaSessionStore(path).Load([]);
            if (opened.Workspace.Active != draft || opened.Workspace.Sessions.Count != 2 ||
                !opened.Workspace.Sessions.Contains(old) || opened.Queue.Single() != frozen)
                throw new Exception("Retry lost a draft, duplicated the jobs fallback, or changed the submitted glossary.");
        }
        CheckSaved();
        store.Save(merged.Workspace, merged.Queue);
        CheckSaved();
    }

    private static void RecoverEditedForm(string path, bool queued)
    {
        var job = Sample() with { Id = "jetty", Status = queued ? HanhuaJobStatus.Queued : HanhuaJobStatus.Succeeded,
            Kind = HanhuaKind.Image, Message = queued ? "排队中" : "上次译文已完成", GameReady = null,
            OutputPath = queued ? null : @"D:\demo-cn" };
        var old = HanhuaSessionWorkspace.FromJob(job) with
        {
            Id = "hanhua-history", Title = queued ? "demo" : "旧稿单独保留",
            Engine = HanhuaEngine.Aliyun, Glossary = "桟橋 = 鹤湾码头\n港長 = 港务长"
        };
        HanhuaQueuedStart[] submitted = queued
            ? [new(old.Id, job.SourcePath, job.Kind, job.Engine, false, "港長 = 已提交")]
            : [];
        var original = new HanhuaSessionWorkspace();
        original.ReplaceAll([old], old.Id);
        new HanhuaSessionStore(path).Save(original, submitted);
        var bytes = File.ReadAllBytes(path);
        var store = new HanhuaSessionStore(path);
        const string words = "试航员 = 领航员\n梧桐港 = 鹤港";
        HanhuaSessionWorkspace view;
        using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.None))
        {
            view = store.Load([job]).Workspace;
            view.Select(job.Id);
            if (store.SaveWindowDraft(view, []) != null) throw new Exception("Navigation created a new draft.");
            view.Remember(view.Active with { Glossary = words });
            try { store.SaveWindowDraft(view, []); throw new Exception("Accepted an unreadable history."); }
            catch (IOException) { }
        }
        using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            try { store.SaveWindowDraft(view, []); throw new Exception("Accepted a blocked replacement."); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
        if (!File.ReadAllBytes(path).SequenceEqual(bytes) || view.Sessions.Count != 1 || view.Active.Glossary != words)
            throw new Exception("A failed close changed history or split the same form twice.");
        var merged = store.SaveWindowDraft(view, []) ?? throw new Exception("A saved job blocked a new editor.");
        var draft = merged.Workspace.Active;
        if (!draft.IsUnsubmittedDraft || draft.Id == job.Id || draft.Id == old.Id || draft.JobId != null ||
            draft.ResultStatus != null || draft.ResultOutputPath != null || draft.ResultMessage != null ||
            draft.Kind != job.Kind || draft.Engine != job.Engine || draft.SourcePath != job.SourcePath || draft.Glossary != words)
            throw new Exception("The new editor inherited a receipt or lost the user's form.");
        store.SaveWindowDraft(merged.Workspace, merged.Queue);
        var opened = new HanhuaSessionStore(path).Load([]);
        if (opened.Workspace.Sessions.Count != 2 || opened.Workspace.Active != draft ||
            !opened.Workspace.Sessions.Contains(old) || !opened.Queue.SequenceEqual(submitted))
            throw new Exception("A repeated close changed the old receipt, duplicated a draft or scheduled work.");
    }

    private static void RecoverRefusedResult(string root)
    {
        var file = Path.Combine(root, "incomplete-jobs.json");
        var jobs = new HanhuaJobStore(file);
        var sessions = new HanhuaSessionStore(Path.Combine(root, "complete-sessions.json"));
        var running = new HanhuaJob("job-a", HanhuaKind.Image, HanhuaEngine.LocalQwen, HanhuaPhase.Fill,
            HanhuaJobStatus.Running, @"D:\A\same.png", @"D:\A\work", null, 1, 3, "填字", null,
            DateTimeOffset.UnixEpoch, DateTimeOffset.UnixEpoch.AddMinutes(1));
        var done = running with { Status = HanhuaJobStatus.Succeeded, Phase = HanhuaPhase.Typeset, Done = 3,
            OutputPath = @"D:\A\work\out", Message = "甲完成", UpdatedUtc = running.UpdatedUtc.AddMinutes(1) };
        var other = new HanhuaSession("b", "same.png", @"D:\B\same.png", running.Kind, running.Engine, null,
            Glossary: "港 = 乙保留");
        var editor = HanhuaSessionWorkspace.FromJob(done) with { Id = "a", Glossary = "港 = 甲手改" };
        var workspace = new HanhuaSessionWorkspace();
        workspace.ReplaceAll([editor, other], other.Id);
        jobs.Upsert(running);
        using (File.Open(file, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            try { jobs.Upsert(done); throw new Exception("A locked job accepted a terminal update."); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            sessions.Save(workspace, []);
            Exception? refusal = null;
            var parked = jobs.MarkInterruptedIfRunning(error => refusal = error);
            if (refusal is not (IOException or UnauthorizedAccessException)
                || parked is not { Status: HanhuaJobStatus.Interrupted, Phase: HanhuaPhase.Fill, Done: 1, Total: 3 }
                || parked.UpdatedUtc != running.UpdatedUtc || parked.WorkPath != running.WorkPath)
                throw new Exception("A refused startup checkpoint hid the interruption or lost its progress.");
        }
        if (jobs.Load().Jobs.Single() != running) throw new Exception("The failed write changed the prior progress.");
        jobs.MarkInterruptedIfRunning();
        var reopened = sessions.Load(jobs.Load().Jobs);
        if (reopened.Workspace.Active != other || reopened.Queue.Count != 0 || !reopened.Workspace.Sessions.Contains(editor))
            throw new Exception("An obsolete running job demoted the terminal result on restart.");
        foreach (var repair in reopened.RecoveredResults) jobs.Upsert(repair);
        if (jobs.Load().Jobs.Single() != done) throw new Exception("The saved result did not repair the stale job.");
        reopened.Workspace.Select(editor.Id);
        sessions.Save(reopened.Workspace, []);
        if (sessions.Load(jobs.Load().Jobs).RecoveredResults.Count != 0)
            throw new Exception("The terminal receipt was repeatedly repaired.");

        // Selection touched the editor after these jobs. Only the actual receipt
        // timestamp and the same run can establish that a job is stale.
        foreach (var replacement in new[]
        {
            running with { UpdatedUtc = done.UpdatedUtc.AddSeconds(1) },
            running with { UpdatedUtc = done.UpdatedUtc },
            running with { StartedUtc = running.StartedUtc.AddSeconds(1) },
            running with { SourcePath = other.SourcePath },
            running with { WorkPath = @"D:\B\work" },
            running with { Engine = HanhuaEngine.Aliyun },
            running with { Status = HanhuaJobStatus.Failed, Message = "已确认失败" }
        })
        {
            var fresh = sessions.Load([replacement]);
            if (fresh.RecoveredResults.Count != 0 || fresh.Workspace.Active.ResultStatus == HanhuaJobStatus.Succeeded)
                throw new Exception("A prior receipt replaced another run, source or authoritative terminal job.");
        }

        var queued = running with { Status = HanhuaJobStatus.Queued };
        var cancelled = queued with { Status = HanhuaJobStatus.Cancelled, Message = "已取消", UpdatedUtc = done.UpdatedUtc };
        workspace.Remember(editor.WithJobReceipt(cancelled));
        sessions.Save(workspace, []);
        var afterCancel = sessions.Load([queued]);
        if (afterCancel.RecoveredResults.Single() != cancelled || afterCancel.UnconfirmedJobs.Count != 0
            || afterCancel.Queue.Count != 0 || afterCancel.Workspace.Active != other)
            throw new Exception("A confirmed cancellation was replayed or reclassified as an unconfirmed submission.");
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
