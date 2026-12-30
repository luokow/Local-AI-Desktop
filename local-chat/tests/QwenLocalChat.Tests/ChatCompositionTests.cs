using QwenLocalChat.Core;

internal static class ChatCompositionTests
{
    private static void Check(bool pass, string why)
    {
        if (!pass) throw new InvalidOperationException(why);
    }

    public static void VerifyReply()
    {
        const string notice = "只给一句话，不加解释。向邻居说明周三上午十点停水。";
        var time = ChatOutputContract.Parse(notice)!;
        Check(time.Violation("邻居们好，周三上午十点左右会停水，提前做好准备。") is not null, "do not soften a firm clock time");
        Check(time.Violation("邻居们好，周三上午十点停水。") is null, "preserve the time");
        Check(time.Violation("周三大约上午十点停水。") is not null, "approximate prefix");
        Check(time.Violation("周三上午十点停水，约两小时后恢复。") is null, "not the same quantity");
        var approx = ChatOutputContract.Parse("帮我写通知，送货时间是周二14:35左右。")!;
        Check(approx.Violation("周二14:35送货。") is not null && approx.Violation("周二约14:35送货。") is null,
            "the original estimate must remain approximate");
        var price = ChatOutputContract.Parse("请替我写一句微信，已确认单价是850元。")!;
        Check(price.Violation("单价约850元。") is not null && price.Violation("单价已确认是850元。") is null, "firm price");
        Check(ChatOutputContract.Parse("写一份通知，时间和地点由你来拟。") is null, "no time present");
        Check(ChatOutputContract.Parse("把“请通知大家明天十点集合”翻译成英语。") is null, "quoted translation");
        Check(ChatOutputContract.Parse("这条通知说周三上午十点停水，是什么意思？") is null, "not writing a notice");
        Check(ChatOutputContract.Parse("请告诉我从下午三点到七点是多久？") is null, "direct question, not a draft");
        Check(ChatOutputContract.Parse("周二十点我给他发过消息，还没有回复，怎么办？") is null, "a report about a reply is not a writing request");
        const string closed = "写一句通知，告诉大家图书室今天闭馆。";
        var shortNote = ChatOutputContract.ForRequest(closed, false);
        Check(shortNote is not null && shortNote.Violation("图书室今日闭馆，明日恢复正常开放。") != null
            && shortNote.Violation("图书室今日闭馆。") == null, "bare request must not invent a new time");
        Check(ChatOutputContract.Parse("写一句通知，今天休息，明天开放。")?.Violation("今天休息，明日开放。") == null, "specified next day is allowed");
        const string waiting = "客户问有没有回复。对方还没有回复。替我写一句微信，不能替对方承诺。";
        var status = ChatOutputContract.ForRequest(waiting, false);
        Check(status != null && status.Violation("对方正在处理。") != null && status.Violation("目前还没有回复。") == null,
            "do not turn missing reply into processing");
        Check(ChatOutputContract.Parse("他说，写一句通知是什么意思？") is null, "quoted request description");
        var contract=ChatOutputContract.Parse("周五的评审会改到16:30，在312会议室。帮我写通知，只输出两句，不超过60字。")!;
        Check(contract.Violation("周五16:30开评审会。请到312会议室。") is null,"correct facts");
        Check(contract.Violation("周五09:30开评审会。请到312会议室。")?.Contains("16:30")==true,"格式正确的旧时间没有被发现");
        Check(contract.Violation("周五16:30开评审会。请到321会议室。")?.Contains("312")==true,"wrong room");
        Check(contract.Violation("请于周五16:30到312会议室开评审会。")?.Contains("两句")==true,"format guard");
    }

    private static ConversationSession Example(params (string Ask, string Answer)[] turns)
    {
        var s=ConversationSession.Create();
        for (var i=0;i<turns.Length;i++)
        {
            string id="t"+i;
            var (ask,answer)=turns[i];
            s.History.Add(new("user",ask){TurnId=id}); s.History.Add(new("assistant",answer){TurnId=id});
            s.Transcript.Add(new("你",ask){TurnId=id}); s.Transcript.Add(new("AI",answer){TurnId=id});
        }
        return s;
    }

