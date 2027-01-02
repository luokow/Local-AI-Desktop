using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiWireTests
{
    private const string ManuscriptPrompt = "  核对当前稿的结尾  ";
    private static readonly ChatReference Card = new("book", "人物卡", 1, "card", "AI", "船长-明", "v3", "raw");
    private static readonly ChatReference EndingA = new("book", "当前稿  归航", 3, "one", "AI", "甲-手改", "v2", "raw");
    private static readonly ChatReference EndingB = new("book", "当前稿  归航", 3, "two", "AI", "乙-另选", "v1", "raw");

    public static void RecoverComposer()
    {
        var root = Directory.CreateTempSubdirectory("chat-api-composer-");
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var ws = new ConversationSessionWorkspace();
            var chat = ws.EnsureBootstrap();
            var profile = new ChatApiProfile(new Uri("http://127.0.0.1:1/v1/chat/completions"), "shared", "A");
            chat.ApiScopeId = profile.ScopeId;
            chat.DraftReference = Card;
            var selected = new ChatTurnInput(ManuscriptPrompt.Trim(), [], ChatReference.Combine([EndingA, Card]));
            var turn = new ChatQueuedTurn(chat.Id, selected.ModelText, selected.Visible, ManuscriptPrompt,
                false, false, false, false, chat.MemosSessionId, [], 0, true, Reference: selected.Reference,
                PlainPrompt: selected.Prompt) { Api = new(profile, false, Deadline, 0) { DraftReference = chat.DraftReference } };
            var bare = turn with { Api = new(profile, false, Deadline, 0), Reference = EndingA };
            Check(bare.RecoverDraft() is { Reference: null, Input: ManuscriptPrompt }
                && (bare with { IsContinuation = true }).RecoverDraft() is null
                && (bare with { RestoreInputOnCancel = false }).RecoverDraft() is null
                && (bare with { RegenerationRollback = ConversationEdit.CaptureRollback(chat) }).RecoverDraft() is null,
                "Absent reference, continue, forced chapter or edit restored request material.");
            const string typed = "  本次问题：原样保留\r\n";
            var attachment = bare with { SubmittedInput = typed, UserMessage = "拼接正文+已选文件切片",
                SubmittedAttachmentPaths = ["draft/file.txt"], SystemInstruction = "章节及项目卡" };
            var onlyFile = attachment.RecoverDraft()!;
            Check(onlyFile is { Input: typed, Reference: null, AttachmentPaths: ["draft/file.txt"] },
                "The raw composer, local attachment path or intentional user formatting changed.");
            var writing = ConversationSession.Create();
            Check(!onlyFile.RestoreOrKeep(writing, editorBusy: true) && writing.DraftInput.Length == 0,
                "A live expanded editor was displaced.");
            var other = ConversationSession.Create();
            other.DraftAttachmentPaths.Add("later.txt");
            Check(!attachment.RecoverDraft()!.RestoreOrKeep(other) && other.DraftAttachmentPaths is ["later.txt"],
                "A later local file was displaced.");
            var quoted = ConversationSession.Create();
            quoted.DraftReference = EndingB;
            Check(!turn.RecoverDraft()!.RestoreOrKeep(quoted) && quoted.DraftReference == EndingB,
                "A later selection was displaced.");
            Check((turn with { Api = null, Reference = Card }).RecoverDraft()?.Reference == Card,
                "The normal local reference was lost.");
            var local = ConversationSession.Create();
            local.DraftInput = "未发底稿";
            var chapter = new ChapterRequest("前情和章卡", []).ForLocalChat(local, "写下一段", 128);
            Check(chapter.RecoverDraft() is null && local.DraftInput == "未发底稿",
                "A local chapter request became an ordinary draft.");
            var queue = new SessionJobQueue<ChatQueuedTurn>(t => t.SessionId);
            chat.DraftReference = null;
            queue.Enqueue(turn);
            Check(queue.TryRemove(chat.Id, out var removed) && removed is not null && queue.Count == 0,
                "The cancelled submission was not removed.");
            var recovery = removed!.RecoverDraft()!;
            chat.DraftInput = "后来输入";
            Check(!recovery.RestoreOrKeep(chat), "Recovery displaced the current draft.");
            store.Save(ws);
            chat = ReopenInterrupted(store).Active;
            Check(chat.DraftInput == "后来输入" && chat.TryRestorePendingSubmission(out var exchanged, out var failed)
                && exchanged && failed && chat.PendingRecoveries.Single().Input == "后来输入"
                && chat.DraftInput == ManuscriptPrompt, "A later draft or the original input was overwritten.");
            var next = new ChatTurnInput(chat.DraftInput.Trim(), [], ChatReference.Combine([EndingB, chat.DraftReference!]));
            Check(next.ModelText.Contains("乙-另选") && next.ModelText.Contains("船长-明")
                && !next.ModelText.Contains("甲-手改") && chat.DraftReference == Card,
                "Cancelling A, reopening and choosing B's ending leaked the previous one-shot selection.");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void InterruptedHistory()
    {
        var root = Directory.CreateTempSubdirectory("chat-api-legacy-interruption-");
        try
        {
            var file = Path.Combine(root.FullName, "sessions.json");
            var store = new ConversationSessionStore(file);
            foreach (var finish in new[] { "stop", null, "cancelled", "length" })
            {
                File.WriteAllText(file, $$"""
                    {"version":1,"activeId":"main","sessions":[{
                      "id":"main","title":"归航","apiScopeId":"A","lastFinishReason":{{JsonSerializer.Serialize(finish)}},
                      "history":[{"role":"user","content":"旧问","turnId":"one","apiScopeId":"A"},
                                 {"role":"assistant","content":"江","turnId":"one","apiScopeId":"A"}],
                      "transcript":[{"label":"你","text":"旧问","turnId":"one"},{"label":"AI","text":"江","turnId":"one"}]}]}
                    """);
                var chat = ReopenInterrupted(store).Active;
                Check(chat.Transcript[^1].Text == "江" && chat.History[^1].Content == "江",
                    "Even a short or interrupted reply must remain readable.");
                var next = ChatApiHistory.Build(chat.History, "A", "新问", 5);
                Check(next.Select(m => m.Content).SequenceEqual(finish is "cancelled" or "length"
                        ? new[] { "新问" } : ["旧问", "江", "新问"]),
                    $"A legacy {finish ?? "unmarked"} answer was incorrectly included in or excluded from a new request.");
                if (finish is not ("cancelled" or "length")) continue;
                var ws = ReopenInterrupted(store);
                AddExchange(ws.Active, "two", "后问", "后答", "stop");
                store.Save(ws);
                var reopenedWorkspace = ReopenInterrupted(store);
                var reopened = reopenedWorkspace.Active;
                Check(reopened.History[1].ApiInterrupted && !reopened.History[3].ApiInterrupted
                    && ChatApiHistory.Build(reopened.History, "A", "再问", 5)
                        .Select(m => m.Content).SequenceEqual(["后问", "后答", "再问"]),
                    "A later completion erased the earlier interruption or lost the valid suffix.");
                AddExchange(reopened, "three", "网络", "断流", "interrupted");
                Check(ConversationExport.CanContinue(reopened.History, reopened.LastFinishReason)
                    && ChatApiHistory.BuildContinuation(reopened.History, "A", 5).Count == 5
                    && ChatApiHistory.Build(reopened.History, "A", "再问", 5).Count == 1,
                    "Manual continuation traversed an older interruption or failed after disconnect.");
                reopened.History[^1] = reopened.History[^1] with
                {
                    Evidence = AnswerEvidence.ForApi(reopened.History.Take(4).ToArray(), [new("user", "网络")], "A", ignored: true)
                };
                store.Save(reopenedWorkspace);
                reopened = ReopenInterrupted(store).Active;
                var resumed = ChatApiHistory.BuildContinuation(reopened.History, "A", 5);
                Check(resumed.Select(m => m.Content).SequenceEqual(["网络", "断流", ConversationExport.ContinuePrompt]),
                    "Continuing a partial reply brought back history skipped for this exchange.");
            }
        }
        finally { root.Delete(recursive: true); }
    }

    public static void OutputLimitHistory() => OutputLimitHistoryAsync().GetAwaiter().GetResult();

    private static async Task OutputLimitHistoryAsync()
    {
        using var a = Listen();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var root = Directory.CreateTempSubdirectory("chat-api-limit-history-");
        try
        {
            var services = new ChatApiStore(root.FullName);
            var alpha = services.SaveModel(null, false, "A", ChatApiProtocol.OpenAIChat, Address(a), "shared", KeyA, new());
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var ws = new ConversationSessionWorkspace();
            var chat = ws.EnsureBootstrap();
            chat.ApiScopeId = alpha.ScopeId;
            AddExchange(chat, "old", "未选的结局", "渡船离岸", "stop");

            async Task<ChatCompletionResult> Send(IReadOnlyList<ChatMessage> rows, string finish, params string[] expected)
            {
                var body = JsonSerializer.Serialize(new { model = "shared", stream = false,
                    messages = expected.Select((content, i) => new { role = i % 2 == 0 ? "user" : "assistant", content }) });
                var call = ChatApiClient.CompleteAsync(services.OpenForChat(alpha, chat), rows, false, Deadline, null, guard.Token);
                using var peer = await Receive(a, call, "Authorization", KeyA, body, guard.Token);
                await Respond(peer, "application/json", Json.Replace("stop", finish), guard.Token);
                var result = await call;
                Check(result.Content == "江面" && result.FinishReason == finish, "Unexpected fixture reply.");
                Console.WriteLine($"RECEIPT A auth=matched messages={string.Join(" / ", expected)} finish={finish}");
                return result;
            }

            // A one-question request must stay independent on explicit continuation.
            const string prompt = "给第二个结局写提示词";
            var single = ChatApiHistory.Build(chat.History, alpha.ScopeId, prompt, 0);
            var reply = await Send(single, "length", prompt);
            var evidence = AnswerEvidence.ForApi(chat.History, single, alpha.ScopeId, ignored: true);
            AddExchange(chat, "limit", prompt, reply.Content, reply.FinishReason!);
            chat.History[^1] = chat.History[^1] with { Evidence = evidence };
            var next = ChatApiHistory.Build(chat.History, alpha.ScopeId, "普通新问题", 4);
            var resume = ChatApiHistory.BuildContinuation(chat.History, alpha.ScopeId, 4);
            Console.WriteLine($"LIMIT partial={chat.History[^1].ApiInterrupted} next=[{string.Join(" / ", next.Select(m => m.Content))}] continue=[{string.Join(" / ", resume.Select(m => m.Content))}]");
            Check(next is [{ Content: "普通新问题" }] && chat.History[^1].ApiInterrupted,
                "A length-limited answer was treated as a completed exchange.");
            Check(resume.Count == 3 && ConversationExport.CanContinue(chat.History, chat.LastFinishReason),
                "Continuing a limited answer brought back the skipped ending or lost the partial reply.");

            var edit = ws.Revise(chat, "limit", "江面", "仅本机的修改", "修改回答", "once", "", "", "");
            chat.ApiScopeId = "B";
            store.Save(ws);
            ws = ReopenInterrupted(store);
            chat = ws.Active;
            Check(chat.History[^1].Content == "仅本机的修改" && chat.ApiScopeId == "B" &&
                ChatApiHistory.Build(chat.History, "B", "新问", 4, ChatApiHistory.CaptureEdits(chat)).Count == 1,
                "Changing routes lost or exposed the author's edit.");
            chat.ApiScopeId = alpha.ScopeId;
            Check(ChatApiHistory.BuildContinuation(chat.History, alpha.ScopeId, 4, ChatApiHistory.CaptureEdits(chat)).Count == 1 &&
                ws.UndoRevision(chat, edit.Id) && chat.LastFinishReason == "length", "The local edit was sent or lost its stop reason.");
            store.Save(ws);
            ws = ReopenInterrupted(store);
            chat = ws.Active;
            Check(chat.History[^1] is { ApiInterrupted: true, Content: "江面" } && !a.Pending(),
                "Undo or reopening promoted an incomplete reply or sent a request.");
            var original = chat;
            chat = ws.CreateContinuation(original.Id, "新问题分支", _ => { }, () => store.Save(ws));
            Check(chat.ApiScopeId is null, "The copy selected the previous route automatically.");
            chat.ApiScopeId = alpha.ScopeId;
            await Send(ChatApiHistory.Build(chat.History, alpha.ScopeId, "普通新问题", 4), "stop", "普通新问题");
            chat = original;
            await Send(ChatApiHistory.BuildContinuation(chat.History, alpha.ScopeId, 4), "stop",
                prompt, "江面", ConversationExport.ContinuePrompt);
            chat.History[^1] = ChatApiHistory.RecordReply(chat.History[^1], alpha.ScopeId, "stop");
            await Send(ChatApiHistory.Build(chat.History, alpha.ScopeId, "新问", 1), "stop", prompt, "江面", "新问");
            Check(!a.Pending(), "Unexpected repeat request.");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void ContinuationLimit() => ContinuationLimitAsync().GetAwaiter().GetResult();

    private static async Task ContinuationLimitAsync()
    {
        static string Event(string json) => $"data: {json}\n\n";
        var start = Event("""{"type":"message_start","message":{"id":"msg_a","type":"message","role":"assistant","content":[],"usage":{"input_tokens":31,"output_tokens":1}}}""");
        var open = Event("""{"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}""");
        var close = Event("""{"type":"content_block_stop","index":0}""");
        var words = Event("""{"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"，灯塔却"}}""");
        var full = Event("""{"type":"message_delta","delta":{"stop_reason":"model_context_window_exceeded"},"usage":{"output_tokens":3,"cost":0.02}}""");
        var end = Event("""{"type":"message_stop"}""");
        var empty = start + open + close;
        await CheckContinuation("empty-eof", empty + full, limited: true, eof: true);
        await CheckContinuation("no-block-eof", start + full, limited: true, eof: true);
        await CheckContinuation("empty-stop", empty + full + end, limited: true);
        await CheckContinuation("cancel-after-limit", empty + full, limited: true, cancel: true);
        await CheckContinuation("partial-eof", start + open + words + close + full, limited: true, eof: true, suffix: "，灯塔却");
        await CheckContinuation("ordinary-eof", empty, limited: false, eof: true);
        await CheckContinuation("rejected", null, limited: false);
    }

    private static async Task CheckContinuation(string name, string? stream, bool limited,
        bool eof = false, bool cancel = false, string suffix = "")
    {
        const string previous = "  潮水未退  ";
        const string expected = """
            {"model":"draft","stream":true,"max_tokens":4096,"messages":[
              {"role":"user","content":"接写第二个结局"},{"role":"assistant","content":"  潮水未退  "},
              {"role":"user","content":"请从上次中断处继续写，不要重复已经输出的内容。"}]}
            """;
        using var a = Listen();
        using var guard = new CancellationTokenSource(Deadline);
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(guard.Token);
        var root = Directory.CreateTempSubdirectory("chat-api-continue-limit-");
        try
        {
            var services = new ChatApiStore(root.FullName);
            var alpha = services.SaveModel(null, false, "A", ChatApiProtocol.Anthropic,
                $"http://{a.LocalEndpoint}/v1", "draft", KeyA, new());
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var ws = new ConversationSessionWorkspace();
            var chat = ws.EnsureBootstrap();
            chat.ApiScopeId = alpha.ScopeId;
            AddExchange(chat, "old", "未选的第一个结局", "渡船离岸", "stop");
            AddExchange(chat, "two", "接写第二个结局", previous, "length");
            chat.History[^1] = chat.History[^1] with { Evidence = new AnswerEvidence("ignored", []) };
            chat.DraftInput = "手改后尚未发送";
            store.Save(ws);
            ws = ReopenInterrupted(store);
            chat = ws.Active;
            Check(ConversationExport.CanContinue(chat.History, chat.LastFinishReason), "Initial draft cannot continue.");
            var prior = chat.History[^1];
            var messages = ChatApiHistory.BuildContinuation(chat.History, alpha.ScopeId, 4);
            var visible = "";
            var reported = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var call = ChatApiClient.CompleteAsync(services.OpenForChat(alpha, chat), messages, true, Deadline,
                delta => visible += delta, stop.Token, prior.Content, () => reported.TrySetResult());
            using var peer = await Receive(a, call, "x-api-key", KeyA, expected, guard.Token, "/v1/messages");
            if (stream is null)
                await peer.GetStream().WriteAsync("HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"u8.ToArray(), guard.Token);
            else if (cancel)
            {
                await OpenEvents(peer, stream, guard.Token);
                await reported.Task.WaitAsync(guard.Token);
                // Closing the window saves the owning session before it cancels the request.
                ChatApiHistory.TryRecordContinuationLimit(chat, prior, reported.Task.IsCompleted);
                store.Save(ws);
                stop.Cancel();
            }
            else await Respond(peer, "text/event-stream", stream, guard.Token);
            try { await call; throw new InvalidOperationException($"The incomplete continuation {name} was accepted."); }
            catch (OperationCanceledException) when (cancel && !guard.IsCancellationRequested) { }
            catch (ChatApiRequestException error)
            {
                Check(!cancel && error.IsTransportInterruption == eof && error.StatusCode == (stream is null ? 401 : null),
                    $"Wrong failure type for {name}.");
                if (error.IsTransportInterruption && visible.Length > 0)
                {
                    var body = AssistantContinuation.MergeResponse(prior.Content, visible);
                    chat.LastFinishReason = reported.Task.IsCompleted ? ChatApiHistory.ContextLimitReason : "interrupted";
                    chat.History[^1] = ChatApiHistory.RecordReply(prior with { Content = body }, alpha.ScopeId, chat.LastFinishReason);
                    chat.Transcript[^1] = chat.Transcript[^1] with { Text = body };
                }
                else ChatApiHistory.TryRecordContinuationLimit(chat, prior, reported.Task.IsCompleted);
                store.Save(ws);
            }
            var saved = ReopenInterrupted(store).Active;
            var canContinue = ConversationExport.CanContinue(saved.History, saved.LastFinishReason);
            var row = ApiUsageSnapshot.Load(root.FullName).Entries.Single();
            Console.WriteLine($"{name} A exact POST=1 second ending only, full={reported.Task.IsCompleted} visible={visible.Length} body=[{saved.History[^1].Content}] " +
                $"reopen={saved.LastFinishReason} continue={canContinue} received={row.Received} unknown={row.Unknown} rejected={row.Rejected} " +
                $"tokens={row.PromptTokens}/{row.CompletionTokens} cost={row.ProviderCost} interim={row.Interim.Cost}");
            Check(row is { Attempted: 1, Received: 0, Saved: null } && row.SessionId == saved.Id
                && row.ScopeId == alpha.ScopeId && !a.Pending() && !File.ReadAllText(store.Path).Contains(KeyA),
                "Lost attribution, extra submission or credential in history.");
            if (stream is null)
                Check(row is { Rejected: 1, Unknown: 0, HttpStatus: 401, ProviderCost: null }, "Wrong HTTP rejection receipt.");
            else
            {
                Check(row is { Unknown: 1, Rejected: 0, PromptTokens: 31 }, $"Wrong receipt for {name}.");
                Check(limited ? row is { CompletionTokens: 3, ProviderCost: 0.02m }
                        && row.Interim == new InterimApiUsage(eof || cancel, eof || cancel)
                        : row is { CompletionTokens: 1, ProviderCost: null }, $"Wrong numbers for {name}.");
            }
            Check(visible == suffix && reported.Task.IsCompleted == limited && saved.History.Count == 4
                && saved.History[^1] is { TurnId: "two", ApiInterrupted: true, Evidence.Mode: "ignored" }
                && saved.History[^1].Content == previous + suffix && saved.Transcript.Count == 4
                && saved.Transcript[^1].TurnId == "two" && saved.Transcript[^1].Text == previous + suffix
                && saved.DraftInput == "手改后尚未发送", $"Partial answer or draft changed for {name}.");
            Check(saved.LastFinishReason == (limited ? "model_context_window_exceeded" : "length") && canContinue == !limited
                && ChatApiHistory.Build(saved.History, alpha.ScopeId, "新问", 4) is [{ Content: "新问" }],
                $"Incorrect continuation or implicit history after reopening {name}.");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void InterruptedChoices()
    {
        var root = Directory.CreateTempSubdirectory("chat-api-choices-");
        try
        {
            var file = Path.Combine(root.FullName, "sessions.json");
            var store = new ConversationSessionStore(file);
            var ws = new ConversationSessionWorkspace();
            var chat = ws.OpenTemporary(_ => { });
            chat.ApiScopeId = "A";
            AddExchange(chat, "partial", "临时独有问题", "未说完", "cancelled");
            store.Save(ws);
            Check(!ws.SaveTemporary(chat, false, () => throw new InvalidOperationException())
                && !File.ReadAllText(file).Contains(chat.Id) && chat.IsTemporary,
                "An unconfirmed temporary reply was saved.");
            Check(ws.SaveTemporary(chat, true, () => { store.Save(ws); return true; }),
                "Confirmed temporary save failed.");
            ws = ReopenInterrupted(store);
            chat = ws.Active;
            var sourceId = chat.Id;
            var branch = ws.CreateContinuation(sourceId, "归航副本", _ => { }, () => store.Save(ws));
            Check(branch.ApiScopeId is null && branch.History[^1].ApiInterrupted
                && ChatApiHistory.Build(branch.History, "A", "问", 5).Count == 1,
                "A branch inherited send authority or lost the interruption.");
            var edit = ws.Revise(branch, "partial", "未说完", "仅本机改稿", "手改", "once", "", "", "");
            store.Save(ws);
            // Simulate a v1 edit over a stopped answer, before per-reply flags existed.
            var legacy = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(file))!;
            foreach (var item in legacy["sessions"]!.AsArray())
                foreach (var row in item!["history"]!.AsArray()) row!.AsObject().Remove("apiInterrupted");
            File.WriteAllText(file, legacy.ToJsonString());
            ws = ReopenInterrupted(store);
            branch = ws.Active;
            Check(branch.Transcript[^1].Text == "仅本机改稿" && ws.Find(sourceId)!.Transcript[^1].Text == "未说完"
                && ChatApiHistory.BuildContinuation(branch.History, "A", 5, ChatApiHistory.CaptureEdits(branch)).Count == 1,
                "Editing the copy changed the source or made private text continuable.");
            Check(ws.UndoRevision(branch, edit.Id) && branch.History[^1].ApiInterrupted
                && ChatApiHistory.Build(branch.History, "A", "问", 5).Count == 1,
                "Undo silently approved the old partial.");
            branch.ApiScopeId = "A";
            const string rawEdit = "  编辑后的问题\r\n";
            var edited = new ChatTurnInput(rawEdit, [], Card);
            Check(ConversationEdit.TryPrepareRegenerate(branch.History, branch.Transcript, "临时独有问题", 0,
                rawEdit, out var prepared, out _, "partial", edited) && prepared!.Input.Prompt == rawEdit.Trim(),
                "The reviewed API request must retain its existing formatting.");
            var rollback = ConversationEdit.CaptureRollback(branch, "partial", edited);
            branch.DraftInput = "独立的输入";
            ConversationEdit.RestoreRollback(branch, rollback);
            store.Save(ws);
            branch = ReopenInterrupted(store).Active;
            Check(branch.RetryEdit?.Restore() is { Prompt: rawEdit, Reference: { Excerpt: "船长-明" } }
                && branch.DraftInput == "独立的输入" && branch.History[^1].ApiInterrupted,
                "Regeneration rollback trimmed the authored edit, displaced the footer or changed the original reply.");
        }
        finally { root.Delete(recursive: true); }
    }

    private static void AddExchange(ConversationSession chat, string id, string prompt, string text, string finish)
    {
        chat.History.Add(new("user", prompt) { TurnId = id, ApiScopeId = chat.ApiScopeId });
        chat.History.Add(ChatApiHistory.RecordReply(new("assistant", text) { TurnId = id }, chat.ApiScopeId, finish));
        chat.Transcript.Add(new("你", prompt) { TurnId = id });
        chat.Transcript.Add(new("AI", text) { TurnId = id });
        chat.LastFinishReason = finish;
    }

    public static void InterruptedStreamErrors()
    {
        var eof = Exchange(true, "text/event-stream", First + "\n");
        Check(eof.Answer is null && eof.Error is { IsTransportInterruption: true } && eof.Deltas is ["江"],
            "Premature EOF lost the visible partial or reported success.");
        var malformed = Exchange(true, "text/event-stream", First + "\ndata: {invalid}\n\n");
        var echo = Exchange(true, "text/event-stream", First + "\ndata: {\"choices\":[{\"delta\":{\"content\":\""
            + KeyA + "\"}}]}\n\n");
        foreach (var blocked in new[] { malformed, echo })
            Check(blocked.Answer is null && blocked.Error is { IsTransportInterruption: false } && blocked.Deltas is ["江"],
                "A rejected response was classified as safe to keep.");
        var complete = Exchange(true, "text/event-stream", First + "\n" + Done);
        Check(complete.Answer is { Content: "江" } && complete.Error is null,
            "A short answer with a valid end marker was mistaken for an interruption.");
    }

    public static void InterruptedDelivery() => InterruptedDeliveryAsync().GetAwaiter().GetResult();

    private static async Task InterruptedDeliveryAsync()
    {
        using var a = Listen();
        using var b = Listen();
        using var guard = new CancellationTokenSource(TimeSpan.FromSeconds(25));
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(guard.Token);
        var root = Directory.CreateTempSubdirectory("chat-api-interrupted-delivery-");
        try
        {
            var services = new ChatApiStore(root.FullName);
            var alpha = services.SaveModel(null, false, "A", ChatApiProtocol.OpenAIChat, Address(a), "shared", KeyA, new());
            var beta = services.SaveModel(null, false, "B", ChatApiProtocol.OpenAIChat, Address(b), "shared", KeyB, new());
            var file = Path.Combine(root.FullName, "sessions.json");
            var store = new ConversationSessionStore(file);
            var ws = new ConversationSessionWorkspace();
            var chat = ws.EnsureBootstrap();
            void Reopen()
            {
                store.Save(ws);
                ws = ReopenInterrupted(store);
                chat = ws.Active;
                var saved = File.ReadAllText(file);
                Check(!saved.Contains(KeyA) && !saved.Contains(KeyB), "A credential was saved with the chat.");
            }

            async Task<string> Send(ChatApiProfile target, IReadOnlyList<ChatMessage> messages, params string[] expected)
            {
                var call = ChatApiClient.CompleteAsync(services.OpenForChat(target, chat), messages,
                    false, Deadline, null, guard.Token);
                var body = JsonSerializer.Serialize(new { model = "shared", stream = false,
                    messages = expected.Select((content, i) => new { role = i % 2 == 0 ? "user" : "assistant", content }) });
                using var peer = await Receive(target == alpha ? a : b, call, "Authorization",
                    target == alpha ? KeyA : KeyB, body, guard.Token);
                var answer = expected[^1] == ConversationExport.ContinuePrompt ? "风起" : "江面";
                await Respond(peer, "application/json", Json.Replace("江面", answer), guard.Token);
                var reply = await call;
                Check(reply.Content == answer, "The loopback answer was not delivered.");
                Console.WriteLine($"RECEIPT {target.ServiceName} auth=matched exactMessages={expected.Length} last={expected[^1].Split('\n')[^1]}");
                return reply.Content;
            }

            chat.ApiScopeId = alpha.ScopeId;
            chat.SystemInstruction = "项目章卡不外发";
            chat.Manuscript = ChatManuscript.Empty.Append(EndingA with { Excerpt = "甲-原稿" }).Append(EndingB)
                .Revise(0, "甲-原稿", [new(2, "原稿", "手改")]);
            chat.DraftReference = Card;
            var selected = new ChatTurnInput(ManuscriptPrompt.Trim(), [], ChatReference.Combine([EndingA, Card]));
            var frozen = new ChatQueuedTurn(chat.Id, selected.ModelText, selected.Visible, ManuscriptPrompt,
                false, false, false, false, chat.MemosSessionId, [], 0, true, Reference: selected.Reference)
                { Api = new(alpha, false, Deadline, 0) { DraftReference = chat.DraftReference } };
            chat.DraftReference = null;
            // A received exactly the selected material, then failed without an answer.
            var failure = ChatApiClient.CompleteAsync(services.OpenForChat(alpha, chat),
                ChatApiHistory.Build([], alpha.ScopeId, frozen.UserMessage, 0), false, Deadline, null, guard.Token);
            var expectedA = JsonSerializer.Serialize(new { model = "shared", stream = false,
                messages = new[] { new { role = "user", content = selected.ModelText } } });
            using (var peer = await Receive(a, failure, "Authorization", KeyA, expectedA, guard.Token))
                await Respond(peer, "application/json", "{}", guard.Token);
            try { await failure; throw new InvalidOperationException("The empty response was accepted."); }
            catch (ChatApiRequestException) { }
            Check(frozen.UserMessage.Contains("甲-手改") && frozen.UserMessage.Contains("船长-明")
                && !frozen.UserMessage.Contains("甲-原稿") && !frozen.UserMessage.Contains("乙-另选")
                && !frozen.UserMessage.Contains(chat.SystemInstruction) && frozen.RecoverDraft()!.RestoreOrKeep(chat),
                "The failed A request or restored draft contained unselected material.");
            Console.WriteLine("RECEIPT A auth=matched selected=edited-A+card invalid-response restored=original");
            Reopen();
            Check(chat.Manuscript!.Parts[0].Text == "甲-手改" && chat.Manuscript.Undo().Parts[0].Text == "甲-原稿"
                && chat.Manuscript.Parts[1].Text == "乙-另选" && chat.DraftReference == Card
                && chat.DraftInput == ManuscriptPrompt, "A revision, original, or author selection was lost.");
            chat.ApiScopeId = beta.ScopeId;
            try { services.OpenForChat(alpha, chat); throw new Exception("A stale connection was reopened."); }
            catch (InvalidOperationException) { }
            var fresh = new ChatTurnInput(chat.DraftInput.Trim(), [], ChatReference.Combine([EndingB, chat.DraftReference!]));
            var wanted = new ChatTurnInput(ManuscriptPrompt.Trim(), [], ChatReference.Combine([EndingB, Card])).ModelText;
            Check(fresh.ModelText.Split("乙-另选").Length == 2 && fresh.ModelText.Split("船长-明").Length == 2
                && !fresh.ModelText.Contains("甲-"), "A reselected passage was duplicated or mixed with the prior one.");
            var bReply = await Send(beta, ChatApiHistory.Build(chat.History, beta.ScopeId, fresh.ModelText, 0), wanted);
            var sentText = fresh.Build(out var sources);
            AddExchange(chat, "selected", sentText, bReply, "stop");
            chat.History[^2] = chat.History[^2] with { Sources = sources };
            chat.Transcript[^2] = chat.Transcript[^2] with { Text = fresh.Visible };
            chat.DraftInput = "";
            chat.DraftReference = null;
            Reopen();
            Check(chat.History[^2].Sources?.Reference?.Parts().SequenceEqual([EndingB, Card]) == true
                && ChatApiHistory.Build(chat.History, beta.ScopeId, "短问", 5).Count == 1,
                "A selected copy was lost locally or reused automatically.");

            chat.ApiScopeId = alpha.ScopeId;
            var deltas = new List<string>();
            var gotBoth = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var stream = ChatApiClient.CompleteAsync(services.OpenForChat(alpha, chat),
                ChatApiHistory.Build(chat.History, alpha.ScopeId, "短问", 5), true, Deadline,
                value => { deltas.Add(value); if (deltas.Count == 2) gotBoth.TrySetResult(); }, stop.Token);
            using var partialPeer = await Receive(a, stream, "Authorization", KeyA,
                """{"model":"shared","stream":true,"stream_options":{"include_usage":true},"messages":[{"role":"user","content":"短问"}]}""", guard.Token);
            await OpenEvents(partialPeer, First + "\ndata: {\"choices\":[{\"delta\":{\"content\":\"上\"}}]}\n\n", guard.Token);
            await gotBoth.Task.WaitAsync(Deadline, guard.Token);
            stop.Cancel();
            try { await stream; throw new InvalidOperationException("The stopped stream returned a complete answer."); }
            catch (OperationCanceledException) when (!guard.IsCancellationRequested) { }
            AddExchange(chat, "partial", "短问", string.Concat(deltas), "cancelled");
            Reopen();
            Check(chat.History[^1] is { ApiInterrupted: true, Content: "江上" }
                && chat.Transcript[^1].Text == "江上" && ConversationExport.CanContinue(chat.History, chat.LastFinishReason),
                "Stopped text or its status was lost.");
            Console.WriteLine("RECEIPT A auth=matched stream=two-deltas stopped=partial reopened=partial");
            Check(ChatApiHistory.Build(chat.History, alpha.ScopeId, ConversationExport.ContinuePrompt, 5).Count == 1
                && ChatApiHistory.BuildContinuation(chat.History, beta.ScopeId, 5).Count == 1
                && ChatApiHistory.BuildContinuation([chat.History[^2] with { Sources = new("短问", [], Card) },
                    chat.History[^1]], alpha.ScopeId, 5).Count == 1, "A prompt or connection bypassed the boundary.");
            var stoppedId = chat.Id;
            var branch = ws.CreateContinuation(stoppedId, "明确继续", _ => { }, () => store.Save(ws));
            Check(ws.TryActivate(stoppedId, _ => { }, out chat), "Could not return to the original stopped chat.");
            var freshReply = await Send(alpha, ChatApiHistory.Build(chat.History, alpha.ScopeId, "新问", 5), "新问");
            AddExchange(chat, "next", "新问", freshReply, "stop");
            Check(ws.TryActivate(branch.Id, _ => { }, out chat), "Could not open the unmodified branch.");
            branch.ApiScopeId = alpha.ScopeId;
            var follow = ChatApiHistory.BuildContinuation(branch.History, alpha.ScopeId, 5);
            var suffix = await Send(alpha, follow, "短问", "江上", ConversationExport.ContinuePrompt);
            var continued = AssistantContinuation.MergeResponse(branch.History[^1].Content, suffix);
            branch.History = AssistantContinuation.ReplaceLastAssistant(branch.History, continued).ToList();
            branch.History[^1] = ChatApiHistory.RecordReply(branch.History[^1], alpha.ScopeId, "stop");
            branch.Transcript[^1] = branch.Transcript[^1] with { Text = continued };
            branch.LastFinishReason = "stop";
            Reopen();
            Check(!chat.History[^1].ApiInterrupted && ChatApiHistory.Build(chat.History, alpha.ScopeId, "下一问", 5)
                .Select(m => m.Content).SequenceEqual(["短问", "江上风起", "下一问"]), "A completed continuation stayed blocked.");
            var original = ws.Find(stoppedId)!;
            Check(original.History[^3].ApiInterrupted && original.History[^3].Content == "江上"
                && original.History[^1].Content == freshReply && original.History[^5].Content == bReply,
                "A continuation changed its original or the received messages were not saved.");
            var usage = ApiUsageSnapshot.Load(root.FullName);
            Check(usage.Unreadable == 0 && usage.Entries.Count == 5 && usage.Entries.All(r => r.Saved is null)
                && usage.Entries.Single(r => r.ScopeId == beta.ScopeId) is { Received: 1, Unknown: 0 }
                && usage.Entries.Count(r => r.ScopeId == alpha.ScopeId && r.Received == 1) == 2
                && usage.Entries.Count(r => r.ScopeId == alpha.ScopeId && r.Unknown == 1) == 2
                && !a.Pending() && !b.Pending(), "Unexpected retry, usage status or cross-connection dispatch.");
            Console.WriteLine("USAGE A=4 received=2 unknown=2 B=1 received=1 unknown=0 stale-route=not-sent. " +
                "REOPEN original=selected+partial+new branch=selected+continued. No saved count inferred from usage.");
        }
        finally { guard.Cancel(); root.Delete(recursive: true); }
    }

    private static ConversationSessionWorkspace ReopenInterrupted(ConversationSessionStore store)
    {
        var ws = new ConversationSessionWorkspace();
        Check(store.LoadInto(ws, backupOnError: false).Restored, "The test conversation did not reopen.");
        return ws;
    }
}
