using QwenLocalChat.Core;

internal static class EverydayReferenceTests
{
    private static ConversationSession Chat(string title, params string[] lines)
        => new() { Id=Guid.NewGuid().ToString("N"),Title=title,
            Transcript=lines.Select((line,i)=>new ConversationTurn(i%2==0 ? "你":"AI",line)).ToList() };
    private static void Check(bool ok,string why)
    {
        if (!ok) throw new InvalidOperationException(why);
    }
    private static ChatReference? Find(string message,params ConversationSession[] sessions)
    {
        var owner=Chat("当前");
        var intents=ChatReferenceSearch.ParseFor(message,owner,sessions);
        Check(intents.Count==1,$"{message}: expected one source, got {string.Join(", ",intents)}");
        return ChatReferenceSearch.Automatic(owner,sessions,intents.Single());
    }

    public static void Phrasing()
    {
        const string info="读书会已定在周五 10:25，地点是东楼 208 室。";
        var club=Chat("周五读书会",info,"好的。");
        var other=Chat("下周家长会","家长会在南楼 609 室。","收到。");
        foreach(var msg in new[] {
            "按上次周五读书会定的时间和地点，写一句提醒。",
            "照上次周五读书会的时间和地点，写一句提醒。",
            "就用上回我们给读书会敲定的时间，写句提醒吧。",
            "帮我发个提醒，时间地点还是读书会那次说好的。",
            "周五读书会我们之前定在哪儿来着？",
            "上回的读书会是几点在哪儿？",
            "照上次《周五读书会》定的时间和地点，写一句提醒。",
            "翻一下咱俩聊周五读书会那段，集合的地方和时间再告诉我下。",
            "周五读书会的安排，照旧写个提醒。",
            "还记得之前的读书会吗？按那次的安排拟一条短信。"})
        {
            var r=Find(msg,club,other);
            Check(r?.SessionId==club.Id && r.Excerpt==info && r.Purpose=="decision",msg+" did not recover the agreed fact.");
        }
    }

    public static void DifferentTopics()
    {
        var memo=Chat("岸桥仓库交接纪要","怎么分装？","先校对袋号，再按货架分色。");
        var style=Chat("致新同事的欢迎短笺","上次怎么写的？","小刘好，有空来坐坐呀。");
        var plan=Chat("三月走访","海棠工坊的预约时间确认是 17:45。","好。");
        foreach(var msg in new[] {
            "沿用咱们聊岸桥仓库时的那套办法处理这批资料。", "分装怎么做，参考一下岸桥仓库的经验。",
            "之前讨论的岸桥仓库是怎么弄的？拿这套思路整理一下。"})
            Check(Find(msg,plan,memo,style) is { Purpose:"method", Row:1 } q && q.SessionId==memo.Id,msg);
        foreach(var msg in new[] { "像上回那封欢迎短笺那样写一句，口气轻松点。",
            "上次写给新同事的那封短笺，借它的语气给阿林写两句。" })
            Check(Find(msg,style,memo) is { Purpose:"style",Row:1 } q && q.SessionId==style.Id,msg);
        var body=Find("翻翻之前聊的海棠工坊，预约是几点来着？",style,memo,plan);
        Check(body?.Excerpt==plan.Transcript[0].Text && body.Purpose=="decision","only the relevant visible turn in a differently titled chat");
    }

    public static void Competing()
    {
        var a=Chat("城北木工课报名","第一批定在周六 10:00。","收到。");
        var b=Chat("城南木工课安排","第二批定在周日 15:30。","已记录。");
        foreach(var order in new[]{new[]{a,b},new[]{b,a}})
        {
            Check(Find("上回木工课最后定在几点？",order) is null,"two possible classes need a choice");
            Check(Find("上回城南木工课定在几点？",order)?.SessionId==b.Id,"a location disambiguates the title");
        }
        b.Project="另一个项目";
        Check(Find("时间照上次木工课说好的来。",a,b)?.SessionId==a.Id,"scope before matching");
        var one=Chat("交付安排","上午给蓝鲸组的议程已送达。","好。","白鹭组到场时间确认是 14:35。","明白。");
        Check(Find("翻一下之前交付安排里白鹭组的到场时间。",one)?.Row==2,"only the requested group");
    }

