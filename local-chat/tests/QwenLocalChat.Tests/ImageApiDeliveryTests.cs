using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ImageApiDeliveryTests
{
    private const string Png = "iVBORw0KGgoAAAANSUhEUgAAAQAAAAEAAQMAAABmvDolAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8YQUAAAAGUExURQAAAP///6XZn90AAAAJcEhZcwAADsMAAA7DAcdvqGQAAAAfSURBVGje7cEBDQAAAMKg909tDjegAAAAAAAAAAC+DSEAAAF/GZynAAAAAElFTkSuQmCC";
    private const string Key = "fixture-images-only";
    private const string Hidden = "private-provider-detail";
    private const string Unselected = "unselected ending";
    private const string OtherKey = "fixture-images-B-only";

    private static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    public static void Run()
    {
        Series("drop", 3).GetAwaiter().GetResult();
        Series("drop", 3, trash: true).GetAwaiter().GetResult();
        Series("drop", 4).GetAwaiter().GetResult();
        Series("blocked", 4).GetAwaiter().GetResult();
        Series("403 Forbidden", 4).GetAwaiter().GetResult();
        JournalUnavailable().GetAwaiter().GetResult();
        RejectionBoundaries();
        ParkBeforeDispatch();
    }

    private static void ParkBeforeDispatch()
    {
        var root = Directory.CreateTempSubdirectory("image-preflight-");
        try
        {
            foreach (var state in new[] { ImageState.Failed, ImageState.Cancelled, ImageState.Interrupted })
            {
                var store = new ImageSessionStore(Path.Combine(root.FullName, state.ToString()));
                var work = store.Load();
                var neighbor = work.Active;
                neighbor.Draft = "other ending";
                var draft = work.NewDraft();
                draft.SelectTarget("fixture-A");
                var size = state == ImageState.Cancelled ? new ImageGenerationSettings(2048, 1536) : new(3840, 2160);
                work.ApplyParameters(size, 2, false);
                draft.DraftPlan = new() { Materials = [new(Guid.NewGuid().ToString("N"), "pier", MaterialKind.Scene, new string('c', 64))] };
                var row = work.BeginAndSave("revised ending", () => { store.Save(work); return true; })!;
                // Reading a missing reference, cancellation or exit can precede the dispatch marker.
                if (state != ImageState.Interrupted) work.Finish(row.Id, state);
                else work = store.Load();
                var originalNotice = work.ApiBatchNotice(work.Active, true);
                work.Active.Draft = "later edit";
                work.Active.SelectTarget(null);
                store.Save(work);
                try { work = store.Load(); }
                catch (InvalidDataException) { throw new Exception($"{state}: parked {size.Width}x{size.Height} API attempt blocked the entire image history"); }
                var reopened = work.Active;
                Check(reopened.Id == row.Id && reopened.Settings == size && reopened.DraftSettings.IsValid &&
                    reopened.Draft == "later edit" && reopened.ApiReceipt == null && reopened.ApiSubmissionStartedAt == null &&
                    work.Sessions.Single(s => s.Id == neighbor.Id).Draft == "other ending", "Parked image or adjacent draft lost");
                var parkedNotice = work.ApiBatchNotice(reopened, true);
                if (state == ImageState.Interrupted)
                    Check(reopened.ApiOutcome == ImageApiOutcome.Unknown && parkedNotice == originalNotice &&
                        parkedNotice.Contains("结果未知 1，未发送 1") && !parkedNotice.Contains("含本张") &&
                        work.ApiBatchNotice(reopened, false).Contains("outcome unknown 1, not sent 1") &&
                        !work.CanContinueUnsent(reopened), "The original interrupted API task lost its accounting after a switch");
                else
                {
                    Console.WriteLine($"{state} before dispatch: before={originalNotice}, parked={parkedNotice}");
                    Check(originalNotice.Contains("未发送 2") && parkedNotice == originalNotice &&
                        !work.CanContinueUnsent(reopened), "Lost the known pre-dispatch outcome after switching to local");
                }
                if (state == ImageState.Failed)
                {
                    var parked = reopened.InactiveParameters;
                    reopened.InactiveParameters = null;
                    store.Save(work);
                    try { store.Load(); throw new Exception("Unmarked local attempt accepted an API-only size"); }
                    catch (InvalidDataException) { }
                    reopened.InactiveParameters = parked;
                    reopened.Settings = size with { Width = 3856 };
                    store.Save(work);
                    try { store.Load(); throw new Exception("Parked image accepted a size beyond the API limit"); }
                    catch (InvalidDataException) { }
                    reopened.Settings = size;
                }
                reopened.SelectTarget("fixture-A");
                int expected = state == ImageState.Interrupted ? 1 : 2;
                Check(reopened.DraftSettings == size && work.ContinueUnsent(reopened) is { State: ImageState.Draft } tail &&
                    tail.DraftSettings == size && tail.DraftCount == expected && tail.Draft == "revised ending" &&
                    tail.DraftPlan.Materials.Single().Name == "pier", "Recovered the wrong inputs or retried an ambiguous slot");
                Console.WriteLine($"{state}: API {size.Width}x{size.Height} -> local -> reopen -> API, original and neighbor retained, prepared={expected}");
            }

            var localStore = new ImageSessionStore(Path.Combine(root.FullName, "local"));
            var local = localStore.Load();
            local.ApplyParameters(new(), 2, false);
            local.BeginAndSave("local only", () => { localStore.Save(local); return true; });
            local = localStore.Load();
            local.Active.SelectTarget("fixture-B");
            localStore.Save(local);
            local = localStore.Load();
            Check(local.Active.State == ImageState.Interrupted && local.ApiBatchNotice(local.Active, true) == ""
                && !local.CanContinueUnsent(local.Active), "Local interruption was attributed to the new API target");
        }
        finally { root.Delete(true); }
    }

    private static async Task JournalUnavailable()
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        var root = Directory.CreateTempSubdirectory("image-unavailable-");
        try
        {
            var catalog = new ChatApiStore(root.FullName, WorkspaceKind.Image);
            var endpoint = $"http://127.0.0.1:{((IPEndPoint)listener.LocalEndpoint).Port}/v1";
            var profile = catalog.SaveModel(null, false, "A", ChatApiProtocol.OpenAIImages, endpoint, "paint", Key, new());
            var store = new ImageSessionStore(root.FullName);
            var work = store.Load();
            work.Active.SelectTarget(profile.ScopeId);
            var large = new ImageGenerationSettings(3840, 2160);
            work.ApplyParameters(large, 1, false);
            var row = work.Begin("approved excerpt");
            row.ApiReceipt = "API A";
            row.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
            store.Save(work);
            File.WriteAllText(Path.Combine(root.FullName, "data", "api-usage"), "blocked");
            try
            {
                await MediaApiClient.ImageAsync(catalog.Open(profile, row.Id), row.Prompt, row.Settings, [], limit.Token);
                throw new Exception("Missing journal allowed submission");
            }
            catch (IOException error)
            {
                row.RecordApiFailure(error);
                work.Finish(row.Id, ImageState.Failed);
            }
            store.Save(work);
            work = store.Load();
            Check(!listener.Pending() && work.Active.ApiSubmissionStartedAt == null &&
                work.ApiBatchProgress(work.Active) == (0, 0, 0, 0, 1), "Blocked before delivery, counted as sent");
            work.Active.SelectTarget(null);
            store.Save(work);
            work = store.Load();
            Check(work.Active.Settings == large && work.Active.DraftSettings.IsValid,
                "A blocked API request broke the local editor");
            work.Active.SelectTarget(profile.ScopeId);
            Check(work.ContinueUnsent(work.Active) is { DraftCount: 1 } next && next.DraftSettings == large,
                "Switching back to the API lost the preflight draft");
            Console.WriteLine("unwritable journal: POST=0, rejected=0, unknown=0, unsent=1, API 3840x2160 -> local -> API restored");
        }
        finally { root.Delete(true); }
    }

    private static void RejectionBoundaries()
    {
        var root = Directory.CreateTempSubdirectory("image-recovery-filter-");
        try
        {
            var store = new ImageSessionStore(root.FullName);
            var work = store.Load();
            const string scope = "11111111222233334444555555555555";
            work.Active.SelectTarget(scope);
            var row = work.Begin("single");
            row.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
            work.Finish(row.Id, ImageState.Failed, error: "403 rejected");
            store.Save(work);
            var usage = root.CreateSubdirectory("data/api-usage");
            var match = new ApiUsageEntry(WorkspaceKind.Image, scope, null, row.Id, DateTimeOffset.UtcNow,
                1, 0, 0, Rejected: 1, HttpStatus: 403);
            void Put(string name, ApiUsageEntry entry) =>
                File.WriteAllText(Path.Combine(usage.FullName, name + ".json"), JsonSerializer.Serialize(entry));
            foreach (var other in new[] {
                match with { ScopeId = "22222222333344445555666666666666" }, match with { SessionId = "other" },
                match with { Trial = true }, match with { Query = true }, match with { Workspace = WorkspaceKind.Video },
                match with { StartedUtc = row.ApiSubmissionStartedAt.Value.AddMinutes(-1) },
                match with { Rejected = 0, Unknown = 1, HttpStatus = 408 } })
            {
                Put("other", other);
                Check(store.Load().Active.ApiOutcome == ImageApiOutcome.Unknown, "Adopted an unrelated rejection");
            }
            Put("same", match);
            Check(store.Load().Active.ApiOutcome == ImageApiOutcome.Unknown, "Guessed between two attempts");
            foreach (var status in new[] { 401, 403, 408, 429, 500, 503 })
            {
                var active = store.Load().Active;
                active.RecordApiFailure(new HttpRequestException("synthetic", null, (HttpStatusCode)status));
                var expected = status is 401 or 403 or 429 ? ImageApiOutcome.Rejected : ImageApiOutcome.Unknown;
                Check(active.ApiOutcome == expected && active.ApiResponseReceivedAt == null, "HTTP " + status);
            }
            row.ApiResponseReceivedAt = DateTimeOffset.UtcNow;
            Check(work.ApiBatchProgress(row) == (0, 1, 0, 0, 0) && !work.CanContinueUnsent(row) && work.ContinueUnsent(row) == null,
                "Received but unsaved response re-entered the send queue");
            Console.WriteLine("7 unrelated or uncertain receipts, a conflicting pair, 401/403/408/429/500/503 and a received but unsaved image checked");
        }
        finally { root.Delete(true); }
    }

    private static async Task Series(string reply, int count, bool trash = false)
    {
        int saved = count - 2;
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var token = limit.Token;
        var root = Directory.CreateTempSubdirectory("image-receipts-");
        try
        {
            var catalog = new ChatApiStore(root.FullName, WorkspaceKind.Image);
            var endpoint = $"http://127.0.0.1:{((IPEndPoint)listener.LocalEndpoint).Port}/v1";
            var profile = catalog.SaveModel(null, false, "A", ChatApiProtocol.OpenAIImages, endpoint, "paint", Key, new());
            var store = new ImageSessionStore(root.FullName);
            var work = store.Load();
            Directory.CreateDirectory(Path.GetDirectoryName(store.Output(work.Active.Id))!);
            bool Save() { store.Save(work); return true; }
            var received = new List<string>();
            work.Active.SelectTarget(profile.ScopeId);
            work.ApplyParameters(new(256, 256), count, false);
            var image = work.BeginAndSave("selected ending", Save)!;
            for (int slot = 1; slot <= saved; slot++)
            {
                if (slot > 1) image = work.BeginNextAndSave(image, Save)!;
                await Send(image, "200 OK", "selected ending");
            }
            image = work.BeginNextAndSave(image, Save)!;
            if (reply == "blocked")
            {
                await BlockedThirdAndNestedRecovery(image);
                return;
            }
            int sent = saved + 1;
            await Send(image, reply, "selected ending");
            image.Draft = Unselected;
            work.Sessions.Single(s => s.Id == received[0]).Draft = "first edit";
            Save();
            work = store.Load();
            image = work.Active;
            var usage = ApiUsageSnapshot.Load(root.FullName);
            var interrupted = usage.Entries.Single(e => e.SessionId == image.Id);
            bool denied = reply == "403 Forbidden";
            Check(!listener.Pending() && received.Count == sent && usage.Unreadable == 0 && usage.Entries.Count == sent &&
                usage.Entries.All(e => e.Workspace == WorkspaceKind.Image && !e.Trial && !e.Query &&
                    e.ScopeId == profile.ScopeId && e.Attempted == 1 && e.ProviderCost == null) &&
                received.All(id => usage.Entries.Count(e => e.SessionId == id) == 1) &&
                usage.Entries.Sum(e => e.Received) == saved &&
                (denied ? interrupted is { HttpStatus: 403, Rejected: 1, Unknown: 0 } :
                          interrupted is { HttpStatus: null, Rejected: 0, Unknown: 1 }), "Unexpected ledger or request owner");
            Check(image.State == ImageState.Failed && image.ApiSubmissionStartedAt != null &&
                image.ApiResponseReceivedAt == null && image.Result == null && image.Id == received[^1] &&
                !File.Exists(store.Output(image.Id)) && received.Take(saved).All(id =>
                    File.ReadAllBytes(store.Output(id)).SequenceEqual(Convert.FromBase64String(Png))),
                "Interruption rewrote receipts or saved files");
            var expectedOutcome = denied ? ImageApiOutcome.Rejected : ImageApiOutcome.Unknown;
            Check(work.Sessions.Where(s => s != image).All(s => !work.CanContinueUnsent(s)),
                "Earlier images offered the interrupted image's continuation");
            var progress = work.ApiBatchProgress(image);
            Check(progress == (saved, 0, denied ? 1 : 0, denied ? 0 : 1, 1) && image.ApiOutcome == expectedOutcome &&
                image.ApiRejectionStatus == interrupted.HttpStatus, "Reopened image disagrees with the ledger");
            if (!denied && count == 4)
            {
                var zh = work.ApiBatchNotice(image, true);
                var en = work.ApiBatchNotice(image, false);
                Console.WriteLine($"3/4 drop: zh={zh}, en={en}");
                Check(zh.Contains("结果未知 1") && zh.Contains("未发送 1") && zh.Contains("服务商") &&
                    en.Contains("outcome unknown 1") && en.Contains("not sent 1") && en.Contains("provider"),
                    "A lost response must still flag the unknown request separately from the unsent image");
            }
            Console.WriteLine($"{sent}/{count} {reply}: POST={received.Count}, received={saved}, saved={progress.Saved}, receivedNotSaved={progress.ReceivedNotSaved}, unknown={progress.Unknown}, rejected={progress.Rejected}, unsent={progress.Unsent}, image rejection={image.ApiRejectionStatus?.ToString() ?? "none"}");
            if (trash)
            {
                Check(work.ShelveActive(image.Id, true, Save), "Could not move the interrupted image to trash");
                work = store.Load();
                Check(work.Active.Id == received[0] && !work.Select(image.Id), "The wrong parent is visible");
            }
            var source = work.Active;
            Check(work.CanContinueUnsent(source) && work.Active == source && source.UnsentContinuationId == null,
                "Checking the action must leave the unsent image available without preparing it");
            var continuation = work.ContinueUnsent(source);
            Check(continuation is { DraftCount: 1, Draft: "selected ending" } && continuation.ParentId == source.Id &&
                !listener.Pending(), "Only the last image is unsent");
            if (!denied)
            {
                continuation!.Draft = "edited final";
                if (trash)
                {
                    var other = catalog.SaveModel(null, false, "B", ChatApiProtocol.OpenAIImages,
                        endpoint + "/b/v1", "paint-B", OtherKey, new());
                    continuation.SelectTarget(other.ScopeId);
                    Save();
                    work = store.Load();
                    Check(work.Active.Id == continuation.Id && work.Active.ApiScopeId == other.ScopeId &&
                        work.ContinueUnsent(work.Sessions.Single(s => s.Id == source.Id)) == null &&
                        !listener.Pending() && ApiUsageSnapshot.Load(root.FullName).Entries.Count == sent,
                        "Switched draft resumed for the wrong service");
                    work.Active.SelectTarget(profile.ScopeId);
                }
                Save();
                work = store.Load();
                var owner = work.Sessions.Single(s => s.Id == source.Id);
                Check(work.CanContinueUnsent(owner) && work.ApiBatchProgress(owner).Unsent == 1 &&
                    work.ContinueUnsent(owner) == work.Active && work.Active.Draft == "edited final",
                    "A prepared draft stopped being available before submission");
                var last = work.BeginAndSave(work.Active.Draft, Save)!;
                Check(last.Id == continuation.Id && last.BatchId == null, "Wrong owner on resume");
                await Send(last, "200 OK", "edited final");
                work = store.Load();
                var final = ApiUsageSnapshot.Load(root.FullName).Entries;
                Check(received.Count == count && received.Distinct().Count() == count && !listener.Pending() &&
                    final.Count == count && final.Sum(e => e.Received) == sent && final.Sum(e => e.Unknown) == 1 &&
                    final.All(e => e.ScopeId == profile.ScopeId) &&
                    final.Single(e => e.SessionId == image.Id) == interrupted && work.Active.Id == last.Id &&
                    work.Sessions.Count(s => s.State == ImageState.Completed && File.Exists(store.Output(s.Id))) == sent &&
                    work.Sessions.Single(s => s.Id == received[0]).Draft == "first edit" &&
                    File.ReadAllBytes(store.Output(received[0])).SequenceEqual(Convert.FromBase64String(Png)) &&
                    work.ContinueUnsent(work.Sessions.Single(s => s.Id == source.Id)) == null, "Replayed a submitted image");
                if (trash)
                {
                    Check(work.RestoreShelved(image.Id, Save), "Could not restore the second record");
                    work = store.Load();
                    var restored = work.Sessions.Single(s => s.Id == image.Id);
                    Check(restored.Draft == Unselected && work.ContinueUnsent(restored) == null && !listener.Pending(),
                        "Restoring the second image reopened the batch");
                }
                Console.WriteLine($"continued (trash={trash}): POST={received.Count}, distinct owners={received.Distinct().Count()}, received={final.Sum(e => e.Received)}, saved={sent}, unknown=1, rejected=0, A only, retained original and edits");
                if (count == 4)
                {
                    Check(work.Select(image.Id), "Could not return to the third image");
                    Save();
                    work = store.Load();
                    var original = work.Active;
                    var after = work.ApiBatchProgress(original);
                    var zh = work.ApiBatchNotice(original, true);
                    var en = work.ApiBatchNotice(original, false);
                    bool offered = work.CanContinueUnsent(original);
                    var retry = work.ContinueUnsent(original);
                    Console.WriteLine($"reopened 3/4 after fourth saved: original saved={after.Saved}, unknown={after.Unknown}, unsent={after.Unsent}, offered={offered}, continuation={retry != null}, POST={received.Count}");
                    Console.WriteLine($"reopened 3/4: zh={zh}, en={en}");
                    Check(original.Id == image.Id && original.Draft == Unselected && after == (2, 0, 0, 1, 0) &&
                        zh.Contains("结果未知 1") && !zh.Contains("未发送 1") && en.Contains("outcome unknown 1") && !en.Contains("not sent 1") &&
                        !offered && retry == null && !listener.Pending(), "Third image still offers the already completed fourth image");
                }
            }
            var data = Path.Combine(root.FullName, "data");
            var history = File.ReadAllText(Path.Combine(data, "image-sessions.json"));
            Check(!history.Contains(Hidden) && !history.Contains(Key) && !history.Contains(OtherKey) &&
                Directory.GetFiles(Path.Combine(data, "api-usage"), "*.json").Select(File.ReadAllText)
                    .All(row => !row.Contains(Key) && !row.Contains(Hidden) && !row.Contains("selected ending") &&
                        !row.Contains("edited final") && !row.Contains(OtherKey) && !row.Contains(Unselected)), "Secret, content or provider body in a receipt");
            if (denied)
            {
                using var doc = JsonDocument.Parse(history);
                var failed = doc.RootElement.GetProperty("sessions").EnumerateArray()
                    .Single(s => s.GetProperty("id").GetString() == interrupted.SessionId);
                Check(failed.GetProperty("apiRejectionStatus").GetInt32() == 403, "Live rejection did not persist");
            }

            async Task BlockedThirdAndNestedRecovery(ImageSession blocked)
            {
                // RunImageApiAsync cannot dispatch if the submission marker cannot be saved.
                blocked.ApiReceipt = "API A paint";
                blocked.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
                using (File.OpenRead(Path.Combine(root.FullName, "data", "image-sessions.json")))
                {
                    try { Save(); throw new Exception("The submission marker was not blocked"); }
                    catch (Exception error) when (error is IOException or UnauthorizedAccessException)
                    {
                        Console.WriteLine($"3/4 marker write blocked: {error.GetType().Name}");
                        blocked.MarkApiDispatchBlocked();
                    }
                }
                work.Finish(blocked.Id, ImageState.Failed);
                Save();
                work = store.Load();
                var third = work.Active;
                var zh = work.ApiBatchNotice(third, true);
                var en = work.ApiBatchNotice(third, false);
                Console.WriteLine($"3/4 blocked: POST={received.Count}, outcome={third.ApiOutcome}, zh={zh}, en={en}");
                Check(third.Id == blocked.Id && third.ApiOutcome == ImageApiOutcome.NotSent &&
                    work.ApiBatchProgress(third) == (2, 0, 0, 0, 2) && received.Count == 2 && !listener.Pending() &&
                    received.All(id => File.Exists(store.Output(id))) && !File.Exists(store.Output(third.Id)) &&
                    ApiUsageSnapshot.Load(root.FullName).Entries.Count == 2, "The blocked third image was counted as sent");
                Check(zh.Contains("未发送 2") && zh.Contains("含本张") && !zh.Contains("服务商") &&
                    en.Contains("not sent 2") && en.Contains("including this image") && !en.Contains("provider"),
                    "Blocked third image incorrectly prompts a provider check");
                third.SelectTarget(null);
                Save();
                work = store.Load();
                Check(work.ApiBatchNotice(work.Active, true) == zh && !work.CanContinueUnsent(work.Active),
                    "A local draft target changed the original dispatch status");
                work.Active.SelectTarget(profile.ScopeId);
                Check(work.CanContinueUnsent(work.Active) && work.ContinueUnsent(work.Active) is { DraftCount: 2 } pending &&
                    pending.ParentId == blocked.Id && !listener.Pending(), "Could not prepare the two unsent images");

                // Lose the first reply of the new pair. Only this new record owns the last slot.
                var pair = work.BeginAndSave("second revision", Save)!;
                await Send(pair, "drop", "second revision");
                work = store.Load();
                var parent = work.Sessions.Single(s => s.Id == blocked.Id);
                Check(!work.CanContinueUnsent(parent) && work.ApiBatchProgress(parent).Unsent == 0 &&
                    work.ContinueUnsent(parent) == null && work.Active.Id == pair.Id &&
                    work.ApiBatchProgress(work.Active) == (0, 0, 0, 1, 1) && work.CanContinueUnsent(work.Active),
                    "The first interruption took over the second recovery");
                var tail = work.ContinueUnsent(work.Active);
                Check(tail is { DraftCount: 1, Draft: "second revision" } && tail.ParentId == pair.Id &&
                    received.Count == 3 && !listener.Pending(), "Nested recovery prepared the wrong image");
                await Send(work.BeginAndSave(work.Active.Draft, Save)!, "200 OK", "second revision");
                work = store.Load();
                Check(received.Count == 4 && received.Distinct().Count() == 4 && !listener.Pending() &&
                    work.Sessions.All(s => !work.CanContinueUnsent(s)) &&
                    work.Sessions.Count(s => s.State == ImageState.Completed && File.Exists(store.Output(s.Id))) == 3,
                    "Nested recovery repeated a submission or lost an image");
                Console.WriteLine("3/4 blocked -> 2 prepared -> 1/2 dropped -> 1 prepared from new owner: POST=4, saved=3, no further continuation");
            }

            async Task Send(ImageSession row, string status, string expected)
            {
                var connection = catalog.Open(catalog.Require(row.ApiScopeId!), row.Id);
                row.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
                row.ApiReceipt = "API A paint";
                Save();
                var call = MediaApiClient.ImageAsync(connection, row.Prompt, row.Settings, [], token);
                await Respond(listener, call, expected, status, token, () =>
                {
                    using var doc = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(root.FullName, "data", "image-sessions.json")));
                    var id = doc.RootElement.GetProperty("activeId").GetString()!;
                    var owner = doc.RootElement.GetProperty("sessions").EnumerateArray().Single(r => r.GetProperty("id").GetString() == id);
                    Check(id == row.Id && owner.GetProperty("state").GetString() == "Running" &&
                        owner.GetProperty("apiSubmissionStartedAt").GetDateTimeOffset() == row.ApiSubmissionStartedAt &&
                        owner.GetProperty("apiScopeId").GetString() == profile.ScopeId && !owner.TryGetProperty("apiResponseReceivedAt", out _),
                        "Receiver did not see the durable marker for this exact image before replying");
                    received.Add(id);
                });
                try
                {
                    var bytes = await call;
                    Check(status == "200 OK", "Failed response accepted as PNG");
                    // The usage receipt is durable first. A crash here must not
                    // invent a saved file, response timestamp or retry.
                    var beforeFile = store.Load();
                    Check(beforeFile.Active.ApiOutcome == ImageApiOutcome.Received &&
                        beforeFile.Active.ApiResponseReceivedAt == null && beforeFile.Active.Result == null &&
                        beforeFile.ApiBatchProgress(beforeFile.Active).ReceivedNotSaved == 1 &&
                        !File.Exists(store.Output(row.Id)), "Ledger received the image but the interrupted owner showed unknown");
                    if (row.BatchSize == 4 && reply == "drop" && row.BatchIndex <= 2)
                    {
                        // Reopening after the receipt and changing the NEXT target
                        // must not change what happened on the original request.
                        string? target = row.BatchIndex == 1 ? "22222222333344445555666666666666" : null;
                        beforeFile.Active.Draft = "next edit";
                        beforeFile.Active.SelectTarget(target);
                        store.Save(beforeFile);
                        var reopened = store.Load();
                        var owner = reopened.Active;
                        Console.WriteLine($"received before PNG save, switched to {(target == null ? "local" : "B")}, reopened: {owner.ApiOutcome}");
                        Check(owner.Id == row.Id && owner.ApiScopeId == target && owner.Draft == "next edit" &&
                            owner.ApiReceipt == "API A paint" && owner.ApiResponseReceivedAt == null && owner.Result == null &&
                            reopened.ApiBatchProgress(owner) == (row.BatchIndex - 1, 1, 0, 0, 4 - row.BatchIndex) &&
                            !listener.Pending() && !File.Exists(store.Output(row.Id)), "Lost the original receipt on target switch");
                    }
                    row.ApiResponseReceivedAt = DateTimeOffset.UtcNow;
                    Save();
                    File.WriteAllBytes(store.Output(row.Id), bytes);
                    work.Finish(row.Id, ImageState.Completed, new(-1, 1, Convert.ToHexString(SHA256.HashData(bytes)),
                        bytes.Length, File.GetLastWriteTimeUtc(store.Output(row.Id)).Ticks));
                }
                catch (Exception error) when (error is InvalidDataException or HttpRequestException)
                {
                    Check(status == "drop" ? error is InvalidDataException :
                        status == "403 Forbidden" && error is HttpRequestException { StatusCode: HttpStatusCode.Forbidden },
                        "Unexpected transport error");
                    // Crash after the ledger write, before the image failure is saved.
                    var earlier = store.Load();
                    var outcome = status == "drop" ? ImageApiOutcome.Unknown : ImageApiOutcome.Rejected;
                    Check(earlier.Active.State == ImageState.Interrupted && earlier.Active.ApiOutcome == outcome &&
                        earlier.Active.ApiResponseReceivedAt == null, "Mismatched ledger recovery for interrupted image");
                    row.RecordApiFailure(error);
                    Check(row.ApiOutcome == outcome && row.ApiResponseReceivedAt == null, "Live failure misclassified");
                    work.Finish(row.Id, ImageState.Failed, error: error.Message);
                }
                Save();
            }
        }
        finally { root.Delete(true); }
    }

    private static async Task Respond(TcpListener listener, Task call, string expected, string status, CancellationToken token, Action onReceipt)
    {
        var accept = listener.AcceptTcpClientAsync(token).AsTask();
        if (await Task.WhenAny(accept, call) == call) await call;
        using var client = await accept;
        using var stream = client.GetStream();
        using var reader = new StreamReader(stream, Encoding.Latin1);
        Check(await reader.ReadLineAsync(token) == "POST /v1/images/generations HTTP/1.1", "Wrong image endpoint");
        int length = 0;
        bool authorized = false;
        while (await reader.ReadLineAsync(token) is { Length: > 0 } line)
        {
            if (line.StartsWith("Content-Length: ")) length = int.Parse(line[16..]);
            if (line.StartsWith("Authorization: ")) authorized = line == "Authorization: Bearer " + Key;
        }
        var body = new char[length];
        Check(authorized && length > 0 && await reader.ReadBlockAsync(body.AsMemory(), token) == length, "Incomplete request");
        using var doc = JsonDocument.Parse(Encoding.Latin1.GetBytes(body));
        var request = doc.RootElement;
        Check(!request.GetRawText().Contains(Unselected) && !request.GetRawText().Contains(OtherKey) &&
            request.GetProperty("n").GetInt32() == 1 && request.GetProperty("prompt").GetString() == expected &&
            request.GetProperty("model").GetString() == "paint" && request.GetProperty("size").GetString() == "256x256",
            "Unapproved image input or count");
        onReceipt();
        if (status == "drop") return;
        string payload = status == "200 OK" ? JsonSerializer.Serialize(new { data = new[] { new { b64_json = Png } } }) :
            JsonSerializer.Serialize(new { error = new { code = "permission_denied", message = Hidden } });
        await stream.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: {payload.Length}\r\n\r\n{payload}"), token);
    }
}