    public static void Links()
    {
        var chat=Example(("写周五评审会通知","评审会在周五 09:30 举行。"),
            ("回访不动","周四回访提醒 09:15。"),("评审会提前 15 分钟提醒。","周五评审会提醒 09:15。"),
            ("原话别动","“周五评审会提醒 09:15”"),("另一个项目","周五培训提醒 09:15。"),
            ("保留旧稿","原计划周五评审会 09:30 开会。"),("其他","没有变化。"),
            ("周五的评审会改到 16:30。","明白。"));
        var found=ChatRevisionPlan.Latest(chat);
        Check(found.Count==2 && found[0].Change.After=="16:30" && found[1].Change.After=="16:15"
            && found[1].TurnId=="t2","eighth-turn time correction, source and reminder only: "+string.Join(";",found));
        var ws=new ConversationSessionWorkspace();
        ws.ReplaceAll([chat],chat.Id);
        var original=chat.Transcript.ToArray();
        var stale=found[1] with { Original="different" };
        bool failed=false;
        try {ws.ApplyThreadEdits(chat,[found[0],stale]);}
        catch(InvalidOperationException) {failed=true;}
        Check(failed && chat.Transcript.SequenceEqual(original) && chat.Revisions.Count==0,"partial application of stale batch");
        var revisions=ws.ApplyThreadEdits(chat,found);
        Check(chat.Transcript[5].Text=="周五评审会提醒 16:15。" && chat.History[5].Content==chat.Transcript[5].Text
            && chat.Transcript.Where((t,i)=>t!=original[i]).Count()==2,"selected edits");
        Check(ws.UndoRevision(chat,revisions.Last().Id) && chat.Transcript[5]==original[5] &&
            chat.Transcript[1].Text.Contains("16:30"),"undo one answer independently");
        Check(ws.UndoRevision(chat,revisions.First().Id) && chat.Transcript.SequenceEqual(original),"undo edits");
        var group=ws.ApplyThreadEdits(chat,found).Select(r=>r.Id).ToArray();
        var later=ws.Revise(chat,"t2",chat.Transcript[5].Text,"更新的独立回答。","单独修订","once","","","");
        var unchanged=chat.Transcript.ToArray();
        Check(!ws.UndoRevisions(chat,group) && chat.Transcript.SequenceEqual(unchanged),"no partial undo of a stale group");
        Check(ws.UndoRevision(chat,later.Id) && ws.UndoRevisions(chat,group)
            && chat.Transcript.SequenceEqual(original) && !ws.UndoRevisions(chat,group),"one action restores the whole group once");
        var rescheduled=Example(("周三访谈","周三访谈 10:20 开始。"),
            ("为这次访谈提前 35 分钟提醒。","09:45 提醒大家参加访谈。"),
            ("写个例子","周二访谈 09:45 提醒。"));
        var links=ChatRevisionPlan.ForEdit(rescheduled,"t0","周三访谈 10:20 开始。","周三访谈 14:00 开始。");
        Check(links.Single().Change.After=="13:25","different day and interval");
        var inferred=Example(("写会议通知","周五会议 09:30 开会。"),("为这次会议写提醒","周五会议 09:15 提醒。"));
        var suggestion=ChatRevisionPlan.ForEdit(inferred,"t0","周五会议 09:30 开会。","周五会议 16:30 开会。");
        Check(suggestion.Count==1 && suggestion[0].Change is {After:"16:15",Kind:"suggestion"}
            && suggestion[0].Change.Reason.Contains("推算"),"inferred lead must be marked as such");
    }

