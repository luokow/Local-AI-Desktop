using QwenLocalChat.Core;

internal static class ChatRevisionTests
{
    private static void Check(bool ok, string why)
    {
        if (!ok) throw new InvalidOperationException(why);
    }

    public static void Selection()
    {
        static void Expect(string markdown, string selection, int expected)
        {
            var actual = MarkdownPresentation.EditableSelectionStart(markdown, selection);
            Check(actual == expected, $"Selection '{selection}' in '{markdown}' targeted {actual}, expected {expected}.");
        }

        // The one exact match in the source belongs to a different visible sentence or link URL.
        Expect("第一处 **北门**，午后。第二处 北门，傍晚。", "北门，", -1);
        Expect("手写 星河\\! 故事。旁白 星河! 保留。", "星河!", -1);
        Expect("题头 **North**-Gate。[地图](https://example.org/North-Gate)", "North-Gate", -1);
        Expect("题头 North\\-Gate。[地图](https://example.org/North-Gate)", "North-Gate", -1);
        Expect("> 停船。\n\n│ 停船。", "│ 停船。", -1);
        Expect("---\n\n旁白 ──────────────── 结束。", "────────────────", -1);
        Expect("- 停靠。\n\n• 停靠。保留", "• 停靠。", -1);
        Expect("1) 起航。\n8) 靠岸。\n\n保留 2) 靠岸。", "2) 靠岸。", -1);
        Expect("> 停船。\n\n│ 离岸。", "停船。", 2);
        Expect("- **停靠**。\n\n• 已走。", "停靠", 4);
        Expect("---\n\n旁白 结束。", "结束", 8);
        Check(MarkdownPresentation.ToPlainText("> 停船。\n\n---\n\n- 上岸。") == "> 停船。\n\n────────\n\n• 上岸。",
            "the editor's rendered marker check changed copied or exported text");
        Expect("纸**船**在水面。", "纸船", -1);
        Expect("会议。会议。", "会议", -1);
        Expect("正文。", "正文。", -1);
        Expect("只改这一句。", "这一句", 2);
        Expect("**旁句** 只改这一句。", "只改这一句", 7);
        Expect("前段 **加粗**。", "加粗", 5);
        Expect("前段 `行内`。", "行内", 4);
        Expect("前段 [原名](https://example.org/)。", "原名", 4);
        Expect("前面 \\! 之后的港口。", "港口", 9);
    }

