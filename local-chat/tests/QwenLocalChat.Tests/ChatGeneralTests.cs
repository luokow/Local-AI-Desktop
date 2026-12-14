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