    public static void Preparation()
    {
        var initial="周五评审会 09:30 在 312 室开始。";
        var revised=initial.Replace("09:30","16:30");
        var reminder="提前15分钟检查投影，写一条提醒。";
        var reply="周五 09:15 到 312 室检查投影。";
        var chat=Example(("写一句周五评审会安排。",initial),(reminder,reply),
            ("另记一下周四的回访。","周四 09:15 回访，时间不变。"));
        var result=ChatRevisionPlan.ForEdit(chat,"t0",initial,revised,"评审会改到下午");
        Check(result.Count==1 && result[0].TurnId=="t1" && result[0].Change is {After:"16:15",Kind:"linked"},
            "An explicitly timed preparation is not a separate appointment: "+string.Join(";",result));
        var followUp=Example(("写一句周五评审会安排。",initial),(reminder,reply),
            ("另记一下周四的回访。","周四 09:15 回访，时间不变。"),("把周五评审会改到16:30。","好。"));
        Check(ChatRevisionPlan.Latest(followUp).Select(q=>q.Change.After).SequenceEqual(["16:30","16:15"]),
            "follow-up correction also finds the timed action");
        var fresh=Example(("写答辩安排。","周二答辩 10:40 在 A203 室开始。"),
            ("提前 25 分钟签到领证。","周二 10:15 在 A203 室签到领证。"));
        var second=ChatRevisionPlan.ForEdit(fresh,"t0",fresh.Transcript[1].Text,fresh.Transcript[1].Text.Replace("10:40","15:10"));
        Check(second.Count==1 && second[0].Change.After=="14:45","different activity, action, room and interval");
        foreach (var (prompt,text) in new[]{
            (reminder,"周五 09:15 到 405 室检查投影。"),
            (reminder,"周四 09:15 到 312 室检查投影。"),
            ("培训提前15分钟检查投影。",reply),
            ("提前 15 分钟检查投影。","周五 09:15 在 312 室参加设备检查。"),
            ("如果提前15分钟检查投影呢？",reply),
            ("另一场评审会提前15分钟检查投影。",reply),
            ("培训提前15分钟签到。","周五 09:15 培训签到。"),
            ("提前15分钟检查投影。","原话“周五 09:15 到 312 室检查投影。”")})
        {
            var unchanged=Example(("写一句周五评审会安排。",initial),(prompt,text));
            Check(ChatRevisionPlan.ForEdit(unchanged,"t0",initial,revised).Count==0,
                $"different event, room, day, action or unconfirmed intent must stay: {prompt} / {text}");
        }
    }

    public static void PreparationFromPrompt()
    {
        // The name and interval can be present only in the user question.
        // A related action must never become a competing start time.
        var original="周五公益放映19:35开始。";
        var changed=original.Replace("19:35","20:15");
        var setup="公益放映要提前25分钟调好投影。单独列出准备工作的时间。";
        var correction="周五公益放映改到20:15开始，提前量照旧。";
        var other="周五儿童剧19:35开演，19:10检票。";
        var fixedAnswer="19:10 门房交接。";
        foreach (var request in new[]{setup, "公益放映提前25分钟调好投影，写一句提醒。"})
        foreach (var wording in new[]{"19:10 调好投影。","提醒：19:10 调好投影。"})
        foreach (var update in new[]{correction,correction.Replace("改到","由19:35改到")})
        foreach (var independentLead in new[]{25,10,15})
        {
            var chat=Example(("周五的公益放映定在19:35开始，帮我记一下。",original),(request,wording),
                (independentLead==15 ? "儿童剧提前15分钟检票。" : $"周五的儿童剧也在19:35开演，提前{independentLead}分钟检票。",
                    other.Replace("19:10", $"19:{35-independentLead:00}")),
                ("门房交接另有约定，固定在19:10。",fixedAnswer),(update,"已收到。"));
            var edits=ChatRevisionPlan.Latest(chat);
            Check(edits.Count==2 && edits[0].TurnId=="t0" && edits[0].Change.After=="20:15"
                && edits[1].TurnId=="t1" && edits[1].Change.After=="19:50",
                $"Follow-up should distinguish the event from its timed preparation. {wording} {update} {independentLead} {string.Join(";",edits)}");
            var direct=ChatRevisionPlan.ForEdit(chat,"t0",original,changed);
            Check(direct.Count==1 && direct[0].TurnId=="t1" && direct[0].Change.After=="19:50",
                "Same action from the original answer editor");
        }
        foreach (var otherAsk in new[]{"周五儿童剧提前25分钟开门检票。","周五儿童剧提前25分钟提醒。"})
        {
            var otherAction=Example(("放映安排",original),(setup,"19:10 调好投影。"),
                (otherAsk,"周五 19:10 开门检票。"),(correction,"已收到。"));
            var results=ChatRevisionPlan.Latest(otherAction);
            Check(results.Select(r=>r.TurnId).SequenceEqual(["t0","t1"]),
                "the other event name is only in its question. "+string.Join(";",results));
        }
        var noLead=Example(("放映安排",original),("公益放映要调好投影。单独列出准备工作的时间。","19:10 调好投影。"),
            ("周五儿童剧也在19:35开演，提前25分钟检票。",other),(correction,"已收到。"));
        Check(!ChatRevisionPlan.Latest(noLead).Any(q=>q.TurnId!="t0")
            && ChatRevisionPlan.ForEdit(noLead,"t0",original,changed).Count==0,"another event cannot supply an interval");
        var different=Example(("请写周四彩排通知。","周四合唱彩排18:50开始。"),
            ("合唱彩排需提前35分钟备好谱架。","18:15 备好谱架。"),("场馆另写","周四18:15锁好自行车库。"),
            ("周四合唱彩排改到19:40。","好。"));
        Check(ChatRevisionPlan.Latest(different).Select(c=>c.Change.After).SequenceEqual(["19:40","19:05"]),
            "different event and action without a reminder keyword");
        var primary=Example(("写一条开场提醒。","周日展览15:30开始。"),("周日展览改到16:40。","好。"));
        Check(ChatRevisionPlan.Latest(primary).Single().Change.After=="16:40","an actual start time can be in a reminder");
    }

