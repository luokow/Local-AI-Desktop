using QwenLocalChat.Core;

internal static class CreativeMemoryTests
{
    private static void Check(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }

    public static void KeepsConfirmedCharacterAcrossTemporaryAndDefaultChanges()
    {
        var a = new ConversationSession
        {
            Id = "a",
            Title = "潮声",
            Transcript =
            [
                new("你", "《潮声》设定：林夏是银白色长发。") { TurnId = "one" },
                new("你", "第三章临时改成黑发。") { TurnId = "two" },
                new("你", "只试一次金发的画面。") { TurnId = "three" },
                new("AI", "我建议她以后用红发。") { TurnId = "four" },
            ],
        };

        var facts = CreativeMemory.Resolve(a, [a], "续写《潮声》第四章，林夏默认改成短发。");

        var fact = facts.SingleOrDefault(f => f.Subject == "林夏");
        Check(fact is not null && fact.Text == "林夏：银白色短发", "formal silver hair must survive temporary, trial and AI-only alternatives");
        Check(fact!.Reason.Contains("已确认", StringComparison.Ordinal) && fact.TurnId == "one", "fact must identify its user-confirmed source");
    }

    public static void DoesNotMixSameNamedCharacterFromAnotherSession()
    {
        var a = new ConversationSession
        {
            Id = "a",
            Title = "潮声",
            Transcript = [new("你", "《潮声》设定：林夏是银白色长发。\n") { TurnId = "one" }],
        };
        var b = new ConversationSession
        {
            Id = "b",
            Title = "潮声（乙作）",
            Transcript = [new("你", "《潮声》设定：林夏是金色短发。") { TurnId = "two" }],
        };

        var facts = CreativeMemory.Resolve(a, [a, b], "续写第四章。");

        Check(facts.Single(f => f.Subject == "林夏").Text == "林夏：银白色长发", "same name in another session must remain isolated");
    }

    public static void AppliesTemporaryChangeOnlyInItsChapterThenRestores()
    {
        var session = new ConversationSession
        {
            Id = "a",
            Transcript =
            [
                new("你", "《潮声》确认：林夏的头发是银白色长发。") { TurnId = "base" },
                new("你", "《潮声》第三章临时改为黑色短发。") { TurnId = "chapter-3" },
                new("你", "《潮声》第四章恢复原设定。") { TurnId = "chapter-4" },
            ],
        };

        var third = CreativeMemory.ResolveDetailed(session, [session], "续写《潮声》第三章。");
        var fourth = CreativeMemory.ResolveDetailed(session, [session], "续写《潮声》第四章。");
        var thirtieth = CreativeMemory.ResolveDetailed(session, [session], "续写《潮声》第三十章。");

        Check(third.Facts.Single(f => f.Subject == "林夏").Text == "林夏：黑色短发", "chapter-local change must apply in chapter three");
        Check(fourth.Facts.Single(f => f.Subject == "林夏").Text == "林夏：银白色长发", "later chapter must recover the confirmed baseline");
        Check(thirtieth.Facts.Single(f => f.Subject == "林夏").Text == "林夏：银白色长发", "chapter 30 must not be confused with chapter 3");
        Check(third.Evidence.Single().EffectiveFrom == 3 && third.Evidence.Single().EffectiveUntil == 3, "time range is not exposed to the caller");
    }

    public static void KeepsWorksSeparateAndSupportsCorrectionUndoAndDialogue()
    {
        var session = new ConversationSession
        {
            Id = "a",
            Transcript =
            [
                new("你", "《潮声》确认：林夏的称呼是夏姐。") { TurnId = "call" },
                new("你", "《潮声》正式确认：林夏的对白用‘我’自称。") { TurnId = "voice" },
                new("你", "《山火》确认：林夏的称呼是林小姐。") { TurnId = "other" },
                new("你", "《潮声》更正：林夏的称呼为阿夏。") { TurnId = "correct" },
                new("你", "《潮声》撤销上条称呼更正。") { TurnId = "undo" },
            ],
        };

        var result = CreativeMemory.ResolveDetailed(session, [session], "为《潮声》写林夏的对白。");

        Check(result.Facts.Any(f => f.Text == "林夏的称呼：夏姐"), "undo must restore the prior work-scoped choice");
        Check(result.Facts.Any(f => f.Text == "林夏的对白：用‘我’自称"), "dialogue requirement was not preserved");
        Check(result.Facts.All(f => !f.Text.Contains("林小姐", StringComparison.Ordinal)), "same-session works leaked through title matching");
        Check(result.Evidence.All(e => e.Original.Length > 0 && e.SourceLabel == "你"), "evidence must retain original user source");
    }

    public static void LimitsTrialToCurrentPromptAndAsksForAmbiguousPronoun()
    {
        var session = new ConversationSession
        {
            Id = "a",
            Transcript =
            [
                new("你", "《潮声》确认：林夏的头发是银白色长发。") { TurnId = "a" },
                new("你", "《潮声》确认：沈舟的头发是黑色短发。") { TurnId = "b" },
                new("你", "《潮声》试稿：林夏改为金色短发。") { TurnId = "trial" },
            ],
        };

        var ordinary = CreativeMemory.ResolveDetailed(session, [session], "续写《潮声》第四章，她走进码头。");
        var trial = CreativeMemory.ResolveDetailed(session, [session], "为《潮声》试稿：林夏改为金色短发。");

        Check(ordinary.Facts.Single(f => f.Subject == "林夏").Text == "林夏：银白色长发", "old trial must not become durable memory");
        Check(ordinary.Clarifications.Any(c => c.Question.Contains("她", StringComparison.Ordinal)), "ambiguous pronoun must be surfaced, not guessed");
        Check(trial.Facts.Single(f => f.Subject == "林夏").Text == "林夏：金色短发", "trial applies only to the current request");
    }

