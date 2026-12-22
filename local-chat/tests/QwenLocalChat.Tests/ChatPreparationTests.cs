using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatPreparationTests
{
    static void Check(bool ok, string why)
    {
        if (!ok) throw new Exception(why);
    }

    public static void Run()
    {
        static string? Direct(string json)
        {
            using var doc = JsonDocument.Parse(json);
            return MemosStdioClient.ReadChatRecall(doc.RootElement).Literal;
        }
        Check(Direct("""{"context":"Word","hits":[{"refId":"ref","refKind":"trace","snippet":"默认发 Word 文件。"}],"literal":{"source":"ref","value":"Word"}}""") == "Word", "single literal from its matching trace");
        foreach (var json in new[] {
            """{"context":"历史资料说 Word"}""",
            """{"context":"ok","hits":[],"literal":{"source":"ref","value":"Word"}}""",
            """{"context":"ok","hits":[{"refId":"other","refKind":"trace","snippet":"Word"}],"literal":{"source":"ref","value":"Word"}}""",
            """{"context":"ok","hits":[{"refId":"ref","refKind":"trace","snippet":"Word"}],"literal":{"source":"ref","value":"PDF"}}""",
            """{"context":"ok","hits":[{"refId":"ref","refKind":"trace","snippet":"<b>Word</b>"}],"literal":{"source":"ref","value":"<b>Word</b>"}}"""
        }) Check(Direct(json) is null, "invalid claim must use regular generation");
        using (var unknown = JsonDocument.Parse("""{"context":"","hits":[],"no_subject_evidence":true}"""))
        {
            string? Missing(string q) => MemosStdioClient.ReadChatRecall(unknown.RootElement, q).Literal;
            Check(Missing("湖畔项目平时的月报交什么格式？没有依据就只写不清楚。") == "不清楚", "explicit fallback comes from the current user");
            Check(Missing("飞檐项目周报用什么文件？没有资料就只写不清楚。") == "不清楚", "a lack of supporting material is an explicit fallback");
            Check(Missing("松帆项目默认文件格式是什么？没记录请只答不知道。") == "不知道", "alternative wording");
            foreach (var q in new[] { "湖畔项目的周报呢？", "如果没有依据就只写不清楚。", "湖畔项目用什么格式？没有依据就只写 PDF。", "请翻译下面这句。湖畔项目用什么格式？没有依据就只写不清楚。" })
                Check(Missing(q) is null, "no implicit fallback or embedded command");
        }
        var image = new RecentChatImage();
        var pixels = new byte[] { 1, 2 };
        var stamp = image.Version;
        image.Remember(stamp, "a", "1", "sample.png", pixels);
        foreach (var text in new[] { "那右下角呢？", "上一张图左上角写的什么？", "图中还有什么文字？", "那上面那个按钮呢", "What about the bottom right?" })
            Check(image.Find("a", "1", text)?.ImageBytes == pixels, text);
        foreach (var text in new[] { "那第二个呢？", "右下角这个词怎么翻译", "别看图，右下角呢？", "图中有多少字这句话怎么翻译", "如果我问“那右下角呢”会怎么样", "不用看图，只根据文字回答", "新的图片中有几个人", "What does 'bottom right' mean?", "图中这句话是什么意思？不要再用图片", "我说的是地图中的位置", "上面的结论对吗？", "上面那段话怎么改？", "图中不用找了，换个话题。"  })
            Check(image.Find("a", "1", text) is null, text);
        Check(image.Find("b","1","那右下角呢") is null && image.Find("a","2","那右下角呢") is null, "session/turn mismatch");
        var photo = image.Find("a", "1", "那右下角呢")!;
        var original = new ChatTurnInput("那右下角呢", [photo]);
        var body = original.Build(out var sources);
        Check(sources?.ImageNames?.Single()=="sample.png" && !JsonSerializer.Serialize(sources).Contains("AQI=")
            && ChatTurnInput.Restore("", new ChatMessage("user", body) { Sources=sources }).Missing, "history and edits must not retain pixels");
        image.Clear();
        image.Remember(stamp, "a", "1", "sample.png", pixels);
        Check(image.Find("a","1","那右下角呢") is null, "must not resurrect after switch");

        var profile = new TextModelProfile("custom","Local","llama.cpp",new ModelServiceConfig { ModelAlias="custom" });
        var card = new TextModelSettingsCard { AutoReasoning=true };
        static bool? Read(string props) { using var doc=JsonDocument.Parse(props); return ChatThinkingPolicy.ReadAutoReasoning(doc.RootElement); }
        var supported=Read("""{"chat_template_caps":{"supports_reasoning_effort":true,"reasoning_effort_levels":["low","high"]},"chat_template":"{% if enable_thinking %}...{% endif %}"}""");
        Check(supported==true && ChatThinkingPolicy.Decide(profile,card,"请逐步计算 17 乘以 32",supported)=="low", "verified custom template");
        Check(ChatThinkingPolicy.Decide(profile,card with {AutoReasoning=false},"请逐步计算",supported) is null, "manual opt out");
        Check(Read("{}") is null && Read("""{"chat_template_caps":{}}""") is null, "old server");
        Check(Read("""{"chat_template_caps":{"supports_reasoning_effort":true,"reasoning_effort_levels":["high"]},"chat_template":"enable_thinking"}""")==false
           && Read("""{"chat_template_caps":{"supports_reasoning_effort":true,"reasoning_effort_levels":["low"]}}""")==false, "insufficient template");
        var known = profile with { Service=profile.Service with { ModelAlias="qwen4" } };
        Check(ChatThinkingPolicy.Decide(known,card,"请逐步计算",false) is null, "live incompatibility wins");
        Check(ChatThinkingPolicy.Decide(known,card,"仅把最后一个“松原”换成“松本”，其余文字、标点和换行均保持不变。只输出改完的两行。\n松原松原")=="low", "positional editing");
        Check(ChatThinkingPolicy.Decide(known,card,"只将第二处“秋季”改为“春季”，其他不变。")=="low", "second occurrence");
        foreach(var text in new[] {"不要思考，只把最后一个“松原”换成“松本”", "翻译这句话：只把最后一个“甲”换成“乙”", "把会议时间改为周五", "“只改最后一个字”是什么意思？"})
            Check(ChatThinkingPolicy.Decide(known,card,text)=="off", text);
        foreach (var query in new[] { "只输出应退金额数字。", "只写应找回的金额数字，不要解释。", "只答应找回的金额数字。", "只给数字。" })
        {
            var format = ChatOutputContract.Parse(query);
            Check(format is not null && format.Normalize("47.50。") == "47.50" && format.Violation("共47.50") is not null, query);
        }
        var width=ChatOutputContract.Parse("只返回五位数字。")!;
        Check(width.Violation("-1234") is not null && width.Violation("12.34") is not null && width.Violation("01234") is null, "fixed width requires digits");
        Check(ChatOutputContract.Parse("只用一句话概括，不加解释。")?.Violation("好。再见。") is not null, "one sentence");
        Check(ChatOutputContract.Parse("只用一句话概括，不加解释。")?.Violation("好。") is null, "one sentence valid");
        Check(ChatOutputContract.Parse("文档写着‘只给数字’，这是什么意思？") is null, "reported numeric command");
        Check(ChatOutputContract.Parse("别只写数字，要写过程。") is null, "negative");
        Check(ChatOutputContract.NormalizeLiteral("只给数字。","-23.40。")=="-23.40"
            && ChatOutputContract.NormalizeLiteral("只给数字。","有23个。")=="有23个。"
            && ChatOutputContract.NormalizeLiteral("说明这句话。","23。")=="23。", "model independent number formatting");
        foreach (var q in new[] {
            "甲订18件，每件25元。已付100元订金。改成14件。请只输出“甲余款数值|收货状态”。",
            "买三个杯子，每个36元，其中只有一个杯子减8元，付了120元。只答应找回的金额数字。",
            "买两张票，每张60元，其中一张改为30元。付过150元。只输出应退金额数字。",
            "外套标价135元，买2件。第二件改为半价，已付250元。只输出应找回的金额数字。"})
            Check(ChatThinkingPolicy.Decide(known,card,q)=="low",q);
        foreach (var q in new[] {
            "我买了三个杯子，每个36元，付了120元。只翻译成英文：还应找回多少钱？",
            "我买了三个杯子，每个36元，付了120元。直接回答应找回多少元。",
            "每件20元买了5件，已付100元。不要计算，只抄录余款数值。",
            "付了40元和80元。帮我写一段催余款的短信。"})
            Check(ChatThinkingPolicy.Decide(known,card,q)=="off",q);
        var pending="我提交了购票申请，还没出票。请替我写一句回复。";
        Check(ChatOutputContract.Parse(pending)!.PrepareRequest(pending).Contains("保留我做过的事和还没发生的事"),"pending work not protected");
        var normal="请替我写一句鼓励朋友的话。";
        Check(!ChatOutputContract.Parse(normal)!.PrepareRequest(normal).Contains("还没发生"),"routine writing should stay unchanged");
        const string explain="用两句大白话解释“截止”和“截至”，各举一个短例子。";
        var pair=ChatOutputContract.Parse(explain);
        Check(pair is not null && pair.Violation("只写了一句。") is not null
            && pair.Violation("截止指结束。截止日期是明天。截至指到某一时间为止。") is not null
            && pair.Violation("明天报名截止。截至今天有三人报名。") is null,"plain language two-sentence explanation");
        Check(ChatOutputContract.Parse("用两句话解释为什么风会吹。")?.Violation("第一句。") is not null, "two sentences recognized");
        Check(ChatOutputContract.Parse("有人用两句话解释这个词，我还是不懂。") is null
            && ChatOutputContract.Parse("不用两句话解释，请展开讲。") is null, "not a whole-answer instruction");
        Check(ChatOutputContract.Parse("只答数字。")!.Normalize("**12**")=="12"
            && ChatOutputContract.Parse("只答数字。")!.Normalize("**12和15**")=="**12和15**", "only unwrap a single number");
        Check(ChatOutputContract.NormalizeLiteral("状态用“待复核”。只输出该状态。","**待复核**")=="待复核"
            && ChatOutputContract.NormalizeLiteral("标签用“入库”。只写标签。","**入库**")=="入库"
            && ChatOutputContract.NormalizeLiteral("状态用“待复核”。不要只输出该状态。","**待复核**")=="**待复核**"
            && ChatOutputContract.NormalizeLiteral("状态用“待复核”。只输出该状态。","**已通过**")=="**已通过**", "declared literal only");
        Overlap().GetAwaiter().GetResult();
    }

    private static async Task Overlap()
    {
        var model = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var recall = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        bool started=false;
        var task=ChatPreparation.RunAsync(_=>model.Task, token=>{started=true;return recall.Task.WaitAsync(token);},default);
        Check(started && !task.IsCompleted, "recall must begin while model is starting");
        recall.SetResult("one");
        Check(!task.IsCompleted,"memory cannot bypass model availability");
        model.SetResult();
        Check((await task).Context=="one","recall lost");
        var failed=await ChatPreparation.RunAsync(_=>Task.CompletedTask,_=>Task.FromException<string>(new IOException("offline")),default);
        Check(failed.Error is IOException && failed.Context is null,"recall failure blocks chat");
        var cancelled=false;
        async Task<string> Hold(CancellationToken token)
        {
            try { await Task.Delay(Timeout.Infinite, token); return ""; }
            finally { cancelled=true; }
        }
        var gate=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var aborted=ChatPreparation.RunAsync(_=>gate.Task,Hold,default);
        gate.SetException(new IOException("model"));
        try { await aborted; throw new Exception("model failure lost"); } catch(IOException e) when(e.Message=="model") {}
        Check(cancelled, "orphaned recall");
        using var stop=new CancellationTokenSource();
        var pending=ChatPreparation.RunAsync(_=>Task.CompletedTask,Hold,stop.Token);
        stop.Cancel();
        try { await pending; throw new Exception("user cancellation lost"); } catch(OperationCanceledException) {}
    }
}