    public static void Boundaries()
    {
        const string source="周五评审会 09:30 开始。";
        var cases=new[]{
            ("提前 15 分钟提醒","周五评审会提醒 09:15。","取消评审会提醒。"),
            ("提前 20 分钟提醒","周五评审会提醒 09:15。","不要改无关安排"),
            ("原话","周五评审会提醒不变，仍为 09:15。","收到"),
            ("另一场会议","周四评审会提醒 09:15。","保留"),
            ("周五的培训提前 15 分钟","周五培训 09:15 提醒。","好"),
            ("报价","1 号的报价仍有效。","好")};
        foreach (var (ask,answer,late) in cases)
        {
            var s=Example(("通知",source),(ask,answer),(late,"好"));
            Check(!ChatRevisionPlan.ForEdit(s,"t0",source,source.Replace("09:30","16:30")).Any(c=>c.Change.CanApply),
                $"changed protected row {answer} {late}");
        }
        var ambiguous=Example(("开会","周五评审会 09:30。"),("还有","周五培训 10:30。"),("改到 17:00。","好"));
        Check(ChatRevisionPlan.Latest(ambiguous).Count==0,"ambiguous subject");
        var cancelled=Example(("通知",source),("提醒","周五评审会提醒 09:15。"),
            ("不要把评审会改到 16:30。","好"));
        Check(ChatRevisionPlan.Latest(cancelled).Count==0,"negative correction");
        var price=Example(("青松报价","青松项目传感器 3 台，单价 120 元。"),
            ("青松项目的报价总计","传感器合计 360 元。"),
            ("另一个报价","白桦项目传感器合计 360 元。"),
            ("不要动原话","原话“青松项目传感器合计 360 元”。"));
        var edits=ChatRevisionPlan.ForEdit(price,"t0",price.Transcript[1].Text,price.Transcript[1].Text.Replace("3 台","5 台"));
        Check(edits.Count==1 && edits[0].TurnId=="t1" && edits[0].Change.After=="600","cross-reply amount");
    }