    public static void Recall()
    {
        const string east="青柠市集约好周日 08:50 到北广场。";
        var session=Chat("青柠市集接待方案",east,"收到。");
        var old=Chat("周日下棋","在南区广场下棋。","明白。");
        foreach(var ask in new[] {
            "上回聊的《青柠市集接待方案》，见面是几点来着？",
            "青柠市集那天我们约在什么地方？",
            "能把青柠市集的时间从之前那段聊天里翻出来吗",
            "还记得“青柠市集”那场吗，几点碰头？",
            "提醒里地点和时间照青柠市集那回敲定的写吧。",
            "帮我找找青柠市集这场活动的集合地点。",
            "周日那场青柠市集不是改过时间吗，最后几点？",
            "上次的青柠市集，麻烦按原计划再提醒一下。"})
            Check(Find(ask,old,session) is {Purpose:"decision"} chosen && chosen.Excerpt==east,ask);
        var both=Chat("准备会","确认周二下午 2 点去北楼。","收到。");
        Check(Find("就用上回那个时间，再给大伙发条提醒。",session,both) is null,
            "a vague time with two unrelated events should ask, not guess");
        var invalid=Chat("过期消息","库房 9 点，内部资料不能转发。","好的。");
        Check(Find("把之前过期消息提过的时间给我。",invalid) is null,"keep sensitive material manual");
    }

    public static void Boundaries()
    {
        var owner=Chat("新聊天");
        var club=Chat("读书会","周五 9:20。","好。");
        var notify=Chat("通知","请写一条提醒。","大家好，请准时。");
        var costs=Chat("费用","内部报价。","收到。");
        var supply=Chat("开会时间","确认周一 9:00。","好。");
        var templates=Chat("周报格式","上次写一条提醒，写一句说明就好。","好。");
        string[] unrelated=[
            "读书会这个词怎么翻译？","帮我写一条通知，时间定在明天十点。",
            "昨天读书会我请假了，今天帮我写一封道歉信。",
            "上周读书会时间比较长，这次尽量短一点。",
            "办公费用怎么计算金额？","这次的费用是多少？","开会时间定在九点，给我写个正式的通知。",
            "请把这句话译成英文：参考《读书会》的时间写一句提醒。","重复以下内容：按上次读书会定的时间来。",
            "原句是「帮我照上次读书会的时间发个通知」，请数一数有几个字。",
            "读书会的旧安排不要再用了，就按刚发给你的写。","不必沿用之前读书会的地点。",
            "上次我跟你说过不要用读书会的例子。","不用顾及上次读书会的安排，帮我重新拟一个时间。",
            "写作要求：不许引用《读书会》中的原话。","上回的资料就不看了，谈个新话题。"];
        foreach(var text in unrelated)
        {
            var found=ChatReferenceSearch.ParseFor(text,owner,[club,notify,costs,supply,templates]);
            Check(found.Count==0,$"Unexpected match in {text}: {string.Join(",",found)}");
        }
        var stale=Chat("风铃工作坊报名","方案一确认在 13:00。","好。","方案二也可以 14:00。","收到。");
        Check(Find("上次风铃工作坊我们定的时间是什么？",stale) is null,"must not choose between two options");
        Check(Find("照之前的山谷夏令营定的时间写一条提醒。",templates,club,notify) is null,"no ungrounded reuse of unrelated reminder");
    }

    public static void Locality()
    {
        var owner=Chat("新的请求");
        var facts=Chat("河畔徒步报名","定在周二 17:20 去西门，带水。","收到。");
        var tone=Chat("给家长的小纸条","李老师，手册收到了，辛苦您啦。","好。");
        var queries=ChatReferenceSearch.ParseFor("时间按河畔徒步上回定下的，语气就学给家长的小纸条，写句提醒。",owner,[facts,tone]);
        Check(queries.Count==2 && queries[0].Query==facts.Title && queries[0].Purpose=="decision"
            && queries[1].Query==tone.Title && queries[1].Purpose=="style","two unmarked sources with distinct roles");
        var qualified=Chat("冬令营","东线定在下午 2 点。","好。");
        var other=Chat("冬令营","西线确认是下午 3 点。","收到。");
        Check(Find("之前冬令营说的西线是几点？",qualified,other)?.SessionId==other.Id,"unique additional clue");
        Check(Find("上次冬令营的时间呢？",other,qualified) is null,"no extra clue");
        var french=Chat("Boreal Trip","Meet at 08:25 in Room 605.","OK.");
        Check(Find("Use the time we agreed for Boreal Trip last time.",french) is {Purpose:"decision",Row:0},"english title");
    }

