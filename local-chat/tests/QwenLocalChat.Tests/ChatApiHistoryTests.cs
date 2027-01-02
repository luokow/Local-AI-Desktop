using QwenLocalChat.Core;

internal static class ChatApiHistoryTests
{
    private const string A = "service-A/1";
    private const string B = "service-B/1";

    // A v1 file written before either the conversation or the rows had API scopes.
    // Both drafts have the same title. Only the ID identifies the one being edited.
    private const string Legacy = """
        {"version":1,"activeId":"main","sessions":[
          {"id":"side","title":"航线稿","draftInput":"东岸旁稿","draftAttachmentPaths":["east/map.txt"],
           "memosSessionId":"side-memory",
           "history":[{"role":"user","content":"东岸原问","turnId":"local"},
                      {"role":"assistant","content":"东岸原答","turnId":"local"}],
           "transcript":[{"label":"你","text":"东岸原问","turnId":"local"},
                         {"label":"AI","text":"东岸原答","turnId":"local"}]},
          {"id":"main","title":"航线稿","draftInput":"西岸底稿","draftAttachmentPaths":["west/map.txt"],
           "memosSessionId":"main-memory","systemInstruction":"仅供本机的写作要求",
           "history":[
             {"role":"user","turnId":"file","content":"核对\r\n\r\n<attached_file name=\"map.txt\">\r\n旧图原文-47\r\n</attached_file>",
              "sources":{"prompt":"核对","files":[{"name":"map.txt","offset":38,"length":7,"truncated":false}]}},
             {"role":"assistant","content":"本机读图结果","turnId":"file"},
             {"role":"user","content":"西岸原问","turnId":"local"},
             {"role":"assistant","content":"西岸原答","turnId":"local"}],
           "transcript":[{"label":"你","text":"核对\r\n\r\n附件：map.txt","turnId":"file"},
                         {"label":"AI","text":"本机读图结果","turnId":"file"},
                         {"label":"你","text":"西岸原问","turnId":"local"},
                         {"label":"AI","text":"西岸原答","turnId":"local"}]}]}
        """;

    public static void SessionRoundTrip()
    {
        var root = Directory.CreateTempSubdirectory("chat-api-history-");
        try
        {
            var path = Path.Combine(root.FullName, "sessions.json");
            File.WriteAllText(path, Legacy);
            var original = File.ReadAllBytes(path);

            ConversationSessionWorkspace Open(string active, string? selection, params (string Id, string Scope)[] turns)
            {
                var ws = new ConversationSessionWorkspace();
                var result = new ConversationSessionStore(path).LoadInto(ws, backupOnError: false);
                Check(result.Restored && result.SessionCount == 2 && ws.Active.Id == active,
                    "The saved active conversation or its neighbor was lost");
                CheckLocalRows(ws);
                var saved = ws.Find("main")!;
                Check(saved.ApiScopeId == selection, "The selection must survive independently of the last message");
                Check(saved.History.Count == 4 + turns.Length * 2 && saved.Transcript.Count == saved.History.Count,
                    "Saving the selection inserted or removed turns");
                for (var i = 0; i < turns.Length; i++)
                {
                    var index = 4 + i * 2;
                    var question = saved.History[index];
                    var answer = saved.History[index + 1];
                    var (id, scope) = turns[i];
                    Check(question is { Role: "user", Sources: null } && answer is { Role: "assistant", Sources: null } &&
                        question.ApiScopeId == scope && answer.ApiScopeId == scope &&
                        question.TurnId == id && answer.TurnId == id,
                        $"The saved rows of API turn {id} lost their identity or inherited the current selection");
                }
                return ws;
            }

            var workspace = Open("main", null);
            var main = workspace.Active;
            main.ApiScopeId = A;
            Expect("first API question", main.History, A, "拟一个船名", 8);
            Check(File.ReadAllBytes(path).SequenceEqual(original), "Opening or reading history rewrote the old file");
            AddReply(main, "a1", "拟一个船名", "晨星");
            var store = new ConversationSessionStore(path);
            store.Save(workspace);

            workspace = Open("main", A, ("a1", A));
            main = workspace.Active;
            Expect("reopened A", main.History, A, "再短点", 8, ("user", "拟一个船名"), ("assistant", "晨星"));
            // Even if an old attachment was mistakenly tagged with A, the source map disqualifies it.
            Expect("old file tagged as A", [main.History[4], main.History[5],
                main.History[0] with { ApiScopeId = A }, main.History[1] with { ApiScopeId = A }], A, "再短点", 8);
            AddReply(main, "a2", "再短点", "星");
            main.ApiScopeId = B;
            // Persist the changed selection while another draft is active, before B has ever replied.
            Check(workspace.TryActivate("side", _ => { }, out _), "Could not select the neighboring draft");
            store.Save(workspace);
            workspace = Open("side", B, ("a1", A), ("a2", A));
            Check(workspace.TryActivate("main", _ => { }, out main), "Could not return to the edited draft");
            Expect("first B", main.History, B, "画面用什么颜色", 8);
            Expect("A rows still belong to A", main.History, A, "回看", 8,
                ("user", "拟一个船名"), ("assistant", "晨星"), ("user", "再短点"), ("assistant", "星"));
            AddReply(main, "b1", "画面用什么颜色", "靛蓝");
            main.ApiScopeId = null;
            store.Save(workspace);

            main = Open("main", null, ("a1", A), ("a2", A), ("b1", B)).Active;
            Expect("after returning to local", main.History, B, "换一种呢", 8,
                ("user", "画面用什么颜色"), ("assistant", "靛蓝"));
            Expect("A cannot reach back through B", main.History, A, "重新开始", 8);
        }
        finally { root.Delete(recursive: true); }
    }