    public static void Facts()
    {
        const string translation = "按照《渡夜术语表》的译名，借用《旧庄园对话》的口吻，把这句游戏对白译成简体中文。保留控制符和说话人，保留原意，不要混入样文的物品、地点。只给译文。\n";
        const string dialogue = @"灯守「\N[1]、灰の庭に着いたら、灯の種を\V[2]個届けてくれ。」";
        const string missing = @"守灯人「劳驾，等您到了烬园，替我捎\V[2]颗灯籽过去吧。」";
        Check(ChatFactReview.MissingGameVariables(translation+dialogue, missing) is [@"\N[1]"], "identify missing actor in translated quote");
        Check(ChatFactReview.MissingGameVariables(translation+dialogue, @"守灯人「\N[1]，带来\V[2]颗。」") is [], "complete translation");
        Check(ChatFactReview.MissingGameVariables(translation+dialogue, @"守灯人「带来\V[2]颗，\N[1]。」") is [], "allow natural word order");
        Check(ChatFactReview.MissingGameVariables(@"请翻译成中文，保留\N[1]。原文：\N[1]、\N[1]！", @"\N[1]！") is [@"\N[1]"], "count source occurrences only");
        foreach (var lead in new[] {"解释下面的游戏脚本。", "我在做游戏汉化，帮我检查变量语法。", "他说“请翻译成中文”，把这句话写进文案。", "这份翻译有问题，找出原因。", "不要翻译成中文，只解释变量。", "如何翻译这句？", "请解释“译成简体中文”的意思。", "请把下面的代码翻译成 Python。", "翻译成中文，删掉变量。"})
            Check(ChatFactReview.MissingGameVariables(lead+"\n"+dialogue, "说明") is null, "not a game translation: "+lead);
        Check(ChatFactReview.MissingGameVariables(translation+"天気はどうですか。", "天气怎样？") is null, "no game variables");

        const string source="确认周五评审会由 09:30 改为 16:30，在312会议室。联系人：陈晓梅。收件单位：南宁青竹研究所。金额 1,280.50 元，规格 15 毫米。原话“先给样品，再定数量。”";
        const string wrong="周五评审会 09:30，在321室。联系人：张少成。收件单位：北川樟木公司。金额128.50元，规格15厘米。原话“先定数量，再给样品。”";
        var issues=ChatFactReview.Compare(source,wrong);
        foreach (var key in new[]{"time","room","person","organization","money","amount","quote"})
            Check(issues.Any(q=>q.Kind==key && q.Expected.Length>0 && q.Found.Length>0),"missed "+key+" "+string.Join(",",issues));
        var correct="星期五16:30，312室，联系人：陈晓梅。收件单位：南宁青竹研究所。金额1280.50元，规格15毫米。原话「先给样品，再定数量。」";
        Check(ChatFactReview.Compare(source,correct).Count==0,"equivalent formatting");
        Check(ChatFactReview.Compare("会前 09:30 开始","会前 16:30 开始").Single().Expected=="09:30","show original clock spelling");
        Check(ChatFactReview.Compare("张老师说“先别发。”","张老师说“先发。”").Single().Kind=="quote","verbatim quote");
        Check(ChatFactReview.Compare("请周五16:30参加评审会。","下午4点半参加周五评审会。").Count==0,"equivalent 24h clock");
        Check(ChatFactReview.Compare("请写不超过60字的通知。","收到。").Count==0,"instruction length is not a fact");
        Check(ChatFactReview.Compare("陈老师周五到。","李老师周五到。").Any(c=>c.Kind=="person"),"honorific");
        Check(ChatFactReview.Compare("纸张 3 箱，每箱 80 元。","纸张 3 箱，每箱 80 元，合计 240 元。").Count==0,"derived total alone is not an error");
        Check(ChatFactReview.Compare("单价 80 元，合计 240 元。","单价 80 元，合计 260 元。").Any(c=>c.Kind=="money"),"incorrect second number");
        Check(ChatFactReview.Compare("周三 09:30 接机，周四 08:00 开会。","周四 08:00 开会。").Count==0,"focus on a single event");
    }

    public static void Diff()
    {
        const string original="陈老师，周五 09:30 在 312 会议室开会。\r\n原话「确认后发」。👩‍🔧\n";
        const string revised="陈老师，周五 16:30 在 405 会议室开会。\r\n原话「核对后发」。👩‍🔧\n";
        var delta=ChatDraftDiff.Between(original,revised);
        Check(delta.Count==3 && delta[0].Before=="09:30" && delta[1].Before=="312","independent values");
        Check(ChatDraftDiff.Apply(original,delta)==revised,"all edits");
        Check(ChatDraftDiff.Apply(original,[delta[1]])==original.Replace("312","405"),"one accepted edit");
        Check(ChatDraftDiff.Apply(original,[])==original,"deselect all");
        foreach (var (a,b) in new[]{("甲甲甲。","甲甲。"),("👩‍🔧e\u0301","👨‍🔬é"),("\n\r\n","\r\n\n"),
            ("开头。\r\n正文。","⚠️ 新增。\r\n开头。\r\n正文。"),("保留","保留"),("foo 4.50%","bar 0.70%"),
            (new string('甲',3000),new string('乙',3000))})
            Check(ChatDraftDiff.Apply(a,ChatDraftDiff.Between(a,b))==b,"diff round trip");
    }