    public static void RoundTrip()
    {
        const string old = "周报初稿，周五评审会 10:30。";
        const string next = "周报先说结论，评审时间待核。";
        var space = new ConversationSessionWorkspace();
        var chat = space.EnsureBootstrap();
        chat.SystemInstruction = "保留单位。";
        chat.DraftInput = "不要覆盖新草稿";
        chat.History = [new("user","写周报"){TurnId="1"}, new("assistant",old){TurnId="1"},
                        new("user","继续"){TurnId="2"}, new("assistant","后续答复"){TurnId="2"}];
        chat.Transcript = [new("你","写周报"){TurnId="1"}, new("AI",old){TurnId="1"},
                           new("你","继续"){TurnId="2"}, new("AI","后续答复"){TurnId="2"}];
        var reference = ChatReference.From(chat, 1, "周五评审会 10:30", "raw");
        var once = space.Revise(chat,"1",old,next,"一次改稿","once","","周报","不能长期记录");
        Check(space.ChatRules.Count == 0 && chat.History[1].Content == next && chat.Transcript[1].Text == next
            && reference.Resolve(space.Sessions) is null && chat.History[3].Content == "后续答复", "one-off or stable identity");
        Check(space.UndoRevision(chat,once.Id) && reference.Resolve(space.Sessions) is not null, "undo failed");
        var revision = space.Revise(chat,"1",old,next,"先讲结论","project"," 松林 ","周报、周小结","先写本周结论。");
        var local = space.ChatRules.Single();
        Check(chat.Project == "松林" && local.SourceSession == chat.Id && local.SourceTurn == "1" && local.Enabled, "project source");
        var general = space.Revise(chat,"2","后续答复","后续简短答复","通用简写","global","","摘要","只写三句。");
        Check(chat.Project == "松林" && space.ChatRules.Count == 2, "global changed project");
        var root = Path.Combine(Path.GetTempPath(), "chat-revision-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root,"sessions.json"));
            store.Save(space);
            var loaded = new ConversationSessionWorkspace();
            Check(store.LoadInto(loaded).Restored, "roundtrip");
            var a = loaded.Active;
            Check(a.Project == "松林" && a.Revisions.Count == 2 && a.History[1].Content == next && loaded.ChatRules.Count == 2, "revision did not persist");
            Check(loaded.RulesFor("松林","写周小结").Single().Id == local.Id
                && !loaded.RulesFor("别处","写周报").Any() && !loaded.RulesFor("松林","回答天气").Any()
                && !loaded.RulesFor("","写周报").Any() && !loaded.RulesFor("松林","周报，这次不用约定").Any(),
                "wrong scope or ignored one-off exception");
            var rules = loaded.RulesFor("别处","写摘要");
            Check(rules.Count == 1 && rules[0].Scope == "global", "global preference lost");
            var sent = ChatRule.Compose(a.SystemInstruction, loaded.RulesFor("松林","写周报"));
            Check(sent.Contains("先写本周结论") && sent.Contains("保留单位") && !sent.Contains("10:30")
                && !sent.Contains(a.Id) && !sent.Contains("松林") && !sent.Contains("只写三句"), "leaked past facts or conflicted with existing instructions");
            loaded.UpdateRule(local.Id,"周报","先写风险。",false);
            Check(loaded.RulesFor("松林","写周报").Count == 0, "disabled rule still matches");
            loaded.UpdateRule(local.Id,"周报","先写风险。",true);
            Check(loaded.RulesFor("松林","写周报").Single().Instruction == "先写风险。", "correction did not replace prior text");
            Check(loaded.UndoRevision(a,revision.Id) && loaded.RulesFor("松林","写周报").Single().Instruction == "先写风险。",
                "undo clobbered the explicitly corrected rule");
            Check(loaded.UndoRevision(a,general.Id) && !loaded.RulesFor("松林","写摘要").Any(), "undo left an active learned preference");
            Check(a.DraftInput == "不要覆盖新草稿" && a.Transcript[1].Text == old && a.History[1].Content == old, "undo lost a draft");
            var locked = loaded.Revise(a,"2","后续答复","更新后","修改","once","","","");
            a.History[3] = a.History[3] with { Content = "更新后的另一版本" };
            Check(!loaded.UndoRevision(a,locked.Id) && a.History[3].Content == "更新后的另一版本", "stale undo clobbered another version");
        }
        finally { if (File.Exists(Path.Combine(root, "sessions.json"))) File.Delete(Path.Combine(root, "sessions.json"));
            if (Directory.Exists(root)) Directory.Delete(root); }
    }

