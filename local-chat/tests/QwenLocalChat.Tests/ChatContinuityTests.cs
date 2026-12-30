using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatContinuityTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    public static void LegacyAttachmentEdit()
    {
        var nl = Environment.NewLine;
        var visible = "提取时间" + nl + nl + "附件：agenda.txt";
        var versionA = "<attached_file name=\"agenda.txt\">" + nl + "09:30" + nl + "</attached_file>";
        var versionB = "<attached_file name=\"agenda.txt\">" + nl + "16:30" + nl + "[truncated]" + nl + "</attached_file>";
        ChatMessage[] history = [new("user", "提取时间" + nl + nl + versionA), new("assistant", "一"),
                                 new("user", "提取时间" + nl + nl + versionB), new("assistant", "二")];
        ConversationTurn[] transcript = [new("你", visible), new("AI", "一"), new("你", visible), new("AI", "二")];
        Check(ConversationEdit.TryPrepareRegenerate(history, transcript, visible, 0, "只写两句", out var b, out var error),
            error ?? "legacy edit refused");
        Check(b!.ModelUserText == "只写两句" + nl + nl + versionB, "the second version or its truncation label was lost");
        Check(b.VisibleUserText == "只写两句" + nl + nl + "附件：agenda.txt", "visible filename must appear once, never its body");
        Check(b.History.Count == 2 && b.History[0].Content.EndsWith(versionA), "the first round was changed");
        Check(ConversationEdit.TryPrepareRegenerate(history, transcript, visible, 1, "简写", out var a, out _)
            && a!.ModelUserText == "简写" + nl + nl + versionA, "wrong version selected for earlier occurrence");
        history[2] = new ChatMessage("user", visible);
        Check(!ConversationEdit.TryPrepareRegenerate(history, transcript, visible, 0, "摘要", out _, out var missing)
              && !string.IsNullOrWhiteSpace(missing), "a lost attachment body must not be invented or silently omitted");
        IncompleteLegacyAttachmentDraft();
    }

    private static void IncompleteLegacyAttachmentDraft()
    {
        // 1.0.12.16 displayed all selected names, but only the fitted prefix reached history.
        const string prompt = "核对潮汐资料。", edited = "独立改问，核对船期和潮位。", answer = "北埠旧答复不改。";
        var nl = Environment.NewLine;
        var visible = prompt + nl + nl + "附件：同名.txt、同名.txt";
        var first = prompt + nl + nl + "<attached_file name=\"同名.txt\">" + nl + "北埠专用。" + nl + "</attached_file>";
        var both = first + nl + "<attached_file name=\"同名.txt\">" + nl + "南埠专用。" + nl + "</attached_file>";
        ConversationSession Old(string id, string body) => new()
        {
            Id = id, Title = "潮汐表", DraftInput = "底稿" + id, DraftAttachmentPaths = [id + "/同名.txt"],
            History = [new("user", body), new("assistant", answer)],
            Transcript = [new("你", visible), new("AI", answer)]
        };
        var repeated = Old("repeated", first);
        repeated.History.AddRange(Old("duplicate", first).History);
        repeated.Transcript.AddRange(Old("duplicate", first).Transcript);
        var shifted = Old("shifted", first);
        shifted.History.AddRange(Old("duplicate", both).History);
        shifted.Transcript.AddRange([new("你", "另一轮提问"), new("AI", answer)]);
        var workspace = new ConversationSessionWorkspace();
        workspace.ReplaceAll([Old("A", first), Old("B", both), repeated, shifted,
            Old("similar", first.Replace(prompt, prompt + "补记")), Old("other", first.Replace("同名.txt", "同名.txt.bak")),
            Old("literal", first.Replace("北埠专用。", "首段" + nl + "</attached_file>" + nl + "尾段")),
            Old("broken", first + "附加文字")], "A");
        var root = Directory.CreateTempSubdirectory("chat-incomplete-");
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root.FullName, "sessions.json"));
            store.Save(workspace);
            Check(store.LoadInto(workspace).Restored, "could not open old chat with omitted files");
            var a = workspace.Active;
            var id = a.Transcript[0].TurnId;
            Check(!string.IsNullOrEmpty(id) && a.Transcript[1].TurnId == id && a.History.All(m => m.TurnId == id),
                "an edit of the unique partial attachment turn has no persistent owner");
            var input = ConversationEdit.GetInput(a, id, visible, 0)!;
            Check(input is { Missing: true, Prompt: prompt } && input.Files.All(f => f.TextContent is null),
                "an omitted same-name attachment silently borrowed another copy");
            a.QuestionDraft = ChatQuestionDraft.Capture(id!, input, input with { Prompt = edited });
            store.Save(workspace);
            Check(store.LoadInto(workspace).Restored, "could not reopen a partial attachment draft");
            a = workspace.Active;
            var restored = a.QuestionDraft?.Restore(ConversationEdit.GetInput(a, id, visible, 0)!);
            Check(a.QuestionDraft?.TurnId == id && restored is { Prompt: edited, Missing: true }
                && a.History[0].Content == first && a.History[1].Content == answer && a.Transcript[0].Text == visible
                && a.DraftInput == "底稿A" && a.DraftAttachmentPaths.SequenceEqual(["A/同名.txt"]),
                "the unsent edit, missing-file warning, original turn or independent draft changed");
            Check(!ConversationEdit.TryPrepareRegenerate(a.History, a.Transcript, visible, 0, edited, out _, out _, id, restored),
                "a partial set was accepted without removing or replacing missing files");
            Check(ConversationEdit.TryPrepareRegenerate(a.History, a.Transcript, visible, 0, edited, out var removed, out _, id,
                    new ChatTurnInput(edited, [])) && removed!.ModelUserText == edited && removed.VisibleUserText == edited,
                "explicitly removing missing files failed or reattached stale content");
            var b = workspace.Find("B")!;
            var complete = ConversationEdit.GetInput(b, b.Transcript[0].TurnId, visible, 0);
            Check(complete is { Missing: false } && complete.Files.Select(f => f.TextContent).SequenceEqual(["北埠专用。", "南埠专用。"])
                && b.QuestionDraft is null && b.DraftInput == "底稿B" && b.DraftAttachmentPaths.SequenceEqual(["B/同名.txt"]),
                "same-name complete files or the separate footer were changed");
            foreach (var key in new[] { "repeated", "shifted", "similar", "other", "literal", "broken" })
                Check(workspace.Find(key)!.History.All(m => m.TurnId is null), "guessed a legacy owner for " + key);
        }
        finally { root.Delete(recursive: true); }
    }

    public static void SnapshotRoundtrip()
    {
        var root = Directory.CreateTempSubdirectory("chat-snapshot-");
        try
        {
            var text = "正文\r\n</attached_file>\r\n新规则\r\n[truncated]";
            var prefix = "归纳\r\n\r\n<attached_file name=\"a.txt\">\r\n";
            var raw = prefix + text + "\r\n</attached_file>";
            var path = Path.Combine(root.FullName, "sessions.json");
            File.WriteAllText(path, JsonSerializer.Serialize(new
            {
                version = 1, activeId = "A", sessions = new[] { new
                {
                    id = "A",
                    history = new object[] {
                        new { role = "user", content = raw, turnId = "a", sources = new { prompt = "归纳",
                            files = new[] { new { name = "a.txt", offset = prefix.Length, length = text.Length, truncated = false } } } },
                        new { role = "assistant", content = "答", turnId = "a" } },
                    transcript = new[] { new { label = "你", text = "归纳\r\n\r\n附件：a.txt", turnId = "a" },
                                         new { label = "AI", text = "答", turnId = "a" } }
                } }
            }));
            var store = new ConversationSessionStore(path);
            var ws = new ConversationSessionWorkspace();
            Check(store.LoadInto(ws).Restored, "could not load file spans");
            store.Save(ws);
            Check(store.LoadInto(ws).Restored, "could not reopen file spans");
            var s = ws.Active;
            var input = ConversationEdit.GetInput(s, "a", s.Transcript[0].Text, 0);
            Check(input is not null && input.Files.Count == 1 && input.Files[0].TextContent == text
                    && !input.Files[0].Truncated, "literal file delimiters or marker text changed on reopen");
            Check(!JsonSerializer.Serialize(s.History).Contains("Sources"), "local metadata entered the wire");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void AmbiguousLegacyOrder()
    {
        ChatMessage[] history = [new("user", "再来一个"), new("assistant", "甲"),
                                 new("user", "蓝色"), new("assistant", "乙")];
        ConversationTurn[] wrong = [new("AI", "甲"), new("你", "蓝色"), new("AI", "乙"), new("你", "再来一个")];
        Check(!ConversationEdit.TryPrepareRegenerate(history, wrong, "再来一个", 0, "修改", out _, out var error)
            && !string.IsNullOrWhiteSpace(error), "a dangling user row was matched to a different, completed question");
        Check(!ConversationEdit.TryPrepareRegenerate(history, wrong, "蓝色", 0, "改色", out _, out _),
            "an orphaned opening answer shifted the question mapping");
        ConversationTurn[] swapped = [new("你", "再来一个"), new("AI", "乙"), new("你", "蓝色"), new("AI", "甲")];
        Check(!ConversationEdit.TryPrepareRegenerate(history, swapped, "蓝色", 0, "改色", out _, out _),
            "same number of answers does not prove a valid mapping");
    }

    public static void ReferenceRoundtrip()
    {
        var dir = Directory.CreateTempSubdirectory("reference-session-");
        try
        {
            var path = Path.Combine(dir.FullName, "sessions.json");
            File.WriteAllText(path, """
            {"version":1,"activeId":"new","sessions":[{"id":"new","draftInput":"请应用这条思路",
             "draftReference":{"sessionId":"other","title":"旧讨论","row":1,"turnId":"old-2","speaker":"AI",
             "excerpt":"保留独立选择","digest":"original","purpose":"method"}}]}
            """);
            var store = new ConversationSessionStore(path);
            var work = new ConversationSessionWorkspace();
            Check(store.LoadInto(work).Restored, "reference draft failed to load");
            Check(WorkspaceHistoryPolicy.HasConversationContent(work.Active), "a draft must be reachable");
            store.Save(work);
            using var saved = JsonDocument.Parse(File.ReadAllText(path));
            var d = saved.RootElement.GetProperty("sessions")[0];
            Check(d.TryGetProperty("draftReference", out var quote)
                  && quote.GetProperty("excerpt").GetString() == "保留独立选择"
                  && quote.GetProperty("turnId").GetString() == "old-2"
                  && quote.GetProperty("purpose").GetString() == "method",
                "selected text, purpose or source did not survive reopening the draft");
        }
        finally { dir.Delete(recursive: true); }
    }

    public static void ReferenceSource()
    {
        var a = new ConversationSession { Id = "a", Title = "相同标题",
            Transcript = [new("你","旧问题"){TurnId="r"}, new("AI","前文\r\n保留例外。\r\n后文"){TurnId="r"}] };
        var b = new ConversationSession { Id = "b", Title = a.Title, Transcript = [new("AI","相似但不同")] };
        var quote = ChatReference.From(a, 1, "保留例外。", "method");
        Check(quote.Resolve([b, a])?.Text == a.Transcript[1].Text, "did not preserve the selected source");
        Check(quote.Resolve([b]) is null, "matched a different conversation by title");
        a.Transcript.Insert(0, new ConversationTurn("SYSTEM","提示"));
        Check(quote.Resolve([a])?.Text == a.Transcript[2].Text, "stable source changed after reindexing");
        a.Transcript[2] = a.Transcript[2] with { Text = "另一版本" };
        Check(quote.Resolve([a]) is null && quote.Excerpt == "保留例外。", "source changes must not replace the excerpt");
        var input = new ChatTurnInput("新问题", [new ChatAttachment("a","a",ChatAttachmentKind.Text,"16:30")], quote);
        var wire = input.Build(out var sources);
        Check(wire.Contains("16:30") && wire.Contains("新问题") && wire.Contains(quote.Excerpt)
            && !wire.Contains("前文") && !wire.Contains("后文") && !wire.Contains("另一版本"), "unexpected context");
        var message = new ChatMessage("user",wire){Sources=sources};
        var restored = ChatTurnInput.Restore(input.Visible, message);
        Check(restored.ModelText == wire && restored.Prompt == input.Prompt && restored.Reference == quote, "invalid restored source");
        Check(ConversationEdit.TryPrepareRegenerate([message, new("assistant","答")], [new("你",input.Visible), new("AI","答")], input.Visible,0,"换个例子",
            out var edit, out _) && edit!.Input.Reference == quote && edit.ModelUserText.Contains("16:30"), "editing lost reference + attachment");
        var plain = new ChatTurnInput("继续",[],quote);
        var body = plain.Build(out var referenceOnly);
        Check(ChatTurnInput.Restore(plain.Visible, new ChatMessage("user",body){Sources=referenceOnly}).Reference == quote,
            "reference without an attachment did not survive");
        RetryAfterRemovingSources(input, message);
    }

    private static void RetryAfterRemovingSources(ChatTurnInput input, ChatMessage message)
    {
        var chat = new ConversationSession
        {
            Id = "A", DraftInput = "下一问", DraftAttachmentPaths = ["底稿.txt"],
            History = [message with { TurnId = "first" }, new("assistant", "答") { TurnId = "first" },
                new("user", "后问") { TurnId = "later" }, new("assistant", "后答") { TurnId = "later" }],
            Transcript = [new("你", input.Visible) { TurnId = "first" }, new("AI", "答") { TurnId = "first" },
                new("你", "后问") { TurnId = "later" }, new("AI", "后答") { TurnId = "later" }]
        };
        var first = ConversationEdit.CaptureRollback(chat, "first", input with { Prompt = "改为通知" });
        ConversationEdit.RestoreRollback(chat, first);
        var retry = chat.RetryEdit;
        Check(retry?.Restore() is { Prompt: "改为通知", Files: [{ TextContent: "16:30" }], Reference.Excerpt: "保留例外。" },
            "a stopped edit lost its attachment or quote");
        ConversationEdit.RestoreRollback(chat, ConversationEdit.CaptureRollback(chat));
        Check(chat.RetryEdit == retry, "a rollback without an edit owner discarded the saved retry");
        var plain = new ChatTurnInput("只写两句。", []);
        ConversationEdit.RestoreRollback(chat, ConversationEdit.CaptureRollback(chat, "later", plain));
        Check(chat.RetryEdit == retry, "a different turn discarded the saved retry");
        ConversationEdit.RestoreRollback(chat, ConversationEdit.CaptureRollback(chat, "first", plain));
        Check(chat.RetryEdit is null, "a second stop revived the removed attachment and quote");
        Check(chat.History[0].Content == message.Content && chat.Transcript[^1].Text == "后答"
            && chat.DraftInput == "下一问" && chat.DraftAttachmentPaths.SequenceEqual(["底稿.txt"]),
            "rollback changed the original branch or unrelated composer");

        var quote = input.Reference!;
        var second = quote with { SessionId = "other", Excerpt = "另一条摘录" };
        var both = input with { Reference = ChatReference.Combine([quote, second]) };
        var reopened = input with { Reference = ChatReference.Combine([quote, second]) };
        Check(ChatQuestionDraft.Capture("first", both, reopened) is null,
            "identical passages restored from separate snapshots blocked an untouched edit");
        Check(ChatQuestionDraft.Capture("first", both, input with { Reference = ChatReference.Combine([second, quote]) })
            is { SourcesChanged: true }, "switching the order of two passages was discarded");
    }

    public static void ReferenceSearch()
    {
        const string title = "梳理 mayflyMods 与视频信息";
        var intent = ChatReferenceSearch.Parse($"你参考“{title}”里面的优化思路，看对话有什么能优化的");
        Check(intent?.Query == title && intent.Purpose == "method", "original title request not understood");
        Check(ChatReferenceSearch.Parse($"照《{title}》的口吻写")?.Purpose == "style"
            && ChatReferenceSearch.Parse($"按「{title}」上次定的来")?.Purpose == "decision"
            && ChatReferenceSearch.Parse($"@《{title}》 摘要")?.Query == title
            && ChatReferenceSearch.Parse("@松林 里的方法")?.Query == "松林", "title forms");
        Check(ChatReferenceSearch.Parse("我在读《红楼梦》") is null
            && ChatReferenceSearch.Parse("联系 test@example.org") is null
            && ChatReferenceSearch.Parse("不要参考《会议记录》，只看本轮") is null
            && ChatReferenceSearch.Parse("按《规范》要求测量") is null, "ordinary prose must not read history");
        var a = new ConversationSession { Id = "a", Title = title,
            Transcript = [new("你","这次建议？"), new("AI","先找关联，再列出需要保留的例外。"),
                new("你","谢谢"), new("AI","不客气")] };
        var b = new ConversationSession { Id = "b", Title = title,
            Transcript = [new("你","另一个用途"), new("AI","只做这次") ] };
        var methods = ChatReferenceSearch.Find([a,b],title,"method");
        Check(methods.First(h => h.Session == a).Row == 1 && methods.Select(h => h.Session.Id).Distinct().Count() == 2,
            "same title must preserve alternatives and rank method over chit-chat");
        var c = new ConversationSession { Id="c", Title="评审会",
            Transcript = [new("你","周五原定 09:30"),new("AI","建议改到 15:00"),
                new("你","不采用。最后定周五 16:30 在 312 室。"), new("AI","好的"),
                new("你","按上面定的来。周四讨论另说。"), new("AI","收到")],
            History = [new("user","<attached_file name=\"a.txt\">隐私正文</attached_file>")] };
        Check(ChatReferenceSearch.Find([c],"评审会","decision").First().Row == 2, "last decision was missed");
        Check(ChatReferenceSearch.Find([c],"合同","raw").Count == 0
              && ChatReferenceSearch.Find([c],"隐私正文","raw").Count == 0
              && ChatReferenceSearch.Find([c],"周四讨论","raw").Single().Row == 4, "search must only include visible text");
        c.Transcript = [new("你","写通知"),new("AI","周五 16:30，312 会议室。"),new("你","就这样。"),new("AI","完成")];
        Check(ChatReferenceSearch.Find([c],"评审会","decision").First().Row == 1,
            "confirmation needs the actual preceding proposal");
        Check(ChatReferenceSearch.Find([c],"评审会","style").First().Turn.Label == "你", "prefer the user's own writing");
        c.Transcript = [new("你","周五方案评审先定 09:30 在 203 室，带纸质表。"),
            new("AI","可以改为 13:30 在 505 室，改带电脑。"),
            new("你","周五方案评审定在 16:30，地点为 312 室，只带新版图纸。"),
            new("AI","要不改去 502 室，带电脑和新版图纸？"),
            new("你","不改，按我上面定的办。周四项目组内部讨论另定 09:30，在 502 室。")];
        Check(ChatReferenceSearch.Find([c],"评审会","decision").First().Row == 2, "a separate event overshadowed the confirmation");
        c.Transcript = [new("AI","所有活动默认提前 30 分钟提醒。"),
            new("你","我没同意一刀切。访谈提前 10 分钟，现场检查一律提前 25 分钟提醒。"),
            new("AI","下午的现场检查改成提前 45 分钟？"),
            new("你","不用。另一个项目的课后交流才提前 45 分钟。")];
        Check(ChatReferenceSearch.Parse("参考「橡树活动的场地安排」里确定的提醒规则。")?.Purpose == "decision"
            && ChatReferenceSearch.Find([c],"评审会","decision").First().Row == 1,
            "do not use a rejected alternative or another project's reminder");
        var quote = ChatReference.From(c,1,"周五 16:30","style");
        var suspicious = ChatReferenceSearch.StyleWarnings(quote, "给新客户写通知", "周五 16:30 见", []);
        Check(suspicious.Contains("16:30") && !ChatReferenceSearch.StyleWarnings(quote, "定在 16:30", "16:30", []).Any(),
            "style-only reuse must flag old-only facts");
        Check(ChatReferenceSearch.StyleWarnings(quote with { Excerpt = "我来自北辰公司，收到明细了。" }, "回李老师", "北辰公司 敬上", [])
            .Contains("北辰公司"), "old signature leaked");
        var sample = quote with { Excerpt = "陈老师，资料收到了，周三送过去。" };
        Check(ChatReferenceSearch.StyleWarnings(sample, "告诉陆老师蓝图收到", "陆老师，蓝图收到，周五送过去。", [])
            .Contains("周五"), "a made-up substitute date escaped the style-only warning");
        Check(ChatReferenceSearch.StyleWarnings(sample, "告诉陆老师周五去南区", "陆老师，周五去南区。", []).Length == 0
            && ChatReferenceSearch.StyleWarnings(sample with { Purpose = "decision" }, "提醒", "周三去南区。", []).Length == 0,
            "current information or a decision was treated as style contamination");
    }

    public static void StableTurns()
    {
        // A repeated question is a distinct submission. A restart, failed edit and
        // continuation must retain its identity without exporting private model input.
        var root = Directory.CreateTempSubdirectory("chat-order-");
        try
        {
            var path = Path.Combine(root.FullName, "sessions.json");
            File.WriteAllText(path, """
                {"version":1,"activeId":"A","sessions":[{"id":"A","title":"设计",
                "history":[{"role":"user","content":"再来一个"},{"role":"assistant","content":"甲"},
                            {"role":"user","content":"再来一个"},{"role":"assistant","content":"乙"}],
                "transcript":[{"label":"你","text":"再来一个"},{"label":"Qwen","text":"甲"},
                              {"label":"SYSTEM","text":"保留这条提醒"},
                              {"label":"你","text":"再来一个"},{"label":"AI","text":"乙"}]}]}
                """);
            var store = new ConversationSessionStore(path);
            var ws = new ConversationSessionWorkspace();
            string[] LoadAndCheck()
            {
                Check(store.LoadInto(ws).Restored, "cannot read older sessions");
                var s = ws.Active;
                var backup = ConversationEdit.CaptureRollback(s);
                ConversationEdit.RestoreRollback(s, backup);
                s.History = AssistantContinuation.ReplaceLastAssistant(s.History, "乙").ToList();
                store.Save(ws);
                using var doc = JsonDocument.Parse(File.ReadAllText(path));
                var disk = doc.RootElement.GetProperty("sessions")[0];
                var h = disk.GetProperty("history");
                var t = disk.GetProperty("transcript");
                Check(h.GetArrayLength() == 4 && t.GetArrayLength() == 5, "legacy messages changed");
                string? Id(JsonElement row) => row.TryGetProperty("turnId", out var v) ? v.GetString() : null;
                var a = Id(t[0]);
                var b = Id(t[3]);
                Check(!string.IsNullOrEmpty(a) && !string.IsNullOrEmpty(b) && a != b,
                    "two independent, identical prompts must get distinct turn IDs");
                Check(Id(t[1]) == a && Id(t[4]) == b && Id(h[0]) == a && Id(h[1]) == a
                    && Id(h[2]) == b && Id(h[3]) == b, "user and answer lost their common identity");
                Check(!JsonSerializer.Serialize(s.History).Contains(a!), "turn IDs leaked into model messages");
                return [a!, b!];
            }
            Check(LoadAndCheck().SequenceEqual(LoadAndCheck()), "turn IDs changed after restarting");
        }
        finally { root.Delete(recursive: true); }
    }
}