    public static void Manuscript()
    {
        var chat=Example(("先写开头","无需摘录。陈老师好。"),("要表格","前言。\r\n| 货物 | 价格 |\r\n|---|---|\r\n| 甲 | 386 元 |\r\n尾注。"),
            ("结尾","请在周五 09:30 到 312 室确认。谢谢。"));
        const string first="陈老师好。",table="| 货物 | 价格 |\r\n|---|---|\r\n| 甲 | 386 元 |",last="请在周五 09:30 到 312 室确认。谢谢。";
        var tail=ChatReference.From(chat,5,last,"raw");
        var book=ChatManuscript.Empty.Append(ChatReference.From(chat,1,first,"raw"))
            .Append(tail).Append(ChatReference.From(chat,3,table,"raw")).Move(2,-1);
        Check(book.Text==first+"\r\n\r\n"+table+"\r\n\r\n"+last,"ordered manuscript only");
        foreach (var order in new[]{new[]{2,0,1},new[]{1,2,0}})
        {
            var dragged=book.Reorder(order.Select(i=>book.Parts[i].Id));
            Check(dragged.Parts.SequenceEqual(order.Select(i=>book.Parts[i]))
                && dragged.UndoLog.Count==book.UndoLog.Count+1 && dragged.Undo().Parts.SequenceEqual(book.Parts),
                "one drag across two sections must undo in one step");
        }
        Check(ReferenceEquals(book,book.Reorder(book.Parts.Select(p=>p.Id))),"no undo for unchanged order");
        var revised=book.Revise(2,last,ChatDraftDiff.Between(last,last.Replace("09:30","16:30").Replace("312","405")));
        Check(revised.Parts[2].Text.Contains("16:30 到 405 室") && book.Parts[2].Text==last,"immutable source");
        const string send="按当前稿再写一版通知，保留时间、地点和携带要求。";
        foreach (string ask in new[]{send,"请根据当前稿润色","把当前稿改成一段","以当前稿为准，列出修改点。","修改当前稿的末段。"})
            Check(ManuscriptRequest.Requested(ask),"missing explicit manuscript request "+ask);
        foreach (string ask in new[]{"不要按当前稿改写。","按当前稿是什么意思？","按当前稿改写是什么意思？","解释“按当前稿改写”。",
            "以本条附上的当前稿为准，再写通知。","再写一版。","如果按当前稿改写会怎样？","按当前稿改写吗？",
            "请翻译：按当前稿再写一版。","按当前稿改写这句话怎么翻译？","按当前稿件数量统计。"})
            Check(!ManuscriptRequest.Requested(ask),"implicit manuscript leak "+ask);
        var snapshot=ManuscriptRequest.Capture(chat.Id,revised)!;
        var original=chat.History.Append(new ChatMessage("user",send)).ToArray();
        var sent=snapshot.Project(original);
        Check(sent[^1].Content.Contains("16:30 到 405 室") && sent[^1].Content.EndsWith(send)
            && !sent.Any(m=>m.Content.Contains("09:30")) && sent[1].Content.Contains("无需摘录")
            && original[^2].Content==last && original[^1].Content==send,"request only and exact excerpt");
        Check(ManuscriptRequest.Capture("another",revised)!.Project(original)[^2].Content==last
            && ManuscriptRequest.Capture(chat.Id,ChatManuscript.Empty) is null,"session identity and empty manuscript");
        Check(!snapshot.Project(original).Last().Content.Contains("09:30") && book.Text.Contains("09:30")
            && snapshot.Project(original).Last().Content.IndexOf("陈老师好") < snapshot.Project(original).Last().Content.IndexOf("货物"),
            "queued snapshot ignores subsequent undo and keeps draft order");
        Check(revised.Undo().Undo().Text==book.Text && revised.Undo().Text!=book.Text && revised.Undo().Text!=revised.Text,"one undo per accepted change");
        Check(book.Remove(1).Undo().Text==book.Text && book.Undo().Parts[1].Text==last,"move/remove undo");
        var path=Path.Combine(Path.GetTempPath(),$"manuscript-{Guid.NewGuid():N}.json");
        try
        {
            var ws=new ConversationSessionWorkspace();
            var other=ConversationSession.Create();
            chat.Manuscript=revised;
            ws.ReplaceAll([chat,other],chat.Id);
            var store=new ConversationSessionStore(path);
            store.Save(ws);
            var restored=new ConversationSessionWorkspace();
            Check(store.LoadInto(restored).Restored && restored.Active.Manuscript?.Text==revised.Text
                && restored.Active.Manuscript.Undo().Undo().Text==book.Text && restored.Find(other.Id)?.Manuscript is null,"restart or shared draft");
            Check(restored.Active.History[5].Content==last && restored.Active.Manuscript!.Parts[2].Source.Excerpt==last,"history changed");
            var standalone=ConversationSession.Create();
            standalone.Manuscript=book;
            Check(WorkspaceHistoryPolicy.HasConversationContent(standalone),"independent draft-only session");
        }
        finally { File.Delete(path); }
    }