    public static void Semantic()
    {
        const string before = "现将结果告知如下。\n烦请于今天回复。\n王老师说：“请务必回复”。\n数量 2 台。\n副标题。\n副标题。";
        const string after = "我说下结果。\n烦请于今天回复。\n王老师说：“请务必回复”。\n数量 2 台。\n副标题。\n副标题。";
        var plan = ChatRevisionPlan.Analyze(before,after,"写一封回复", "少一些公文腔");
        var requests = ChatRevisionAdvisor.Messages(plan, "写一封回复");
        Check(requests.Count == 2 && requests[0].Role == "system" && requests[^1].Content.Contains("烦请于今天回复"),
            "only this draft and correction should be analyzed");
        var options = new ChatGenerationOptions("test", 0.7, 512, false, TimeSpan.FromMinutes(1));
        var ordinary = System.Text.Json.JsonSerializer.SerializeToElement(options.ToRequestBody(requests));
        var guided = System.Text.Json.JsonSerializer.SerializeToElement(
            (options with { ResponseFormat = ChatRevisionAdvisor.ResponseFormat }).ToRequestBody(requests));
        var format = guided.GetProperty("response_format");
        var schema = format.GetProperty("json_schema").GetProperty("schema");
        Check(!ordinary.TryGetProperty("response_format",out _) && format.GetProperty("type").GetString() == "json_schema"
            && !schema.GetProperty("additionalProperties").GetBoolean()
            && schema.GetProperty("properties").GetProperty("suggestions").GetProperty("maxItems").GetInt32() == 3,
            "only explicit analysis should request structured output");
        var result = ChatRevisionAdvisor.Read(plan, """
            {"reason":"希望语气更自然","trigger":"回复","instruction":"把公文套话改成日常用语，原话除外。",
             "suggestions":[{"before":"烦请于今天回复","after":"今天方便回我一下吗","reason":"同类书面语"},
               {"before":"请务必回复","after":"记得回复","reason":"quoted"},
               {"before":"数量 2 台","after":"数量 3 台","reason":"quantity"},
               {"before":"我说下结果","after":"旧稿","reason":"override user edit"},
               {"before":"副标题","after":"新标题","reason":"ambiguous"},
               {"before":"编造的位置","after":"不存在","reason":"missing"}]}
            """);
        Check(result.Suggestions.Count == 1 && result.Suggestions[0].Before == "烦请于今天回复"
            && result.Rejected == 5 && result.Instruction.Contains("日常用语"), "unsafe suggestions escaped review");
        var extended = plan with { Changes = plan.Changes.Concat(result.Suggestions).ToList() };
        Check(extended.Apply([]) == after && extended.Apply([result.Suggestions[0].Start]).Contains("今天方便回我一下吗"),
            "AI edits must require individual acceptance");
        Check(!ChatRevisionAdvisor.Read(plan, "这不是合法 JSON。").Valid, "malformed AI response applied");
    }

    public static void Evidence()
    {
        const string old = "周五现场检查 10:30，提醒 10:05。周三 10:30 访谈不变。原话「周五 10:30」。";
        var updated = old.Replace("现场检查 10:30","现场检查 15:10");
        var session = new ConversationSession { Id = "plan", Transcript = [
            new("你","周五现场检查固定提前 25 分钟提醒。周三访谈提前 10 分钟。"){TurnId="one"},
            new("AI","要不要改成提前 45 分钟？"){TurnId="one"},
            new("你","请写一段日程。"){TurnId="two"},new("AI",old){TurnId="two"},
            new("你","后面的现场检查要提前 40 分钟"){TurnId="three"}] };
        var earlier = ChatRevisionPlan.EarlierQuestions(session, "two");
        var p = ChatRevisionPlan.Analyze(old,updated,"请写一段日程。","",earlier);
        var a = p.Changes.Single(c => c.CanApply);
        Check(a.Reason.Contains("前文") && a.Reason.Contains("25") && p.Apply([a.Start]) == updated.Replace("10:05","14:45"),
            "mixed paragraph or wrong evidence from a later turn");
        var no = ChatRevisionPlan.Analyze(old,updated,"请写一段日程。","",["周四现场检查提前 25 分钟。","访谈提前 25 分钟。"]);
        Check(!no.Changes.Any(c => c.CanApply), "evidence from a different day or task");
        var later = ChatRevisionPlan.Analyze(old,updated,"请写一段日程。","",["周五现场检查提前 25 分钟。","周五现场检查取消提醒。"]);
        Check(!later.Changes.Any(c => c.CanApply), "used an invalidated reminder");
        var corrected = ChatRevisionPlan.Analyze(old,updated,"请写一段日程。","",["现场检查提前 40 分钟。","更正，现场检查现在提前 25 分钟。"]);
        Check(corrected.Changes.Single(c => c.CanApply).After == "14:45", "missed the superseding decision");
    }

