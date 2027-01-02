using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiWireTests
{
    public static void WithdrawnTextEdit() => WithdrawnTextEditAsync().GetAwaiter().GetResult();

    private static async Task WithdrawnTextEditAsync()
    {
        using var a = Listen();
        using var b = Listen();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var root = Directory.CreateTempSubdirectory("chat-api-withdrawn-edit-");
        try
        {
            var services = new ChatApiStore(root.FullName);
            var alpha = services.SaveModel(null, false, "A", ChatApiProtocol.OpenAIChat, Address(a), "shared", KeyA, new());
            var beta = services.SaveModel(null, false, "B", ChatApiProtocol.OpenAIChat, Address(b), "shared", KeyB, new());
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            ConversationSession Withdraw(string raw, string later)
            {
                var ws = new ConversationSessionWorkspace();
                var chat = ws.EnsureBootstrap();
                chat.ApiScopeId = alpha.ScopeId;
                AddExchange(chat, "one", "结局一：留在码头", "旧答一", "stop");
                AddExchange(chat, "two", "结局二：渡船离岸", "旧答二", "stop");
                var entered = new ChatTurnInput(raw, []);
                Check(ConversationEdit.TryPrepareRegenerate(chat.History, chat.Transcript, "结局二：渡船离岸", 0,
                    raw, out var edit, out _, "two", entered) && edit is not null, "Could not edit the second question.");
                var queue = new SessionJobQueue<ChatQueuedTurn>(item => item.SessionId);
                queue.Enqueue(new(chat.Id, edit!.ModelUserText, edit.VisibleUserText, chat.DraftInput,
                    false, false, false, false, chat.MemosSessionId, edit.History, 0, false,
                    RegenerationRollback: ConversationEdit.CaptureRollback(chat, "two", entered),
                    RegenerationDraftInput: raw, RegenerationTranscriptBase: edit.Transcript, PlainPrompt: edit.Input.Prompt)
                    { Api = new(alpha, false, Deadline, 5) });
                chat.DraftInput = later;
                Check(queue.TryRemove(chat.Id, out var turn) && turn?.RegenerationRollback is not null && queue.Count == 0,
                    "The edit was not withdrawn.");
                var rollback = turn!.RegenerationRollback!;
                ConversationEdit.RestoreRollback(chat, rollback);
                var restored = rollback.RecoverDraft(turn.RegenerationDraftInput)?.RestoreOrKeep(chat);
                Check(restored == false && chat.DraftInput == later, "Withdrawal automatically filled the ordinary composer.");
                chat.ApiScopeId = beta.ScopeId;
                store.Save(ws);
                var reopened = ReopenInterrupted(store).Active;
                Check(reopened.ApiScopeId == beta.ScopeId && reopened.History.Count == 4
                    && reopened.History[2].ApiScopeId == alpha.ScopeId && reopened.History[2].Content == "结局二：渡船离岸"
                    && reopened.Transcript[^1].Text == "旧答二", "Switch or restart changed the original exchange.");
                Console.WriteLine($"REOPEN selected=B footerLength={reopened.DraftInput.Length} pending={reopened.PendingRecoveries.Count}");
                Check(reopened.DraftInput == later && reopened.PendingRecoveries is [{ Input: var saved, Reference: null,
                    AttachmentPaths.Count: 0 }] && saved == raw, "The edit was lost, exposed as a new prompt, or replaced newer input.");
                return reopened;
            }

            var empty = Withdraw("  只改结局二：她收起船票。\r\n", "");
            Check(empty.TryRestorePendingSubmission(out var swapped, out _) && !swapped
                && empty.DraftInput == "  只改结局二：她收起船票。\r\n" && empty.PendingRecoveries.Count == 0,
                "Explicit recovery lost the author's text.");

            var chat = Withdraw("改成清晨离岸，人物不变", "另写一条短提示词");
            var messages = ChatApiHistory.Build(chat.History, beta.ScopeId, chat.DraftInput.Trim(), 5);
            var call = ChatApiClient.CompleteAsync(services.OpenForChat(beta, chat), messages, false, Deadline, null, guard.Token);
            var expected = JsonSerializer.Serialize(new { model = "shared", stream = false,
                messages = new[] { new { role = "user", content = "另写一条短提示词" } } });
            using var peer = await Receive(b, call, "Authorization", KeyB, expected, guard.Token);
            await Respond(peer, "application/json", Json, guard.Token);
            await call;
            Console.WriteLine("RECEIPT B auth=B exactMessages=1 content=independent-draft");
            Check(!a.Pending() && !b.Pending(), "Unexpected extra delivery.");

            var local = ConversationSession.Create();
            AddExchange(local, "local", "原问", "原答", "stop");
            var plain = ConversationEdit.CaptureRollback(local, "local", new("本机修改", []));
            Check(plain.RecoverDraft("本机修改")?.RestoreOrKeep(local) == true && local.DraftInput == "本机修改"
                && local.PendingRecoveries.Count == 0 && plain.RecoverDraft(null) is null,
                "A local edit stopped returning to an empty composer or an unchanged edit became a draft.");
            chat.ApiScopeId = alpha.ScopeId;
            var quoted = ConversationEdit.CaptureRollback(chat, "two", new("使用人物卡", [], Card));
            ConversationEdit.RestoreRollback(chat, quoted);
            Check(quoted.RecoverDraft("使用人物卡") is null && chat.RetryEdit?.Restore().Reference?.Excerpt == "船长-明",
                "An edit with a reference was duplicated as an ordinary draft or lost its material.");
        }
        finally { root.Delete(recursive: true); }
    }
}
