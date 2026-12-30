using QwenLocalChat.Core;

internal static class HanhuaSessionRegressionTests
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static void RerunOwnership(string root)
    {
        var path = Path.Combine(root, "rerun.json");
        var store = new HanhuaSessionStore(path);
        var old = new HanhuaJob("first-pier", HanhuaKind.Image, HanhuaEngine.LocalQwen, HanhuaPhase.Translate,
            HanhuaJobStatus.Succeeded, @"D:\ref-1\same.png", null, @"D:\ref-1\旧图.png", 1, 1, "第一版北埠",
            null, DateTimeOffset.UnixEpoch, DateTimeOffset.UnixEpoch);
        var latest = old with { Id = "second-pier", Engine = HanhuaEngine.Aliyun, OutputPath = @"D:\ref-2\新图.png",
            Message = "第二版南埠", UpdatedUtc = old.UpdatedUtc.AddMinutes(2) };
        // 1.0.12.16 imports a job under its own ID. A fresh run changes JobId, not the editor ID.
        var editor = new HanhuaSession(old.Id, "same.png", latest.SourcePath, latest.Kind, latest.Engine,
            latest.Id, latest.UpdatedUtc, "港長 = 南埠长\n白鳥 = 天鹅", latest.OutputPath, latest.Status, latest.Message);
        var peer = new HanhuaSession("peer-unsubmitted", "same.png", @"D:\ref-2\same.png", old.Kind, old.Engine,
            null, Glossary: "港長 = 北埠长");
        var saved = new HanhuaSessionWorkspace();
        saved.ReplaceAll([editor, peer], editor.Id);
        store.Save(saved, []);
        var opened = store.Load([latest, old]).Workspace;
        Check(opened.Active.Id == editor.Id && opened.Active.JobId == latest.Id
            && opened.Active.ResultOutputPath == latest.OutputPath && opened.Active.ResultEngine == latest.Engine
            && opened.Active.Glossary == editor.Glossary, "the first run stole the rerun editor or its receipt");
        var recovered = opened.Sessions.Single(s => s.JobId == old.Id);
        Check(recovered.Id != editor.Id && recovered.ResultOutputPath == old.OutputPath && recovered.ResultEngine == old.Engine
            && recovered.Glossary == "" && opened.Sessions.Contains(peer), "old result or independent draft was not restored separately");
        opened.Remember(opened.Active with { Glossary = "港長 = 南埠主任" });
        store.Save(opened, []);
        var reopened = store.Load([old, latest]).Workspace;
        Check(reopened.Sessions.Count == 3 && reopened.Sessions.Contains(recovered) && reopened.Sessions.Contains(peer)
            && reopened.Active.Id == editor.Id && reopened.Active.JobId == latest.Id && reopened.Active.Glossary == "港長 = 南埠主任",
            "reopening a rerun duplicated a result or moved its glossary");

        var queued = latest with { Status = HanhuaJobStatus.Queued, OutputPath = null };
        var waiting = new HanhuaQueuedStart(editor.Id, queued.SourcePath, queued.Kind, queued.Engine, false, "已提交");
        saved.ReplaceAll([editor with { ResultStatus = null, ResultOutputPath = null, ResultMessage = null }], editor.Id);
        store.Save(saved, [waiting]);
        var earlierQueue = old with { Status = HanhuaJobStatus.Queued, OutputPath = null };
        var loaded = store.Load([queued, earlierQueue]);
        Check(loaded.Queue.Single() == waiting && loaded.Workspace.Active.JobId == queued.Id
            && loaded.Workspace.Active.Glossary == editor.Glossary && loaded.UnconfirmedJobs.Single().Id == old.Id
            && loaded.Workspace.Sessions.Single(s => s.JobId == old.Id).ResultStatus == HanhuaJobStatus.Failed,
            "an obsolete job borrowed the rerun's queue entry");

        // Without a saved queue, reconstruct it from the queued job's own editor.
        File.WriteAllText(path, """
            {"version":1,"active_id":"first-pier","sessions":[{"Id":"first-pier","Title":"same.png",
            "SourcePath":"D:\\ref-1\\same.png","Kind":"image","Engine":"aliyun","JobId":"second-pier","Glossary":"南埠长"}]}
            """);
        var legacy = store.Load([latest, earlierQueue]);
        var recoveredQueue = legacy.Queue.Single();
        Check(legacy.Workspace.Active.JobId == latest.Id && recoveredQueue.SessionId != editor.Id
            && recoveredQueue.Glossary == "" && legacy.Workspace.Sessions.Single(s => s.Id == recoveredQueue.SessionId).JobId == old.Id,
            "queue reconstruction took the rerun's ID or glossary");

        saved.ReplaceAll([peer with { Id = old.Id }], old.Id);
        store.Save(saved, []);
        var draft = store.Load([old]).Workspace;
        Check(draft.Active.JobId is null && draft.Active.Glossary == peer.Glossary && draft.Active.ResultStatus is null
            && draft.Sessions.Single(s => s.JobId == old.Id).Id != old.Id, "an independent draft acquired another job's result");
    }

    private static void RecoverQueueHandoff(string root)
    {
        var path = Path.Combine(root, "queue-handoff.json");
        var store = new HanhuaSessionStore(path);
        var job = new HanhuaJob("run-a", HanhuaKind.Image, HanhuaEngine.LocalQwen, HanhuaPhase.Fill,
            HanhuaJobStatus.Interrupted, "A/same.png", "A/work", null, 3, 8, "中断",
            null, DateTimeOffset.UnixEpoch, DateTimeOffset.UnixEpoch.AddMinutes(1));
        var submitted = new HanhuaQueuedStart("editor-a", job.SourcePath, job.Kind, job.Engine, false, "港 = 已提交");
        var edited = new HanhuaSession(submitted.SessionId, "same.png", @"D:\next\same.png", job.Kind,
            HanhuaEngine.Aliyun, job.Id, Glossary: "港 = 甲手改");
        var peer = new HanhuaSession("editor-b", "same.png", @"D:\B\same.png", job.Kind, job.Engine,
            null, Glossary: "港 = 乙保留");
        var saved = new HanhuaSessionWorkspace();
        saved.ReplaceAll([edited, peer], peer.Id);
        foreach (var status in new[] { HanhuaJobStatus.Interrupted, HanhuaJobStatus.Cancelled })
        {
            // The job file advanced, but the session replacement failed before it
            // could remove the queue entry and separate the unsubmitted edit.
            store.Save(saved, [submitted]);
            var settled = job with { Status = status };
            var loaded = store.Load([settled]);
            var work = loaded.Workspace;
            Check(loaded.Queue.Count == 0 && work.Active == peer && work.Sessions.Count == 3,
                "a consumed queue item was replayed, lost its private edit or replaced the active peer");
            var draft = work.Sessions.Single(s => s.IsUnsubmittedDraft);
            Check(draft.JobId is null && draft.ResultStatus is null && draft.SourcePath == edited.SourcePath
                && draft.Engine == edited.Engine && draft.Glossary == edited.Glossary, "queue recovery changed an unsent edit");
            work.Select(edited.Id);
            Check(work.Active.JobId == job.Id && work.Active.SourcePath == job.SourcePath && work.Active.Engine == job.Engine
                && work.Active.Glossary == submitted.Glossary && work.Active.ResultStatus == status,
                "the receipt lost its submitted source, engine or glossary");
            store.Save(work, loaded.Queue);
            var again = store.Load([settled]);
            Check(again.Queue.Count == 0 && again.Workspace.Sessions.Count == 3 && again.Workspace.Sessions.Contains(draft)
                && again.Workspace.Sessions.Contains(peer) && again.Workspace.Active.Id == edited.Id,
                "a second restart duplicated an edit or changed its neighbor");
        }
        saved.ReplaceAll([submitted.SubmittedForm(edited), peer], peer.Id);
        store.Save(saved, [submitted]);
        Check(store.Load([job]).Workspace.Sessions.Count == 2, "an unchanged queue item created a duplicate draft");

        // Legacy sessions without a queue still have independent editable fields.
        saved.ReplaceAll([edited, peer], peer.Id);
        store.Save(saved, []);
        var legacy = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(path))!.AsObject();
        legacy.Remove("queue");
        File.WriteAllText(path, legacy.ToJsonString());
        var waiting = store.Load([job with { Status = HanhuaJobStatus.Queued }]);
        Check(waiting.Queue.Single() == (submitted with { Glossary = edited.Glossary })
            && waiting.Workspace.Sessions.Contains(edited) && waiting.Workspace.Active == peer,
            "migrating a legacy queue overwrote the next form or submitted the wrong source");
    }

    private static void RecoverImageProgress(string root)
    {
        var store = new HanhuaSessionStore(Path.Combine(root, "progress.json"));
        var work = Directory.CreateDirectory(Path.Combine(root, "work-a")).FullName;
        var source = Path.Combine(root, "A", "same.png");
        var otherSource = Path.Combine(root, "B", "same.png");
        var output = Directory.CreateDirectory(Path.Combine(work, "out")).FullName;
        var otherOutput = Directory.CreateDirectory(Path.Combine(root, "work-b", "out")).FullName;
        Directory.CreateDirectory(Path.GetDirectoryName(source)!);
        Directory.CreateDirectory(Path.GetDirectoryName(otherSource)!);
        File.WriteAllText(source, "甲原件");
        File.WriteAllText(otherSource, "乙原件");
        File.WriteAllText(Path.Combine(output, "same.png"), "甲成品");
        File.WriteAllText(Path.Combine(otherOutput, "same.png"), "乙成品");
        File.WriteAllText(Path.Combine(work, "translations.json"), "{}");
        var ended = new HanhuaJob("image-a", HanhuaKind.Image, HanhuaEngine.LocalQwen, HanhuaPhase.Typeset,
            HanhuaJobStatus.Succeeded, source, work, output, 8, 8, "甲完成", null,
            DateTimeOffset.UnixEpoch, DateTimeOffset.UnixEpoch.AddMinutes(5));
        var otherJob = ended with { Id = "image-b", SourcePath = otherSource, WorkPath = null,
            Engine = HanhuaEngine.Aliyun, OutputPath = otherOutput, Message = "乙完成", Done = 2, Total = 2 };
        var peer = HanhuaSessionWorkspace.FromJob(otherJob) with { Id = "editor-b", Glossary = "港 = 乙保留" };
        var editor = HanhuaSessionWorkspace.FromJob(ended) with
        {
            Id = "editor-a", Engine = HanhuaEngine.Aliyun, Glossary = "港 = 甲手改"
        };
        var saved = new HanhuaSessionWorkspace();
        saved.ReplaceAll([editor, peer], peer.Id);
        store.Save(saved, []);
        var pruned = store.Load([otherJob]).Workspace;
        Check(pruned.Active == peer && HanhuaImageFiles.FindResult(pruned.Active.SourcePath,
            pruned.Active.ResultOutputPath) is { } otherFile && File.ReadAllText(otherFile) == "乙成品",
            "recovering an older image changed the active peer");
        pruned.Select(editor.Id);
        var result = HanhuaSessionWorkspace.RestoredResult(pruned.Active)
            ?? throw new InvalidOperationException("a pruned image lost its receipt");
        Check(result == ended && HanhuaCatchUp.CanCatchUp(result)
            && HanhuaImageFiles.FindResult(result.SourcePath, result.OutputPath) is { } image && File.ReadAllText(image) == "甲成品",
            "the pruned image lost its working directory, counters, phase or actual job times");
        Check(HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(ended.Kind, source, result, [otherJob])
            && !HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(ended.Kind, peer.SourcePath, result, [otherJob]),
            "a pruned translation skipped the continue choice or offered it on a same-name peer");
        store.Save(pruned, []);
        var interrupted = ended with { Phase = HanhuaPhase.Fill, Status = HanhuaJobStatus.Interrupted,
            Done = 3, Total = 10, Message = "后续任务中断", OutputPath = null, UpdatedUtc = ended.UpdatedUtc.AddMinutes(1) };
        var recent = store.Load([interrupted]).Workspace;
        store.Save(recent, []);
        var again = store.Load([]).Workspace;
        Check(again.Active.Engine == editor.Engine && again.Active.Glossary == editor.Glossary
            && again.Sessions.Contains(peer) && HanhuaSessionWorkspace.RestoredResult(again.Active) == interrupted,
            "a restarted editor changed its draft or would resume in the wrong phase or work folder");

        var next = new HanhuaQueuedStart(editor.Id, source, editor.Kind, editor.Engine, false, editor.Glossary);
        var (resume, parked) = next.PrepareQueue(interrupted);
        Check(parked.Id == interrupted.Id && parked.Status == HanhuaJobStatus.Queued && parked.Engine == editor.Engine
            && parked is { Phase: HanhuaPhase.Fill, Done: 3, Total: 10 } && parked.WorkPath == work,
            "queueing an interrupted image started a new OCR job");
        again.Remember(again.Active.WithJobReceipt(parked));
        store.Save(again, [resume]);
        var reopened = store.Load([parked]);
        var submitted = reopened.Queue.Single();
        Check(submitted.ResumesImage(parked) && !submitted.ResumesImage(parked with { Id = "other" })
            && !submitted.ResumesImage(parked with { SourcePath = peer.SourcePath }),
            "a queued continuation lost the exact image checkpoint or borrowed a same-name job");
        var older = ended with { Id = "older-translation" };
        Check(!HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(editor.Kind, source, parked, [parked, older], submitted)
            && HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(editor.Kind, source, parked, [parked, older], next),
            "a previous translation displaced the queued resume or suppressed the normal fresh-start choice");
        var (updated, retained) = (next with { Glossary = "港 = 调整" }).PrepareQueue(parked, submitted);
        Check(updated.ResumesImage(retained) && retained.WorkPath == work && retained.Done == 3,
            "a glossary update silently discarded the queue's resume point");
        var (changed, reset) = (next with { SourcePath = peer.SourcePath }).PrepareQueue(parked, submitted);
        Check(!changed.ResumesImage(reset) && reset.WorkPath is null && reset.Phase == HanhuaPhase.Ocr && reset.Done == 0,
            "a replacement source inherited the wrong image workspace");
        var (fresh, restart) = next.PrepareQueue(parked, submitted, startFresh: true);
        Check(!fresh.ResumesImage(restart) && restart.WorkPath is null && restart.Phase == HanhuaPhase.Ocr,
            "explicit start fresh retained an interrupted job's working files");

        // Queueing a catch-up assigns a fresh job ID and clears the editor's
        // old result. A pruned original can no longer be found by ID alone.
        var pending = ended with { Id = "waiting-a", Status = HanhuaJobStatus.Queued, Engine = editor.Engine,
            WorkPath = null, OutputPath = null, Done = 0, Total = 0 };
        var request = new HanhuaQueuedStart(editor.Id, source, editor.Kind, editor.Engine, true, editor.Glossary, ended.Id)
            { CatchUpWorkPath = result.WorkPath };
        pruned.Remember(pruned.Active.WithJobReceipt(pending));
        store.Save(pruned, [request]);
        var waiting = store.Load([pending]);
        var item = waiting.Queue.Single();
        var target = HanhuaCatchUp.QueuedImageTarget(item, pending)
            ?? throw new InvalidOperationException("the waiting image lost its confirmed target");
        Check(waiting.Workspace.Active.ResultProgress is null && waiting.Workspace.Active.ResultStatus is null
            && waiting.Workspace.Sessions.Contains(peer) && item == request
            && target == (pending with { Id = ended.Id, WorkPath = work }),
            "the queued catch-up lost its confirmed workspace or kept a stale receipt");
        var edit = next with { CatchUp = true, Glossary = "港 = 新稿", CatchUpJobId = target.Id, CatchUpWorkPath = target.WorkPath };
        var (resubmitted, stillPending) = edit.PrepareQueue(pending, item);
        Check(HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(editor.Kind, source, pending, [pending], item)
            && !item.IsImageCatchUpFor(peer.Kind, peer.SourcePath)
            && !item.IsImageCatchUpFor(HanhuaKind.Game, source) && resubmitted.CatchUpJobId == ended.Id
            && stillPending.Id == pending.Id && HanhuaCatchUp.QueuedImageTarget(resubmitted, stillPending)?.WorkPath == work,
            "updating a catch-up replaced the chosen original with its own pending ID");
        Check(HanhuaCatchUp.QueuedImageTarget(item, pending with { SourcePath = peer.SourcePath }) is null
            && HanhuaCatchUp.QueuedImageTarget(item with { CatchUp = false }, pending) is null,
            "another source or a fresh submission inherited a previous work folder");
        File.Delete(Path.Combine(work, "translations.json"));
        Check(!HanhuaCatchUp.ShouldPromptInsteadOfFreshStart(ended.Kind, source, result, [])
            && HanhuaCatchUp.QueuedImageTarget(item, pending) is null,
            "a missing translation table was treated as recoverable");
        Check(File.ReadAllText(source) == "甲原件" && File.ReadAllText(otherSource) == "乙原件"
            && File.ReadAllText(Path.Combine(otherOutput, "same.png")) == "乙成品",
            "queue recovery modified a source file or peer output");
    }

    // Register this one method from Program.cs; keeping it isolated lets the
    // desktop acceptance runner exercise the UI separately.
    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-session-regression-");
        try
        {
            RerunOwnership(root.FullName);
            RecoverQueueHandoff(root.FullName);
            RecoverImageProgress(root.FullName);
            var store = new HanhuaSessionStore(Path.Combine(root.FullName, "hanhua-sessions.json"));
            var job = new HanhuaJob(
                "older-result", HanhuaKind.Game, HanhuaEngine.Aliyun, HanhuaPhase.Inject,
                HanhuaJobStatus.Succeeded, @"D:\fixtures\old-game", null, @"D:\fixtures\old-game\Chinese",
                4, 4, "已完成并写入结果。", null, DateTimeOffset.UnixEpoch, DateTimeOffset.UtcNow);
            var workspace = HanhuaSessionWorkspace.FromJobs([job]);
            var active = workspace.Active;
            store.Save(workspace, []);

            // Simulate the bounded job store dropping this completed job while
            // the session document itself remains available after restart.
            var reloaded = store.Load([]);
            var old = reloaded.Workspace.Sessions.Single(session => session.Id == active.Id);
            var restored = HanhuaSessionWorkspace.RestoredResult(old);
            Check(restored is { Status: HanhuaJobStatus.Succeeded }, "old terminal task must retain its result state");
            Check(restored!.OutputPath == job.OutputPath, "old terminal task must retain its output path");
            Check(restored.Message == job.Message, "old terminal task must retain its receipt text");

            // A job still present in the authoritative job store refreshes the
            // result receipt without erasing the per-session glossary draft.
            reloaded.Workspace.Remember(old with { Glossary = "Alice = 爱丽丝" });
            store.Save(reloaded.Workspace, []);
            var changed = job with { Status = HanhuaJobStatus.Failed, OutputPath = null, Message = "脚本退出。" };
            var merged = store.Load([changed]).Workspace.Active;
            Check(merged.Glossary == "Alice = 爱丽丝", "job refresh must not erase glossary draft");
            Check(merged.ResultStatus == HanhuaJobStatus.Failed && merged.ResultMessage == "脚本退出。",
                "present job must refresh the saved terminal receipt");

            // A submitted job owns its receipt. The draft controls the next run, even when
            // its engine changed later and its session id differs from the interrupted job.
            foreach (var savedEngine in new[] { HanhuaEngine.LocalQwen, HanhuaEngine.Aliyun })
            {
                var nextEngine = savedEngine == HanhuaEngine.LocalQwen ? HanhuaEngine.Aliyun : HanhuaEngine.LocalQwen;
                var interrupted = job with { Engine = savedEngine, Status = HanhuaJobStatus.Interrupted, Message = "Stopped" };
                var editStore = new HanhuaSessionStore(Path.Combine(root.FullName, $"editor-{savedEngine}.json"));
                var fromJob = editStore.Load([interrupted], nextEngine).Workspace;
                Check(fromJob.Active.Engine == savedEngine, "without a draft the job supplies its own engine");
                var edit = fromJob.Active with
                {
                    Id = "different-session", Engine = nextEngine, ResultMessage = "stale",
                    SourcePath = @"D:\fixtures\new-folder", Kind = HanhuaKind.Image, Title = "new-folder"
                };
                fromJob.ReplaceAll([edit], edit.Id);
                editStore.Save(fromJob, []);
                var reopened = editStore.Load([interrupted], savedEngine).Workspace;
                Check(reopened.Active.Engine == nextEngine, "a previous job must not replace a saved editor engine");
                Check(reopened.Active.SourcePath == edit.SourcePath && reopened.Active.Kind == edit.Kind
                    && reopened.Active.Title == edit.Title, "a new directory and kind must not be replaced by a prior receipt");
                Check(reopened.Active.ResultMessage == interrupted.Message, "a previous job still provides its current receipt");
                Check(HanhuaSessionWorkspace.RestoredResult(reopened.Active)?.Engine == savedEngine,
                    "the previous receipt must retain the submitted engine");
                editStore.Save(reopened, []);
                var aged = editStore.Load([], savedEngine).Workspace.Active;
                Check(aged.Engine == nextEngine && HanhuaSessionWorkspace.RestoredResult(aged)?.Engine == savedEngine,
                    "after the job ages out the next engine and the previous receipt must still be independent");
                var receipt = HanhuaSessionWorkspace.RestoredResult(aged)!;
                Check(receipt.SourcePath == job.SourcePath && receipt.Kind == job.Kind,
                    "the old result must not be attributed to the newly selected input");
                var compatible = aged with { ResultEngine = null, ResultSourcePath = null, ResultKind = null };
                var previousFormat = HanhuaSessionWorkspace.RestoredResult(compatible)!;
                Check(previousFormat.Engine == compatible.Engine && previousFormat.Kind == compatible.Kind
                    && previousFormat.SourcePath == compatible.SourcePath, "legacy receipts must fall back to existing fields");
            }

            // Version-1 session files did not contain any result receipt fields.
            // They must still deserialize as ordinary editable task drafts.
            var legacyPath = Path.Combine(root.FullName, "legacy-hanhua-sessions.json");
            File.WriteAllText(legacyPath, """
                {"version":1,"active_id":"legacy","sessions":[{"id":"legacy","title":"旧任务","sourcePath":"D:\\old","kind":"game","engine":"localQwen","jobId":"old-job","updatedAt":"2026-12-07T00:00:00+08:00"}],"queue":[]}
                """);
            var legacy = new HanhuaSessionStore(legacyPath).Load([]).Workspace.Active;
            Check(legacy.Id == "legacy" && legacy.ResultStatus is null && legacy.ResultOutputPath is null,
                "old session documents must load without synthetic terminal receipts");

            var queue = new SessionJobQueue<HanhuaQueuedStart>(entry => entry.SessionId);
            var first = new HanhuaQueuedStart("b", @"D:\fixtures\before", HanhuaKind.Game, HanhuaEngine.LocalQwen, false, "old");
            var update = first with { SourcePath = @"D:\fixtures\after", Engine = HanhuaEngine.Aliyun, Glossary = "new" };
            var later = new HanhuaQueuedStart("c", @"D:\fixtures\later", HanhuaKind.Image, HanhuaEngine.Aliyun, false);
            Check(queue.Enqueue(first) == 1 && queue.Enqueue(later) == 2, "queue must establish FIFO order");
            Check(queue.Enqueue(update) == 1, "resubmitting B must retain B's position");
            Check(queue.Items[0] == update && queue.Items[1] == later, "queue update must replace payload without moving later work");
            Check(queue.Remove("b") && queue.Dequeue() == later, "cancelling B must not cancel or reorder C");

            // A later form edit is not a queue update, even across a restart.
            var submitted = job with { Status = HanhuaJobStatus.Queued, Engine = HanhuaEngine.LocalQwen, OutputPath = null };
            var queued = HanhuaSessionWorkspace.FromJobs([submitted]);
            var entry = new HanhuaQueuedStart(queued.Active.Id, submitted.SourcePath, submitted.Kind, submitted.Engine, false, "");
            queued.Remember(queued.Active with
            {
                SourcePath = @"D:\fixtures\lettering", Kind = HanhuaKind.Image,
                Engine = HanhuaEngine.Aliyun, Glossary = "Alice = 艾丽丝"
            });
            store.Save(queued, [entry]);
            var waiting = store.Load([submitted]);
            Check(waiting.Workspace.Active is { SourcePath: @"D:\fixtures\lettering", Kind: HanhuaKind.Image,
                Engine: HanhuaEngine.Aliyun, Glossary: "Alice = 艾丽丝" }, "restart lost unsubmitted folder, kind, engine or glossary");
            Check(waiting.Queue.Single() == entry, "an edit leaked into the saved queue");
            store.Save(queued, [entry with { Glossary = null }]);
            var legacyQueue = store.Load([submitted]);
            Check(legacyQueue.Queue.Single().Glossary == "Alice = 艾丽丝", "freeze a legacy queue glossary when loading it");
            store.Save(queued, [entry]);
            Check(store.Load([job]).Queue.Count == 0, "a completed job must never be replayed from a stale queue entry");
            store.Save(queued, []);
            Check(store.Load([submitted]).Queue.Count == 0, "an orphaned queued job must not silently run after restart");
        }
        finally
        {
            root.Delete(recursive: true);
        }
    }
}