    public static void Guard()
    {
        var plan = ChatRevisionPlan.Analyze("请审阅。\n麻烦大家看看。\n烦请尽快回复。",
            "麻烦大家看看。\n已收悉。\n烦请尽快回复。","写回信");
        var proposed = ChatRevisionAdvisor.Read(plan, """
            {"suggestions":[{"before":"麻烦大家看看","after":"敬请审阅","reason":"旧稿有这句，但用户特意改到开头"},
                            {"before":"烦请尽快回复","after":"请尽快回我","reason":"未改动的句子"}]}
            """);
        Check(proposed.Suggestions.Count == 1 && proposed.Suggestions[0].Before == "烦请尽快回复",
            "model offered to overwrite the user's own edit");
        var quotes = ChatRevisionPlan.Analyze("旧开头。\n他说『烦请核对』。\n请确认时间。","开头。\n他说『烦请核对』。\n请确认时间。","写回信");
        Check(ChatRevisionAdvisor.Read(quotes, """
            {"suggestions":[{"before":"他说『烦请核对』","after":"请确认一下","reason":"包含原话"}]}
            """).Suggestions.Count == 0, "suggestion spanning a direct quote was selectable");
    }

    public static void LegacyMismatch()
    {
        var session = new ConversationSession
        {
            Id = "legacy",
            History = [new("user","另一轮的问题与资料"), new("assistant","同一句回答。")],
            Transcript = [new("你","仅可见提问"),new("AI","同一句回答。")],
        };
        Check(ConversationEdit.GetInput(session,null,"仅可见提问",0) is null,
            "a different prompt matched by position and answer alone");
        Check(!ConversationEdit.TryPrepareRegenerate(session.History, session.Transcript, "仅可见提问",0,
            "补充一句", out _, out _), "regeneration overwrote an unmatched legacy question");
        session.History[0] = new ChatMessage("user","仅可见提问");
        Check(ConversationEdit.GetInput(session,null,"仅可见提问",0)?.Prompt == "仅可见提问",
            "a valid old question became inaccessible");
        session.Transcript[0] = new ConversationTurn("你", "仅可见提问\n\n附件：旧文件.txt");
        Check(ConversationEdit.GetInput(session,null,session.Transcript[0].Text,0) is { Missing:true },
            "show the replace/remove options when a pre-existing filename has lost its contents");
        MissingLegacyAttachmentDraft();
        RetryWithoutMovingHistory();
        TemporarilyUnreadableHistory();
    }

