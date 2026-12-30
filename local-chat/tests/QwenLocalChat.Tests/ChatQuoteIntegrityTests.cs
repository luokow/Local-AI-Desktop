using QwenLocalChat.Core;

internal static class ChatQuoteIntegrityTests
{
    public static void Run()
    {
        var root = Path.Combine(Path.GetTempPath(), "chat-quote-" + Guid.NewGuid().ToString("N"));
        try
        {
            const string excerpt = "桥身有两处缺口。";
            const string request = "引用《石桥场景卡》的原文，借用《沙丘分镜》的写法。";
            var card = new ConversationSession { Id = "card", Title = "石桥场景卡",
                Transcript = [new("你", excerpt + "这句未选。") { TurnId = "card-turn" }] };
            var example = new ConversationSession { Id = "example", Title = "沙丘分镜",
                Transcript = [new("你", "镜头从平视侧面跟拍。") { TurnId = "example-turn" }] };
            var pick = ChatReference.From(card, 0, excerpt, "raw") with { InferPurpose = true };
            var a = new ConversationSession { Id = "a", Title = "分镜稿", DraftInput = request, DraftReference = pick };
            var b = new ConversationSession { Id = "b", Title = "分镜稿", DraftInput = "另一份独立稿。" };
            var workspace = new ConversationSessionWorkspace();
            workspace.ReplaceAll([a, b, card, example], a.Id);
            var store = new ConversationSessionStore(Path.Combine(root, "sessions.json"));
            store.Save(workspace);
            var reopened = new ConversationSessionWorkspace();
            if (!store.LoadInto(reopened).Restored || reopened.Active.Id != "a"
                || reopened.Active.DraftReference != pick || reopened.Find("b")?.DraftInput != "另一份独立稿。")
                throw new InvalidOperationException("同名聊天重开后未保留各自的草稿和手选原文。");

            var draft = reopened.Active.DraftReference!;
            var manual = draft with { Purpose = "method", InferPurpose = false };
            if (ChatReferenceSearch.ForRequest(manual, request) != manual
                || ChatReferenceSearch.ForRequest(draft, "只借这段的写法。")?.Purpose != "style")
                throw new InvalidOperationException("手选用途或单段推断被改动。");

            var intents = ChatReferenceSearch.ParseFor(request, reopened.Active, reopened.Sessions);
            var first = ChatReferenceSearch.ForRequest(draft, request, intents)!;
            var pending = ChatReferenceSearch.Missing(intents, first);
            if (pending is not [{ Query: "沙丘分镜", Purpose: "style" }])
                throw new InvalidOperationException("已手选的场景卡只应留下待补的分镜写法。");
            var second = ChatReferenceSearch.Automatic(reopened.Active, reopened.Sessions, pending[0])
                ?? throw new InvalidOperationException("未找到唯一的分镜样例。");
            var pair = ChatReference.Combine([first, second])!;
            if (pair.Parts() is not [{ SessionId: "card", Excerpt: excerpt, Purpose: "raw" },
                { SessionId: "example", Excerpt: "镜头从平视侧面跟拍。", Purpose: "style" }])
                throw new InvalidOperationException($"第二份写法改变了第一份的原文用途。实际为 {first.Purpose} / {second.Purpose}。");
            if (ChatReferenceSearch.ForRequest(draft, request) != draft
                || ChatReferenceSearch.ForRequest(manual, request, intents) != manual
                || ChatReferenceSearch.ForRequest(draft, "请用《石桥场景卡》当时约定的步骤写个提醒。")?.Purpose != "decision")
                throw new InvalidOperationException("原调用或手动指定的用途被另一份写法覆盖。");

            void CheckUse(string text, string expected)
            {
                var uses = ChatReferenceSearch.ParseFor(text, reopened.Active, reopened.Sessions);
                var selected = ChatReferenceSearch.ForRequest(draft, text, uses);
                if (selected != (draft with { Purpose = expected }))
                    throw new InvalidOperationException($"选段应保留出处且用途为 {expected}，实际为 {selected?.Purpose}。{text}");
            }
            CheckUse("借用《沙丘分镜》的写法，引用《石桥场景卡》的原文。", "raw");
            CheckUse("参考《石桥场景卡》的结论，借用《沙丘分镜》的写法。", "decision");
            CheckUse("借用《沙丘分镜》的写法，参考《石桥场景卡》的思路。", "method");
            CheckUse("借用《沙丘分镜》的写法。", "raw");
            CheckUse("只借这段的写法。", "style");
            CheckUse("把当时定下来的做法写成一句提醒。", "decision");

            var source = reopened.Find("example")!;
            source.Transcript.Insert(0, new("SYSTEM", "资料已保存。"));
            if (ChatReferenceSearch.NeedsReview(pair, reopened.Sessions, request))
                throw new InvalidOperationException("通知移位不应使有稳定编号的原文失效。");
            source.Transcript[1] = source.Transcript[1] with { Text = "镜头改为俯拍。" };
            if (!ChatReferenceSearch.ReviewIndices(pair, reopened.Sessions, request).SetEquals([1])
                || pair.Parts()[1].Excerpt != "镜头从平视侧面跟拍。" || reopened.Active.DraftReference != pick)
                throw new InvalidOperationException("只应提示第二份来源有变，并保留历史副本和未发送的选段。");
            SourceIdentity(new ConversationSessionStore(Path.Combine(root, "owners.json")));
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
        LinkedAnswers();
        ConfirmedSources();
        SelectedExcerptByAlias();
        ResultsBeforeSourceChange();
    }

    private static void ResultsBeforeSourceChange()
    {
        var source = new ConversationSession { Id = "b", Title = "交接",
            Transcript = [new("你", "在哪集合？") { TurnId = "original" },
                new("AI", "桥东集合。") { TurnId = "original" }] };
        var hit = ChatReferenceSearch.Find([source], "桥东", "raw").Single();
        var shown = ChatReference.From(source, 1, "桥东集合。", "raw");
        // Another chat can finish regenerating while the results are open.
        source.Transcript = [new("你", "换个地方。") { TurnId = "new" }, new("AI", "桥西集合。") { TurnId = "new" }];
        var selected = ChatReference.From(hit, "raw");
        if (selected != shown || !ChatReferenceSearch.NeedsReview(selected, [source], "用这一条"))
            throw new InvalidOperationException("搜索结果的旧选段被挂到了后来占据同一行的新消息。");
        source.Transcript.Clear();
        if (ChatReference.From(hit, "raw") != shown || selected.Resolve([source]) is not null)
            throw new InvalidOperationException("结果失效后应保留显示时的摘录，不能再按旧行号读取。");
        source.Transcript.Add(hit.Turn);
        if (!ReferenceEquals(selected.Resolve([source]), hit.Turn))
            throw new InvalidOperationException("同一条原文仅换行号时应仍可定位。");
    }

    private static void SourceIdentity(ConversationSessionStore store)
    {
        var a = new ConversationSession { Id = "a", Title = "同名簿", DraftInput = "甲手改", DraftAttachmentPaths = ["a/记录.txt"] };
        var b = new ConversationSession { Id = "b", Title = a.Title, DraftInput = "乙独立稿" };
        void Add(ConversationSession chat, string id, string content, ChatReference? source = null)
        {
            var input = new ChatTurnInput("按这份办。", [new("记录.txt", "记录.txt", ChatAttachmentKind.Text, content)], source);
            var body = input.Build(out var map);
            chat.History.Add(new("user", body) { TurnId = id, Sources = map });
            chat.History.Add(new("assistant", "收到。") { TurnId = id });
            chat.Transcript.Add(new("你", input.Visible) { TurnId = id });
            chat.Transcript.Add(new("AI", "收到。") { TurnId = id });
        }
        Add(a, "second", "甲件");
        Add(b, "first", "乙第一件");
        Add(b, "second", "乙第二件");
        var work = new ConversationSessionWorkspace();
        work.ReplaceAll([a, b], b.Id);
        var hit = ChatReferenceSearch.Find(work.Sessions, "记录.txt", "raw").Single(h => h.Id == "b:2");
        var quote = ChatReference.From(hit, "raw") with { Excerpt = "按这份办。" };
        if (!work.TryActivate("a", _ => { }, out var target)) throw new InvalidOperationException("未能切回甲。");
        target.DraftReference = quote;
        store.Save(work);
        var reopened = new ConversationSessionWorkspace();
        if (!store.LoadInto(reopened).Restored || reopened.Active.Id != "a" || reopened.Active.DraftReference != quote
            || quote is not { SessionId: "b", TurnId: "second", Row: 2 } || reopened.Find("b") is not { } other)
            throw new InvalidOperationException("重开后未能保留乙的第二条手选原文。");
        a = reopened.Active;
        b = other;
        var beside = ChatReference.From(a, 0, "按这份办。", "raw");
        var both = ChatReference.Combine([beside, quote])!;
        if (both.Count != 2 || ChatReference.Combine(both.Parts().Skip(1)) != quote
            || !ReferenceEquals(quote.Resolve([a, b]), b.Transcript[2])
            || quote.Resolve([a]) is not null || ChatReferenceSearch.NeedsReview(both, [b, a], "对比"))
            throw new InvalidOperationException("同文同名附件跨会话或跨轮串用。");

        b.Transcript[0] = b.Transcript[0] with { TurnId = "second" };
        if (quote.Resolve([b, a]) is not null || !ChatReferenceSearch.ReviewIndices(both, [a, b], "对比").SetEquals([1]))
            throw new InvalidOperationException("重号旧行不能被当作同文选段的原件。");
        b.Transcript.Reverse();
        if (quote.Resolve([b]) is not null || both.Parts()[1].Excerpt != "按这份办。")
            throw new InvalidOperationException("不应靠行序猜测来源或改写选段副本。");

        Add(a, "quoted", "甲新件", quote);
        if (!ChatReference.SentByTurn(a).TryGetValue("quoted", out var sent) || sent != quote
            || !a.History[2].Content.Contains("甲新件") || a.History[2].Content.Contains("乙第一件")
            || a.History[2].Content.Contains("乙第二件"))
            throw new InvalidOperationException("唯一对应的原提问应可查看当时的摘录，即使原件已经变化。");
        a.History[0] = a.History[0] with { TurnId = "quoted" };
        if (ChatReference.SentByTurn(a).ContainsKey("quoted"))
            throw new InvalidOperationException("未引用的同号提问也会造成发送记录归属不明。");
        a.History[0] = a.History[0] with { TurnId = "second" };
        a.Transcript[0] = a.Transcript[0] with { TurnId = "quoted" };
        if (ChatReference.SentByTurn(a).ContainsKey("quoted") || a.DraftInput != "甲手改"
            || a.DraftAttachmentPaths is not ["a/记录.txt"] || b.DraftInput != "乙独立稿")
            throw new InvalidOperationException("不应给重号的可见提问挂接摘录，也不能改变旁稿。");

        var legacy = new ConversationSession { Id = "old", Transcript = [new("你", "同文"), new("你", "同文")] };
        var older = ChatReference.From(legacy, 1, "同文", "raw");
        if (!ReferenceEquals(older.Resolve([legacy]), legacy.Transcript[1]))
            throw new InvalidOperationException("无编号旧摘录仍按保存的行号核对。");
        legacy.Transcript.RemoveAt(1);
        if (older.Resolve([legacy]) is not null)
            throw new InvalidOperationException("删除旧行后不能改指另一条同文消息。");
    }

    private static void SelectedExcerptByAlias()
    {
        var owner = new ConversationSession { Id = "a", Title = "南堤夜班交接" };
        const string selected = "钥匙放在蓝盒里。";
        var source = new ConversationSession { Id = "b", Title = owner.Title,
            Transcript = [new("你", selected + "红牌另存。") { TurnId = "key" }, new("AI", "收到。") { TurnId = "key" }] };
        var pick = ChatReference.From(source, 0, selected, "raw");
        const string request = "引用《夜班交接》的原文。";
        var intents = ChatReferenceSearch.ParseFor(request, owner, [owner, source]);
        var pending = ChatReferenceSearch.Missing(intents, pick);
        var added = pending.Select(i => ChatReferenceSearch.Automatic(owner, [owner, source], i)).OfType<ChatReference>();
        var prepared = ChatReference.Combine([pick, .. added])!;
        var wire = new ChatTurnInput(request, [], prepared).ModelText;
        if (intents is not [{ CandidateIds: ["b"] }]
            || ChatReferenceSearch.Automatic(owner, [owner, source], intents[0])?.Excerpt != selected + "红牌另存。")
            throw new InvalidOperationException("未手选时应仍能由简称取得唯一的普通来源。");
        if (pending.Length != 0 || prepared != pick || !wire.Contains(selected) || wire.Contains("红牌"))
            throw new InvalidOperationException("点名同一来源的简称不能把手选的一句扩成整段。");

        const string style = "借用《夜班交接》的写法。";
        var uses = ChatReferenceSearch.ParseFor(style, owner, [owner, source]);
        if (ChatReferenceSearch.ForRequest(pick with { InferPurpose = true }, style, uses)?.Purpose != "style"
            || ChatReferenceSearch.ForRequest(pick, style, uses) != pick)
            throw new InvalidOperationException("简称须沿用选段，只对尚未手选用途的引用推断用途。");

        var other = new ConversationSession { Id = "c", Title = "夜班交接", Transcript = [new("你", "另一本交接簿。")] };
        var exact = ChatReferenceSearch.ParseFor(request, owner, [owner, source, other]);
        if (ChatReferenceSearch.Missing(exact, pick) is not [{ Query: "夜班交接" }])
            throw new InvalidOperationException("名称相似的手选材料不能抵掉另行点名的完整标题。");

        source.Transcript.Insert(0, new("SYSTEM", "保存提示。"));
        source.Transcript.Add(new("你", "另一份单据在北岸。") { TurnId = "bill" });
        var byText = ChatReferenceSearch.ParseFor("引用《蓝盒里》的原文。", owner, [owner, source]);
        var otherRow = ChatReferenceSearch.ParseFor("引用《另一份单据》的原文。", owner, [owner, source]);
        if (byText.Count != 1 || ChatReferenceSearch.Missing(byText, pick).Length != 0
            || ChatReferenceSearch.Missing(otherRow, pick) is not [{ Query: "另一份单据" }])
            throw new InvalidOperationException("原文移位后，选段里的词仍指向手选摘录，同会话另一条仍须另取。");
    }

    private static void LinkedAnswers()
    {
        const string reply = "交给接班人蓝色记录簿。";
        var owner = new ConversationSession { Id = "home", Title = "日记" };
        void Check(string name, string? questionId, string? answerId, int? expectedRow, params ConversationTurn[] gap)
        {
            var src = new ConversationSession { Id = "record", Title = "交接清单",
                Transcript = [new("你", "请问水獭救护站怎么交接？") { TurnId = questionId },
                    .. gap, new("AI", reply) { TurnId = answerId }] };
            var ask = ChatReferenceSearch.ParseFor("引用《水獭救护站》的原文。", owner, [owner, src]).Single();
            var hits = ChatReferenceSearch.Choices(owner, [owner, src], ask);
            var selected = ChatReferenceSearch.Automatic(owner, [owner, src], ask);
            if (expectedRow is int row
                ? hits.Count != 2 || !hits.Any(h => h.Row == 0) || !hits.Any(h => h.Row == row && h.Turn.Text == reply)
                    || selected is not { Speaker: "AI", Excerpt: reply } || selected.Row != row || selected.TurnId != answerId
                : hits is not [{ Row: 0 }] || selected is not null)
                throw new InvalidOperationException($"问答引文配对有误。{name}，候选行 {string.Join(",", hits.Select(h => h.Row))}，选中 {selected?.Row}。");
        }
        var notice = new ConversationTurn("SYSTEM", "已切换模型。");
        Check("相邻", "t", "t", 1);
        Check("相邻的旧记录", null, null, 1);
        Check("编号冲突", "t", "other", null, notice);
        Check("中间又有提问", "t", "t", null, notice, new("你", "另一个问题") { TurnId = "other" });
        Check("未知行", "t", "t", null, new ConversationTurn("待核", "不确定归属。"));
        Check("隔行且缺编号", "t", null, null, notice);
        Check("隔行的旧记录", null, null, null, notice);
        Check("提示属于其他轮", "t", "t", null, notice with { TurnId = "other" });
        Check("同轮隔行", "t", "t", 2, notice);
        Check("多条提示", "t", "t", 3, notice, notice with { Label = "system", TurnId = "t" });
    }

    private static void ConfirmedSources()
    {
        void Check(string prompt, string response, int? expectedRow, bool warning, string answerId = "q")
        {
            var src = new ConversationSession { Id = "place", Title = "老码头",
                Transcript = [new("你", prompt) { TurnId = "q" }, new("AI", "建议在东岸集合。") { TurnId = answerId }] };
            if (warning) src.Transcript.Add(new("SYSTEM", "这条回复可能被截断。") { TurnId = answerId });
            src.Transcript.Add(new("你", response) { TurnId = "next" });
            var hits = ChatReferenceSearch.Find([src], "老码头", "decision");
            if (hits.Count != 3 || hits.Any(h => h.Turn.Label == "SYSTEM")
                || (expectedRow is int row ? hits[0].Row != row || hits[0].Cue != response
                    : hits.Any(h => h.Cue.Length != 0) || hits[0].Turn.Label == "AI"))
                throw new InvalidOperationException($"确认语指错来源。{prompt} / {response} / 警告 {warning} / 回答编号 {answerId}。");
        }
        foreach (var warning in new[] { false, true })
        {
            Check("你觉得在哪里集合？", "就按这个。", 1, warning);
            Check("定在南埠集合。", "就按这个。", 0, warning);
            Check("定在南埠集合。", "不用。", 0, warning);
            Check("你觉得在哪里集合？", "不用。", null, warning);
            Check("你觉得在哪里集合？", "就按这个。", null, warning, "other");
        }
    }
}
