using QwenLocalChat.Core;

internal static class ImageApiContinuationTests
{
    private static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    private static readonly ImageResult Saved = new(-1, 1, new string('A', 64), 80, 1);

    public static void Run()
    {
        var root = Directory.CreateTempSubdirectory("api-image-continuation-");
        try
        {
            var failures = new List<string>();
            foreach (var mode in new[] { "keep", "trash", "archive", "remove" })
            {
                try { Interrupted(new ImageSessionStore(Path.Combine(root.FullName, mode)), mode); }
                catch (Exception error) { failures.Add(mode + ": " + error.Message); }
            }
            Check(failures.Count == 0, string.Join(" / ", failures));
            LegacyAndNested(new ImageSessionStore(Path.Combine(root.FullName, "legacy")));
            IndependentSingles(new ImageSessionStore(Path.Combine(root.FullName, "single")));
            RemovalRollback(new ImageSessionStore(Path.Combine(root.FullName, "rollback")));
            OldDraft(new ImageSessionStore(Path.Combine(root.FullName, "old-draft")));
            ConflictingBatches(new ImageSessionStore(Path.Combine(root.FullName, "conflict")));
            RestoredWithoutSiblings(new ImageSessionStore(Path.Combine(root.FullName, "old-copy")));
        }
        finally { root.Delete(true); }
    }

    // A previous recipe stripped the provider and omitted the rest of the
    // batch. These bytes cannot distinguish a stopped batch from a full one.
    private static void RestoredWithoutSiblings(ImageSessionStore store)
    {
        var work = store.Load();
        work.Active.SelectTarget("A");
        work.Active.DraftCount = 4;
        var row = work.Begin("original");
        row.ApiReceipt = "API  author";
        work.Finish(row.Id, ImageState.Completed, Saved);
        Check(work.CanContinueUnsent(row) && work.ApiBatchProgress(row).Unsent == 3, "local batch lost its normal tail");
        row.BatchIndex = 2;
        row.ApiReceipt = "API";
        row.SelectTarget(null);
        row.Draft = "edit after copying";
        store.Save(work);
        var copy = store.Load();
        copy.Active.SelectTarget("B");
        Check(!copy.CanContinueUnsent(copy.Active) && copy.ApiBatchProgress(copy.Active).Unsent == 0 &&
            copy.ContinueUnsent(copy.Active) == null && copy.BeginNext(copy.Active) == null,
            "Old recipe invented an unsent tail");
        Check(copy.ApiBatchNotice(copy.Active, true).Contains("原记录") &&
            !copy.ApiBatchNotice(copy.Active, false).Contains("not sent 0"), "Missed legacy warning");
        Check(copy.Active.Draft == "edit after copying", "Old recipe lost the editable draft");
        var fresh = copy.Begin("a new, independent request");
        Check(fresh.BatchSize == 1 && fresh.Id != row.Id && fresh.ApiScopeId == "B" &&
            copy.Sessions.Single(s => s.Id == row.Id).Prompt == "original", "Old recipe blocked a new draft or changed the source");
    }

    private static void ConflictingBatches(ImageSessionStore store)
    {
        var work = store.Load();
        work.Active.SelectTarget("fixture-A");
        work.Active.DraftCount = 3;
        var first = work.Begin("same");
        work.Finish(first.Id, ImageState.Completed, Saved);
        var second = work.BeginNext(first)!;
        work.Finish(second.Id, ImageState.Interrupted);
        Check(work.ShelveActive(second.Id, true, () => true), "Could not park second");
        second.BatchSize = 4;
        Check(work.ContinueUnsent(first) == null, "Mixed batch lengths guessed a safe tail");
        second.BatchSize = 3;
        second.BatchIndex = first.BatchIndex;
        Check(work.ContinueUnsent(first) == null, "Duplicate position guessed a safe tail");
        second.BatchIndex = 2;
        second.BatchRetiredThrough = -1;
        Check(work.ContinueUnsent(first) == null, "Invalid deletion position authorized a request");
        second.BatchRetiredThrough = 0;
        // A separate batch sharing this frame and text must not be counted.
        second.BatchId = second.Id;
        var ordinary = work.ContinueUnsent(first)!;
        Check(ordinary.DraftCount == 2, "A different batch on the same frame consumed a position");
        Console.WriteLine("ambiguous count, duplicate slot and invalid deletion marker stopped, distinct same-frame batch ignored");
    }