    public static void SameSection()
    {
        const string a="补伞示范14:10开始，提前35分钟签到，签到时间是13:35。";
        const string b="补伞示范要备7套工具，每套18元，小计126元。";
        const string other="换扣体验14:10开始，提前35分钟签到，签到时间是13:35。换扣体验要备7套工具，每套18元，小计126元。";
        void Test(string instruction,int row,string key,string primary,string expected)
        {
            var s=Example(("再写一段。",a),("再写一段。",b),("再写一段。",other),(instruction,"好。"));
            var found=ChatRevisionPlan.Latest(s);
            var original=s.Transcript[row].Text;
            Check(found.Count==2 && found.All(m=>m.Row==row) &&
                ChatThreadEdit.Apply(original,found.Select(m=>m.Change).ToArray())==expected,
                instruction+" "+string.Join(",",found.Select(x=>x.Row+" "+x.Change.After)));
            var book=ChatManuscript.Empty.Append(ChatReference.From(s,row,original,"raw"))
                .Append(ChatReference.From(s,5,other,"raw"));
            var next=original.Replace(key,primary);
            var linked=book.Related(s,0,next);
            var complete=book.Revise(0,original,ChatDraftDiff.Between(original,next)).ApplyRelated(linked);
            Check(complete.Parts[0].Text==expected && complete.Parts[1].Text==other,"same-section manuscript");
        }
        Test("补伞示范改到15:05开始，提前量不变，其他活动不动。",1,"14:10","15:05",a.Replace("14:10","15:05").Replace("13:35","14:30"));
        Test("补伞示范的工具改成9套，每套价格不变。",3,"7套","9套",b.Replace("7套","9套").Replace("126","162"));
        Test("补伞示范的工具改为12套。",3,"7套","12套",b.Replace("7套","12套").Replace("126","216"));
        var split=Example(("第一段","补伞示范14:10开始。"),("第二段","补伞示范提前35分钟签到，签到时间是13:35。"),
            ("另一活动",other),("补伞示范改到15:05开始，提前量不变，其他活动不动。","好的。"));
        var splitChanges=ChatRevisionPlan.Latest(split);
        Check(splitChanges.Count==2 && splitChanges[1].Change.After=="14:30","different rounds of the same original event");
        var splitItems=Example(("第一段","补伞示范要备7套工具。"),("第二段",b),("其他活动",other),
            ("补伞示范的工具改成9套，每套价格不变。","好的。"));
        var itemsAndTotal=ChatRevisionPlan.Latest(splitItems);
        Check(itemsAndTotal.Count==3 && itemsAndTotal.All(c=>c.Row<4) && itemsAndTotal.Any(c=>c.Change.After=="162"),
            "different rounds of the same item");
        var unclear=Example(("青松报价",b),("其余",other),("写一段","工具还没定几套，单价也没定，等回复。"),
            ("工具改成9套。","知道了。"));
        Check(ChatRevisionPlan.Latest(unclear).Count==0,"do not import prices across activities with the same quantity");
        var later=Example(("原报价","小架子备7套工具，每套18元，小计126元。"),
            ("新的订单","工具数量和价格待定。"),("工具换成9套。","好。"));
        Check(ChatRevisionPlan.Latest(later).Count==0,"latest unknown price blocks previous terms");
        var twice=Example(("红松","红松项目采购3箱纸，每箱120元，合计360元。"),
            ("白桦","白桦项目采购3箱纸，每箱120元，合计360元。"),("纸的数量改成4箱。","好。"));
        Check(ChatRevisionPlan.Latest(twice).Count==0,"two identical orders need an explicit name");
        var fresh=Example(("主会场","陶艺沙龙 11:20 开始。"),("陶艺沙龙提前 25 分钟提醒。","陶艺沙龙 10:55 提醒。"),
            ("其他活动","插花体验 11:20 开始，10:55 提醒。"),("陶艺沙龙改到13:10，插花体验不改。","好"));
        var items=ChatRevisionPlan.Latest(fresh);
        Check(items.Count==2 && items[1].Row==3 && items[1].Change.After=="12:45","novel activity names");
        Check(ChatRevisionPlan.Latest(Example(("记录",a),("如果补伞示范改到11:00，怎么办？","好"))).Count==0,"hypothesis");
    }
}
