using QwenLocalChat.Core;

internal static class ChatGeneralTests
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static ChatMessage[] History(int rounds) => Enumerable.Range(1, rounds)
        .SelectMany(i => new[] { new ChatMessage("user", $"question {i}"), new ChatMessage("assistant", $"answer {i}") })
        .ToArray();

    public static void SingleValueFollowUp()
    {
        const string original = "库房已把编号改为 PN-42，只给编号。";
        const string submitted = original + "\n\n请保留原编号。";
        ChatMessage[] history = [new("user", original) { TurnId = "one" }, new("assistant", "PN-42") { TurnId = "one" }];
        ChatMessage[] sent = [new("user", submitted)];
        var prefix = new SingleValuePrefix("a", history.ToArray(), sent);
        FittedPrompt Fit(string session, ChatMessage[] records, int room = 800)
            => prefix.FitAsync(session, records, "现在哪里？只答地名。",
                new LiteralPromptTokens(m => m[0].Content == submitted ? 701 : 680),
                new(room + 512, 256), default).GetAwaiter().GetResult();
        var next = Fit("a", history);
        Check(next.Messages[0].Content == submitted && next.PromptTokens == 701,
            "changed the actual previous user request or counted a different template");
        Check(history[0].Content == original && next.Messages[1].Content == "PN-42" && next.Messages[2].Content == "现在哪里？只答地名。",
            "request instructions changed the stored text, answer or current prompt");
        Check(Fit("b", history).Messages[0].Content == original, "reused across sessions");
        Check(Fit("a", [history[0], history[1] with { Content = "PN-33" }]).Messages[0].Content == original,
            "reused after an edit");
        var small = Fit("a", history, 700);
        Check(small.Messages.Count == 3 && small.Messages[0].Content == original && small.PromptTokens == 680,
            "optional instructions displaced real history");
    }

    public static void GuidedHistory()
    {
        ChatMessage[] history = [
            new("user", "Our label is green with white letters."), new("assistant", "Understood."),
            new("user", "Correction: make it orange. Keep the white letters."), new("assistant", "OK."),
            new("user", "Make a list."), new("assistant", new string('x', 5400)),
            new("user", "It might rain tomorrow."), new("assistant", "Pack a raincoat.")];
        const string ask = "Use the revised plan. Which color is the background of the label? Answer with one lowercase word.";
        var formatted = ChatOutputContract.ForRequest(ask, true)!.PrepareRequest(ask);
        int Count(IReadOnlyList<ChatMessage> messages) => 12 + messages.Sum(m => m.Content.Length + 4);
        FittedPrompt Fit(int room, ChatMessage[] source, string question, string? prepared) =>
            ConversationContext.BuildAsync(source, question, new LiteralPromptTokens(Count),
                policy: new(room + 512, 256) { PreferRecentHistory = true },
                formattedRequest: prepared).GetAwaiter().GetResult();
        var original = Fit(3600, history, ask, null);
        var sent = Fit(3600, history, ask, formatted);
        Check(sent.Messages.SkipLast(1).SequenceEqual(original.Messages.SkipLast(1)) &&
            sent.Messages.Contains(history[0]) && sent.Messages.Contains(history[2]) &&
            sent.Messages[^2] == history[^1] && !sent.Messages.Contains(history[5]),
            "a format hint hid the changed plan or displaced a recent exchange");
        Check(sent.Messages[^1].Content == formatted && formatted != ask && sent.PromptTokens == Count(sent.Messages),
            "sent an unmeasured format hint or lost it despite sufficient space");
        foreach (var source in new[] { history, history[..4] })
        {
            var limit = Fit(3600, source, ask, formatted).PromptTokens;
            var exact = Fit(limit, source, ask, formatted);
            var tight = Fit(limit - 1, source, ask, formatted);
            Check(exact.PromptTokens == limit && exact.Messages[^1].Content == formatted &&
                tight.Messages[^1].Content == ask && tight.PromptTokens == Count(tight.Messages) &&
                tight.Messages.SkipLast(1).SequenceEqual(exact.Messages.SkipLast(1)),
                "a one-token overflow dropped evidence instead of optional guidance");
        }
        ChatMessage[] venue = [new("user", "周三去东湖。"), new("assistant", "好。"),
            new("user", "地点改到白杏园，日期不变。"), new("assistant", "行。"), .. history[4..]];
        const string where = "按最后确认的来，现在哪里？只答地名。";
        var request = ChatOutputContract.ForRequest(where, true)!.PrepareRequest(where);
        var cached = new SingleValuePrefix("a", venue, [.. venue[..^1]]);
        var fit = cached.FitAsync("a", venue, where, new LiteralPromptTokens(Count),
            new() { PreferRecentHistory = true }, default, request).GetAwaiter().GetResult();
        Check(request != where && fit.Messages[^1].Content == request && fit.Messages.Contains(venue[2]) &&
            !fit.Messages.Contains(venue[5]) && fit.PromptTokens == Count(fit.Messages),
            "a cache miss ignored the original question or restored an oversized prefix");
        using var cancel = new CancellationTokenSource();
        try
        {
            ConversationContext.BuildAsync(history, ask, new LiteralPromptTokens(ms => {
                if (ms.SequenceEqual(sent.Messages)) cancel.Cancel();
                return Count(ms);
            }), policy: new() { PreferRecentHistory = true }, cancellationToken: cancel.Token,
                formattedRequest: formatted).GetAwaiter().GetResult();
            throw new InvalidOperationException("cancel during final recount did not abort");
        }
        catch (OperationCanceledException) when (cancel.IsCancellationRequested) { }
    }

    public static void FollowUp()
    {
        var history = History(5);
        FittedPrompt Fit(int window, int cap, int turnCost, bool prefer = true, int rounds = 40)
            => ConversationContext.BuildAsync(history, "What about the second one?",
                new LiteralPromptTokens(m => 32 + m.Count / 2 * turnCost),
                policy: new(window, cap, rounds) { PreferRecentHistory = prefer }).GetAwaiter().GetResult();
        var small = Fit(4096, 4096, 500);
        Check(small.Messages.Count == 7 && small.Messages[0] == history[4], "lost short follow-ups in a small window");
        Check(small.PromptTokens == 1532, "wrong count for preserved turns");
        var regular = Fit(8192, 4096, 500);
        Check(regular.Messages.Count == 11, "changed an in-budget conversation");
        var longReply = Fit(8192, 4096, 4050);
        Check(longReply.Messages.Count == 3 && longReply.Messages[1] == history[^1], "lost the latest full answer");
        var budget = ContextBudget.Plan(longReply.PromptTokens,8192,4096,true);
        Check(budget.AnswerTokens == 3700 && budget.MaxTokens + 4082 + 410 == 8192, "overflow after keeping last answer");
        Check(Fit(8192,4096,5702).Messages.Count == 3, "last exchange exactly fits");
        Check(Fit(8192,4096,5703).Messages.Count == 1, "not enough room to answer");
        Check(Fit(8192,4096,4050,false).Messages.Count == 1, "strict reservation was not respected");
        Check(Fit(8192,256,7500).Messages.Count == 1, "small configured reply budget was reduced");
        Check(Fit(4096,4096,100,true,1).Messages.Count == 3, "exceeded configured history limit");
        Check(history.Length == 10 && history[0].Content == "question 1", "edited stored conversation");
    }

    public static void FitPatterns()
    {
        // Also run this case alone to include first-use pattern initialization.
        // A synchronous counter excludes HTTP and generation from the allocation check.
        ChatMessage[] chat = [
            new("user","周二去甲馆。"),new("assistant","好。"),
            new("user","地点以新通知的乙馆为准。"),new("assistant","收到。"),
            new("user","请列清单。"),new("assistant",new string('x',4200)),
            new("user","天气呢？"),new("assistant","晴。")];
        var policy = new ContextWindowPolicy { PreferRecentHistory = true };
        var counter = new LiteralPromptTokens(m=>m.Sum(v=>v.Content.Length));
        FittedPrompt Fit(string q, ChatMessage[]? h = null) =>
            ConversationContext.BuildAsync(h ?? chat,q,counter,policy:policy).GetAwaiter().GetResult();
        var start = GC.GetAllocatedBytesForCurrentThread();
        var recalled = Fit("我把要去的地方改成哪里了？");
        var applied = Fit("按最后确认的来，只答星期和地点。");
        var allocated = GC.GetAllocatedBytesForCurrentThread() - start;
        Check(recalled.Messages[0] == chat[0] && recalled.Messages[5].Content.Contains("省略") &&
            applied.Messages.Skip(1).Take(4).SequenceEqual(chat.Take(4)), "lost a quoted change or definitive notice");
        // The original recall-only implementation allocated about 18 MB.
        // Avoid returning to 56 MB on first use in the 16 GB desktop client.
        Check(allocated < 24 * 1024 * 1024, $"excessive cold chat pattern allocations: {allocated} bytes");
        var repeated = string.Concat(Enumerable.Repeat("我把资料放在抽屉，以后再看", 8000));
        var unrelated = Fit(repeated+"？");
        Check(unrelated.Messages.Count==1 && unrelated.Messages[0].Content==repeated+"？",
            "a long non-match was mistaken for a correction");
        var changed = Fit("按新版来。", [new("user",repeated),..chat[1..]]);
        Check(changed.Messages.Count==3 && changed.Messages[0] == chat[^2],
            "an oversized user history bypassed the context limit");
    }

    public static void Recall()
    {
        // The camping list alone exceeds the input budget. Both locations came
        // from the user. Keep their order, even when the latest reply is about rain.
        var list = new string('x', 4100);
        ChatMessage[] chat = [
            new("user", "原计划在青石桥碰头。"), new("assistant", "好。"),
            new("user", "改一下，最后在银杏亭碰头。"), new("assistant", "知道了。"),
            new("user", "列一份露营清单。"), new("assistant", list),
            new("user", "明天可能有小雨。"), new("assistant", "记得带伞。")];
        const string ask = "我后来改成在哪里碰头了？只说地点。";
        var policy = new ContextWindowPolicy { PreferRecentHistory = true };
        int calls = 0;
        FittedPrompt Fit(string question, ContextWindowPolicy? custom = null, ChatMessage[]? history = null)
        {
            calls = 0;
            return ConversationContext.BuildAsync(history ?? chat, question,
                new LiteralPromptTokens(ms => { calls++; return ms.Sum(m => m.Content.Length); }),
                systemInstruction: "用中文", policy: custom ?? policy).GetAwaiter().GetResult();
        }
        var fit = Fit(ask);
        Check(fit.Messages.Select(m => m.Content).Where((_,i) => i % 2 == 1)
            .SequenceEqual(["原计划在青石桥碰头。","改一下，最后在银杏亭碰头。","列一份露营清单。","明天可能有小雨。",ask]),
            "lost my correction before the long reply");
        Check(fit.Messages[0].Content == "用中文" && fit.Messages[^2] == chat[^1] &&
            fit.Messages[6].Role == "assistant" && fit.Messages[6].Content.Contains("省略") &&
            chat[5].Content == list, "lost the prefix, final reply or unabridged stored history");
        Check(fit.PromptTokens == fit.Messages.Sum(m => m.Content.Length) && fit.PromptTokens <= 3686 &&
            calls == 2, "expected one exact recount of the compact request");
        var full = Fit(ask, policy with { ContextSize = 16384 });
        Check(calls == 1 && full.Messages.Skip(1).Take(8).SequenceEqual(chat), "changed an in-budget chat");
        void ExpectRecent(FittedPrompt result) => Check(result.Messages.Count == 4 &&
            result.Messages.Skip(1).Take(2).SequenceEqual(chat.TakeLast(2)), "unexpected history substitution");
        ExpectRecent(Fit(ask, policy with { PreferRecentHistory = false }));
        ExpectRecent(Fit(ask, policy with { MaxHistoryRounds = 1 }));
        ExpectRecent(Fit("换个话题。天空为什么是蓝的？"));
        ExpectRecent(Fit("请帮我写几条实用建议，如何在雨天出发？"));
        ExpectRecent(Fit("能帮我改成疑问句吗？"));
        ExpectRecent(Fit("Why did I get this error?"));
        ExpectRecent(Fit("先不要用我之前说的方案，能不能重新设计？"));
        ExpectRecent(Fit("我刚才说错了，改在南门，接着你刚才的回答往下讲好吗？"));
        ExpectRecent(Fit("我之前说过露营，你当时给了什么建议？"));
        ExpectRecent(Fit("翻译成英文：我后来改成在哪里碰头了？"));
        ExpectRecent(Fit(ask, history: [chat[0] with { Sources = new("上传", [new("x", 0, 1, false)]) }, ..chat[1..]]));
        ExpectRecent(Fit(ask, history: [..chat[..4], new("user", list), ..chat[5..]]));
        var many = History(50);
        many[0] = new("user", "我的读书卡代号是北斗松。");
        for (int i = 1; i < many.Length; i += 2) many[i] = new("assistant", new string('a', 100));
        foreach (var question in new[] { "我最开始说的读书卡代号是什么？", "我最早定下的名字是什么？",
            "你还记得我说过的代号吗？", "我后来把名字改成了什么？", "What did I say my card name was?",
            "What did I call the card? Don't guess." })
        {
            var result = Fit(question, policy with { MaxHistoryRounds = 50 }, many);
            Check(result.Messages[1] == many[0] && result.Messages[^2] == many[^1] && calls == 2,
                "lost the original user premise in a long conversation");
        }
        Check(!Fit(ask, history: many).Messages.Contains(many[0]), "read outside the user's history limit");
    }

    public static void ApplyCorrection()
    {
        // A large answer between a changed plan and a request to act on it
        // used to leave only the weather. Neither the date nor the venue can
        // be inferred from that last pair.
        ChatMessage[] chat = [
            new("user", "周三去青石桥。"), new("assistant", "好。"),
            new("user", "改一下，在银杏亭集合，日期不变。"), new("assistant", "明白。"),
            new("user", "列一份清单。"), new("assistant", new string('x', 4100)),
            new("user", "明天有小雨。"), new("assistant", "记得带伞。")];
        const string ask = "那就按刚才改的来，写出集合日期和地点。";
        var policy = new ContextWindowPolicy { PreferRecentHistory = true };
        var fit = ConversationContext.BuildAsync(chat, ask,
            new LiteralPromptTokens(ms => ms.Sum(m => m.Content.Length)),
            systemInstruction: "请用中文", policy: policy).GetAwaiter().GetResult();
        var sent = fit.Messages;
        Check(sent.Contains(chat[2]) && sent.Contains(chat[0]), "lost the revised venue or unchanged date");
        Check(sent[0].Content == "请用中文" && sent[^1].Content == ask &&
            sent[^3] == chat[^2] && sent[^2] == chat[^1], "lost the actual question, prefix or latest reply");
        Check(fit.PromptTokens == sent.Sum(m => m.Content.Length) && fit.PromptTokens <= 3686 &&
            chat[5].Content.Length == 4100, "used an uncounted prompt or changed the transcript");

        // The same five facts must survive ordinary continuation and an explicit rewrite.
        var scenes=new List<ChatMessage> {
            new("user","《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用一枚白瓷纽扣开闸。警报是三短一长，闸门一开城里所有钟会倒走一分钟。"),
            new("assistant","好，我记下守闸人的设定。"),
            new("user","改一下，守闸人现在用青铜顶针开闸，白瓷纽扣这个方案废弃。其他设定全部保留。"),
            new("assistant","好，按这次改动写。") };
        for (var i=0; i<38; i++)
        {
            scenes.Add(new("user", $"写港口场景第{i+1}段。"));
            scenes.Add(new("assistant",new string('甲',142)));
        }
        FittedPrompt Story(string q, IReadOnlyList<ChatMessage>? history=null, int rounds=50)
            => ConversationContext.BuildAsync(history ?? scenes, q,
                new LiteralPromptTokens(ms=>ms.Sum(m=>m.Content.Length)),
                policy:policy with {MaxHistoryRounds=rounds}).GetAwaiter().GetResult();
        foreach (var q in new[]{"接着写开闸这场戏。用一段120字左右的小说正文自然写出守闸人的全名、哪侧耳朵听不见、警报的长短顺序、她拿什么开闸和开闸后城里的钟怎样变化。只给正文。",
                "按我改后的设定，改写开闸这一段，只给正文。","接着写开闸这场戏。","按我改后的设定，接着写开闸这一段，只给正文。"})
        {
            var result=Story(q);
            Check(result.Messages.Contains(scenes[0]) && result.Messages.Contains(scenes[2])
                && result.Messages[^2]==scenes[^1] && result.Messages[^1].Content==q
                && result.PromptTokens==result.Messages.Sum(m=>m.Content.Length) && result.PromptTokens<=3686,
                "missing story facts after clipping: "+q);
        }
        foreach (var q in new[]{"不要接着写开闸。","请翻译“接着写开闸这场戏”。","接着写《另一部》的开闸情节。",
            "换个话题，接着写开闸这场戏。","接着写送货的通知。","改写下面的通知。","‘接着写开闸’是什么意思？"})
            Check(!Story(q).Messages.Contains(scenes[0]),"story crossed a task boundary: "+q);
        const string resume="接着写开闸这场戏。";
        Check(!Story(resume,rounds:5).Messages.Contains(scenes[0]) &&
            !Story(resume,[..scenes.Take(4),new("user","换个话题，写新故事。"),new("assistant","好。"),..scenes.Skip(4)]).Messages.Contains(scenes[0]) &&
            !Story(resume,[scenes[0] with { Sources=new("摘录",[]) },..scenes.Skip(1)]).Messages.Contains(scenes[0]),
            "resurrected a different story, excluded history or an attachment");
        ChatMessage[] second = [new("user","人物设定：报时员田沐，穿灰衣，靠木笛报时。"),new("assistant","好。"),
            new("user","更正，换成铜铃报时，其他不变。"),new("assistant","明白。"),..scenes.Skip(4)];
        var otherStory=Story("续写报时的场面。",second).Messages;
        Check(otherStory.Contains(second[0]) && otherStory.Contains(second[2]),"second story lost its correction");
    }

    public static void CarryChain()
    {
        // The decision is a pointer into a prior answer. It is still needed
        // when a follow-up changes just the quantity, not the chosen option.
        ChatMessage[] chat = [
            new("user","包装有几种选项？"), new("assistant","甲每盒 6 个，乙每盒 8 个。"),
            new("user","先选甲。"), new("assistant","收到。"),
            new("user","更正，最后换成乙。"), new("assistant","好的。"),
            new("user","列一下周末安排。"), new("assistant",new string('x',4200)),
            new("user","周六可能有雨。"), new("assistant","记得带伞。"),
            new("user","按刚才改的来，装两盒一共几个？"), new("assistant","16"),
            new("user","那三盒呢？"), new("assistant","24")];
        var fit = ConversationContext.BuildAsync(chat, "那五盒呢？只答数字。",
            new LiteralPromptTokens(ms => ms.Sum(m => m.Content.Length)),
            policy: new ContextWindowPolicy { PreferRecentHistory = true }).GetAwaiter().GetResult();
        var sent = fit.Messages;
        Check(sent.Contains(chat[4]) && sent.Contains(chat[1]) && sent.SkipLast(1).TakeLast(4).SequenceEqual(chat[^4..]),
            "a short follow-up lost the chosen option, its meaning or the preceding calculation");
        Check(!sent.Contains(chat[7]) && fit.PromptTokens == sent.Sum(m => m.Content.Length),
            "unrelated large reply displaced the active decision");
    }

    public static void CarryBoundaries()
    {
        ChatMessage[] chat = [
            new("user","最初预约周一去西馆。"), new("assistant","好。"),
            new("user","周二改成东馆。"), new("assistant","还可考虑北馆。"),
            new("user","不对，还是西馆，周二不变。"), new("assistant","明白。"),
            new("user","写一篇长报告。"), new("assistant",new string('z',4300)),
            new("user","今天天气如何？"), new("assistant","晴。")];
        const string ask = "还是按最新改的来，只写预约时间和地点。";
        var policy = new ContextWindowPolicy { PreferRecentHistory = true };
        FittedPrompt Fit(string q, ChatMessage[]? h = null, ContextWindowPolicy? p = null, string? system = null)
            => ConversationContext.BuildAsync(h ?? chat, q,
                new LiteralPromptTokens(ms => ms.Sum(m => m.Content.Length)), systemInstruction:system,
                policy:p ?? policy).GetAwaiter().GetResult();
        var focused = Fit(ask);
        var sent = focused.Messages;
        Check(sent[0].Role == "system" && sent[0].Content.Contains("更正") && !sent[0].Content.Contains("西馆") &&
            sent.Skip(1).Take(6).SequenceEqual(chat.Take(6)) && sent[^1].Content == ask,
            "missing decision guidance or promoted a value into the instruction");
        Check(focused.PromptTokens == sent.Sum(m => m.Content.Length) &&
            chat[7].Content.Length == 4300, "did not count the guidance or mutated original messages");
        var custom = Fit(ask, system:"只用一行回答。").Messages;
        Check(custom[0].Content == "只用一行回答。" && custom.Skip(1).SequenceEqual(sent.Skip(1)),
            "overrode the selected system instruction");
        var english = Fit("Use the revised plan. What day should I book?", [
            new("user","Plan for Friday."),new("assistant","Got it."),
            new("user","Correction, make it Monday."),new("assistant","OK."),..chat[6..]]).Messages;
        Check(english[0].Role == "system" && english[0].Content.Contains("correction") &&
            english[3].Content.Contains("Monday"), "English follow-up lost its correction");
        foreach (var other in new[] {
            "别按最新改的来，重新安排。", "我不想按最新改的来。", "把“按最新改的来”翻译成英文。",
            "你上次建议的地点，按最新改的来了吗？", "不要按最新改的来。", "那五个呢？",
            "Do not use the revised plan.", "Don't follow the updated plan.", "What about four?" })
            Check(Fit(other).Messages.SkipLast(1).SequenceEqual(chat.TakeLast(2)), "wrongly applied a decision: "+other);
        Check(Fit(ask,p:policy with { MaxHistoryRounds = 2 }).Messages.Count == 3 &&
            Fit(ask,p:policy with { PreferRecentHistory = false }).Messages.Count == 3 &&
            Fit(ask,p:policy with { ContextSize = 16384 }).Messages.SkipLast(1).SequenceEqual(chat),
            "bypassed history limits or changed an in-budget or non-chat request");
        Check(Fit(ask, [chat[0] with { Sources = new("摘录", [new("a",0,1,false)]) },..chat[1..]]).Messages.Count == 3 &&
            Fit(ask, [new("user","<attached_file id='a'>"),..chat[1..]]).Messages.Count == 3 &&
            Fit(ask, [new("user","按原方案。"),new("assistant","更正，周二。"),..chat[6..]]).Messages.Count == 3,
            "treated a quote, attachment or assistant statement as a user decision");
        foreach (var sample in new[] { "文中说“更正，去北馆”。", "请翻译：改成下周见。", "What does \"make it Friday\" mean?" })
            Check(Fit(ask,[new("user",sample),new("assistant","OK"),..chat[6..]]).Messages.Count == 3,
                "a quoted or translated change was treated as a live correction: "+sample);
        var named = Fit(ask,[chat[0],chat[1],new("user","馆名改成“文化馆”，其他不变。"),chat[3],..chat[6..]]);
        Check(named.Messages[0].Role == "system" && named.Messages[3].Content.Contains("“文化馆”"),
            "a quoted name in a real correction was lost");
        ChatMessage[] separated = [
            new("user", "周三出发，住两天，带帐篷。"), new("assistant", "好。"),
            new("user", "先列交通方案。"), new("assistant", "可以坐火车。"),
            new("user", "地点改成银杏亭。"), new("assistant", "明白。"),
            new("user", "写一篇长报告。"), new("assistant", new string('z', 4300)),
            new("user", "今天天气如何？"), new("assistant", "晴。")];
        var separatedFit = Fit("按最后确认的来，只写日期、天数、装备和地点。", separated);
        Check(separatedFit.Messages.Contains(separated[0]) && separatedFit.Messages.Contains(separated[4]) &&
            separatedFit.Messages[^1].Content.Contains("日期、天数、装备和地点"),
            "a later correction dropped earlier unchanged user conditions");
        ChatMessage[] switched = [
            new("user", "小说标题改成夜雨。"), new("assistant", "很不错。"),
            new("user", "换个话题，周三出发，住两天，带帐篷。"), new("assistant", "好。"),
            new("user", "地点改成银杏亭。"), new("assistant", "明白。"),
            new("user", "写一篇长报告。"), new("assistant", new string('z', 4300)),
            new("user", "今天天气如何？"), new("assistant", "晴。")];
        var switchedFit = Fit("按最后确认的来，只写日期、天数、装备和地点。", switched);
        Check(!switchedFit.Messages.Contains(switched[0]) && switchedFit.Messages.Contains(switched[2]) &&
            switchedFit.Messages.Contains(switched[4]) && switchedFit.Messages[^1].Content.Contains("日期、天数、装备和地点"),
            "an unrelated topic before a switch displaced the active conditions or correction");
        Check(Fit("那三天呢？", [..chat,new("user",ask),new("assistant","周二西馆。"),
            new("user","换个话题，游泳练几天？"),new("assistant","两天。")]).Messages[0] == chat[^2],
            "reused a correction through an intervening change of subject");
        Check(Fit(ask,[..chat[..5],new("assistant",new string('y',4500)),..chat[6..]]).Messages.Count==3,
            "an oversized selection displaced the most recent turn");
    }

    public static void CarryReversal()
    {
        ChatMessage[] chat = [
            new("user","周五出发，先买红色的。"), new("assistant","好。"),
            new("user","颜色改成蓝色。"), new("assistant","行。"),
            new("user","想了想，还是用绿色吧。"), new("assistant","明白。"),
            new("user","把清单写出来。"), new("assistant",new string('x',5000)),
            new("user","今天什么天气？"), new("assistant","晴。")];
        IReadOnlyList<ChatMessage> Sent(string q)
            => ConversationContext.BuildAsync(chat, q, new LiteralPromptTokens(m=>m.Sum(v=>v.Content.Length)),
                policy:new ContextWindowPolicy { PreferRecentHistory = true }).GetAwaiter().GetResult().Messages;
        foreach (var q in new[] {"按新版来。只答颜色。", "那就照新的来，颜色写哪个？", "按最后确认的结果，只写颜色。"})
            Check(Sent(q).Skip(1).Take(6).SequenceEqual(chat.Take(6)), "lost a later reversal or unchanged detail: " + q);
        foreach (var q in new[] {"按最后确认的来，只答星期和颜色，保留“周”字。", "请用「/」隔开，按新版来。",
            "按新版来，不要解释。", "Use the revised plan. Put a \"/\" in between." })
            Check(Sent(q).Skip(1).Take(6).SequenceEqual(chat.Take(6)), "formatting hid a decision request: "+q);
        foreach (var q in new[] {"“按新版来”这句话怎么理解？", "我想知道按新版来的反义词。", "请别再按新版来。",
            "有人写了“按新版来”，这合适吗？", "「按新版来」合适吗？", "Does \"use the revised plan\" sound clear?",
            "不需要按新版来，重新选。", "请勿按最后确认的来。", "先取消按新版来的要求。"})
            Check(Sent(q).SkipLast(1).SequenceEqual(chat[^2..]), "confused a cancellation or quote with an instruction: "+q);
    }

    public static void NaturalSwitch()
    {
        var history = History(50);
        var policy = new ContextWindowPolicy(8192,4096,50) { PreferRecentHistory = true };
        FittedPrompt Fit(string q, ContextWindowPolicy? p = null)
            => ConversationContext.BuildAsync(history,q,new LiteralPromptTokens(ms=>32+(ms.Count-2)/2*110),
                systemInstruction:"简洁",policy:p ?? policy).GetAwaiter().GetResult();
        foreach (var q in new[] {"换个话题，水变成固体叫什么？", "另一个问题。苹果树会开花吗？", "New topic: what is snow?"})
        {
            var sent=Fit(q).Messages;
            Check(sent.Count == 4 && sent[0].Content == "简洁" && sent.Skip(1).Take(2).SequenceEqual(history.TakeLast(2))
                && sent[^1].Content == q, "explicit topic switch still loaded unrelated history");
        }
        foreach (var q in new[] {"换个话题，之前那个地点天气如何？","换个话题，照原来的配色画海报。","换个话题，你上面列了哪几种？",
            "这里的“换个话题”是什么意思？","换个话题，翻译我第一句。","New topic: use the earlier list."})
            Check(Fit(q).Messages.Count == 68, "ambiguous switch discarded the recent context: "+q);
        Check(Fit("换个话题，水变成固体叫什么？",policy with { ContextSize = 16384 }).Messages.Count == 102,
            "in-budget topic changed the request");
    }

    public static void CountText()
    {
        // A chat server can count the templated input in one response. Keep
        // the template-specific arguments and the strict old route for older servers.
        const string path = "/v1/chat/completions/input_tokens";
        var options = new ChatGenerationOptions("local", .1, 4096, true, TimeSpan.FromMinutes(1),
            EnableThinking: true, ReasoningEffort: "low");
        ChatMessage[] messages = [new("system", "简短"), new("user", "之前"), new("assistant", "答复"),
            new("user", "那下一页呢？") { TurnId = "not-for-the-wire" }];
        var handler = new RoutedJsonHandler();
        handler.Map("POST", path, """{"input_tokens":135}""");
        handler.Map("POST", "/apply-template", """{"prompt":"template text"}""");
        handler.Map("POST", "/tokenize", """{"tokens":[10,11,12]}""");
        using var client = new QwenChatClient(new Uri("http://127.0.0.1:9/v1/chat/completions"), new HttpClient(handler));
        var counter = client.ForTemplate(options);
        Check(counter.CountAsync(messages).GetAwaiter().GetResult() == 135 && handler.Paths.SequenceEqual([path]),
            "transferred rendered prompt and token array despite direct server count");
        using var sent = System.Text.Json.JsonDocument.Parse(handler.Bodies.Single());
        var body = sent.RootElement;
        Check(body.GetProperty("messages")[3].GetProperty("content").GetString() == "那下一页呢？" &&
            body.GetProperty("chat_template_kwargs").GetProperty("reasoning_effort").GetString() == "low" &&
            body.GetProperty("chat_template_kwargs").GetProperty("enable_thinking").GetBoolean() &&
            !handler.Bodies[0].Contains("not-for-the-wire"), "different template, text or private metadata");
        handler.Paths.Clear();
        handler.Map("POST", path, """{"input_tokens":0}""");
        var legacy = client.ForTemplate(options);
        Check(legacy.CountAsync(messages).GetAwaiter().GetResult() == 3 &&
            legacy.CountAsync(messages[1..]).GetAwaiter().GetResult() == 3 &&
            handler.Paths.SequenceEqual([path, "/apply-template", "/tokenize", "/apply-template", "/tokenize"]),
            "invalid or unavailable count must fall back without retrying for every suffix");
    }

    public static void FitLarge()
    {
        var policy = new ContextWindowPolicy(8192,4096,50) { PreferRecentHistory = true };
        int calls = 0;
        var history = History(50);
        var fit = ConversationContext.BuildAsync(history, "last one?", new LiteralPromptTokens(ms => {
            calls++;
            return 32 + 110 * (ms.Count / 2);
        }), policy: policy).GetAwaiter().GetResult();
        // 33 pairs cost 3662 and the next would cost 3772, over the 3686 budget.
        Check(fit.PromptTokens == 3662 && fit.Messages.SkipLast(1).SequenceEqual(history[34..]),
            "skipped a fitting turn or counted only approximately");
        Check(calls <= 3, $"uniform 50-turn history still needs {calls} full template passes");

        // Cost estimates are deliberately misleading. Compare every possible
        // cut to a linear scan, including the special allowance for the last pair.
        foreach (var position in new[] {0, 17, 49})
        foreach (var fixedCost in new[] {1, 59, 2500, 3600, 4300, 5800})
        foreach (var largeCost in new[] {0, 700, 3700, 6200})
        {
            var expensive = history[2*position];
            int Cost(IEnumerable<ChatMessage> ms) => fixedCost + ms.Count()*47 + (ms.Contains(expensive) ? largeCost : 0);
            calls = 0;
            var actual = ConversationContext.BuildAsync(history, "new", new LiteralPromptTokens(ms => {
                calls++; return Cost(ms);
            }), systemInstruction:"language", policy:policy).GetAwaiter().GetResult();
            int skip = 0;
            List<ChatMessage> expected = [new("system","language"), .. history, new("user","new")];
            while (skip < 50 && Cost(expected) > (skip == 49 ? 5734 : 3686)) {
                expected.RemoveRange(1,2); skip++;
            }
            Check(actual.Messages.SequenceEqual(expected) && actual.PromptTokens == Cost(expected) && calls <= 9,
                $"incorrect cut or excessive probes for an irregular history: {position}/{fixedCost}/{largeCost}");
        }
    }

    public static void ManyRounds()
    {
        // Exhaustively compare each possible cut to a sequential whole-turn trim.
        foreach (int rounds in new[] { 0, 1, 2, 3, 8, 17, 40, 99, 100 })
        foreach (bool prefill in new[] { false, true })
        {
            if (prefill && rounds == 0) continue;
            var history = History(rounds);
            var costs = history.Select((m,i) => (m,i)).ToDictionary(v => v.m.Content, v => 1 + v.i*v.i%247);
            int Cost(ChatMessage m) => costs.GetValueOrDefault(m.Content, 10);
            for (int keep = prefill ? 1 : 0; keep <= rounds; keep++)
            {
                int expected = history.TakeLast(keep*2).Sum(Cost) + (prefill ? 10 : 30);
                int window = 65536;
                var policy = new ContextWindowPolicy(window, window - ContextBudget.SafetyMargin(window) - expected, 100);
                int calls = 0;
                var counter = new LiteralPromptTokens(m => { calls++; return m.Sum(Cost); });
                var fit = prefill
                    ? AssistantContinuation.BuildPrefillAsync(history,counter,policy,systemInstruction:"instruction")
                        .GetAwaiter().GetResult()
                    : ConversationContext.BuildAsync(history,"new turn",counter,"memory","instruction",policy)
                        .GetAwaiter().GetResult();
                Check(fit.PromptTokens == expected && fit.Messages.Sum(Cost)==expected, "uncounted suffix");
                Check(fit.Messages[0].Content == "instruction" && (prefill || fit.Messages[1].Content.Contains("memory")),
                    "missing protected message");
                Check(fit.Messages.Skip(prefill?1:2).Take(keep*2).SequenceEqual(history.TakeLast(keep*2)), "wrong cut");
                Check(fit.Messages[^1].Content == (prefill?history[^1].Content:"new turn"), "wrong final message");
                Check(calls <= 15 && (rounds != keep || calls == 1) && (rounds - keep != 1 || calls==2),
                    $"excessive counting ({calls} calls for {rounds} -> {keep})");
            }
        }
    }

    public static void CancelFit()
    {
        using var stop = new CancellationTokenSource();
        int calls = 0;
        var counter = new LiteralPromptTokens(_ => { calls++; stop.Cancel(); return 10000; });
        try
        {
            ConversationContext.BuildAsync(History(40), "next", counter, cancellationToken:stop.Token)
                .GetAwaiter().GetResult();
            throw new InvalidOperationException("cancelled count returned a request");
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested)
        {
            Check(calls == 1, "counted history after cancellation");
        }
    }
}