    private static void OldDraft(ImageSessionStore store)
    {
        var work = store.Load();
        bool Save() { store.Save(work); return true; }
        work.Active.SelectTarget("fixture-A");
        work.Active.DraftCount = 3;
        var first = work.Begin("original");
        work.Finish(first.Id, ImageState.Completed, Saved);
        var second = work.BeginNext(first)!;
        second.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        work.Finish(second.Id, ImageState.Failed);
        Check(work.ShelveActive(second.Id, true, Save), "Did not delete second record");
        // Recreate a two-request continuation already saved by the old UI.
        var old = work.Fork(first, false);
        first.UnsentContinuationId = old.Id;
        old.ApiScopeId = first.ApiScopeId;
        old.DraftCount = 2;
        old.Draft = "hand edited";
        Save();
        work = store.Load();
        first = work.Sessions.Single(s => s.Id == first.Id);
        Check(work.ContinueUnsent(first) == null, "Reopened an oversized continuation via its parent");
        bool wrote = false;
        try { work.BeginAndSave(work.Active.Draft, () => wrote = true); }
        catch (InvalidDataException) { }
        Check(!wrote && work.Active is { State: ImageState.Draft, Draft: "hand edited", DraftCount: 2 },
            "Opening an old two-request draft directly allowed a second charge");
        work.Active.DraftCount = 1;
        Check(work.BeginAndSave(work.Active.Draft, Save) is { BatchSize: 1, Prompt: "hand edited" },
            "Could not submit a corrected draft");
        Console.WriteLine("legacy linked 2-image draft blocked on direct submit, edit retained, corrected to 1 and accepted");
    }

    private static void LegacyAndNested(ImageSessionStore store)
    {
        // An old interrupted record has no transport fields. It cannot tell
        // whether its own request was delivered, but the next three were not.
        var work = store.Load();
        bool Save() { store.Save(work); return true; }
        var legacy = work.Active;
        legacy.ApiScopeId = "fixture-A";
        legacy.BatchId = legacy.Id;
        legacy.BatchSize = 4;
        legacy.Prompt = "same subject";
        legacy.Draft = "manual revision";
        legacy.State = ImageState.Interrupted;
        Save();
        work = store.Load();
        var draft = work.ContinueUnsent(work.Active)!;
        Check(draft.DraftCount == 3 && draft.Draft == "same subject", "Legacy interruption resubmitted its own slot");
        var first = work.BeginAndSave(draft.Draft, Save)!;
        Check(first.BatchId == draft.Id && first.Series != legacy.Series && first.BatchSize == 3 &&
            first.ParentId == legacy.Id, "Resumed batch reused the old identity");
        work.Finish(first.Id, ImageState.Completed, Saved);
        var second = work.BeginNextAndSave(first, Save)!;
        second.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        work.Finish(second.Id, ImageState.Failed);
        Check(work.DeleteAndSave(second, Save), "Could not delete interrupted child");
        work = store.Load();
        first = work.Sessions.Single(s => s.Id == first.Id);
        var original = work.Sessions.Single(s => s.Id == legacy.Id);
        Check(work.BeginNext(first) == null && work.ContinueUnsent(original) == null &&
            original.Draft == "manual revision", "Deleting a child reopened a consumed slot");
        var tail = work.ContinueUnsent(first)!;
        Check(tail.DraftCount == 1 && tail.ParentId == first.Id && tail.Series != first.Series,
            "Second interruption did not keep exactly the last unsent image");
        Check(work.ShelveActive(tail.Id, true, Save), "Cannot delete continuation");
        work = store.Load();
        Check(work.Sessions.All(s => work.ContinueUnsent(s) == null), "A deleted draft was recreated");
        Console.WriteLine("legacy 1/4 -> new batch 2/3 interrupted -> 1 remaining, deleted draft stayed deleted");
    }

    private static void IndependentSingles(ImageSessionStore store)
    {
        var work = store.Load();
        work.Active.SelectTarget("fixture-A");
        var sent = work.Begin("same prompt");
        sent.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        work.Finish(sent.Id, ImageState.Failed);
        var unsent = work.Begin("same prompt");
        work.Finish(unsent.Id, ImageState.Cancelled);
        store.Save(work);
        work = store.Load();
        sent = work.Sessions.Single(s => s.Id == sent.Id);
        unsent = work.Active;
        Check(sent.BatchId == null && unsent.BatchId == null && sent.Frame == unsent.Frame &&
            sent.Series == unsent.Series && work.ContinueUnsent(sent) == null, "Unknown single was retried");
        var draft = work.ContinueUnsent(unsent)!;
        Check(draft.DraftCount == 1 && draft.ParentId == unsent.Id, "Unsent single was blocked by another version");
        draft.SelectTarget("fixture-B");
        Check(work.ContinueUnsent(unsent) == null, "Reopened a draft on a different service");
        draft.SelectTarget("fixture-A");
        draft.ParentId = sent.Id;
        Check(work.ContinueUnsent(unsent) == null, "Mislinked a same-name continuation");
        Console.WriteLine("same frame, two singles: unknown stopped, unsent prepared once, wrong target or parent stopped");
    }

