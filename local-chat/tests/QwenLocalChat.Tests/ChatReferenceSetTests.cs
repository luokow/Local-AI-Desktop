using QwenLocalChat.Core;

internal static class ChatReferenceSetTests
{
    private static void Check(bool ok, string why)
    {
        if (!ok) throw new InvalidOperationException(why);
    }

    public static void Purposes()
    {
        var first = ChatReferenceSearch.Parse("参考《周五评审》的结论，借用《上周的通知》的口吻。");
        Check(first is { Query: "周五评审", Purpose: "decision" }, $"first reference was {first}");
        void Expect(string prompt, params ChatReferenceIntent[] expected)
        {
            var actual = ChatReferenceSearch.ParseAll(prompt);
            Check(actual.SequenceEqual(expected), $"{prompt} -> {string.Join(" / ", actual.Select(x => $"{x.Query} {x.Purpose}"))}");
        }
        Expect("参考《周五评审》的结论，借用《上周的通知》的口吻。",
            new("周五评审","decision"),new("上周的通知","style"));
        Expect("参考《交货确认》的结论，借用《老客户回信》的口吻。只说收到样册。",
            new("交货确认","decision"),new("老客户回信","style"));
        Expect("时间按《排期》，语气照《范例》。",new("排期","decision"),new("范例","style"));
        Expect("参考《上周的通知》的写法，参考《周五评审》的最新安排。",
            new("上周的通知","style"),new("周五评审","decision"));
        // A setting supplies facts. A later style reference must not change its purpose.
        Expect("按照《石桥场景卡》的设定，借用《沙丘分镜》的写法，写提示词。",
            new("石桥场景卡","raw"),new("沙丘分镜","style"));
        Expect("按照《雾岛人物卡》的设定，借用《旧庄园对话》的口吻，写短篇。",
            new("雾岛人物卡","raw"),new("旧庄园对话","style"));
        Expect("按照《雾岛人物卡》的人设，借用《沙丘分镜》的写法，写提示词。",
            new("雾岛人物卡","raw"),new("沙丘分镜","style"));
        Expect("按照《渡夜术语表》的译名，借用《沙丘分镜》的写法，写提示词。",
            new("渡夜术语表","raw"),new("沙丘分镜","style"));
        Expect("按照《旧庄园对话》的风格，借用《沙丘分镜》的写法，写提示词。",
            new("旧庄园对话","style"),new("沙丘分镜","style"));
        Expect("按照《石桥场景卡》的设定，写提示词。", new ChatReferenceIntent("石桥场景卡","raw"));
        Expect("用《春江》的标题做海报，文字用“限时免费”。");
        var owner = Sample("owner", "当前创作", "只保留当前会话。");
        var card = Sample("card", "石桥场景卡", "桥身有两处缺口，邮差穿墨绿雨披。");
        var example = Sample("example", "沙丘分镜", "镜头从平视侧面跟拍。");
        var named = ChatReferenceSearch.ParseFor("按照《石桥场景卡》的设定，借用《沙丘分镜》的写法，写提示词。",
            owner, [owner, card, example]);
        Check(named.SequenceEqual(new[] { new ChatReferenceIntent("石桥场景卡", "raw"),
            new ChatReferenceIntent("沙丘分镜", "style") }), "named setting and style sources were not kept separate");
        var profile = Sample("profile", "雾岛人物卡", "阿葵左耳失聪，带着青铜顶针。");
        var glossary = Sample("glossary", "渡夜术语表", "灯守、灰之庭与灯之种的固定译名。");
        Check(ChatReferenceSearch.ParseFor("按照《雾岛人物卡》的人设，借用《沙丘分镜》的写法，写提示词。",
            owner, [owner, profile, example]).SequenceEqual(new[] { new ChatReferenceIntent("雾岛人物卡", "raw"),
            new ChatReferenceIntent("沙丘分镜", "style") }), "named persona and style sources were not kept separate");
        Check(ChatReferenceSearch.ParseFor("按照《渡夜术语表》的译名，借用《沙丘分镜》的写法，写提示词。",
            owner, [owner, glossary, example]).SequenceEqual(new[] { new ChatReferenceIntent("渡夜术语表", "raw"),
            new ChatReferenceIntent("沙丘分镜", "style") }), "named glossary and style sources were not kept separate");
        Expect("参考《甲》和《乙》的结论",new("甲","decision"),new("乙","decision"));
        Expect("不要参考《甲》的写法，参考《乙》的结论",new ChatReferenceIntent("乙","decision"));
        Expect("@甲 的安排，@乙 的语气",new("甲","decision"),new("乙","style"));
        Expect("参考《订单》的数量和《回信》的措辞。",new("订单","decision"),new("回信","style"));
        Expect("时间用《会议》，语气用《通知》。",new("会议","decision"),new("通知","style"));
        Expect("我在读《红楼梦》和《三国演义》。");
        Check(ChatReferenceSearch.Parse("参考《周五评审》的结论，写通知。")?.Purpose == "decision", "single decision");
        var excerpt = ChatReference.From(Sample("1","日程","路过白桦林。"),0,"路过白桦林。","style")
            with { MatchedQuery="白桦林" };
        var restored = System.Text.Json.JsonSerializer.Deserialize<ChatReference>(
            System.Text.Json.JsonSerializer.Serialize(excerpt))!;
        Check(ChatReferenceSearch.Missing(ChatReferenceSearch.ParseAll("@白桦林 的写法"), restored).Length==0,
            "must reuse a confirmed phrase hit after restart");
        Check(ChatReferenceSearch.Missing(ChatReferenceSearch.ParseAll("@白桦林 的写法，@杉树林 的结论"),restored)
            .Single().Query=="杉树林","a different query must still ask");
        Check(ChatReferenceSearch.Missing(ChatReferenceSearch.ParseAll("参考《白桦林》的写法，参考《白桦林》的结论"),
            restored).Single().Purpose=="decision","one excerpt cannot fulfill two uses");
        Check(ChatReferenceSearch.Parse("我不参考《会议》的结论。") is null, "excluded title");
    }

