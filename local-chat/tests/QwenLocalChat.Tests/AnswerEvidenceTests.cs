using QwenLocalChat.Core;
using System.Text.Json;

internal static class AnswerEvidenceTests
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    public static void Receipts()
    {
        // The API adapter strips local metadata. Only the same connection's
        // actual history may be referenced by this new answer, never replayed.
        var localFact = new AnswerEvidence("literal", [new AnswerSource("trace","a","private note")]);
        ChatMessage[] prior = [
            new("user", "private") { TurnId="local" }, new("assistant", "internal") { TurnId="local", Evidence=localFact },
            new("user", "shared") { TurnId="pair", ApiScopeId="one" },
            new("assistant", "reply") { TurnId="pair", ApiScopeId="one", Evidence=localFact }];
        var apiMessages = ChatApiHistory.Build(prior, "one", "follow up", 5);
        var apiEvidence = AnswerEvidence.ForApi(prior,apiMessages,"one",false);
        Check(apiMessages.Count==3 && apiEvidence.PriorTurns?.Single()=="pair"
            && !JsonSerializer.Serialize(apiMessages).Contains("private"), "mixed local and API evidence");
        Check(AnswerEvidence.ForApi(prior,apiMessages,"two",false).PriorTurns is null, "other API in receipt");
        var oneTurn = ChatApiHistory.Build(prior, "one", "follow up", 0);
        var skipped = AnswerEvidence.ForApi(prior,oneTurn,"one",true);
        Check(oneTurn.Count==1 && skipped.Mode=="ignored" && skipped.PriorTurns is null, "skip did not apply to API");
        Check(AnswerEvidence.ForApi(prior,[new("user","changed"),apiMessages[1],apiMessages[2]],"one",false)
            .PriorTurns is null, "modified input was attributed to an earlier question");

        const string original = "松岩周报交 PDF。";
        const string context = "用户原话\n\"松岩周报交 PDF。\"";
        var result = JsonSerializer.SerializeToElement(new {
            context, hits = new[] {new {refId = "t1", refKind = "trace", snippet = original}},
            literal = new {value = "PDF", source = "t1"},
            evidence = new[] {
                new {id="t1", text=original, ts=1710000000000L, reason="current"},
                new {id="other", text="无权引用的记忆", ts=1710000000000L, reason="temporary"}
            }
        });
        var recalled = MemosStdioClient.ReadEvidence(result, "松岩周报交什么？");
        Check(recalled.Sources.Single().Text == original && recalled.Literal == "PDF", "ranked or fabricated evidence");
        ChatMessage[] wire = [new("system", "仅供参考\n" + context),new("user","松岩周报交什么？")];
        var sent = AnswerEvidence.Capture(wire, [], recalled, "model");
        var direct = AnswerEvidence.Capture([], [], recalled, "literal");
        Check(sent.Mode == "model" && sent.Items.Single().Id == "t1" && direct.Mode == "literal"
            && direct.Items.Single().Text == original, "direct/model distinction");
        Check(AnswerEvidence.Capture([wire[1]], [], recalled, "model").Items.Count == 0, "unsent context");
        Check(AnswerEvidence.Capture(wire, [new("rule","r1","已变更的规则")], null, "off").Items.Count == 0,
            "unsent rules");
        var message = new ChatMessage("assistant","PDF"){TurnId = "a", Evidence = direct};
        var space = new ConversationSessionWorkspace();
        var chat = space.EnsureBootstrap();
        chat.History = [new("user","松岩周报交什么？"){TurnId="a"},message];
        chat.Transcript = [new("你","松岩周报交什么？"){TurnId="a"},new("AI","PDF"){TurnId="a"}];
        var root = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
        try
        {
            var store = new ConversationSessionStore(Path.Combine(root,"sessions.json"));
            store.Save(space);
            using var stored = JsonDocument.Parse(File.ReadAllText(store.Path));
            var owner = stored.RootElement.GetProperty("sessions")[0];
            var history = owner.GetProperty("history");
            Check(!history[1].TryGetProperty("evidence",out _) && !history.GetRawText().Contains("t1"),
                "private source, progress or project settings escaped to history");
            var next = new ConversationSessionWorkspace();
            Check(store.LoadInto(next).Restored && next.Active.History[1].Evidence?.Items.Single().Text == original,
                "lost original after restart");
            Check(!JsonSerializer.Serialize(next.Active.History).Contains("t1"), "private provenance escaped to wire");
            var continued = AssistantContinuation.ReplaceLastAssistant(next.Active.History,"PDF 格式");
            Check(continued[1].Evidence?.Mode == "literal", "lost evidence on extension");
            next.Active.History.Clear();
            next.Active.Transcript.Clear();
            store.Save(next);
            using var cleared = JsonDocument.Parse(File.ReadAllText(store.Path));
            Check(!cleared.RootElement.GetProperty("sessions")[0].TryGetProperty("answerEvidence",out _),
                "cleared turn retained original evidence");
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root,true); }
    }

    public static void FollowUp()
    {
        foreach (var ask in new[] {"你为什么这么写？","你为什么把她写成黑头发？","刚才的回答依据是什么？","查看依据","Why did you say that?"})
            Check(AnswerEvidence.IsQuestion(ask), ask);
        foreach (var other in new[] {"为什么？","把“你为什么这么写？”翻译成英文","为什么头发是黑色的？","查看依据后重写","不必告诉我你为什么这么写。","你为什么这么写？顺便重写第三章"})
            Check(!AnswerEvidence.IsQuestion(other), other);
    }
    public static void RejectsAmbiguousAndUnsentSources()
    {
        var evidence = JsonSerializer.SerializeToElement(new {
            context="历史\n   [user] 风桥默认 PDF。\n   [assistant] 收到。",
            hits = new[]{new {refKind="trace",refId="slot",snippet="摘要"}},
            evidence = new[]{new {id="slot",text="风桥默认 PDF。",reason="history"}}
        });
        Check(MemosStdioClient.ReadEvidence(evidence,"格式？").Sources.Single().Id=="slot","verified ranked user line lost");
        var unrelated = JsonSerializer.SerializeToElement(new {
            context="原话并未提供", hits = new[]{new {refKind="trace",refId="slot",snippet="风桥默认 PDF。"}},
            evidence = new[]{new {id="slot",text="风桥默认 PDF。",reason="current"}}
        });
        Check(MemosStdioClient.ReadEvidence(unrelated,"格式？").Sources.Count==0,"unused hit reported as evidence");
        var previous=new ChatMessage("user","之前的说明"){TurnId="pre"};
        var altered=previous with {Content="已压缩"};
        ChatMessage query = new("user","继续");
        Check(AnswerEvidence.Capture([previous,query],[],null,"off",[previous]).PriorTurns?.Single()=="pre","lost prior user turn");
        Check(AnswerEvidence.Capture([altered,query],[],null,"off",[previous]).PriorTurns==null,"restored missing input after truncation");
    }
}
