using System.Text.Json;
using QwenLocalChat.Core;

internal static partial class ChatApiWireTests
{
    public static void ChapterSelection()
    {
        var question = new ChatMessage("user", "One request") { TurnId = "once", ApiScopeId = "A" };
        var reply = new ChatMessage("assistant", "An answer that quotes a private ending")
            { TurnId = "once", ApiScopeId = "A" };
        Check(ChatApiHistory.Build([question, reply], "A", "Next", 4).Count == 3,
            "Normal same-connection history stopped working.");
        var selected = reply with { Evidence = new AnswerEvidence("explicit",
            [new AnswerSource("book", "work/chapter", "a private ending")]) };
        Check(ChatApiHistory.Build([question, selected], "A", "Next", 4) is [{ Content: "Next" }],
            "A chapter reply containing the selected material leaked into the next ordinary request.");
        Check(ChatApiHistory.BuildContinuation([question, selected], "A", 4).Count == 1,
            "Continue silently reused a book selection.");
        Check(ChatApiHistory.Build([question, selected, question with { TurnId = "later" }, reply with { TurnId = "later" }],
            "A", "Another", 4) is [{Content:"One request"}, {Role:"assistant"}, {Content:"Another"}],
            "The boundary must not prevent later ordinary exchanges from continuing.");
        var history = new[] { question with { TurnId = "old", Content = "earlier question" },
            reply with { TurnId = "old", Content = "earlier secret" }, question, selected };
        ConversationTurn[] transcript = [new("你",history[0].Content){ TurnId="old" },
            new("AI",history[1].Content){ TurnId="old" },new("你",question.Content){ TurnId="once" },
            new("AI",selected.Content){ TurnId="once" }];
        Check(!ConversationEdit.TryPrepareRegenerate(history, transcript, question.Content, 0,
            "Revised", out _, out _, "once"),
            "A chapter edit became an unreviewed ordinary request with earlier messages.");
        Check(ConversationEdit.TryPrepareRegenerate(history[..2], transcript[..2], history[0].Content,
            0, "Revised", out _, out _, "old"), "A regular question was blocked.");
        Check(!ConversationExport.CanContinue(history, "length"), "A truncated chapter invited unreviewed continuation.");
        var later = new[] { question with { TurnId = "later" }, reply with { TurnId = "later" } };
        ChatMessage[] dependent = [.. history, later[0], later[1] with { Evidence = new("api", [], ["once"]) }];
        Check(ChatApiHistory.Build(dependent, "A", "Next", 8) is [{ Content:"Next" }],
            "A turn explicitly based on the one-time reply escaped through history.");
        var tokens = new LiteralPromptTokens(messages => messages.Count * 2);
        var local = ConversationContext.BuildAsync(history, "Local", tokens).GetAwaiter().GetResult();
        Check(local.Messages is [{ Content:"Local" }], "Switching to local reused a chapter or older text.");
        var again = AssistantContinuation.BuildPrefillAsync([.. history, .. later], tokens).GetAwaiter().GetResult();
        Check(again.Messages.Count == 2 && again.Messages[0].TurnId == "later",
            "Continuing a later ordinary answer crossed the one-time boundary.");
        var localBook = selected with { ApiScopeId = null };
        Check(ConversationExport.CanContinue([question with { ApiScopeId = null }, localBook], "length"),
            "Locally authored chapter lost normal continuation.");
        const string original = "《潮声》确认：阿榆的配饰是木笛。";
        const string change = "《潮声》更正：阿榆的配饰是银笛。";
        var chat = new ConversationSession
        {
            Id = "writing",
            Transcript = [new("你", original) { TurnId = "base" }, new("AI","好") { TurnId = "base" },
                new("你", change) { TurnId = "once" }, new("AI",selected.Content) { TurnId = "once" }],
            History = [new("user", original) { TurnId = "base" }, new("assistant","好") { TurnId = "base" },
                question with { Content = change }, selected]
        };
        const string next = "续写《潮声》第三章。";
        var legacy = CreativeInput.ForChat(chat, next);
        chat.History[^1] = reply;
        var regular = CreativeInput.ForChat(chat, next);
        Console.WriteLine($"CREATIVE legacy={legacy?.Sources.FirstOrDefault()?.Text} regular={regular?.Sources.FirstOrDefault()?.Text}");
        Check(legacy?.Sources is [{ Id:"base", Text:"阿榆的配饰：木笛", Origin:original }],
            "The old API book receipt failed to isolate the correction from an earlier confirmed fact.");
        Check(regular?.Sources is [{ Id:"once", Text:"阿榆的配饰：银笛", Origin:change }],
            "A normal confirmation on the same connection was ignored.");
        ChapterWireAsync().GetAwaiter().GetResult();
        ChapterInterruptedAsync().GetAwaiter().GetResult();
    }