    private static void CheckLocalRows(ConversationSessionWorkspace ws)
    {
        var side = ws.Find("side")!;
        Check(side is { Title: "航线稿", DraftInput: "东岸旁稿", DraftAttachmentPaths: ["east/map.txt"],
                MemosSessionId: "side-memory", ApiScopeId: null } &&
            side.History is [{ Role: "user", Content: "东岸原问", TurnId: "local", ApiScopeId: null, Sources: null },
                             { Role: "assistant", Content: "东岸原答", TurnId: "local", ApiScopeId: null, Sources: null }] &&
            side.Transcript is [{ Label: "你", Text: "东岸原问", TurnId: "local" },
                                { Label: "AI", Text: "东岸原答", TurnId: "local" }],
            "The same-title neighbor was modified");
        var main = ws.Find("main")!;
        Check(main is { Title: "航线稿", DraftInput: "西岸底稿", DraftAttachmentPaths: ["west/map.txt"],
                MemosSessionId: "main-memory", SystemInstruction: "仅供本机的写作要求" } &&
            main.History is [
                { Role: "user", TurnId: "file", ApiScopeId: null,
                  Content: "核对\r\n\r\n<attached_file name=\"map.txt\">\r\n旧图原文-47\r\n</attached_file>",
                  Sources: { Prompt: "核对", Files: [{ Name: "map.txt", Offset: 38, Length: 7, Truncated: false }] } },
                { Role: "assistant", Content: "本机读图结果", TurnId: "file", ApiScopeId: null, Sources: null },
                { Role: "user", Content: "西岸原问", TurnId: "local", ApiScopeId: null, Sources: null },
                { Role: "assistant", Content: "西岸原答", TurnId: "local", ApiScopeId: null, Sources: null }, ..] &&
            main.Transcript is [{ Label: "你", Text: "核对\r\n\r\n附件：map.txt", TurnId: "file" },
                { Label: "AI", Text: "本机读图结果", TurnId: "file" },
                { Label: "你", Text: "西岸原问", TurnId: "local" }, { Label: "AI", Text: "西岸原答", TurnId: "local" }, ..],
            "The local draft, attachment snapshot, visible text or message ownership changed");
    }

    private static void AddReply(ConversationSession session, string turn, string question, string answer)
    {
        session.History.Add(Row("user", question, turn, session.ApiScopeId));
        session.History.Add(Row("assistant", answer, turn, session.ApiScopeId));
        session.Transcript.Add(new("你", question) { TurnId = turn });
        session.Transcript.Add(new("AI", answer) { TurnId = turn });
    }