    private static void TemporarilyUnreadableHistory()
    {
        var root = Directory.CreateTempSubdirectory("chat-history-read-");
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            var workspace = new ConversationSessionWorkspace();
            var first = store.LoadInto(workspace);
            Check(!first.Restored && first.Warning is null && first.CorruptBackupPath is null
                && workspace.Sessions.Count == 1 && !File.Exists(store.Path), "missing history is an ordinary first run");
            const string valid = """
                {"version":1,"activeId":"A","sessions":[
                  {"id":"A","title":"码头","draftInput":"聊天左岸"},
                  {"id":"B","title":"码头","draftInput":"聊天右岸"}]}
                """;
            File.WriteAllText(store.Path, valid);
            if (OperatingSystem.IsWindows())
            {
                var current = workspace.Active;
                current.DraftInput = "等待重试的草稿";
                using (File.Open(store.Path, FileMode.Open, FileAccess.Read, FileShare.Delete))
                {
                    var blocked = store.LoadInto(workspace);
                    Check(!blocked.Restored && blocked.Warning is not null && blocked.CorruptBackupPath is null
                        && workspace.Active == current && current.DraftInput == "等待重试的草稿",
                        "a read lock must not archive valid history or replace a live draft");
                    try
                    {
                        store.LoadInto(new ConversationSessionWorkspace(), backupOnError: false);
                        throw new InvalidOperationException("retry did not report the continuing read lock");
                    }
                    catch (IOException) { }
                }
            }
            foreach (var backupOnError in new[] { false, true })
            {
                var recovered = new ConversationSessionWorkspace();
                var result = store.LoadInto(recovered, backupOnError);
                Check(result.Restored && result.Warning is null && result.CorruptBackupPath is null
                    && recovered.Active.Id == "A" && recovered.Active.DraftInput == "聊天左岸"
                    && recovered.Find("B")?.DraftInput == "聊天右岸" && recovered.Sessions.Count == 2
                    && File.ReadAllText(store.Path) == valid && root.GetFiles().Length == 1,
                    "the two intact drafts must reopen in place after the lock is released");
            }
        }
        finally { root.Delete(recursive: true); }
    }

    private static void RetryWithoutMovingHistory()
    {
        var root = Directory.CreateTempSubdirectory("chat-history-retry-");
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            const string incomplete = "{\"version\":1,\"sessions\":[";
            File.WriteAllText(store.Path, incomplete);
            var workspace = new ConversationSessionWorkspace();
            var current = workspace.EnsureBootstrap();
            current.DraftInput = "暂时打不开历史时写下的新稿";
            try
            {
                store.LoadInto(workspace, backupOnError: false);
                throw new InvalidOperationException("a failed history retry must reach the caller");
            }
            catch (System.Text.Json.JsonException) { }
            Check(File.ReadAllText(store.Path) == incomplete && root.GetFiles().Length == 1
                && workspace.Active == current && current.DraftInput == "暂时打不开历史时写下的新稿",
                "a failed retry moved the original history or replaced the live draft");
            var regular = store.LoadInto(new ConversationSessionWorkspace());
            Check(!regular.Restored && regular.CorruptBackupPath is { } backup && File.ReadAllText(backup) == incomplete,
                "the ordinary load no longer preserves corrupt history in a backup");
        }
        finally { root.Delete(recursive: true); }
    }

    private static void MissingLegacyAttachmentDraft()
    {
        const string prompt = "仅可见提问", answer = "同一句回答。";
        const string visible = prompt + "\n\n附件：旧文件.txt";
        const string edited = "手改提问，删除缺失附件，保留底部独立稿和原有答复。";
        ConversationSession Example(string id, string? existingId = null) => new()
        {
            Id = id, Title = "同一标题", DraftInput = "独立底稿" + id, DraftAttachmentPaths = [id + ".txt"],
            History = [new("user", prompt) { TurnId = existingId }, new("assistant", answer) { TurnId = existingId }],
            Transcript = [new("你", visible) { TurnId = existingId }, new("AI", answer) { TurnId = existingId }]
        };

        var other = Example("other");
        other.History[0] = new("user", "另一轮问题");
        var wrongAnswer = Example("reply");
        wrongAnswer.Transcript[1] = new("AI", "另一轮回答");
        var reversed = Example("reversed");
        reversed.Transcript.Reverse();
        var extra = Example("extra");
        extra.Transcript[0] = new("你", visible + "\n另一段正文");
        var ambiguous = Example("ambiguous");
        ambiguous.History.AddRange(Example("duplicate").History);
        ambiguous.Transcript.AddRange(Example("duplicate").Transcript);
        var mapped = Example("mapped");
        mapped.History[0] = new("user", prompt) { Sources = new(prompt, [new("旧文件.txt", 99, 12, false)]) };
        var multi = Example("multi");
        multi.Transcript[0] = new("你", prompt + "\r\n\r\n附件：另一份.txt");
        multi.History.AddRange([new("user", "正常提问"), new("assistant", answer)]);
        multi.Transcript.AddRange([new("你", "正常提问"), new("AI", answer)]);
        var workspace = new ConversationSessionWorkspace();
        workspace.ReplaceAll([Example("A"), Example("B", "known-17"), other, wrongAnswer, reversed, extra, ambiguous, mapped, multi], "A");
        var root = Directory.CreateTempSubdirectory("chat-legacy-draft-");
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            store.Save(workspace);
            Check(store.LoadInto(workspace).Restored, "legacy attachment load failed");
            foreach (var key in new[] { "other", "reply", "reversed", "extra", "ambiguous", "mapped" })
            {
                var rejected = workspace.Find(key)!;
                Check(rejected.History.All(m => m.TurnId is null) && rejected.Transcript.All(t => t.TurnId is null),
                    "linked an unverified legacy attachment turn: " + key);
            }
            var a = workspace.Active;
            var turn = a.Transcript[0].TurnId;
            Check(!string.IsNullOrEmpty(turn) && a.History.All(m => m.TurnId == turn) && a.Transcript[1].TurnId == turn,
                "the editable legacy question has no stable draft owner");
            var turns = workspace.Find("multi")!.Transcript;
            Check(turns[0].TurnId is not null && turns[2].TurnId is not null && turns[0].TurnId != turns[2].TurnId,
                "different prompts with the same short answer must retain separate turns");
            var original = ConversationEdit.GetInput(a, turn, visible, 0);
            Check(original is { Missing: true, Prompt: prompt }, "missing attachment was silently dropped");
            a.QuestionDraft = ChatQuestionDraft.Capture(turn!, original!, new(edited, []));
            store.Save(workspace);
            Check(store.LoadInto(workspace).Restored, "legacy attachment edit did not reopen");
            a = workspace.Active;
            var restored = a.QuestionDraft?.Restore(ConversationEdit.GetInput(a, turn, visible, 0)!);
            Check(a.QuestionDraft?.TurnId == turn && restored is { Prompt: edited, Files.Count: 0 }
                && a.History[0].Content == prompt && a.Transcript[0].Text == visible && a.History[1].Content == answer
                && a.DraftInput == "独立底稿A" && a.DraftAttachmentPaths.SequenceEqual(["A.txt"]),
                "lost the edit or file removal, or changed the original question or separate footer");
            var b = workspace.Find("B")!;
            Check(b.Transcript[0].TurnId == "known-17" && b.QuestionDraft is null && b.DraftInput == "独立底稿B"
                && b.DraftAttachmentPaths.SequenceEqual(["B.txt"]) && workspace.Find("mapped")!.History[0].Sources is not null,
                "another session, stable ID or existing source map changed");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void Meeting()
    {
        const string initial = "周五评审会 09:30，312 会议室。\n会前提醒 09:15 检查投影。\n周四 09:30 客户回访。\n旧通知原文「周五评审会 09:30」。";
        var revised = initial.Replace("09:30，312","16:30，312");
        var p = ChatRevisionPlan.Analyze(initial,revised,"请写周五的通知和提醒。","地点不变。",
            ["周五评审会固定提前 15 分钟检查投影。"]);
        var linked = p.Changes.Where(c => c.CanApply).ToArray();
        Check(linked.Length == 1 && linked[0].Before == "09:15" && linked[0].After == "16:15",
            "missed the reminder for an explicitly named pre-meeting action");
        Check(p.Apply([linked[0].Start]) == revised.Replace("09:15","16:15"),
            "changed the meeting room, customer follow-up or old notice");
        var other = ChatRevisionPlan.Analyze(initial.Replace("会前提醒","周五设备检查提醒"),
            revised.Replace("会前提醒","周五设备检查提醒"), "评审会提前 15 分钟检查投影");
        Check(!other.Changes.Any(c => c.CanApply), "unrelated equipment inspection reused the reminder");
        var later = ChatRevisionPlan.Analyze(initial,revised,"周五评审会通知", "",
            ["周五评审会提前 15 分钟检查投影。", "周五评审会取消会前提醒。"]);
        Check(!later.Changes.Any(c => c.CanApply), "revived a revoked reminder");
        var noMarker = ChatRevisionPlan.Analyze(initial.Replace("会前提醒 ",""),revised.Replace("会前提醒 ",""),
            "评审会通知里提前 15 分钟检查投影。");
        Check(noMarker.Changes.Single(c => c.CanApply).After == "16:15", "the earlier reminder action should identify its own row");
        var cancelled = ChatRevisionPlan.Analyze("周三培训 16:00。提醒 15:30，提前 30 分钟。","周三培训 18:00。提醒 15:30，提前 30 分钟。",
            "改培训通知","培训取消提醒，时间以外不动。");
        Check(!cancelled.Changes.Any(c => c.CanApply),"an old lead in the draft overrode the user's cancellation");
        var explicitRoom = ChatRevisionPlan.Analyze(initial.Replace("会议室。","会议室不变。"),
            revised.Replace("会议室。","会议室不变。"),"周五评审会提前 15 分钟检查投影。");
        Check(explicitRoom.Changes.Count(c => c.After == "16:15") == 1, "room-specific exception swallowed the time edit");
    }

    public static void IndependentFacts()
    {
        const string schedule = "周五评审会 09:30。\n周五评审会提醒 09:15。\n周三培训 10:00，提前 15 分钟签到。";
        var unrelated = ChatRevisionPlan.Analyze(schedule, schedule.Replace("09:30","16:30"), "写会议安排");
        Check(!unrelated.Changes.Any(c => c.CanApply), "a later clause lost its day and training context");
        var quote = schedule.Replace("周三培训 10:00，提前 15 分钟签到。","他说「我建议提前 15 分钟」。");
        Check(!ChatRevisionPlan.Analyze(quote,quote.Replace("09:30","16:30"),"写日程").Changes.Any(c=>c.CanApply),
            "attributed speech is not an instruction");
        const string price = "甲公司设备数量 2 台。\n乙公司设备单价 2200 元，小计 4400 元。";
        var amounts = ChatRevisionPlan.Analyze(price,price.Replace("2 台","3 台"),"两份报价");
        Check(!amounts.Changes.Any(c => c.CanApply), "matched an independent price and total using arithmetic coincidence");
        const string day = "甲项目评审会 09:30。\n乙项目评审会提醒 09:15。";
        Check(!ChatRevisionPlan.Analyze(day,day.Replace("09:30","16:30"),"甲项目评审会提前 15 分钟提醒。")
            .Changes.Any(c=>c.CanApply), "a different project also has a review meeting");
    }

    public static void TimeLinks()
    {
        const string original = "周五现场检查 10:30，在 312 室。\r\n周五检查提醒 10:05，提前 25 分钟。\r\n周三 10:30 访谈。\r\n原话「周五检查还是 10:30」。";
        var revised = original.Replace("现场检查 10:30", "现场检查 15:10");
        var plan = ChatRevisionPlan.Analyze(original, revised, "把检查通知和提醒写在一起。", "");
        var choice = plan.Changes.Single(c => c.CanApply);
        Check(choice.Before == "10:05" && choice.After == "14:45" && choice.Reason.Contains("25"), "wrong relative time");
        Check(plan.Changes.Count(c => c.Kind == "keep") >= 2, "the other day and quotation need an explicit boundary");
        Check(plan.Apply([]) == revised && plan.Apply([choice.Start]) == revised.Replace("10:05","14:45"), "changed unrelated text");
        Check(plan.Instruction.Contains("25") && !plan.Instruction.Contains("15:10") && !plan.Instruction.Contains("312"),
            "one-off facts polluted a reusable rule");
        var proposal = ChatRevisionPlan.Analyze("评审 09:30\n请在 09:15 发提醒", "评审 16:30\n请在 09:15 发提醒", "写评审会通知", "");
        Check(!proposal.Changes.Any(c => c.CanApply) && proposal.Changes.Any(c => c.Kind == "review"),
            "a 15-minute offset must not be inferred from coincidence");
        var explicitRule = ChatRevisionPlan.Analyze("评审 09:30\n请在 09:15 发提醒", "评审 16:30\n请在 09:15 发提醒",
            "评审会提前 15 分钟提醒", "");
        Check(explicitRule.Changes.Single(c => c.CanApply).After == "16:15", "a reminder from the user's request was ignored");
        var overnight = ChatRevisionPlan.Analyze("周五会议 18:20\n提醒 17:50，提前 30 分钟", "周五会议 00:10\n提醒 17:50，提前 30 分钟", "会议", "");
        Check(!overnight.Changes.Any(c => c.CanApply), "changing the calendar day must be reviewed");
        var conflict = ChatRevisionPlan.Analyze("周五会议 18:20\n提醒 17:50，提前 30 分钟", "周五会议 16:10\n提醒 17:50，提前 30 分钟",
            "周五会议提前 10 分钟提醒", "");
        Check(!conflict.Changes.Any(c => c.CanApply), "contradictory evidence must not produce a time change");
    }

    public static void MoneyLinks()
    {
        const string old = "泵 A 数量 2 台，单价 2,200 元，小计 4,400 元。\n泵 B 数量 2 台，单价 900 元，小计 1,800 元。\n历史报价 4,400 元。";
        var edited = old.Replace("泵 A 数量 2", "泵 A 数量 3");
        var p = ChatRevisionPlan.Analyze(old, edited, "更新设备报价", "");
        var link = p.Changes.Single(c => c.CanApply);
        Check(link.Before == "4,400" && link.After == "6,600" && link.Reason.Contains("2,200"), "price calculation");
        Check(p.Apply([link.Start]) == edited.Replace("小计 4,400", "小计 6,600"), "a historical price or a second product changed");
        Check(!p.Instruction.Contains("2,200") && !p.Instruction.Contains("泵 A"), "term or product leak");
        var specified = ChatRevisionPlan.Analyze("采购水泵 2 台，单价 2200 元保持不变，小计 4400 元。","采购水泵 3 台，单价 2200 元保持不变，小计 4400 元。","给客户的报价");
        Check(specified.Changes.Single(c => c.CanApply).After == "6600", "an explicitly fixed price must still be usable for arithmetic");
        var fixedTotal = ChatRevisionPlan.Analyze("采购水泵 2 台，单价 2200 元，小计 4400 元不变。","采购水泵 3 台，单价 2200 元，小计 4400 元不变。","报价");
        Check(!fixedTotal.Changes.Any(c=>c.CanApply),"a protected subtotal was changed");
        var missing = ChatRevisionPlan.Analyze("数量 2 台，小计 4400 元", "数量 3 台，小计 4400 元", "报价", "");
        Check(missing.Changes.Any(c => c.Kind == "review") && !missing.Changes.Any(c => c.CanApply), "inferred a missing unit price");
        var discount = ChatRevisionPlan.Analyze("3 件，单价 20 元，折后小计 55 元", "5 件，单价 20 元，折后小计 55 元", "报价", "");
        Check(!discount.Changes.Any(c => c.CanApply), "overwrote a discount");
        var separate = ChatRevisionPlan.Analyze("数量：4 台\n单价：12.50 元\n合计：50.00 元",
            "数量：5 台\n单价：12.50 元\n合计：50.00 元", "写个报价", "");
        Check(separate.Changes.Single(c => c.CanApply).After == "62.50", "did not link exact line items");
    }

    public static void Wording()
    {
        const string old = "周报开头：现将安排告知如下。\n结尾：现将安排告知如下。\n王老师说：“现将安排告知如下。”\n旧稿：现将安排告知如下。";
        var revised = old.Replace("周报开头：现将安排告知如下", "周报开头：跟你说下安排");
        var plan = ChatRevisionPlan.Analyze(old, revised, "请写一份周报", "语气自然，保留老师原话");
        var match = plan.Changes.Single(c => c.CanApply);
        Check(plan.Apply([match.Start]) == revised.Replace("结尾：现将安排告知如下","结尾：跟你说下安排"), "changed a quotation or old version");
        Check(plan.Trigger.Contains("周报") && plan.Instruction.Contains("自然"), "missing user correction");
        var html = ChatRevisionPlan.Analyze("发至样例 A\n通知样例 A\n```\n样例 A\n```", "发至样例 B\n通知样例 A\n```\n样例 A\n```", "改写", "");
        Check(!html.Changes.Any(c => c.CanApply && c.Start > html.Draft.IndexOf("```", StringComparison.Ordinal)),
            "source code should never be rewritten by a prose edit");
        var multiedit = ChatRevisionPlan.Analyze("旧一\n旧二\n旧一", "新一\n新二\n旧一", "润色", "");
        Check(!multiedit.Changes.Any(c => c.CanApply), "ambiguous multi-line change needs manual review");
    }
}