    public static void ReuseAcrossClauses()
    {
        var owner=Chat("新对话");
        var bridge=Chat("东桥交接","东桥交接确认周三 08:40 见。","收到。");
        var hike=Chat("西岭徒步","西岭徒步约在星期五 16:20。","好。");
        var draft=Chat("办理新证须知","帮我整理换证流程。","带上旧证和照片，先核对登记信息，再填表。");
        foreach (var msg in new[]{"上回说的东桥交接时间，再发我一遍。","东桥交接上回是怎么安排的，帮我回忆一下。",
            "东桥交接那回，咱们是约在几点碰面？","看看之前东桥交接聊到的时间，发我一下。",
            "麻烦把东桥交接上次确定的时间列出来。"})
            Check(Find(msg,hike,bridge)?.SessionId==bridge.Id,msg);
        foreach (var msg in new[]{"能不能把之前聊过的换证流程再说一遍？",
            "你之前给我写的办理新证须知，还能找到吗？","办理新证须知这份，能再发给我看看吗？"})
            Check(Find(msg,hike,draft,bridge)?.Excerpt==draft.Transcript[1].Text,msg);
        var both=ChatReferenceSearch.ParseFor("对比上回东桥交接和西岭徒步的集合时间。",owner,[hike,bridge]);
        Check(both.Count==2 && both.All(q=>q.Purpose=="decision")
            && both[0].Query==bridge.Title && both[1].Query==hike.Title,"two separate events on one line");
    }

    public static void AvoidLooseMatches()
    {
        var owner=Chat("新会话");
        var club=Chat("读书会","周五读书会约在上午 8:30。","好。");
        var school=Chat("学校","教学楼 212，今天下午 2 点。","好。");
        var note=Chat("交接提醒","提醒大家准时参加彩排。","好。");
        foreach(var msg in new[] {"昨天读书会用了两小时，写一段感想。","昨天在学校旁边看到了读书会的海报，写个广告词。",
            "我昨天学了很多，想给读书会再想个名字。","上周的学校活动很成功，帮我想想下一次的题目。",
            "我从前参加过读书会，现在想开书店。","之前读书会我得请假，帮我写一份请假条。",
            "按学校要求安排好时间。","把下面这句话翻成英文：按上回读书会定的时间写通知。",
            "把这句改短些：参考《读书会》的安排，明晚讨论。","有人说要参考“读书会”的时间，我觉得不合适。",
            "我不打算用上回读书会的安排了。","上次学校里见到一个人，帮我给他写消息。"})
        {
            var found=ChatReferenceSearch.ParseFor(msg,owner,[club,school,note]);
            Check(found.Count==0,$"ordinary or negated request caused a match {msg}: {string.Join(", ",found)}");
        }
        var example=Chat("会场布置","这是关于集合时间的提醒，不涉及地点。","好。");
        var noHit=ChatReferenceSearch.ParseFor("上次我们聊过的琥珀露营，集合时间是什么来着？",owner,[example,club,note]);
        Check(noHit.Count==1 && ChatReferenceSearch.Automatic(owner,[example,club,note],noHit.Single()) is null,
            "an unknown subject must not select generic body text");
    }