    private static ConversationSession Sample(string id,string title,string answer)
        => new() { Id=id, Title=title, Transcript=[new("你",answer){ TurnId=id+"1" }] };

    public static void Multiple()
    {
        var a=Sample("a","排期","确认周五 16:30 在 312 室。前后文不传。");
        var b=Sample("b","口吻","陈老师，麻烦周二再来一趟。");
        var first=ChatReference.From(a,0,"周五 16:30 在 312 室。","decision");
        var second=ChatReference.From(b,0,b.Transcript[0].Text,"style");
        var doc=System.Text.Json.JsonSerializer.SerializeToNode(first)!;
        doc["additional"]=System.Text.Json.JsonSerializer.SerializeToNode(new[]{second});
        var pair=System.Text.Json.JsonSerializer.Deserialize<ChatReference>(doc.ToJsonString())!;
        var msg=new ChatTurnInput("写一条提醒。",[new("f","报价",ChatAttachmentKind.Text,"总额 320 元。")],pair);
        Check(msg.Visible.Contains("排期") && msg.Visible.Contains("口吻"),"the second excerpt disappeared from the question");
        var wire=msg.Build(out var sources);
        Check(wire.Contains("周五 16:30 在 312 室。") && wire.Contains("陈老师，麻烦周二再来一趟。")
            && !wire.Contains("前后文") && wire.Contains("采用结论") && wire.Contains("只借写法")
            && wire.Contains("总额 320 元。") && wire.Split("写一条提醒。").Length==2,"mixed references or lost attachment");
        var restored=ChatTurnInput.Restore(msg.Visible, new ChatMessage("user",wire){Sources=sources});
        Check(!restored.Missing && restored.ModelText==wire && restored.Files.Single().TextContent=="总额 320 元。","lost source map on edit");
        Check(ChatReferenceSearch.StyleWarnings(pair,msg.Prompt,"周五 16:30 在 312 室。",msg.Files).Length==0,
            "style check misclassified a confirmed fact");
        Check(ChatReferenceSearch.StyleWarnings(pair,msg.Prompt,"陈老师，周二再来。",msg.Files).Contains("周二"),
            "failed to check the non-primary example for a leaked date");
    }

