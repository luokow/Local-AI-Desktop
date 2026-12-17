using QwenLocalChat.Core;

internal static class HanhuaSessionRegressionTests
{
    // Register this one method from Program.cs; keeping it isolated lets the
    // desktop acceptance runner exercise the UI separately.
    public static void Run()
    {
        static void Check(bool condition, string message)
        {
            if (!condition) throw new InvalidOperationException(message);
        }

        var root = Directory.CreateTempSubdirectory("hanhua-session-regression-");
        try
        {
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
