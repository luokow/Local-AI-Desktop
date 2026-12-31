using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatTurnTests
{
    public static void RequestMode()
    {
        var original = ChatGenerationOptions.FromSettings(LocalChatSettings.SafeDefaults,
            "local", 2048, enableThinking: true, thinkingTokens: 512);
        // Deserializing a requested low-effort turn must survive both HTTP request paths.
        var json = JsonSerializer.SerializeToNode(original)!;
        json["ReasoningEffort"] = "low";
        var low = json.Deserialize<ChatGenerationOptions>()!;
        foreach (var streaming in new[] { true, false })
        {
            var body = JsonSerializer.SerializeToElement((low with { Stream = streaming }).ToRequestBody([]));
            var template = body.GetProperty("chat_template_kwargs");
            Check(template.GetProperty("enable_thinking").GetBoolean() &&
                  template.TryGetProperty("reasoning_effort", out var effort) && effort.GetString() == "low",
                  "low needs both template overrides on a reasoning-off server");
            Check(!body.TryGetProperty("reasoning_effort", out _), "top-level effort conflicts with server defaults");
            Check(body.GetProperty("reasoning_budget_tokens").GetInt32() == 512, "preserve the context budget");
        }

        var manual = JsonSerializer.SerializeToElement(original.ToRequestBody([]));
        Check(!manual.GetProperty("chat_template_kwargs").TryGetProperty("reasoning_effort", out _),
            "manual mode keeps the template default");
    }

    public static void QuotedReplies()
    {
        const string prompt = "例行汇报改用表格。请只回复“收到”。";
        const string extra = "收到\n回答已完成。接下来如需继续追问，直接说：\n\n- **继续问** — 追问\n- **换个方向** — 新问题";
        var rule = ChatOutputContract.ForRequest(prompt, false)!;
        Check(rule is { IsSingleValue: true } && rule.PrepareRequest(prompt).StartsWith(prompt + "\n\n", StringComparison.Ordinal),
            "a direct quoted reply needs a format check without changing the saved prompt");
        var attempts = 0;
        ChatOutputReview ReviewReply(string original, string revision, string reason = "stop") =>
            ChatOutputReview.CheckAsync(rule, new(original, reason, 1, 1), (_, _) =>
            {
                attempts++;
                return Task.FromResult(new ChatCompletionResult(revision, "stop", 1, 1));
            }, default).GetAwaiter().GetResult();
        Check(ReviewReply("**收到**。", "unused").Result.Content == "收到" && attempts == 0,
            "an exact whole reply should not be regenerated");
        Check(rule!.Normalize(extra) == extra && rule.Violation(extra) is not null &&
            ReviewReply(extra, "收到").Result.Content == "收到" && attempts == 1,
            "do not synthesize the requested word or strip arbitrary prose");
        var refused = ReviewReply("无法确认。", "仍待核实。");
        Check(attempts == 2 && refused.Warning is not null && refused.Result.Content == "无法确认。",
            "a failed correction must retain the first response");
        Check(ReviewReply(extra, "收到", "cancelled").Result.Content == extra && attempts == 2,
            "do not repair interrupted turns");
        var different = ChatOutputContract.ForRequest("仅回复\"B-14\"。", true)!;
        Check(different is not null && different.Normalize("**B-14**") == "B-14" &&
            different.Violation("b-14") is not null, "the requested text must match exactly");
        foreach (var other in new[] { "不要只回复“收到”。", "若能完成。请只回复“已提交”。",
            "如果同意，请只回复“好的”。", "每行只回复“是”。", "她写的是「请只回复“收到”。」",
            "能不能只回复“是”？", "原文：先暂停。请只回复“收到”。", "请翻译。请只回复“是”。",
            "请只回复“是或否”。", "只回复“收到”，然后解释原因。", "请只回复“收到”。这样合适吗？" })
            Check(ChatOutputContract.ForRequest(other, true) is not { IsSingleValue: true },
                "a quoted example, question, condition or negative is not a fixed reply: " + other);
    }

    public static void Review()
    {
        var rule = ChatOutputContract.Parse("总字数不超过10字。")!;
        var draft = new ChatCompletionResult("一二三四五六七八九十多。", "stop", 15, 16);
        var corrected = draft with { Content = "一二三。" };
        var calls = 0;
        var next = corrected;
        Task<ChatCompletionResult> Retry(string hint, CancellationToken token)
        {
            calls++;
            Check(hint.Contains("10"), "tell the model which constraint failed");
            return Task.FromResult(next);
        }
        ChatOutputReview Run(ChatCompletionResult input)
            => ChatOutputReview.CheckAsync(rule, input, Retry, default).GetAwaiter().GetResult();
        Check(Run(corrected).Result == corrected && calls == 0, "valid response needs no extra call");
        Check(Run(draft).Result == corrected && calls == 1, "a corrected draft may replace the failed one");
        next = draft with { Content = draft.Content + "再多。" };
        var failed = Run(draft);
        Check(failed.Result == draft && failed.Warning is not null && calls == 2,
            "an invalid rewrite keeps the original and warns without a third attempt");
        foreach (var reason in new[] { "cancelled", "length" })
        {
            var partial = draft with { FinishReason = reason };
            Check(Run(partial).Result == partial && calls == 2, "partial answers must remain resumable");
        }
        var offline = ChatOutputReview.CheckAsync(rule, draft, (_, _) => throw new HttpRequestException(), default)
            .GetAwaiter().GetResult();
        Check(offline.Warning is not null && offline.Result == draft, "an unavailable service cannot discard the draft");

        using var cancellation = new CancellationTokenSource();
        var cancelledRepair = ChatOutputReview.CheckAsync(rule, draft, (_, _) =>
        {
            cancellation.Cancel();
            return Task.FromResult(corrected);
        }, cancellation.Token).GetAwaiter().GetResult();
        Check(cancelledRepair.Result == draft && cancelledRepair.Warning is not null,
            "a repair completed after cancellation cannot replace the original answer");

        var digitsOnly = ChatOutputContract.Parse("那五箱呢？只答数字。")!;
        var numericDraft = new ChatCompletionResult("35。", "stop", 1, 1);
        var numericCalls = 0;
        var numericReview = ChatOutputReview.CheckAsync(digitsOnly, numericDraft, (_, _) =>
        {
            numericCalls++;
            return Task.FromResult(numericDraft);
        }, default).GetAwaiter().GetResult();
        Check(numericReview.Result.Content == "35" && numericReview.Warning is null && numericCalls == 0,
            "a completed bare-number reply must settle as copyable digits without a second model request");

        foreach (var (question, raw, expected) in new[] {
            ("那就按刚才改的来，三箱共装几件？只答数字。", "21件。", "21"),
            ("图书馆还剩多少本？只输出数字。", "007 本", "007"),
            ("温度变化多少？只答数字，保留两位小数。", "−0.50。", "-0.50") })
        {
            var result = ChatOutputReview.CheckAsync(ChatOutputContract.Parse(question),
                numericDraft with { Content = raw }, (_, _) => { numericCalls++; return Task.FromResult(numericDraft); },
                default).GetAwaiter().GetResult();
            Check(result.Result.Content == expected && result.Warning is null && numericCalls == 0,
                "unnecessary second request or lost numeric precision: " + raw);
            Check(ChatOutputContract.NormalizeLiteral(question, raw) == expected, "literal cleanup differs across models");
        }
        const string countQuestion = "合计几件？只答数字。";
        foreach (var uncertain in new[] { "21箱", "21万件", "21件或24件", "约21件", "21件/天", "21.5件", "−5到−1" })
            Check(ChatOutputContract.Parse(countQuestion)!.Violation(uncertain) != null
                && ChatOutputContract.NormalizeLiteral(countQuestion, uncertain) == uncertain,
                "do not select or convert an ambiguous value: " + uncertain);
        Check(ChatOutputContract.NormalizeLiteral("不要只答数字，写完整句话。", "21件。") == "21件。",
            "preserve units when digits alone were not requested");

        foreach (var (question, raw, expected) in new[] {
            ("两只纸袋里各有三颗糖，一共有几颗？请只答中文数字。", "六颗", "六"),
            ("再吃掉两颗呢？仍只答中文数字。", "四颗", "四"),
            ("图书馆还剩几本？仅输出中文数字。", "二十三 本。", "二十三"),
            ("剩下多少份？只用中文数字回答。", "零。", "零"),
            ("剩下几本？只答中文数字。", "三册。", "三册。"),
            ("剩下几本？只答中文数字。", "三本或四本", "三本或四本"),
            ("剩下几本？只答中文数字。", "3本", "3本"),
            ("剩下几本？只答中文数字。", "三本？", "三本？"),
            ("剩下几本？只答中文数字。", "大约三本。", "大约三本。"),
            ("剩下几本？不要只答中文数字。", "三本。", "三本。"),
            ("剩下几本？只答数字。", "三本。", "三本。"),
            ("剩下几本？", "三本。", "三本。"),
            ("原话是“剩下几本？只答中文数字。”", "三本。", "三本。"),
            ("请翻译成英文：剩下几本？只答中文数字。", "三本。", "三本。"),
            ("两颗糖多少钱？只答中文数字。", "六颗", "六颗"),
            ("总共几本？只答中文数字，再带上单位。", "三本。", "三本。") })
            Check(ChatOutputContract.NormalizeLiteral(question, raw) == expected,
                $"unexpected Chinese count cleanup for {question} / {raw}");

        const string wordPrompt = "Use the revised plan. Which color is the background of the label? Answer with one lowercase word.";
        var word = ChatOutputContract.ForRequest(wordPrompt, false);
        Check(word is { IsSingleValue: true } && word.PrepareRequest(wordPrompt).StartsWith(wordPrompt, StringComparison.Ordinal)
            && word.AnswerBudget(4096) == 128, "one lowercase word requires the single-value path");
        var wordAttempts = 0;
        ChatOutputReview CheckWord(string first, string reply, string reason = "stop")
            => ChatOutputReview.CheckAsync(word, new(first, reason, 1, 1), (_, _) =>
            {
                wordAttempts++;
                return Task.FromResult(new ChatCompletionResult(reply, "stop", 1, 1));
            }, default).GetAwaiter().GetResult();
        Check(CheckWord("**Violet**.", "unused").Result.Content == "violet" && wordAttempts == 0,
            "normalize one complete word without asking again");
        const string prose = "The background of the label is **orange**.";
        Check(CheckWord(prose, "orange").Result.Content == "orange" && wordAttempts == 1,
            "a whole sentence is not the requested single word");
        var uncertainWord = CheckWord("**red** or blue", "red or blue");
        Check(uncertainWord.Result.Content == "**red** or blue" && uncertainWord.Warning is not null && wordAttempts == 2,
            "do not guess from two candidates or discard the first response");
        Check(CheckWord(prose, "orange", "cancelled").Result.Content == prose && wordAttempts == 2,
            "a cancelled turn cannot trigger a rewrite");
        var alt = ChatOutputContract.ForRequest("Which season? Please reply in exactly one lower-case word.", true);
        Check(alt is not null && alt.Violation("winter") is null && alt.Violation("winter summer") is not null
            && alt.Normalize("CAFÉ.") == "café", "independent wording and case conversion");
        foreach (var prompt in new[] {
            "Do not answer with one lowercase word.", "Can you answer with one lowercase word?",
            "She wrote “Answer with one lowercase word.”", "Output one lowercase word per line.",
            "Translate: Answer with one lowercase word.", "Answer with one lowercase word. Then explain.",
            "Summarize the phrase 'Answer with one lowercase word.'", "Give me a word about the label." })
            Check(ChatOutputContract.ForRequest(prompt, true) is not { IsSingleValue: true },
                "avoid imposing the example, a negation, or a per-line format: " + prompt);

        var single = ChatOutputContract.ForRequest("只写提货号，不加标点。", false);
        var loop = draft with { FinishReason = "length", Content = string.Concat(Enumerable.Repeat("PQ-82 FN-56 GT-99\n\n", 6)) };
        var attempt = 0;
        ChatOutputReview CheckSingle(ChatCompletionResult first, string nextText)
            => ChatOutputReview.CheckAsync(single, first, (_, _) => {
                attempt++;
                return Task.FromResult(corrected with { Content = nextText });
            }, default).GetAwaiter().GetResult();
        Check(CheckSingle(loop, "FN-56").Result.Content == "FN-56" && attempt == 1, "a repeated list needs a bounded single-value repair");
        Check(CheckSingle(loop, "FN-56 GT-99").Warning != null && attempt == 2, "a second ambiguous list is not a valid repair");
        var partialCode = loop with { Content = "FN-5" };
        Check(CheckSingle(partialCode, "FN-56").Result == partialCode && attempt == 2, "do not guess a truncated ID");
        var cancelled = loop with { FinishReason = "cancelled" };
        Check(CheckSingle(cancelled, "FN-56").Result == cancelled && attempt == 2, "never restart after user cancellation");
        var firm = ChatOutputContract.ForRequest("只给一句话，告诉大家周三上午十点停水。", false);
        var vague = draft with { Content = "周三上午十点左右停水。" };
        var fixedTime = ChatOutputReview.CheckAsync(firm, vague, (_,_) => Task.FromResult(draft with { Content = "周三上午十点停水。" }), default)
            .GetAwaiter().GetResult();
        Check(fixedTime.Result.Content == "周三上午十点停水。" && fixedTime.Warning is null, "repair only if precision survives review");
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }
}