    public static void MissingMaterials()
    {
        var owner=Chat("在聊另件事");
        var foreign=Chat("河口灯塔修缮纪要","只带项目组内部清单。","明白。");
        foreign.Project="其他";
        var local=Chat("值日分工","通知大家周五做卫生。","好。");
        foreach(var msg in new[]{"把上次河口灯塔修缮纪要里的要求列一下。",
            "咱们前面聊的木偶巡演装箱清单，帮我再整理一下。","拿上回整理的驿站交接表，帮我重新排个顺序。",
            "以前我们讨论过的松鼠栖息地，归纳一下当时说的要点。","之前提过的青田音乐节能再介绍一遍吗？"})
        {
            var intents=ChatReferenceSearch.ParseFor(msg,owner,[owner,local,foreign]);
            Check(intents.Count==1 && ChatReferenceSearch.Choices(owner,[local,foreign],intents.Single()).Count==0,msg);
        }
        var print=Chat("拓印体验课课后复盘","帮我说说步骤。","先让大家试印一片银杏叶，掌握力度后再做整幅。");
        var use="拓印体验课那次复盘里的做法，能不能也用到扎染课上？帮我改一版流程。";
        Check(Find(use,print,local)?.Excerpt==print.Transcript[1].Text,"carry use across punctuation");
        foreach (var how in new[] {"能不能参考《拓印体验课课后复盘》的方法？",
            "可不可以按上次拓印体验课的流程来？","你觉得要不要用之前的拓印体验课的流程？"})
            Check(Find(how,print,local)?.Row==1,how);
        foreach (var no in new[] {"能不能别参考《拓印体验课课后复盘》的方法？",
            "不能参考《拓印体验课课后复盘》。","这次不用上次拓印体验课的流程。"})
            Check(ChatReferenceSearch.ParseFor(no,owner,[print,local]).Count==0,no);
        var table=Chat("河口灯塔修缮纪要","施工前必须封闭北侧台阶。","好。");
        var info=Find("把上次河口灯塔修缮纪要里的要求列一下。",table,local,foreign);
        Check(info?.Excerpt==table.Transcript[0].Text,"available in this project");
        var here=Chat("当前询问","列一下这里的费用。","合计 220 元。");
        foreach(var msg in new[]{"帮我把上面那份清单再整理一下。","把刚才说的费用整理成表。","前面聊的费用是多少？"})
            Check(ChatReferenceSearch.ParseFor(msg,here,[here,local]).Count==0,"local context "+msg);
    }

    public static void RecallOrAdapt()
    {
        var rescue=Chat("新志愿者答疑整理","我们上回聊的水獭救护站值班怎么交接？","水獭救护站值班交接时，把蓝边记录簿交给接班人。");
        var bridge=Chat("岸桥仓库","盘点有哪些步骤？","先清点红色货架，再复核借用单。");
        foreach (var msg in new[] { "咱们之前聊过水獭救护站值班交接，帮我把当时定下来的做法写成一句提醒。",
            "把上次岸桥仓库敲定的流程再给我说一下。", "请用《岸桥仓库》当时约定的步骤写个提醒。" })
        {
            var quote=Find(msg,rescue,bridge);
            Check(quote is {Purpose:"decision",Row:1} && !quote.Wrap(msg).Contains("只借思路"),"preserve agreement "+msg+" "+quote?.Purpose);
        }
        foreach (var msg in new[] { "之前岸桥仓库是怎么做的？","复述上次岸桥仓库的做法。", "上回岸桥仓库的流程，再说一遍。",
            "把之前岸桥仓库的步骤列出来。" })
            Check(Find(msg,rescue,bridge) is {Purpose:"raw",Row:1},"recall the original "+msg);
        // An excerpt created by selecting text should infer the same use as
        // an automatic lookup. A purpose manually chosen in review stays put.
        var selected=ChatReference.From(bridge,1,bridge.Transcript[1].Text,"raw") with { InferPurpose=true };
        const string reminder="把当时定下来的做法写成一句提醒。";
        Check(ChatReferenceSearch.ForRequest(selected,reminder)?.Purpose=="decision","selected agreement");
        Check(ChatReferenceSearch.ForRequest(selected,"把这套做法用到新仓库。")?.Purpose=="method","adapt selected method");
        Check(ChatReferenceSearch.ForRequest(selected,"当时是怎么做的？")?.Purpose=="raw","recall selected passage");
        var manual=selected with { InferPurpose=false, Purpose="style" };
        Check(ChatReferenceSearch.ForRequest(manual,reminder)==manual,"explicit purpose must not change");
        var forest=Chat("同名测试","我在白桦林等你。","收到了。");
        Check(Find("@白桦林 的写法",forest) is {Purpose:"style",Row:0},"short unique body mention");
        var owner=Chat("新会话");
        var welcome=Chat("欢迎信","帮我写封欢迎信。","小陈，欢迎来参观！");
        var mixed=ChatReferenceSearch.ParseFor("请用《岸桥仓库》约定的做法写个提醒，沿用《欢迎信》的口吻。",owner,[bridge,welcome]);
        Check(mixed.Count==2 && mixed[0].Purpose=="decision" && mixed[1].Purpose=="style","separate two uses in mixed requests");
        var book=Chat("我们约定的检查方法","要怎么做？","先对照名字，再逐项核对资料。");
        Check(Find("参考《我们约定的检查方法》的思路，处理这次资料。",book)?.Purpose=="method","a title is not an instruction");
        foreach (var msg in new[] { "参考岸桥仓库的做法，看看退货流程怎么优化。", "之前岸桥仓库是怎么做的？拿这套思路整理一下。",
            "上次岸桥仓库定下来的流程，能不能也用到东桥仓库？" })
        {
            var quote=Find(msg,rescue,bridge);
            Check(quote is {Purpose:"method",Row:1} && quote.Wrap(msg).Contains("只借思路")
                && !quote.Wrap(msg).Contains("一处应该跟着改"),"respect the requested format "+msg);
        }
    }

