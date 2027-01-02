using System.Text.Json;
using QwenLocalChat.Core;

internal static class HanhuaApiGuardTests
{
    public static void DisplayLocation()
    {
        static string Where(string text, bool english = false)
        {
            using var data = JsonDocument.Parse(text);
            return TranslationReviewLocation.Describe(data.RootElement, english);
        }
        var eventLocation = """{"file":"Map001.json","kind":"message","owner":"event:7:page:0","index":12,"speaker":"空","before":["更早","等我"],"following":["快走"],"after":[],"secret":"杂项"}""";
        Check(Where(eventLocation) == "事件 7 · 第 1 页 · 第 13 项 · 空\n上句　等我\n下句　快走",
            "Review should identify the actual speaker and adjacent lines.");
        Check(Where("""[{"file":"main.ks","line":22}]""", true) == "Line 22", "Tyrano line numbers already start at one.");
        Check(Where("""{"index":0}""", true) == "Entry 1", "Wrong first glossary position.");
        Check(Where("""[{"line":1},{"line":5}]""") == "同文共 2 处", "Multiple locations shown as one.");
        Check(Where("""{"box":[1,2,30,40],"page":"opaque"}""") == "气泡 1, 2, 30, 40", "Review exposed a blob id.");
        Check(Where("""{"index":"one","before":{},"file":"x"}""") == "", "Unknown metadata must not leak raw JSON.");
        using var shared = JsonDocument.Parse("""
            {"location":[{"speaker":"船长","file":"Map1","line":5},{"speaker":"车长","file":"Map2","line":6}],
            "location_values":["准备登船。",""], "manual_target":1}
            """);
        var body = TranslationReviewLocation.ForEntry(shared.RootElement, false);
        Check(body.Contains("船长") && body.Contains("准备登船。") && body.Contains("车长") && body.Contains("本次只补第 2 处")
            && body.Contains("Map2") && !body.Contains("manual_target"), "The target of a location edit is ambiguous.");
        Check(TranslationReviewLocation.ForEntry(shared.RootElement, true).Contains("Only fill location 2"),
            "The English confirmation no longer says which speaker will change.");
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    public static void EditShelved()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-edit-");
        try
        {
            var store = new HanhuaSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var workspace = HanhuaSessionWorkspace.FromJobs([]);
            foreach (var key in new[] { "c", "d" })
            {
                var form = workspace.Active;
                workspace.Restore(form with { Title = "港", Glossary = "港 = " + key });
                Check(workspace.ShelveActive(form.Id, key == "d", () => true), "could not shelve draft");
            }
            store.Save(workspace, []);
            var copy = workspace.CopyForEdit();
            copy.Remember(copy.Active with { ApiScopeId = new string('a', 32), Engine = HanhuaEngine.Aliyun });
            Check(copy.Active.Id == workspace.Active.Id && workspace.Active.ApiScopeId == null
                && copy.Shelved.SequenceEqual(workspace.Shelved), "selection modified a live draft or dropped an entry");
            var discarded = copy.CopyForEdit();
            Check(discarded.RestoreShelved(discarded.Shelved[0].Session.Id, () => true)
                && copy.Shelved.Count == 2 && workspace.Shelved.Count == 2, "discarding edits cannot restore a hidden draft");
            store.Save(copy, []);
            var reopened = store.Load([]).Workspace;
            Check(reopened.Active.ApiScopeId == copy.Active.ApiScopeId && reopened.Shelved.SequenceEqual(workspace.Shelved),
                "committing an API selection changed archived drafts or the bin");
            var next = reopened.CopyForEdit();
            next.CreateContinuation(next.Active.Id);
            next.NewSession(HanhuaEngine.LocalQwen, HanhuaKind.Image);
            store.Save(next, []);
            Check(store.Load([]).Workspace.Shelved.SequenceEqual(workspace.Shelved), "continuation or transfer dropped a draft");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void CatchUp()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-queue-");
        try
        {
            var source = Path.Combine(root.FullName, "page.png");
            File.WriteAllText(source, "original");
            var work = root.CreateSubdirectory("checkpoint").FullName;
            File.WriteAllText(Path.Combine(work, "translations.json"), """{"ending":"","title":"手改"}""");
            var now = DateTimeOffset.UtcNow;
            var previous = new HanhuaJob("112233445566", HanhuaKind.Image, HanhuaEngine.Aliyun,
                HanhuaPhase.Fill, HanhuaJobStatus.Failed, source, work, null, 0, 1, null, "timeout", now, now)
                { ApiScopeId = new string('a', 32), ApiPolicy = new(1, "", []) };
            var submit = new HanhuaQueuedStart("own-session", source, previous.Kind, previous.Engine, true, "", previous.Id)
                { CatchUpWorkPath = work, ApiScopeId = previous.ApiScopeId, ApiPolicy = previous.ApiPolicy };
            var (request, pending) = submit.PrepareQueue(previous);
            Check(pending.Id == previous.Id && pending.WorkPath == work && pending.ApiScopeId == previous.ApiScopeId,
                "queue lost the 1/1 ledger or the workspace containing the unknown entry");
            var (update, parked) = (submit with { Glossary = "ending = 结局" }).PrepareQueue(pending, request);
            var store = new HanhuaSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var editor = new HanhuaSession(submit.SessionId, "a", source, previous.Kind, previous.Engine, previous.Id)
                { ApiScopeId = previous.ApiScopeId };
            var workspace = new HanhuaSessionWorkspace();
            workspace.ReplaceAll([editor.WithJobReceipt(parked)], editor.Id);
            store.Save(workspace, [update]);
            var restored = store.Load([parked]);
            var entry = restored.Queue.Single();
            var target = HanhuaCatchUp.QueuedImageTarget(entry, parked);
            Check(entry.ApiPolicy?.Limit == 1 && entry.ApiScopeId == previous.ApiScopeId
                && restored.Workspace.Active.JobId == previous.Id && parked.Id == previous.Id
                && target?.Id == previous.Id && target.WorkPath == work, "queue update or reopen reset the budget");
            Check(HanhuaCatchUp.ExecutionId(previous, previous.ApiScopeId, previous.Id, null) == previous.Id
                && HanhuaCatchUp.ExecutionId(target!, entry.ApiScopeId, parked.Id, entry) == previous.Id
                && HanhuaCatchUp.ExecutionId(target!, entry.ApiScopeId, "001122334455", entry) is null,
                "a pending ID replaced the approved ledger at worker admission");
            Check(HanhuaCatchUp.QueuedImageTarget(entry, parked with { ApiScopeId = new string('b', 32) }) is null
                && HanhuaCatchUp.QueuedImageTarget(entry, parked with { Id = "001122334455" }) is null
                && HanhuaCatchUp.QueuedImageTarget(entry, parked with { WorkPath = root.FullName }) is null
                && HanhuaCatchUp.QueuedImageTarget(entry, parked with { SourcePath = source + ".other" }) is null,
                "a different service, workspace or source could borrow a confirmation");
            var (fresh, clean) = (submit with { CatchUp = false, CatchUpJobId = null, CatchUpWorkPath = null })
                .PrepareQueue(parked, entry, startFresh: true);
            Check(clean.Id != previous.Id && clean.WorkPath is null && fresh.ResumeJobId is null,
                "fresh queue replacement reused a billed job");
            var (_, local) = (submit with { Engine = HanhuaEngine.LocalQwen, ApiScopeId = null, ApiPolicy = null })
                .PrepareQueue(previous);
            Check(local.Id != previous.Id && local.ApiScopeId is null && local.ApiPolicy is null, "local draft inherited a cloud job");
            var localTarget = previous with { ApiScopeId = null, Engine = HanhuaEngine.LocalQwen, ApiPolicy = null };
            Check(HanhuaCatchUp.ExecutionId(localTarget, null, previous.Id, null) == previous.Id
                && HanhuaCatchUp.ExecutionId(localTarget, null, local.Id, submit with { ApiScopeId = null }) == local.Id,
                "a local catch-up lost its existing ID behavior");
            Check(File.ReadAllText(source) == "original" && File.ReadAllText(Path.Combine(work, "translations.json"))
                == """{"ending":"","title":"手改"}""", "queueing modified the original or a manual edit");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void ProcessEnvironment()
    {
        string[] names = [HanhuaCommand.ApiScopeEnv, HanhuaCommand.CloudConfigEnv, "HANHUA_API_BATCH", "HANHUA_UNITY_ENGINE"];
        var old = names.ToDictionary(name => name, name => Environment.GetEnvironmentVariable(name));
        try
        {
            foreach (var name in names) Environment.SetEnvironmentVariable(name, "inherited");
            var launch = new HanhuaLaunch("fixture", [], ".", new Dictionary<string, string>());
            var local = HanhuaProcessHost.CreateStartInfo(launch);
            Check(!names.Any(local.Environment.ContainsKey), "local worker inherited a prior cloud connection or budget");
            var approved = HanhuaProcessHost.CreateStartInfo(launch with { Environment = names.ToDictionary(k => k, _ => "current") });
            Check(names.All(k => approved.Environment[k] == "current"), "the approved selection was removed");
        }
        finally { foreach (var (key, value) in old) Environment.SetEnvironmentVariable(key, value); }
    }

    public static void Batch()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-review-");
        try
        {
            const string session = "own-session", job = "112233445566", other = "123456789abc";
            var scope = new string('a', 32);
            var path = Path.Combine(root.FullName, job + ".json");
            var receipt = Path.ChangeExtension(path, ".review");
            string Ledger(string id, int sent, int received, int saved, int unknown) => JsonSerializer.Serialize(new
                { version = 1, job_id = id, session_id = session, scope_id = scope, limit = 10, sent, received, saved, unknown });
            bool Blocked(string? continuing = null, string? selected = null) =>
                HanhuaApiBatch.HasUnsettled(root.FullName, session, job, continuing, selected ?? scope);
            var original = Ledger(job, 1, 0, 0, 1);
            File.WriteAllText(path, original);
            var owner = new HanhuaSession(session, "A", root.FullName, HanhuaKind.Image,
                HanhuaEngine.LocalQwen, job, ResultStatus: HanhuaJobStatus.Failed)
                { ApiScopeId = new string('c', 32), ResultApiScopeId = scope };
            var matched = HanhuaApiBatch.ForReceipt(root.FullName, owner);
            var image = HanhuaSessionWorkspace.RestoredResult(owner)!;
            var game = image with { Kind = HanhuaKind.Game };
            foreach (var draftScope in new[] { owner.ApiScopeId, null, scope })
                Check(HanhuaApiBatch.ReviewTarget(root.FullName, session, image, draftScope, null) == (job, scope)
                    && HanhuaApiBatch.ReviewTarget(root.FullName, session, game, draftScope, null) == (job, scope),
                    "changing an editor redirected an original batch");
            Check(HanhuaApiBatch.ReviewTarget(root.FullName, session, image with { HistoryOnly=true }, scope, null) == null
                && HanhuaApiBatch.ReviewTarget(root.FullName, session, image with { ApiScopeId=null }, scope, null) == null,
                "an imported or unbilled receipt borrowed a draft connection");
            Check(matched is { Sent: 1, Saved: 0, Unknown: 1, Unsettled: true }, "match result, not next connection");
            foreach (var foreign in new[] { owner with { Id = "peer" }, owner with { JobId = "../" + job },
                         owner with { ResultApiScopeId = new string('b', 32) }, owner with { ResultStatus = null } })
                Check(HanhuaApiBatch.ForReceipt(root.FullName, foreign) == null, "unrelated receipt exposed");
            File.WriteAllText(path, "{");
            Check(HanhuaApiBatch.ForReceipt(root.FullName, owner) == null, "invalid receipt guessed as zero");
            File.WriteAllText(path, original);
            Check(Blocked() && !Blocked(job) && Blocked(job, new string('b', 32)), "fresh, same-job and switched service guards");
            Check(!HanhuaApiBatch.HasUnsettled(root.FullName, "peer", null, null, scope), "a peer draft was blocked");
            File.WriteAllText(receipt, "{");
            Check(Blocked(), "interrupted review write released an unknown");
            string Reviewed(string id, string owner, string service) => JsonSerializer.Serialize(new
                { version = 1, job_id = id, session_id = owner, scope_id = service, sent = 1, unknown = 1 });
            foreach (var wrong in new[] { Reviewed(other, session, scope), Reviewed(job, "peer", scope),
                                           Reviewed(job, session, new string('b', 32)) })
            {
                File.WriteAllText(receipt, wrong);
                Check(Blocked(), "a mismatched review released this job");
            }
            File.WriteAllText(receipt, Reviewed(job, session, scope));
            Check(!Blocked() && File.ReadAllText(path) == original, "manual settlement reset the ledger or the draft stayed blocked");
            File.WriteAllText(path, Ledger(job, 2, 0, 0, 2));
            Check(Blocked(), "a stale review released a new unknown");
            File.WriteAllText(path, Ledger(job, 2, 1, 0, 1));
            Check(Blocked() && Blocked(job), "an unsaved reply was ignored during a fresh start or resume");
            File.WriteAllText(path, Ledger(job, 2, 1, 1, 1));
            Check(!Blocked(), "saving later work re-opened the old hold");
            File.WriteAllText(Path.Combine(root.FullName, other + ".json"), Ledger(other, 1, 0, 0, 1));
            Check(Blocked() && Blocked(job), "one review released another unfinished job");
            var work = root.CreateSubdirectory("work");
            var stage = work.CreateSubdirectory("重译检查");
            string ReviewId(string owner, string selected) =>
                HanhuaApiBatch.ReviewJob(root.FullName, owner, selected, job, work.FullName);
            Check(ReviewId(session, scope) == job, "an unrelated batch was mistaken for this game's selection");
            File.WriteAllText(Path.Combine(stage.FullName, $".api-positions-{other}-abcdef0123456789.json"), "{}");
            Check(HanhuaApiBatch.ReviewTarget(root.FullName, session, game with { ApiScopeId=owner.ApiScopeId },
                scope, work.FullName) == (other, scope), "an independent failed retry was hidden by a previous service");
            Check(ReviewId(session, scope) == other && ReviewId("peer", scope) == job
                && ReviewId(session, new string('b', 32)) == job, "review lost the pending selection or borrowed one");
            File.WriteAllText(Path.ChangeExtension(Path.Combine(root.FullName, other + ".json"), ".review"),
                Reviewed(other, session, scope));
            Check(ReviewId(session, scope) == job && !Blocked(), "reviewing the last selection did not restore the main job");
            File.WriteAllText(Path.Combine(root.FullName, other + ".json"), Ledger(other, 1, 0, 1, 0));
            Check(Blocked() && !HanhuaApiBatch.HasUnsettled(root.FullName, "peer", null, null, scope),
                "a corrupt job belonging to this draft was ignored or blocked its peer");
            File.WriteAllText(path, Ledger(job, 7, 6, 6, 0));
            var rejected = HanhuaApiBatch.Read(path, session);
            Check(rejected is { Rejected: 1, Received: 6, Saved: 6, Unknown: 0, Limit: 10, Sent: 7 },
                "the rejected request was not counted separately");
            File.WriteAllText(Path.Combine(root.FullName, other + ".json"), Ledger(other, 1, 1, 1, 0));
            // A received reply that missed the table write is not an unknown request.
            // Keep counters cumulative. A v1 review cannot close this gap.
            var held = Ledger(job, 7, 7, 6, 0);
            File.WriteAllText(path, held);
            string Repair(int received=7, int saved=6, int missing=1, int count=20, string? otherJob=null,
                string? ownerId=null, string? peerId=null, string? digest=null, int through=7, int lost=0, int version=2, int pending=0)
                => JsonSerializer.Serialize(new
                {
                    version, pending_unknown_items = pending, job_id = otherJob ?? job, session_id = ownerId ?? session,
                    scope_id = peerId ?? scope, sent = through, received, saved, unknown = lost,
                    resolved_unsaved = missing, manual_items = count, proof = digest ?? new string('c',64)
                });
            foreach (var incomplete in new[] { Reviewed(job, session, scope), Repair(saved:7), Repair(missing:2),
                Repair(otherJob:other), Repair(ownerId:"peer"), Repair(peerId:new string('b',32)),
                Repair(count:0), Repair(digest:"none"), Repair(through:6), Repair(through:8),
                Repair(received:6,saved:5), Repair(lost:1) })
            {
                File.WriteAllText(receipt, incomplete);
                Check(Blocked() && Blocked(job), "A mismatched receipt released an unsaved reply.");
            }
            File.WriteAllText(receipt, Repair());
            Check(!Blocked(job) && File.ReadAllText(path) == held, "Confirmed work remained blocked or lost its original count.");
            File.WriteAllText(path, Ledger(job, 8, 7, 6, 1));
            Check(Blocked() && !Blocked(job) && Blocked(other) && Blocked(job, new string('e',32)),
                "A later unknown crossed the original job or prevented a bounded continuation.");
            File.WriteAllText(receipt, Repair(through:8, lost:1, version:3, pending:20));
            Check(Blocked() && !Blocked(job) && Blocked(other) && Blocked(job, new string('e',32))
                && HanhuaApiBatch.Read(path,session) is { ConfirmedTranslations:20, Reviewed:false, PendingSave:false },
                "An earlier unknown cannot release another job or prevent sending untouched rows.");
            File.WriteAllText(receipt, Repair(through:8, lost:1, version:3, pending:0));
            Check(Blocked(job), "An incomplete partial receipt was treated as a complete review.");
            File.WriteAllText(receipt, Repair());
            File.WriteAllText(path, Ledger(job, 9, 8, 6, 1));
            Check(Blocked(job), "A new missed save borrowed the previous reconciliation.");
            File.WriteAllText(path, Ledger(job, 10, 10, 9, 0));
            Check(!Blocked() && HanhuaApiBatch.Read(path,session) is { Received:10, Saved:9, Unknown:0, Reviewed:true },
                "Later successful saves invalidated the completed reconciliation.");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void Approval()
    {
        var root = Directory.CreateTempSubdirectory("hanhua-approval-");
        try
        {
            const string session = "draft-A", job = "aabbccddeeff";
            var scope = new string('b', 32);
            var folder = Path.Combine(root.FullName, "hanhua-api-batches");
            var legacy = Path.Combine(root.FullName, "legacy.json");
            const string old = """{"baseUrl":"https://example.invalid/v1","apiKey":"dummy-only","model":"qwen-mt"}""";
            File.WriteAllText(legacy, old);
            var original = LocalChatSettings.SafeDefaults with { HanhuaPackRoot = root.FullName,
                HanhuaCloudConfig = legacy, HanhuaPythonExe = Path.Combine(root.FullName, "fake.exe") };
            var settings = original with { HanhuaCloudConfig = Path.Combine(root.FullName, "hanhua-api.bin"),
                HanhuaApiScope = scope, HanhuaApiPack = root.FullName };
            var policy = new HanhuaApiPolicy(1, "story", [new("选段", "chosen")]);
            const HanhuaEngine cloud = HanhuaEngine.Aliyun;
            var local = HanhuaCommand.ImageFill(original, HanhuaEngine.LocalQwen, root.FullName);
            Check(!local.Environment.ContainsKey(HanhuaCommand.ApiScopeEnv)
                && !local.Environment.ContainsKey(HanhuaCommand.CloudConfigEnv), "local inherited a provider");
            Check(HanhuaApiBatch.Configuration(HanhuaCommand.ImageFill(original, cloud, root.FullName),
                folder, job, session, null, policy) is null, "old cloud JSON bypassed the selection");
            foreach (var launch in new[]
            {
                HanhuaCommand.Game(settings, cloud, root.FullName),
                HanhuaCommand.ImageFill(settings, cloud, root.FullName),
                HanhuaCommand.ImageFillCatchUp(settings, cloud, root.FullName),
                HanhuaCommand.UnityPlay(settings, cloud, root.FullName),
                HanhuaCommand.ReviewGame(settings, cloud, root.FullName, null, null, "")
            })
            {
                Check(HanhuaApiBatch.Configuration(launch, folder, job, session, null, policy) is null
                    && HanhuaApiBatch.Configuration(launch, folder, job, session, scope, null) is null
                    && HanhuaApiBatch.Configuration(launch, folder, job, session, new string('c', 32), policy) is null
                    && HanhuaApiBatch.Configuration(launch, folder, job, session, scope, policy with { Limit = 0 }) is null,
                    "missing, cancelled or changed approval was allowed");
                var config = HanhuaApiBatch.Configuration(launch, folder, job, session, scope, policy)
                    ?? throw new InvalidOperationException("approved cloud worker rejected");
                var info = HanhuaProcessHost.CreateStartInfo(launch);
                using var data = JsonDocument.Parse(config);
                var row = data.RootElement;
                Check(row.GetProperty("limit").GetInt32() == 1 && row.GetProperty("scope_id").GetString() == scope
                    && row.GetProperty("session_id").GetString() == session && row.GetProperty("job_id").GetString() == job
                    && info.Environment[HanhuaCommand.CloudConfigEnv] == settings.HanhuaCloudConfig
                    && !row.GetRawText().Contains("dummy-only"), "wrong approval at the worker boundary");
            }
            Check(!Directory.Exists(folder) && File.ReadAllText(legacy) == old, "approval consumed a request or rewrote settings");
        }
        finally { root.Delete(recursive: true); }
    }
}