    public static void KeepsSelectedVersionAndWrittenDirectionAfterAutomaticFacts()
    {
        var source = new CreativePiece(StudioArea.Chat, "a", "passage", "v1", "潮声", "码头场景");
        var selected = new CreativePick("person", 2, StudioKind.Person, "林夏 · v2", source);
        var fact = new CreativeFact("林夏：银白色长发", "本会话用户已确认设定", "a", "one", "林夏");

        const string direction = "手写：从背后跟拍。 ";
        var carried = CreativeInput.WithContext(source,[fact],[selected],direction);
        var text = StudioImageDraft.Carry(carried,[selected],direction,kind => kind.ToString());
        var image = StudioImageDraft.Create(carried,[selected],direction);
        Check(image.Materials.Single().Id == selected.Id && !image.Text.Contains(fact.Text)
            && !image.Text.Contains(selected.Name) && image.Text.EndsWith(direction), "selected inputs were duplicated or lost");
        var plain = CreativeInput.WithContext(source, [fact], [], direction);
        Check(plain.Text == source.Text && plain.Context?.Contains(fact.Text) == true
            && source.Context is null && StudioImageDraft.Create(plain,[],direction).Text.EndsWith(direction),
            "added context must not change the saved source or overwrite instructions");

        Check(!text.Contains(fact.Text) && text.Contains("林夏 · v2") && text.EndsWith("手写：从背后跟拍。 "),
            "automatic facts must not overwrite selected version or written direction");
    }

    public static void BranchAndChangeBoundaries()
    {
        var chat = new ConversationSession { Id="a", Transcript = [
            new("你","《潮声》的林夏留银白色长发。"){ TurnId="base" },
            new("你","第三章临时写成黑发，只限第三章。"){ TurnId="mask" },
            new("你","《潮声》第三十章确认：林夏的武器是长剑。"){ TurnId="future" },
            new("你","假如林夏的头发改成紫色呢？"){ TurnId="if" },
            new("你","不要撤销上次更正。"){ TurnId="not" },
            new("你","转述：他问‘林夏的头发改成红色是正式设定吗？’"){ TurnId="quote" }
        ] };
        var initial = CreativeInput.ForChat(chat,"请续写第四章，林夏从码头回来。");
        Check(initial?.Sources.Single().Text == "林夏：银白色长发", "future, quote or one-shot entered chapter four");
        Check(CreativeInput.ForChat(chat,"什么是光合作用？") == null, "creative facts leaked to ordinary chat");
        Check(CreativeInput.ForChat(chat,"只用本条内容续写第四章。") == null,"source exclusion");
        Check(CreativeInput.ForChat(chat,"写《另一部》第四章，林夏走在街上。")?.Sources.Count is null or 0, "work leak");
        chat.Transcript.Add(new("你","更正：把她的头发改短，颜色不变。"){ TurnId="short" });
        var changed = CreativeInput.ForChat(chat,"续写《潮声》第五章。");
        Check(changed?.Sources.Single().Text=="林夏：银白色短发", "partial correction lost colour");
        chat.Transcript.Add(new("你","撤销刚才的更正。"){TurnId="undo"});
        Check(CreativeInput.ForChat(chat,"续写《潮声》第五章。")?.Sources.Single().Text=="林夏：银白色长发", "undo failed");
        Check(CreativeInput.ForChat(chat,"续写第三章。",chat.Transcript.Take(1).ToList())?.Sources.Single().Id=="base","edit sees later branch");
        var old = chat.Transcript.Count;
        chat.Transcript.Add(new("AI","林夏在码头。"){TurnId="reply"});
        chat.History.Add(new("assistant","林夏在码头。"){TurnId="reply", Evidence=new("off",initial!.Sources)});
        var source=ChatReference.From(chat,old,"林夏在码头。","raw");
        Check(CreativeInput.FromAnswer(chat,source,"林夏在码头。").Single().Text=="林夏：银白色长发","wrong version at handoff");
        Check(CreativeInput.FromAnswer(chat,source with {Excerpt="码头。"},"码头。").Count==0,"expanded explicit excerpt");
        Check(CreativeInput.FromAnswer(chat,source,"林夏在码头。","《新作》清晨").Count==0,"another work received setting");
        Check(CreativeInput.FromAnswer(chat,source,"林夏在码头。","改成红发").Count==0,"explicit direction lost");
        var history=chat.Transcript.Take(old).SelectMany(t=>new[] {new ChatMessage("user",t.Text){TurnId=t.TurnId},new ChatMessage("assistant","已确认"){TurnId=t.TurnId}}).ToArray();
        var usable=CreativeInput.ProjectHistory(history,"续写《潮声》第五章。");
        Check(!usable.Any(x=>x.TurnId=="future") && usable.Any(x=>x.TurnId=="base") && history.Any(x=>x.TurnId=="future"),"future chapter reached earlier scene or was deleted");
    }
}
