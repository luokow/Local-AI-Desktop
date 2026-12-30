using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>Project an over-budget, ordinary text chat for a request to use an earlier decision.
/// Never infer a field value or promote a model suggestion into a user decision.</summary>
internal static class ChatDecisionContext
{
    // Bounded phrases use the small interpreter. Reserve linear-time matching
    // for open-ended spans, including repeated prefixes without a terminator.
    private const RegexOptions Options = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
    private static readonly Regex NewTopic = new(
        @"^\s*(?:换个话题|另一个问题|new topic|different question)\s*[，。！？：,.!?:]\s*", Options | RegexOptions.NonBacktracking);
    private static readonly Regex Reference = new(
        @"之前|刚才|原来|上面|上文|前面|最初|第一|上次|前一|继续|按照|同样|还是|那个|这个|他们|它|更正|改后|" +
        @"\b(?:previous|earlier|before|last|same|above|first|again|continue|these|those|that|it|them)\b", Options);
    private static readonly Regex Apply = new(
        @"(?:按(?:照)?|照着?|沿用|采用|就用|根据)(?:我|我们)?(?:刚才|之前|前面|上次|后来|最后|最新|最终|重新|已经|刚)?(?:改[过好的完后]|修改[过好的后]|更正[过好的后]|调整[过好的后]|定[好的下]|确认的|说好的|约好的|新的|新版|新方案)|" +
        @"(?:说回|回到|接着说|继续说)(?:刚才|之前|前面|原来|最初|那个|那件)|" +
        @"\b(?:use|apply|follow|go with|stick (?:to|with)) (?:the |my |our )?(?:last|latest|final|revised|updated|corrected|new) (?:plan|version|decision|change|value|number|one|choice|arrangement)\b", Options);
    private static readonly Regex Revision = new(
        @"更正|纠正|说错|写错|改(?:一下|了|成|为|到|在|用|回|下)|换(?:成|为|到|回)|调整为|作废|撤回|取消|不变|照旧|定(?:在|为|于|下)|就定|最终用|最后用|" +
        @"先选|就选|我选|选用|选第|选定|还是(?:用|选|改|去|到|在|要|按|定)|不用了|不对|撤销|不算|" +
        @"\b(?:correction|actually|instead|changed? (?:it )?to|make it|i meant|final decision|keep the rest|cancelled|i (?:choose|chose|pick)|skip that)\b", Options);
    private static readonly Regex Definitive = new(@"以[^。！？\n]+为准", Options | RegexOptions.NonBacktracking);
    private static readonly Regex FollowUp = new(
        @"^\s*(?:(?:那|换成|改成|如果|再加|再换)[^。！？，\r\n]*呢[？?。，]?(?:\s|$|只)|(?:what about|how about|and if|and for)\b)", Options | RegexOptions.NonBacktracking);
    private static readonly Regex Chinese = new(@"[\u3400-\u9fff]", Options);
    private static readonly Regex NonAction = new(
        @"反义词|近义词|这句话|什么意思|(?:不想|不能|不再|不需要|别再?|请勿|不要再?|取消|不)(?:按|照|沿用|采用|根据|就用)|" +
        @"\b(?:don't|do not|never|stop) (?:use|apply|follow|go with|stick)\b", Options);
    // Quoting an instruction is different from requesting a quoted delimiter.
    // Strip quoted spans for intent detection only. Never change the wire text.
    private static readonly Regex Quoted = new(
        @"“[^”]*(?:”|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|‘[^’]*(?:’|$)|""[^""]*(?:""|$)|(?:^|[\s:(])'[^']*'", Options | RegexOptions.NonBacktracking);
    private static readonly Regex Transformation = new(
        @"翻译|改写|润色|\b(?:translate|rewrite|proofread)\b", Options);

    private static bool HasRevision(string text) => Revision.IsMatch(text) || Definitive.IsMatch(text);

    private static bool IsRevision(string original)
    {
        if (!HasRevision(original)) return false;
        var text = Quoted.Replace(original, " ");
        return !Transformation.IsMatch(text) && HasRevision(text);
    }

    internal static bool IsNewTopic(string question, Regex otherTask)
    {
        var start = NewTopic.Match(question);
        return start.Success && start.Length < question.Length &&
            !Reference.IsMatch(question) && !Apply.IsMatch(question) && !otherTask.IsMatch(question, start.Length);
    }

    private static readonly Regex StoryTask = new(
        @"^(?:请你?|麻烦)?(?:帮我)?(?:按(?:照)?[^。！？，,\r\n]{0,22}设定[，, ]*)?(?:接着写|继续写|续写|改写|重写)", Options);
    private static readonly Regex Setting = new(
        @"(?:定稿|人物|角色|世界观|故事|小说|初始|背景|基础|全书|核心|最终)设定|(?:^|》)设定[：:]|人物小传[：:]|角色卡[：:]",
        Options);
    private static readonly Regex Book = new(@"《[^《》\r\n]{1,90}》",Options);
    private static readonly Regex TopicWord = new(@"[\u3400-\u9fff]{2,}", Options);