    private static void RemovalRollback(ImageSessionStore store)
    {
        var work = store.Load();
        work.Active.SelectTarget("fixture-A");
        work.Active.DraftCount = 3;
        var first = work.Begin("subject");
        work.Finish(first.Id, ImageState.Completed, Saved);
        var second = work.BeginNext(first)!;
        second.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        work.Finish(second.Id, ImageState.Failed);
        string Snapshot() => System.Text.Json.JsonSerializer.Serialize(work);
        var before = Snapshot();
        Check(!work.DeleteAndSave(second, () => false) && before == Snapshot(), "Rejected deletion changed live history");
        try { work.DeleteAndSave(second, () => throw new IOException()); }
        catch (IOException) { }
        Check(before == Snapshot() && !work.ShelveActive(second.Id, true, () => false) && before == Snapshot(),
            "Failed shelf or delete write left a stale boundary");
        Check(work.ShelveActive(second.Id, true, () => { store.Save(work); return true; }), "Did not shelf");
        var draft = work.ContinueUnsent(first)!;
        Check(draft.DraftCount == 1 && work.Select(first.Id) &&
            work.DeleteAndSave(first, () => { store.Save(work); return true; }), "Could not remove the continuation owner");
        work = store.Load();
        Check(work.RestoreShelved(second.Id, () => { store.Save(work); return true; }), "Could not restore second image");
        work = store.Load();
        Check(work.ContinueUnsent(work.Sessions.Single(s => s.Id == second.Id)) == null &&
            work.Sessions.Single(s => s.Id == draft.Id).State == ImageState.Draft,
            "Deleting the owner let a restored record create a duplicate");
        Console.WriteLine("failed deletes rolled back, removing the owner did not release an existing continuation");
    }

    private static void Interrupted(ImageSessionStore store, string mode)
    {
        var work = store.Load();
        bool Save() { store.Save(work); return true; }
        const string scope = "11111111222233334444555555555555";
        work.Active.SelectTarget(scope);
        work.Active.DraftApiQuality = "low";
        work.ApplyParameters(new(1024, 1024), 3, false);
        var first = work.Begin("approved excerpt");
        first.ApiSubmissionStartedAt = first.ApiResponseReceivedAt = DateTimeOffset.UtcNow;
        work.Finish(first.Id, ImageState.Completed, Saved);
        first.Draft = "manual next version";
        var second = work.BeginNextAndSave(first, Save)!;
        second.ApiSubmissionStartedAt = DateTimeOffset.UtcNow;
        second.Draft = "private second draft";
        Save(); // Simulate losing the reply before Finish.
        work = store.Load();
        Check(work.Active.Id == second.Id && work.Active.State == ImageState.Interrupted, "Wrong interrupted slot");
        if (mode != "keep")
        {
            Check(mode == "remove" ? work.DeleteAndSave(work.Active, Save)
                : work.ShelveActive(second.Id, mode == "trash", Save), "Did not remove the second record");
            if (mode == "remove")
            {
                var json = System.Text.Json.JsonSerializer.Serialize(work);
                Check(!json.Contains("private second draft") && !json.Contains(second.Id), "Kept a removed image record");
            }
            work = store.Load();
            Check(work.Active.Id == first.Id && !work.Select(second.Id), "Removed row became visible");
        }
        var source = work.Active;
        var draft = work.ContinueUnsent(source);
        Console.WriteLine($"3 images / {mode}: prepared={draft?.DraftCount}, expected=1");
        Check(draft is { State: ImageState.Draft, DraftCount: 1, Draft: "approved excerpt", DraftApiQuality: "low",
              ApiScopeId: scope, ApiSubmissionStartedAt: null } && draft.ParentId == source.Id &&
              draft.Series != first.Series, mode + " must only prepare image 3 in an independent draft");
        Check(work.Sessions.Single(s => s.Id == first.Id).Draft == "manual next version", "First edit lost");
        draft!.Draft = "edited continuation";
        Save();
        work = store.Load();
        source = work.Sessions.Single(s => s.Id == source.Id);
        Check(work.ContinueUnsent(source) == work.Active && work.Active.Draft == "edited continuation",
            "Reopening the continuation lost edits or made a second draft");
        if (mode is "trash" or "archive")
        {
            Check(work.RestoreShelved(second.Id, Save), "Restore failed");
            work = store.Load();
            var restored = work.Sessions.Single(s => s.Id == second.Id);
            Check(restored.Draft == "private second draft" && work.ContinueUnsent(restored) == null,
                "Restoring the interrupted item authorized a second continuation");
        }
        var resumed = work.BeginAndSave("edited continuation", Save)!;
        Check(resumed.Id == draft.Id && resumed.BatchId == null && resumed.BatchSize == 1, "Wrong group for the third image");
        work.Finish(resumed.Id, ImageState.Completed, Saved);
        Save();
        work = store.Load();
        Check(work.Sessions.All(s => work.ContinueUnsent(s) == null), "Consumed continuation recreated");
        Check(work.BeginNext(work.Sessions.Single(s => s.Id == first.Id)) == null, "Live advance revisited a used slot");
    }
}