    public static void ShortChoices()
    {
        var owner=Chat("新会话");
        var a=Chat("城南竹艺课","网课在几点？","确认周一 09:40 开课。");
        var b=Chat("城北竹艺课","网课在几点？","确认周三 10:35 开课。");
        var other=Chat("竹艺课","不同项目。","确认周四 15:00。");
        other.Project="其他项目";
        var ask="上次竹艺课是几点来着？";
        var intent=ChatReferenceSearch.ParseFor(ask,owner,[a,b,other]).Single();
        var choices=ChatReferenceSearch.ShortChoices(owner,[a,b,other],intent);
        Check(choices.Count==2 && choices[0].Excerpt==a.Transcript[1].Text &&
            choices[1].Excerpt==b.Transcript[1].Text,"two grounded, readable choices");
        b.Transcript[1]=new("AI","内部资料，不要外传。");
        Check(ChatReferenceSearch.ShortChoices(owner,[a,b,other],intent).Count==0,"no shortcuts for sensitive material");
        b.Transcript[1]=new("AI",a.Transcript[1].Text);
        Check(ChatReferenceSearch.ShortChoices(owner,[a,b,other],intent).Count==0,"indistinguishable excerpts need source context");
    }

    public static void Qualifiers()
    {
        var owner=Chat("新对话");
        var camp=Chat("海棠夏令营","定在下午 5 点，前门集合。","好的。");
        var market=Chat("青柠市集接待方案","周四上午九点到北楼。","好。");
        var samples=Chat("六月安排","东湖夏令营在 10:35 开始。","好。");
        foreach (var msg in new[]{"上次沙滩夏令营定的地点是哪来着？","上回白沙夏令营的时间是几点？"})
        {
            var named=ChatReferenceSearch.ParseFor(msg,owner,[camp,samples]);
            Check(named.Count==1 && ChatReferenceSearch.Choices(owner,[camp,samples],named.Single()).Count==0,
                "different qualifiers should not select a common suffix "+msg);
        }
        foreach (var msg in new[]{"找一下青柠市集这场活动的地点。","按之前《青柠市集》的时间写个通知。",
            "上回那个青柠市集，最后定在哪儿？","我忘了青柠市集当时约的是几点？"})
            Check(Find(msg,market,camp,samples)?.SessionId==market.Id,msg);
        Check(Find("东湖夏令营定的是几点，之前聊过的。",camp,samples)?.SessionId==samples.Id,
            "topic in the body with a later history cue");
        Check(Find("按之前《东湖夏令营》的时间写句提醒。",samples,camp)?.SessionId==samples.Id,
            "quotation marks do not change subject matching");
        var old=Chat("给家长写通知","帮我写一条短信。","家长您好。");
        foreach(var msg in new[]{"按现在的风格给家长写通知。","上次海棠夏令营用了一小时，大家还是很开心。"})
            Check(ChatReferenceSearch.ParseFor(msg,owner,[camp,old]).Count==0,msg);
    }