    public static void ImplicitFollowup()
    {
        const string ask = "列一下之前的行程。";
        var chat = new ConversationSession { Id = "here", ApiScopeId = A };
        bool Blocked(string prompt, string scope = A, int rounds = 6) =>
            ChatReferenceSearch.RequiresApiSelection(prompt, chat, [chat], scope, rounds);
        Check(Blocked(ask), "no history to refer to");
        AddReply(chat, "first", "周四在东湖见面。", "好。");
        AddReply(chat, "move", "先改到常青桥。", "明白。");
        AddReply(chat, "now", "还是白杏园吧。", "行。");
        Check(ChatReferenceSearch.ParseFor(ask, chat, [chat]) is [{ CandidateIds.Count: 0 }],
            "local lookup still asks for a source");
        Check(!Blocked(ask), "follow-up inside the current connection should use its visible context");
        Check(!Blocked("重写之前的结尾。") && !Blocked("把原先的结局改一下。"), "ordinary writing follow-ups");
        Check(Blocked(ask, B) && Blocked(ask, A, 0)
            && ChatReferenceSearch.RequiresApiSelection(ask, chat, [chat]), "no permission to send these rounds");
        foreach (var prompt in new[] { "列一下之前其他对话里的行程。", "列一下先前聊天记录里的行程。",
            "重写之前另一篇的结尾。", "请引用《行程》里的时间。", "整理上次的行程。" })
            Check(ChatReferenceSearch.ParseFor(prompt, chat, [chat]).Count > 0 && Blocked(prompt),
                "still requires a manual selection: " + prompt);
        var other = new ConversationSession { Id = "other", Title = "行程" };
        AddReply(other, "other", "行程定在周三。", "好。");
        Check(ChatReferenceSearch.RequiresApiSelection(ask, chat, [chat, other], A, 6),
            "a competing local source must not silently resolve to this conversation");
        Check(!Blocked("只写这句话。", B, 0) && !Blocked("不要引用《行程》，只写下面的例子。"), "no lookup requested");
        chat.History[^1] = chat.History[^1] with { ApiInterrupted = true };
        Check(Blocked(ask), "a partial last answer is not eligible history");
        AddReply(chat, "newtopic", "行程改到周四。", "可以。");
        Check(Blocked(ask, B), "another service has not seen the trip mentioned in this transcript");
        bool Editing(int before, int rounds = 6) => ChatReferenceSearch.RequiresApiSelection(ask,
            chat, [chat], A, rounds, requestHistory: chat.History.Take(before).ToArray());
        Check(!Editing(2) && Editing(0) && Editing(2, 0), "only the submitted branch can supply an edited follow-up");
        Check(Editing(chat.History.Count - 2), "not the later topic across an interrupted answer");
        bool Selecting(string prompt) => ChatReferenceSearch.RequiresApiSelection(prompt,
            chat, [chat], B, 0, selectingText: true);
        Check(!Selecting("重写之前的结尾。") && Selecting("请引用《行程》里的时间。")
            && Selecting("列一下之前其他对话里的行程。"), "file review is not permission to fetch other sources");
        Check(ChatReferenceSearch.RequiresApiSelection(ask, chat, [chat, other], B, 0, selectingText: true),
            "a matching conversation must still be selected explicitly");
        Check(!Blocked(ask, A) && !Blocked(ask, A, 0), "a known phrase is still usable when skipping one exchange");
        Check(ChatReferenceSearch.RequiresApiSelection(ask, chat, [chat]), "comparison sends no history");
        chat.ApiScopeId = B;
        AddReply(chat, "other-service", "只写一首诗。", "好。");
        Check(Blocked(ask, A), "the latest complete exchange is not on A");
    }