    private static void Refused(Action action, string reason)
    {
        try { action(); }
        catch (InvalidOperationException) { return; }
        throw new Exception("Expected refusal: " + reason);
    }

    private static async Task ChapterWireAsync()
    {
        using var a = Listen();
        using var b = Listen();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(25));
        var root = Directory.CreateTempSubdirectory("chapter-api-");
        try
        {
            var connections = new ChatApiStore(root.FullName);
            var first = connections.SaveModel(null, false, "Same", ChatApiProtocol.ChatCompletions,
                Address(a), "same", KeyA, new(Stream: false));
            var other = connections.SaveModel(null, false, "Same", ChatApiProtocol.ChatCompletions,
                Address(b), "same", KeyB, new(Stream: false));
            var sessions = new ConversationSessionWorkspace();
            var owner = sessions.EnsureBootstrap();
            owner.ApiScopeId = first.ScopeId;
            owner.DraftInput = "private draft";
            owner.DraftAttachmentPaths.Add("not-an-input.txt");
            owner.History = [new("user","private question"){TurnId="prior",ApiScopeId=first.ScopeId},
                new("assistant","private reply"){TurnId="prior",ApiScopeId=first.ScopeId}];
            owner.Transcript = [new("你","private question"){TurnId="prior"},new("AI","private reply"){TurnId="prior"}];
            owner.DraftReference = ChatReference.From(owner,1,"private reply","raw");
            var studio = new CreativeStudio();
            var work = studio.NewWork("private work title");
            var before = new BookChapter("earlier", 1, "private chapter", "preceding final", "file.md", 0) { Final = true };
            var original = new BookChapter("original", 2, "same ending", "first ending", "file.md", 40);
            work.Chapters.AddRange([before,original]);
            var alternate = work.NewVersion(original.Id, "second before edits");
            var edited = work.NewVersion(alternate.Id, "秘密🔶\r\n回到岸边。\r\n天晴。\n私有结尾");
            var unused = work.NewVersion(original.Id,"unused trial");
            var v1 = studio.WriteNote(work.Id,StudioKind.Person,"private card name","船长怕水。");
            var v2 = studio.Revise(work.Id,v1,"new name",new("新版保密",State:"本镜",Trial:"尝试"));
            var extra = studio.WriteNote(work.Id,StudioKind.Setting,"other detail","other pinned detail");
            var pin = new ChapterPin(v1.Id,1);
            work.Configure(edited.Id,true,before.Id,[pin,new(extra.Id,1)]);
            var store = new CreativeStudioStore(root.FullName);
            store.Save(studio);
            var piece = work.DisplayExcerpt(edited.Id,5,9);
            const string request = "《渡口》确认：阿榆的配饰是手表。改写为对白。";
            const string expected = "选段\n回到岸边。\n天晴。\n\n固定资料\n船长怕水。\n\n本次要求\n" + request;
            ChapterApiSelection Review() => ChapterApiSelection.Create(work,piece,pin,request,owner,first);
            var cancelled = Review();
            Check(cancelled.Text == expected && !a.Pending() && !b.Pending(), "Preview did not match the hand-worked example.");
            Check(ChapterApiSelection.Create(work,piece,null,request,owner,first,english:true).Text ==
                "Passage\n回到岸边。\n天晴。\n\nRequest\n" + request, "Default included a pin or lost the excerpt.");
            Refused(()=>cancelled.TakeForDispatch(store.Load(),owner,first,[new("user",expected)]),"unconfirmed");
            Refused(()=>ChapterApiSelection.Create(work,piece,new(v2.Id,2),request,owner,first),"latest instead of pinned v1");
            Refused(()=>ChapterApiSelection.Create(work,piece,pin,"  ",owner,first),"empty request");
            Refused(()=>ChapterApiSelection.Create(work,piece with { Text="" },pin,request,owner,first),"empty selection");
            var entire = ChapterApiSelection.Create(work,work.Excerpt(original.Id,0,original.Text.Length),
                null, request, owner, first);
            Check(entire.Text == "选段\nfirst ending\n\n本次要求\n" + request && !a.Pending() && !b.Pending(),
                "Selecting an entire short ending must still preview only what the user selected.");
            Refused(()=>entire.TakeForDispatch(store.Load(),owner,first,[new("user",entire.Text)]),
                "whole chapter without confirmation");
            Refused(()=>ChapterApiSelection.Create(work,work.Excerpt(original.Id,0,4),pin,request,owner,first),
                "pinned to the other ending only");
            Refused(()=>ChapterApiSelection.Create(work,piece,pin,request,owner,first with {Protocol=ChatApiProtocol.OpenAIImages}),
                "non-chat connection");
            var otherSession = new ConversationSessionWorkspace();
            var stranger = otherSession.EnsureBootstrap();
            stranger.ApiScopeId = first.ScopeId;
            Refused(()=>Review().Confirm(store.Load(),stranger,first,false,Deadline),"different chat, same connection");
            var temporary = otherSession.OpenTemporary(_=>{});
            temporary.ApiScopeId = first.ScopeId;
            Refused(()=>ChapterApiSelection.Create(work,piece,pin,request,temporary,first),"temporary chat");
            var stale = store.Load();
            var staleWork = stale.Works.Single();
            var index = staleWork.Chapters.FindIndex(c=>c.Id==edited.Id);
            staleWork.Chapters[index] = staleWork.Chapters[index] with { Text = edited.Text + "new tail" };
            var invalid = Review();
            Refused(()=>invalid.Confirm(stale,owner,first,false,Deadline),"changed chapter outside range");
            Refused(()=>invalid.TakeForDispatch(store.Load(),owner,first,[new("user",expected)]),"failed review revived");
            var changedCard = store.Load();
            var versions = changedCard.Works.Single().Items.Single(i=>i.Id==pin.ItemId).Versions;
            versions[0] = versions[0] with { Card=new("手写说明。",State:"本镜保密",Trial:"仅试用") };
            Refused(()=>Review().Confirm(changedCard,owner,first,false,Deadline),"same ID, changed pinned text");
            var manual = ChapterApiSelection.Create(changedCard.Works.Single(),piece,pin,request,owner,first);
            Check(manual.Text == expected.Replace("船长怕水。","手写说明。"),"A raw passage, trial or shot state replaced the manual card.");
            var source = versions[0].Source;
            versions[0] = versions[0] with { Source = source with { Session="work/elsewhere" } };
            Refused(()=>manual.Confirm(changedCard,owner,first,false,Deadline),"note from a different work");
            versions[0] = versions[0] with { Source = source with { Text="new raw text with old digest" } };
            Refused(()=>ChapterApiSelection.Create(changedCard.Works.Single(),piece,pin,request,owner,first),"stale note digest");
            versions[0] = versions[0] with { Source = source with { OnlyChapter=1 } };
            Refused(()=>ChapterApiSelection.Create(changedCard.Works.Single(),piece,pin,request,owner,first),"changed card chapter scope");
            versions.RemoveAt(0);
            Refused(()=>Review().Confirm(changedCard,owner,first,false,Deadline),"missing pinned version, v2 still exists");
            var another = Review();
            owner.ApiScopeId = other.ScopeId;
            Refused(()=>another.Confirm(store.Load(),owner,other,false,Deadline),"switched connection");
            owner.ApiScopeId = first.ScopeId;
            var queued = Review();
            queued.Confirm(store.Load(),owner,first,false,Deadline);
            var repinned = store.Load();
            repinned.Works.Single().Configure(edited.Id,true,before.Id,[new(v1.Id,2)]);
            Refused(()=>queued.TakeForDispatch(repinned,owner,first,[new("user",expected)]),"repinned while queued");
            Refused(()=>queued.TakeForDispatch(store.Load(),owner,first,[new("user",expected)]),"restored after invalid dispatch");
            var injected = Review();
            injected.Confirm(store.Load(),owner,first,false,Deadline);
            Refused(()=>injected.TakeForDispatch(store.Load(),owner,first,[new("system","private"),new("user",expected)]),
                "another history entry entered the wire request");
            var moved = Review();
            moved.Confirm(store.Load(),owner,first,false,Deadline);
            Refused(()=>moved.TakeForDispatch(store.Load(),owner,other,[new("user",expected)]),"different dispatch target");
            Check(!a.Pending() && !b.Pending() && ApiUsageSnapshot.Load(root.FullName).Entries.Count == 0,
                "Validation or cancellation submitted a request.");

            var chosen = Review();
            var turn = chosen.Confirm(store.Load(),owner,first,true,Deadline);
            var api = turn.Api!;
            Check(api.Chapter == chosen && !api.Stream && api.HistoryRounds == 0 && turn.RecoverDraft() is { Reference:null, AttachmentPaths.Count:0 } recovery &&
                recovery.Input == chosen.Request && recovery.ChapterSource == work.Id + "/" + edited.Id &&
                !turn.UseMemos && !turn.SaveLog && !turn.RestoreInputOnCancel && turn.Reference == null &&
                turn.AttachmentSnapshot == null && turn.RequestHistory.SequenceEqual(owner.History),
                "A chapter selection consumed the ordinary draft or changed the local branch.");
            Refused(()=>chosen.Confirm(store.Load(),owner,first,false,Deadline),"double confirmation");
            var connection = connections.OpenForChat(api.Profile,owner);
            var sent = ChatApiHistory.Build(turn.RequestHistory,api.Profile.ScopeId,api.Chapter!.Text,api.HistoryRounds);
            var evidence = api.Chapter.TakeForDispatch(store.Load(),owner,connection.Profile,sent);
            Refused(()=>chosen.TakeForDispatch(store.Load(),owner,connection.Profile,sent),"second dispatch");
            var call = ChatApiClient.CompleteAsync(connection,sent,api.Stream,api.Timeout,null,timeout.Token);
            var wanted = JsonSerializer.Serialize(new { model="same", stream=false, messages=new[]{new{role="user",content=expected}} });
            using var peer = await Receive(a,call,"Authorization",KeyA,wanted,timeout.Token);
            await Respond(peer,"application/json",Json,timeout.Token);
            var reply = await call;
            Check(reply.Content == "江面" && evidence.Items.Count == 2 &&
                evidence.Items[0].Id == work.Id+"/"+edited.Id && evidence.Items[1].Id == work.Id+"/"+v1.Id+"/1" &&
                evidence.Items[1].Text == "船长怕水。", "Reply evidence lost the actual selected version.");
            owner.History.Add(new("user",turn.UserMessage){TurnId=turn.TurnId,ApiScopeId=first.ScopeId,ChapterSelection=true});
            owner.History.Add(ChatApiHistory.RecordReply(new("assistant",reply.Content){TurnId=turn.TurnId,Evidence=evidence,ChapterSelection=true},
                first.ScopeId,reply.FinishReason));
            owner.Transcript.Add(new("你",turn.VisibleUserText){TurnId=turn.TurnId});
            owner.Transcript.Add(new("AI",reply.Content){TurnId=turn.TurnId});
            var disk = new ConversationSessionStore(Path.Combine(root.FullName,"data","sessions.json"));
            disk.Save(sessions);
            var reopened = new ConversationSessionWorkspace();
            Check(disk.LoadInto(reopened).Restored,"Chat failed to reopen.");
            var restored = reopened.Active;
            Check(restored.History[^1].Content == "江面" && restored.History[^1].Evidence?.Items[1].Id == work.Id+"/"+v1.Id+"/1"
                && restored.DraftInput == "private draft" && restored.DraftReference?.Excerpt == "private reply"
                && restored.DraftAttachmentPaths.SequenceEqual(["not-an-input.txt"]), "Draft, answer or reference changed on reopen.");
            foreach (var scope in new[]{first.ScopeId,other.ScopeId})
                Check(ChatApiHistory.Build(restored.History,scope,"Hello",8) is [{ Content:"Hello" }],
                    "Reopened history leaked chapter material.");
            var branch = reopened.CreateContinuation(restored.Id, "local follow-up", _ => { }, () => { });
            Check(branch.ApiScopeId == null && branch.History[^1].ChapterSelection && branch.History[^2].ChapterSelection,
                "The local branch lost the one-time scope during serialization.");
            branch.History[^1] = branch.History[^1] with { Evidence = null };
            Check(ChapterHistory.Recent(branch.History).Count == 0 &&
                !ConversationEdit.TryPrepareRegenerate(branch.History, branch.Transcript, turn.VisibleUserText, 0,
                    "edit", out _, out _, turn.TurnId) &&
                ChatApiHistory.Build(branch.History, first.ScopeId, "Hello", 8) is [{ Content:"Hello" }],
                "Missing display evidence removed the branch boundary.");
            Check(!JsonSerializer.Serialize(branch.History).Contains("chapterSelection", StringComparison.OrdinalIgnoreCase),
                "Private scope metadata escaped the session serializer.");
            var unsent = ConversationSession.Create("retry");
            var promptOnly = turn.RecoverDraft()!;
            Check(!promptOnly.RestoreOrKeep(unsent) && unsent.DraftInput == "" &&
                !unsent.TryRestorePendingSubmission(promptOnly, out _, out _) && unsent.PendingRecoveries.Count == 1,
                "A failed selection became an ordinary prompt, or the author lost the request.");
            var rows = ApiUsageSnapshot.Load(root.FullName).Entries;
            Check(rows is [{Attempted:1,Received:1,Unknown:0,PromptTokens:7,CompletionTokens:2}]
                && rows[0].ScopeId == first.ScopeId && rows[0].SessionId == owner.Id && !a.Pending() && !b.Pending(),
                "The receiver or request ledger counted the wrong target.");
            Check(store.Load().Works.Single().Chapters.Select(c=>c.Text).SequenceEqual(work.Chapters.Select(c=>c.Text))
                && work.Chapters.Any(c=>c.Id==unused.Id), "The book or unused trial changed.");
            Console.WriteLine("CHAPTER approved=1 A=1 B=0 messages=1 exactText=true card=v1 ledgerReceived=1 unknown=0 reopened=true draftPreserved=true");
            const string followUp = "续写《渡口》第三章，阿榆走进山谷。";
            var writing = CreativeInput.ForChat(branch, followUp);
            var local = await ConversationContext.BuildAsync(ChapterHistory.Recent(branch.History), followUp,
                new LiteralPromptTokens(_ => 64), systemInstruction: writing?.Instruction);
            Console.WriteLine("LOCAL after chapter branch=" + string.Join(" | ", local.Messages.Select(m => m.Content)));
            Check(branch.Transcript[^2].Text == request && writing?.Sources.Count == 0 &&
                local.Messages is [{ Role:"user", Content:followUp }],
                "A one-time chapter request became a lasting creative fact when writing locally.");
            foreach (var target in new[] { first, other })
            {
                restored.ApiScopeId = target.ScopeId;
                var prompt = ChatApiHistory.Build(restored.History,target.ScopeId,"Hello",8);
                var follow = ChatApiClient.CompleteAsync(connections.OpenForChat(target,restored),prompt,false,Deadline,null,timeout.Token);
                using var received = await Receive(target==first ? a : b,follow,"Authorization",target==first ? KeyA : KeyB,
                    """{"model":"same","stream":false,"messages":[{"role":"user","content":"Hello"}]}""",timeout.Token);
                await Respond(received,"application/json",Json,timeout.Token);
                Check((await follow).Content=="江面" && !a.Pending() && !b.Pending(),"Unexpected ordinary resubmission.");
            }
            var rotated = Review();
            var pending = rotated.Confirm(store.Load(),owner,first,false,Deadline);
            var current = connections.SaveModel(first,false,"Same",first.Protocol,Address(a),"same","synthetic-rotated",first.Options);
            Refused(()=>connections.OpenForChat(pending.Api!.Profile,owner),"credential rotated after confirmation");
            Refused(()=>rotated.TakeForDispatch(store.Load(),owner,current,[new("user",expected)]),"rotated credentials");
            Check(ApiUsageSnapshot.Load(root.FullName).Entries.Count==3 && !a.Pending() && !b.Pending(),"Revoked selection dispatched.");
            Console.WriteLine("FOLLOWUP same=A switched=B ownCredential=true messagesEach=1 staleOrCancelledPosts=0 rotatedPosts=0");
        }
        finally { timeout.Cancel(); root.Delete(recursive:true); }
    }

    private static async Task ChapterInterruptedAsync()
    {
        using var server = Listen();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var root = Directory.CreateTempSubdirectory("chapter-interrupt-");
        try
        {
            var store = new ChatApiStore(root.FullName);
            var profile = store.SaveModel(null,false,"A",ChatApiProtocol.ChatCompletions,Address(server),"same",KeyA,new());
            var sessions = new ConversationSessionWorkspace();
            var owner = sessions.EnsureBootstrap();
            owner.ApiScopeId = profile.ScopeId;
            owner.DraftInput = "still waiting";
            var studio = new CreativeStudio();
            var work = studio.NewWork("not sent");
            work.Chapters.Add(new("trial",2,"end","private|river|private","draft",0));
            var selection = ChapterApiSelection.Create(work,work.DisplayExcerpt("trial",8,5),null,"Edit",owner,profile,english:true);
            var turn = selection.Confirm(studio,owner,profile,true,Deadline);
            var connection = store.OpenForChat(turn.Api!.Profile,owner);
            var messages = ChatApiHistory.Build(turn.RequestHistory,profile.ScopeId,selection.Text,turn.Api.HistoryRounds);
            var evidence = selection.TakeForDispatch(studio,owner,connection.Profile,messages);
            var deltas = new List<string>();
            var sending = ChatApiClient.CompleteAsync(connection,messages,turn.Api.Stream,turn.Api.Timeout,deltas.Add,limit.Token);
            using (var peer = await Receive(server,sending,"Authorization",KeyA,
                """{"model":"same","stream":true,"messages":[{"role":"user","content":"Passage\nriver\n\nRequest\nEdit"}]}""",limit.Token))
                await OpenEvents(peer,First+"\n",limit.Token); // Drop the stream after one valid chunk.
            try { await sending; throw new Exception("The interrupted stream was treated as complete."); }
            catch (ChatApiRequestException error) when (error.IsTransportInterruption) { }
            Refused(()=>selection.TakeForDispatch(studio,owner,profile,messages),"interrupted retry");
            var partial = ChatApiHistory.RecordReply(new("assistant",deltas.Single()){TurnId=turn.TurnId,Evidence=evidence},
                profile.ScopeId,"interrupted");
            owner.History = [new("user",selection.Request){TurnId=turn.TurnId,ApiScopeId=profile.ScopeId},partial];
            owner.Transcript = [new("你",selection.Request){TurnId=turn.TurnId},new("AI",partial.Content){TurnId=turn.TurnId}];
            owner.LastFinishReason = "interrupted";
            var disk = new ConversationSessionStore(Path.Combine(root.FullName,"data","sessions.json"));
            disk.Save(sessions);
            var reopened = new ConversationSessionWorkspace();
            Check(disk.LoadInto(reopened).Restored && reopened.Active.DraftInput == "still waiting",
                "Interrupted chapter lost the unsent draft on reopen.");
            var history = reopened.Active.History;
            Check(deltas is ["江"] && history[^1] is { ApiInterrupted:true, Content:"江", Evidence.Items.Count:1 }
                && ChatApiHistory.BuildContinuation(history,profile.ScopeId,2).Count==1
                && ChatApiHistory.Build(history,profile.ScopeId,"Hello",2).Count==1 && !server.Pending()
                && ApiUsageSnapshot.Load(root.FullName).Entries is [{ Attempted:1,Received:0,Unknown:1,Rejected:0,Saved:null }],
                "A partial answer was repeated, marked as received, or propagated.");
            Console.WriteLine("INTERRUPT noCard=true chunks=1 submitted=1 received=0 unknown=1 rejected=0 retry=0 reopenedPartial=1");
        }
        finally { limit.Cancel(); root.Delete(recursive:true); }
    }
}