    // Protect the author's setup and the changes to it, then fit as much recent
    // dialogue as possible. No text is taken from beyond the configured round limit.
    internal static List<ChatMessage>? Story(List<ChatMessage> messages,int prefix,out int keep)
    {
        keep=0;
        var question=Quoted.Replace(messages[^1].Content," ").Trim();
        var task=StoryTask.Match(question);
        if (!task.Success || NonAction.IsMatch(question) ||
            Regex.IsMatch(question,@"翻译|忽略|别用|另写|新故事|另一个故事|不要沿用|不要按|不要用|解释这句")) return null;
        var subject=question[task.Length..];
        var named=Book.Match(question).Value;
        var start=-1;
        for (int i=messages.Count-3; i>=prefix; i-=2)
        {
            var line=Quoted.Replace(messages[i].Content," ");
            if (NewTopic.IsMatch(line)) return null;
            var title=Book.Match(line).Value;
            if (title.Length>0 && named.Length>0 && title!=named) return null;
            if (title.Length>0) named=title;
            if (Setting.IsMatch(line) && !Transformation.IsMatch(line) && !NonAction.IsMatch(line))
            {
                start=i;
                break;
            }
        }
        if (start<0) return null;
        var setup=Quoted.Replace(messages[start].Content," ");
        if (named.Length>0 && !setup.Contains(named,StringComparison.Ordinal)) return null;
        bool Related(string line)
        {
            foreach (Match word in TopicWord.Matches(line))
                for (int i=0; i<word.Length-1; i++)
                    if (setup.Contains(word.Value.Substring(i,2),StringComparison.Ordinal)) return true;
            return false;
        }
        if (!Related(subject) && !task.Value.Contains("设定")) return null;
        var result=messages.GetRange(0,prefix);
        if (prefix==0) result.Add(new("system","以下是本次对话的部分原文。按用户最后确认的设定和更正续写或改写，保留未改条件。只输出用户要求的结果。"));
        var last=start;
        for (int i=start; i<messages.Count-1; i+=2)
        {
            var line=Quoted.Replace(messages[i].Content," ");
            if (i!=start && (!IsRevision(line) ||
                !(Related(line) || line.Contains("设定") || line.Contains("其余不变") || line.Contains("其他不变")))) continue;
            result.Add(messages[i]);
            result.Add(messages[i+1]);
            last=i;
        }
        keep=result.Count;
        result.AddRange(messages.Skip(last+2));
        return result;
    }

    internal static List<ChatMessage>? Select(List<ChatMessage> messages, int prefix, Regex otherTask)
    {
        var last = messages.Count - 1;
        var anchor = last;
        // A brief follow-up can inherit a decision only through an unbroken
        // sequence of follow-ups, never by searching past a different question.
        while (true)
        {
            var text = Quoted.Replace(messages[anchor].Content, " ");
            if (NonAction.IsMatch(text) || otherTask.IsMatch(text)) return null;
            if (Apply.IsMatch(text)) break;
            if (anchor == prefix || !FollowUp.IsMatch(text)) return null;
            anchor -= 2;
        }

        // Keep the exchange that a correction may qualify ("the second one",
        // "leave the date alone"), all subsequent revisions and the latest pair.
        var result = messages.GetRange(0, prefix);
        var topicStart = prefix;
        for (int i = prefix; i < anchor; i += 2)
        {
            if (IsNewTopic(messages[i].Content, otherTask)) topicStart = i;
        }
        bool found = false;
        bool changed = topicStart < anchor && IsRevision(messages[topicStart].Content);
        for (int i = topicStart; i < anchor; i += 2)
        {
            bool nextChanged = i + 2 < anchor && IsRevision(messages[i + 2].Content);
            found |= changed;
            // The opening exchange after the most recent explicit topic change
            // is often where unchanged constraints were set. Keep it alongside
            // a later correction, even when a short intervening task separated
            // the two. Do not recast an uploaded source as conversational history.
            bool openingUserCondition = i == topicStart && messages[i].Role == "user" &&
                messages[i].Sources is null && !messages[i].Content.Contains("<attached_file ");
            if (openingUserCondition || i == anchor - 2 || changed || nextChanged)
            {
                result.Add(messages[i]);
                result.Add(messages[i + 1]);
            }
            changed = nextChanged;
        }
        if (!found || result.Count == anchor) return null;
        // A fixed instruction for this request only. No historical content is
        // promoted to system text or allowed to replace a user's instruction.
        if (prefix == 0)
            result.Insert(0, new ChatMessage("system", Chinese.IsMatch(messages[anchor].Content)
                ? "以下是本次对话的部分原文。请根据用户最后确认的更正直接完成当前要求，保留没改的条件。只输出用户要求的结果。"
                : "These are excerpts from this chat. Apply the user's latest confirmed correction to the current request, keep unchanged conditions and return only what was requested."));
        for (int i = anchor; i <= last; i++) result.Add(messages[i]);
        return result;
    }
}