    public static void LocalRevisionsAreNotRemoteHistory()
    {
        var root = Directory.CreateTempSubdirectory("api-private-revision-");
        try
        {
            var path = Path.Combine(root.FullName, "sessions.json");
            var store = new ConversationSessionStore(path);
            var ws = new ConversationSessionWorkspace();
            var chat = ws.EnsureBootstrap();
            chat.ApiScopeId = A;
            AddReply(chat, "first", "上一个问题", "上一个回答");
            AddReply(chat, "edited", "原问题", "原回答");
            string[] Outgoing() => ChatApiHistory.Build(chat.History, A, "新问题", 6, ChatApiHistory.CaptureEdits(chat))
                .Select(x => x.Content).ToArray();

            void Reopen()
            {
                store.Save(ws);
                ws = new ConversationSessionWorkspace();
                Check(store.LoadInto(ws, backupOnError: false).Restored, "Revision fixture not restored");
                chat = ws.Active;
            }
            Check(Outgoing().SequenceEqual(["上一个问题", "上一个回答", "原问题", "原回答", "新问题"]),
                "Normal conversations lost their context");
            chat.ApiScopeId = null;
            var first = ws.Revise(chat, "edited", "原回答", "仅本机私稿", "修改回答", "once", "", "", "");
            Reopen();
            Check(chat.ApiScopeId is null && chat.Revisions.Single().Id == first.Id
                && chat.History[^1].ApiScopeId == A && chat.Transcript[^1].Text == "仅本机私稿",
                "The local change or its provenance did not survive reload");
            chat.ApiScopeId = A;
            Check(Outgoing().SequenceEqual(["新问题"]), "A locally edited answer would be sent to the original API");
            Check(ChatReferenceSearch.RequiresApiSelection("重写之前的结尾。", chat, [chat], A, 4),
                "a local-only revision must not count as API context for a follow-up");
            var second = ws.Revise(chat, "edited", "仅本机私稿", "替换稿", "修改回答", "once", "", "", "");
            Check(Outgoing().SequenceEqual(["新问题"]), "An edit while the same API was selected acquired send permission");
            Check(ws.UndoRevision(chat, second.Id) && Outgoing().SequenceEqual(["新问题"]),
                "A partial undo made an older draft eligible");
            var queuedHistory = chat.History.ToArray();
            var queuedEdits = ChatApiHistory.CaptureEdits(chat);
            Check(ws.UndoRevision(chat, first.Id), "Could not undo the last local edit");
            Check(ChatApiHistory.Build(queuedHistory, A, "已排队", 6, queuedEdits) is [{ Content: "已排队" }],
                "Undo retroactively exposed a queued draft");
            Reopen();
            Check(Outgoing().SequenceEqual(["上一个问题", "上一个回答", "原问题", "原回答", "新问题"]),
                "Full undo should restore the original contiguous replies");
            chat.ApiScopeId = B;
            ws.Revise(chat, "edited", "原回答", "另一账户编辑", "修改回答", "once", "", "", "");
            chat.ApiScopeId = A;
            AddReply(chat, "after", "切回后的问题", "切回后的回答");
            Reopen();
            Check(Outgoing().SequenceEqual(["切回后的问题", "切回后的回答", "新问题"]),
                "The boundary should preserve the normal turns after an edit and nothing earlier");
        }
        finally { root.Delete(recursive: true); }
    }

    public static void RecentRounds()
    {
        ChatMessage[] history = [
            Row("user", "一号站", "r1"), Row("assistant", "枫桥", "r1"),
            Row("user", "下一站", "r2"), Row("assistant", "水门", "r2"),
            Row("user", "下一站", "r3"), Row("assistant", "月台\n北口", "r3")];
        Expect("empty", [], A, "起点", 4);
        Expect("zero", history, A, "下一站", 0);
        Expect("one", history, A, "下一站", 1, ("user", "下一站"), ("assistant", "月台\n北口"));
        Expect("two newest", history, A, "下一站", 2,
            ("user", "下一站"), ("assistant", "水门"), ("user", "下一站"), ("assistant", "月台\n北口"));
        Expect("all three", history, A, "请列出\n全部站点", 3,
            ("user", "一号站"), ("assistant", "枫桥"), ("user", "下一站"), ("assistant", "水门"),
            ("user", "下一站"), ("assistant", "月台\n北口"));
    }