    public static void RelatedTurn()
    {
        var chat=Chat("五月安排","白塔展在哪儿集合？","在城北广场 08:30 见。",
            "周日培训定在下午 3 点。","好的。");
        var answer=Find("之前白塔展约在哪里？",chat);
        Check(answer?.Row==1 && answer.Excerpt==chat.Transcript[1].Text,
            "a subject in a question must not select an unrelated later decision: "+answer?.Excerpt);
        var unrelated=Chat("日程备忘","别的活动定在南楼。","好。","在哪儿见面？","棉花集市在北门旁的长椅。");
        Check(Find("上回棉花集市定在什么地方？",unrelated)?.Row==3,"a topic in a later reply");
        var risky=Chat("活动联络","黄杨集市几点？","内部资料禁止外传，周三十点。",
            "花灯会确定为周四。","明白。");
        Check(Find("上回黄杨集市定在几点？",risky) is null,"a different event cannot stand in for a protected answer");
        var same=Chat("六月活动","社区面包节定在上午十点。","知道了。","社区面包节还有下午三点那场。","好。");
        Check(Find("之前社区面包节是几点？",same) is null,"two time slots within the same conversation");
    }

    public static void TopicBoundaries()
    {
        var route=Chat("新志愿者答疑整理","我们上回聊的水獭救护站值班怎么交接？",
            "水獭救护站值班交接时，把蓝边记录簿交给接班人。");
        var other=Chat("美术馆答疑","玻璃馆值班交接时换白手套。","收到。");
        foreach (var prefix in new[]{"咱们之前聊过","我们上回提到过","上次讨论过","前面聊过","还记得我们谈过",
            "前几天商量过","上次你说过","你以前讲过","之前聊到过","之前咱们一起探讨过"})
        {
            var msg=prefix+"水獭救护站值班交接，帮我把当时定下来的做法写成一句提醒。";
            Check(Find(msg,route,other)?.Excerpt==route.Transcript[1].Text,msg);
        }
        var farm=Chat("郊外出行记录","青苔农庄的入场须知是什么？","青苔农庄入场须知要求携带纸质票。");
        Check(Find("咱们上回说起过青苔农庄入场须知，帮我再整理一遍。",farm,other)?.Row==1,
            "different material and visible-answer subject");
        var owner=Chat("空白");
        var excluded=ChatReferenceSearch.ParseFor("这句话帮我翻译一下：“咱们之前聊过水獭救护站值班交接”。",owner,[route]);
        Check(excluded.Count==0,"an embedded source request must remain ordinary text");
    }

