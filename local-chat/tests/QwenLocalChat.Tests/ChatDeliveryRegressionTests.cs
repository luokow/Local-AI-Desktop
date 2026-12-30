using QwenLocalChat.Core;

internal static class ChatDeliveryRegressionTests
{
    public static void Run()
    {
        RestoringFailedSubmissionExchangesRatherThanOverwritesNewerDraft();
        MultipleFailedSubmissionsRemainRecoverable();
        RecoverySurvivesSessionStoreRoundTrip();
        EmptyRecoverySlotDoesNotBlockOtherDrafts();
    }

    private static void RestoringFailedSubmissionExchangesRatherThanOverwritesNewerDraft()
    {
        var session = NewSession();
        session.DraftInput = "new question";
        session.DraftAttachmentPaths = ["D:\\new.txt"];
        session.PendingRecoveries.Add(ConversationDraftRecovery.FromSubmission(
            "failed question", ["D:\\failed.txt"])!);

        Expect(session.TryRestorePendingSubmission(out var exchanged, out var restoredFailed), "failed submission should restore");
        Expect(exchanged && restoredFailed, "restoring a failed submission with a newer draft should exchange both drafts");
        Expect(session.DraftInput == "failed question", "failed text should become the visible draft");
        Expect(session.DraftAttachmentPaths.SequenceEqual(["D:\\failed.txt"]), "failed attachments must move with failed text");
        Expect(session.PendingRecoveries.Single().IsFailedSubmission == false, "the swapped-out newer draft must not be mislabeled as failed");

        Expect(session.TryRestorePendingSubmission(out _, out var restoredNewer), "swapped-out newer draft should be recoverable");
        Expect(!restoredNewer, "second restore should be presented as switching back, not another failed submission");
        Expect(session.DraftInput == "new question", "second restore should return the newer draft");
        Expect(session.DraftAttachmentPaths.SequenceEqual(["D:\\new.txt"]), "newer attachments must return with newer text");
    }

    private static void MultipleFailedSubmissionsRemainRecoverable()
    {
        var session = NewSession();
        session.DraftInput = "current draft";
        var firstFailure = ConversationDraftRecovery.FromSubmission("first failure", ["D:\\first.txt"])!;
        session.PendingRecoveries.Add(firstFailure);
        session.PendingRecoveries.Add(ConversationDraftRecovery.FromSubmission("second failure", ["D:\\second.txt"])!);

        Expect(session.TryRestorePendingSubmission(out _, out var newestWasFailed) && newestWasFailed, "the latest failure should restore first");
        Expect(session.DraftInput == "second failure", "latest failure must not overwrite or discard older recovery");
        Expect(session.PendingRecoveries.Any(item => item.Input == "first failure" && item.IsFailedSubmission), "older failure must remain recoverable");
        Expect(session.TryRestorePendingSubmission(firstFailure, out _, out var olderWasFailed) && olderWasFailed, "older failed submission should remain selectable for recovery");
        Expect(session.DraftInput == "first failure", "older failed submission must remain reachable");
    }

    private static void RecoverySurvivesSessionStoreRoundTrip()
    {
        var root = Path.Combine(Path.GetTempPath(), $"qwen-chat-recovery-{Guid.NewGuid():N}");
        try
        {
            var workspace = new ConversationSessionWorkspace();
            var session = workspace.EnsureBootstrap();
            session.PendingRecoveries.Add(ConversationDraftRecovery.FromSubmission("failed with file", ["D:\\source.md"])!);
            var path = Path.Combine(root, "sessions.json");
            new ConversationSessionStore(path).Save(workspace);

            var restored = new ConversationSessionWorkspace();
            Expect(new ConversationSessionStore(path).LoadInto(restored).Restored, "session store should load saved recovery");
            var recovery = restored.Active.PendingRecoveries.Single();
            Expect(recovery.Input == "failed with file" && recovery.AttachmentPaths.SequenceEqual(["D:\\source.md"]), "recovery text and attachments must persist together");
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    private static void EmptyRecoverySlotDoesNotBlockOtherDrafts()
    {
        var root = Path.Combine(Path.GetTempPath(), $"qwen-chat-recovery-{Guid.NewGuid():N}");
        try
        {
            Directory.CreateDirectory(root);
            var path = Path.Combine(root, "sessions.json");
            File.WriteAllText(path, """
                {"version":1,"activeId":"A","sessions":[
                  {"id":"A","title":"同名","draftInput":"甲手改","draftAttachmentPaths":["a.txt"],
                   "pendingRecoveries":[{"input":"旧提问"},null,{"input":"旁稿","isFailedSubmission":false}]},
                  {"id":"B","title":"同名","draftInput":"乙独有"}]}
                """);
            var store = new ConversationSessionStore(path);
            var workspace = new ConversationSessionWorkspace();
            Expect(store.LoadInto(workspace).Restored, "an empty recovery slot must not block loading the workspace");
            var active = workspace.Active;
            Expect(active.Id == "A" && active.PendingRecoveries is
                [{ Input: "旧提问", IsFailedSubmission: true }, { Input: "旁稿", IsFailedSubmission: false }],
                "keep valid recoveries on both sides in order, including the legacy failure default");
            Expect(active.TryRestorePendingSubmission(out var exchanged, out var failed) && exchanged && !failed,
                "the last valid draft should still be selectable");
            store.Save(workspace);
            var reopened = new ConversationSessionWorkspace();
            Expect(new ConversationSessionStore(path).LoadInto(reopened).Restored
                && reopened.Active.Id == "A" && reopened.Active.DraftInput == "旁稿"
                && reopened.Active.PendingRecoveries is
                    [{ Input: "旧提问" }, { Input: "甲手改", AttachmentPaths: ["a.txt"], IsFailedSubmission: false }]
                && reopened.Find("B")?.DraftInput == "乙独有", "swapping and reopening must preserve both chats and the displaced draft");
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    private static ConversationSession NewSession()
        => ConversationSession.Create();

    private static void Expect(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