    public static void InvalidPairStopsHistory()
    {
        var first = Row("user", "前文", "before");
        var reply = Row("assistant", "前答", "before");
        var u = Row("user", "中间问题", "mid");
        var a = Row("assistant", "中间答复", "mid");
        var last = Row("user", "新问题", "after");
        var answer = Row("assistant", "新答复", "after");
        var image = new ChatSourceMap("中间问题", []) { ImageNames = ["note.png"] };
        (string Reason, ChatMessage Question, ChatMessage Answer)[] breaks = [
            ("local pair", u with { ApiScopeId = null }, a with { ApiScopeId = null }),
            ("local user", u with { ApiScopeId = null }, a),
            ("local assistant", u, a with { ApiScopeId = null }),
            ("other user scope", u with { ApiScopeId = B }, a),
            ("other assistant scope", u, a with { ApiScopeId = B }),
            ("case-distinct scope", u with { ApiScopeId = "service-a/1" }, a with { ApiScopeId = "service-a/1" }),
            ("other pair", u with { ApiScopeId = B }, a with { ApiScopeId = B }),
            ("distinct turn IDs", u, a with { TurnId = "next" }),
            ("case-distinct IDs", u, a with { TurnId = "MID" }),
            ("missing IDs", u with { TurnId = null }, a with { TurnId = null }),
            ("empty IDs", u with { TurnId = "" }, a with { TurnId = "" }),
            ("blank IDs", u with { TurnId = " \t" }, a with { TurnId = " \t" }),
            ("missing user ID", u with { TurnId = null }, a),
            ("missing assistant ID", u, a with { TurnId = null }),
            ("user sources", u with { Sources = image }, a),
            ("assistant sources", u, a with { Sources = new ChatSourceMap("中间答复", []) }),
            ("system instead of user", u with { Role = "system" }, a),
            ("tool instead of assistant", u, a with { Role = "tool" }),
            ("two users", u, a with { Role = "user" }),
            ("two assistants", u with { Role = "assistant" }, a),
            ("reversed roles", a, u),
            ("empty user", u with { Content = "" }, a),
            ("empty assistant", u, a with { Content = "" }),
            ("blank user", u with { Content = " \n" }, a),
            ("blank assistant", u, a with { Content = "\t" })];

        foreach (var (reason, left, right) in breaks)
        {
            Expect(reason + " at end", [first, reply, left, right], A, "请续写", 6);
            Expect(reason + " before valid tail", [first, reply, left, right, last, answer], A, "请续写", 6,
                ("user", "新问题"), ("assistant", "新答复"));
        }
        Expect("unanswered question", [first, reply, u], A, "请续写", 6);
        Expect("orphan reply", [first, reply, a], A, "请续写", 6);
        foreach (var empty in new[] { "", " \t" })
        {
            ChatMessage[] unscoped = [u with { ApiScopeId = empty }, a with { ApiScopeId = empty }];
            Expect("unscoped rows", [first, reply, .. unscoped], A, "请续写", 6);
            Expect("empty scope cannot match itself", unscoped, empty, "请续写", 6);
        }
    }

    public static void RotatedScopeAndInterruptedTurn()
    {
        const string rotated = "service-A/2";
        var oldUser = Row("user", "选哪条线", "old");
        var oldReply = Row("assistant", "旧线", "old");
        Expect("same service, new scope", [oldUser, oldReply], rotated, "还走吗", 4);
        var user = Row("user", "选哪条线", "new", rotated);
        var reply = Row("assistant", "新线", "new", rotated);
        Expect("new scope has its own context", [oldUser, oldReply, user, reply], rotated, "还走吗", 4,
            ("user", "选哪条线"), ("assistant", "新线"));

        // A dangling question makes the length odd. The newest complete pair is still usable.
        // Changing only the answer's ownership breaks that pair too, even when the text matches.
        var interrupted = Row("user", "选哪条线", "pending", rotated);
        ChatMessage[] prefix = [Row("user", "起点", "start", rotated), Row("assistant", "南门", "start", rotated), interrupted];
        Expect("odd prefix", [.. prefix, user, reply], rotated, "还走吗", 4,
            ("user", "选哪条线"), ("assistant", "新线"));
        Expect("reply to interrupted turn", [.. prefix, user, reply with { TurnId = "pending" }], rotated, "还走吗", 4);
    }

    private static ChatMessage Row(string role, string text, string turn, string? scope = A)
        => new(role, text) { TurnId = turn, ApiScopeId = scope };

    private static void Expect(string scenario, IReadOnlyList<ChatMessage> history, string scope, string question,
        int maxRounds, params (string Role, string Content)[] previous)
    {
        var before = history.ToArray();
        var result = ChatApiHistory.Build(history, scope, question, maxRounds);
        Check(history.SequenceEqual(before), scenario + ": building the request changed the input history");
        Check(result.Count == previous.Length + 1, $"{scenario}: expected {previous.Length + 1} rows, got {result.Count}");
        for (var i = 0; i < previous.Length; i++)
            Check((result[i].Role, result[i].Content) == previous[i] && result[i].Sources is null,
                $"{scenario}: wrong role, text, order or sources at row {i}");
        Check(result[^1] is { Role: "user", Sources: null } && result[^1].Content == question,
            scenario + ": the last row must be the current plain-text question");
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