    public static void Recheck()
    {
        var cardNumber = ChatFactReview.Compare("当前清单是 9个、10个、11个、12个。", "交接卡 086 只改了目的地。");
        Check(!cardNumber.Any(x=>x.Kind=="amount"), "a card number followed by an adverb was treated as a quantity");
        var renamedCard = ChatFactReview.Compare("当前清单是 9个、10个、11个、12个。", "记录 204 只换了签收人。");
        Check(!renamedCard.Any(x=>x.Kind=="amount"), "a second card number followed by an adverb was treated as a quantity");
        var changedCranes = ChatFactReview.Compare("架子上有 86 只纸鹤。", "架子上有 87 只纸鹤。", flagMissing:true);
        Check(changedCranes.Any(x=>x.Kind=="amount" && x.Expected=="86 只" && x.Found=="87 只"),
            "a real count change must still be reviewed");
        Check(ChatFacts.Read("从库房取了12个纸盒。").GetValueOrDefault("amount")?.SetEquals(["12个"])==true,
            "non-只 units must remain available to review callers");
        foreach (var source in new[] { "交接卡 086 改了目的地", "交接卡 086 只改了目的地", "记录 204 只换了签收人", "工单：51只更新了备注" })
            Check(!ChatFacts.Read(source).ContainsKey("amount"), "record id: " + source);
        foreach (var source in new[] { "有86只改装玩具", "86只换了项圈的猫", "86只纸鹤", "库存86只" })
            Check(ChatFacts.Read(source)["amount"].Contains("86只"), "counter: " + source);
        var a=Sample("a","排期","周五评审会 16:30 在 312 室开始。");
        var b=Sample("b","排期","周五评审会 16:30 在 312 室开始。");
        var c=Sample("c","口吻","王老师，周一上午 09:15 麻烦您来一趟。");
        var first=ChatReference.From(a,0,a.Transcript[0].Text,"decision");
        var style=ChatReference.From(c,0,c.Transcript[0].Text,"style");
        var other=ChatReference.From(b,0,b.Transcript[0].Text,"decision");
        a.Transcript.Add(new("AI","我建议改到 08:00。"));
        a.Transcript.Add(new("你","另一个安排，周四讨论最终定在 15:15。"));
        Check(!ChatReferenceReview.Later(first,[a,b,c]).Any(), "assistant proposal or unrelated event was treated as a correction");
        a.Transcript.Add(new("你","有调整。周五评审会最终定在 17:00，地点改为 405 室。"){TurnId="a3"});
        var later=ChatReferenceReview.Later(first,[b,a,c]);
        Check(later.Count==1 && later[0].TurnId=="a3" && later[0].SessionId=="a", "no warning for an appended decision");
        Check(first.Excerpt.Contains("16:30") && first.Resolve([a]) is not null, "read-only inspection mutated the source or original selection");
        Check(!ChatReferenceReview.Later(first with {Purpose="style"},[a]).Any() && !ChatReferenceReview.Later(other,[a,b]).Any(),
            "style or different session was checked for factual updates");
        Check(!ChatReferenceReview.Conflicts([first,style,other]).Any(),"style example or agreement treated as a conflict");
        Check(ChatReferenceReview.Conflicts([first,style,later[0]]).Any(x=>x.Left==0 && x.Right==2), "missed conflicting schedules");
        var raw=Sample("d","采购","A 型阀门单价 900 元。");
        var next=Sample("e","采购","A 型阀门单价 960 元。");
        Check(ChatReferenceReview.Conflicts([ChatReference.From(raw,0,raw.Transcript[0].Text,"decision"),
            ChatReference.From(next,0,next.Transcript[0].Text,"decision")]).Any(), "missed conflicting prices");
        var duo=ChatReference.Combine([first,style])!;
        Check(duo.Count==2 && duo.Parts()[1].SessionId=="c" && !duo.Parts()[0].Wrap("问").Contains("王老师"),"selections should be flat and independent");
        Check(ChatReference.Combine(duo.Parts().Skip(1))?.Wrap("问")==style.Wrap("问"),"removing first also removed second");
    }

    public static void Continuation()
    {
        const string pick="周四修补课14:20在蓝厅开场，限12组家庭。";
        const string changed="更正，周四修补课开场时间由14:20改为15:10，地点和名额不变。";
        var source=Sample("one","修补课",pick+"这段内部备注禁止带入。");
        source.Transcript.Add(new("你",changed){TurnId="next"});
        var chosen=ChatReference.From(source,0,pick,"decision");
        var again=chosen with {MatchedQuery="修补"};
        var combined=ChatReference.Combine([again,chosen,chosen with {Purpose="method"}])!;
        Check(combined.Count==2 && combined.Parts()[0].MatchedQuery=="修补","deduplicate same excerpt and purpose, keep different purposes");
        var corrected=ChatReferenceReview.Later(chosen,[source]).Single();
        var wire=corrected.Wrap("通知家长");
        Check(corrected.Excerpt==changed && wire.Contains("15:10") && wire.Contains("蓝厅") && wire.Contains("12组")
            && !wire.Contains("内部备注"),"later correction must retain only selected conditions");
        var equal=chosen with {Excerpt="周四修补课15:10在蓝厅开场，限12组家庭。"};
        Check(ChatReferenceReview.Conflicts([corrected,equal]).Count==0,"retired time mistaken for conflict");
        Check(ChatReferenceReview.Conflicts([corrected,chosen]).Single().Fields.Contains("time"),"live disagreement");
        var different=Sample("two","寄样","红松项目发 3 箱，每箱 120 元。内部编号不带。");
        var original=ChatReference.From(different,0,"红松项目发 3 箱，每箱 120 元。","decision");
        different.Transcript.Add(new("你","数量改为 5 箱，单价照旧。"){TurnId="q2"});
        var output=ChatReferenceReview.Later(original,[different]).Single().Wrap("给我本次要点");
        Check(output.Contains("120 元") && output.Contains("5 箱") && !output.Contains("内部编号"),"quantity-only correction");
        different.Transcript.Add(new("你","前案作废，改为只送样本。"){TurnId="q3"});
        Check(!ChatReferenceReview.Later(original,[different]).First().Wrap("新要求").Contains("120 元"),"withdrawn decision cannot return");
    }
}