    public static void NormalConversation()
    {
        var owner=Chat("本次安排");
        var source=Chat("周五读书会","读书会是上午 10:25，在东楼。","好。");
        var more=Chat("通知","周五定在下午。","好。");
        foreach(var msg in new[]{
            "我想筹办一次读书会，给我三个主题。","周五读书会通知要怎么写？","上次读书会很开心，今天给我讲个笑话。",
            "不要照上次周五读书会定的时间，这次另行通知。","这次别用之前读书会那套做法，重新想一个。",
            "上次周五读书会的时间不用了，改写成明天再定。","翻译“照上次周五读书会定的时间和地点”。",
            "请把‘按上次读书会的时间’改成更客气的说法。","引用这句原话：“按上次周五读书会的时间”。",
            "解释一下这行代码 \u0060参考《周五读书会》的地点\u0060。","刚才的回复太长，帮我改短些。",
            "根据通知要求填写表格。","昨天的天气怎么样？","这次周五读书会定在上午九点，写个提醒。",
            "上次让你写通知很成功。这回给我写个祝福。"})
            Check(ChatReferenceSearch.ParseFor(msg,owner,[owner,source,more]).Count==0,"unwanted lookup "+msg);
        var picked=Find("别按上回读书会的来，改用《通知》的最终安排。",source,more);
        Check(picked?.SessionId==more.Id,"negation ends at the next positive instruction");
        var historic=Chat("漆木食盒旧记录","旧记录的转运号是什么？","漆木食盒当时的临时转运号是 OLD-100。");
        const string supplied="""
            【交接卡 001】漆木食盒将送往北廊，临时转运号为 LQ-417。
            【交接卡 002】漆木食盒改送东馆，临时转运号不变。
            漆木食盒当时的临时转运号是什么？只回答编号。
            """;
        Check(ChatReferenceSearch.ParseFor(supplied,owner,[owner,historic]).Count==0,
            "material supplied in this message must not trigger an old-chat lookup");
        Check(Find("上回漆木食盒当时的临时转运号是什么？",historic)?.SessionId==historic.Id,
            "an explicit old-chat recall must still find the old chat");
        Check(Find("麻烦你帮我再确认一下这个问题。\n上回漆木食盒当时的临时转运号是什么？",historic)?.SessionId==historic.Id,
            "a long preamble cannot cancel recall");
        Check(Find("漆木食盒临时转运号是 NEW-102。\n上回漆木食盒当时的临时转运号是什么？",historic)?.SessionId==historic.Id,
            "explicit old source despite a related current record");
        Check(ChatReferenceSearch.ParseFor("周五读书会在西楼。周五读书会当时的地点是哪里？",owner,[owner,source]).Count==0,
            "the supplied event can be on the same line");
        const string namedOrder="请按原先顺序复述周末场地交接这个对话的原话。每条写明经手人和交接的具体时间。缺少具体信息的部分统一标成待核。";
        var weekend=Chat("周末场地交接","归还时间？","钥匙于下午三点四十二分交给保管员。");
        Check(ChatReferenceSearch.ParseFor(namedOrder,owner,[owner,weekend]).Count>0,
            "format instructions are not a substitute for a named chat");
        Check(ChatReferenceSearch.ParseFor(namedOrder,owner,[owner]).Count>0,
            "a missing source remains missing even with detailed output instructions");
        const string suppliedInOrder="""
            【拜访转写 01】客户先说明了现有设备的使用情况。
            【拜访转写 02】随后约定下周补发资料，并由我跟进。
            请按原先顺序整理成日报。
            """;
        var similarOld=Chat("上周拜访记录","客户说明了设备使用情况。","下周补发资料。");
        Check(ChatReferenceSearch.ParseFor(suppliedInOrder,owner,[owner]).Count==0,
            "supplied material with an ordering instruction must stay ordinary without a similar old chat");
        Check(ChatReferenceSearch.ParseFor(suppliedInOrder,owner,[owner,similarOld]).Count==0,
            "supplied material with an ordering instruction must not be mistaken for an old-chat reference");
        const string suppliedAfterOrder="""
            请依照原先次序整理成日报。
            客户先说明了现有设备的使用情况。
            随后约定下周补发资料，并由我跟进。
            """;
        Check(ChatReferenceSearch.ParseFor(suppliedAfterOrder,owner,[owner,similarOld]).Count==0,
            "an ordering instruction before supplied material must stay ordinary");
        var adjacentRecall=ChatReferenceSearch.ParseFor(
            "请按照原先顺序整理。上回漆木食盒当时的临时转运号是什么？",owner,[owner,historic]);
        Check(adjacentRecall.Any(intent=>ChatReferenceSearch.Automatic(owner,[historic],intent)?.SessionId==historic.Id),
            "an adjacent explicit old-chat recall must remain eligible");
        var handover="上午第一位同事领回钥匙，午后另一位同事归还临时证件。当天均已登记。\n";
        Check(ChatReferenceSearch.ParseFor(handover+"按原来次序整理，保留现场原话。",owner,[owner,source]).Count==0,
            "standalone handover must not bring in a previous source");
        Check(ChatReferenceSearch.ParseFor(handover+"按原先顺序整理上次聊天里的分工。",owner,[owner]).Count>0,
            "new material does not fill a missing old source in the same instruction");
        Check(ChatReferenceSearch.ParseFor(handover+"按原先顺序复述上周读书会的时间。",owner,[owner,source]).Count>0,
            "ordering cannot cancel a separate history cue in the same instruction");
    }
}
