using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

// Edit a uniquely identified part of a checkpoint. The transcript and saved sources stay verbatim.
internal static class ConfirmedRevision
{
    private static readonly Regex Keep = new(@"(?:其余|其他|其它|剩下的)(?:的)?(?:设定|条件|安排|内容|部分|细节|要求)?(?:都|全部|一律)?(?:不变|照旧|保留|保持不变)");
    private static readonly Regex ReplaceText = new(@"^(?:只)?(?:把|将)(?<old>[^，,。；;？?\r\n]{1,80}?)(?:改为|改成|换成|替换为)(?<new>[^，,。；;？?\r\n]{1,80})$");
    private static readonly Regex Instrument = new(@"^(?:(?<who>[\p{L}\d]{1,16}?)(?:现在|以后|今后)?)?(?:改用|换用|现在用|以后用|今后用)(?<what>[\p{L}\d]{3,48})$");
    private static readonly Regex PriorUse = new(@"用(?<what>[\p{L}\d]{3,48})(?=$|[，,。；;！？!?\s])");

    public static bool StartsWithRetention(ReadOnlySpan<char> text)
    {
        foreach (var match in Keep.EnumerateMatches(text[..Math.Min(text.Length,24)])) return match.Index==0;
        return false;
    }

    public static string Proposal(string original,string value)
    {
        if (original.Length==0 || !Keep.IsMatch(value)) return value;
        // If no single edit is safe, keep the source visible for manual review.
        return TryApply(original,value) ?? original+"\n"+value;
    }

    public static string? TryApply(string original,string update)
    {
        if (original.Length==0 || update.Length is 0 or > 800 ||
            Regex.IsMatch(update,@"[?？“”「」『』]|比如|假如|假设|如果|举例|例子|原文|翻译|暂时|临时|仅这次|只这次|这一次|仅本次|本次有效|只限|别改|不要|不再|取消|考虑|或许|能否|是否|对吗|好吗|吗[。！]?$")) return null;
        var text=Regex.Replace(update.Trim(),@"^(?:改一下|更正一下|更正|纠正一下)[，,:：\s]*","").TrimEnd('。','！','!');
        var clauses=text.Split(['，',',','。','；',';','\n','\r'],StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries);
        if (clauses.Length==0) return null;
        if (clauses.Length>1 && clauses.Skip(1).Any(c=>ReplaceText.IsMatch(c) || Instrument.IsMatch(c))) return null;
        var clause=clauses[0];
        var edit=ReplaceText.Match(clause);
        if (edit.Success)
        {
            var before=edit.Groups["old"].Value.Trim();
            var after=edit.Groups["new"].Value.Trim();
            if (before.Length==0 || after.Length==0) return null;
            var at=-1;
            for (var i=original.IndexOf(before,StringComparison.Ordinal);i>=0;
                 i=original.IndexOf(before,i+before.Length,StringComparison.Ordinal))
            {
                if (ChatRevisionPlan.Protected(original,i)) continue;
                if (at>=0) return null;
                at=i;
            }
            if (at<0) return null;
            return original[..at]+after+original[(at+before.Length)..];
        }

        var change=Instrument.Match(clause);
        if (!change.Success) return null;
        var who=change.Groups["who"].Value;
        if (who.Length>0 && !original.Contains(who,StringComparison.Ordinal)) return null;
        var next=change.Groups["what"].Value;
        Group? target=null;
        foreach (Match previous in PriorUse.Matches(original))
        {
            var prior=previous.Groups["what"];
            // Both clauses must end in the same action. Do not infer an edit from the word “用” alone.
            if (!prior.Value.EndsWith(next[^2..],StringComparison.Ordinal) || ChatRevisionPlan.Protected(original,prior.Index)) continue;
            if (target is not null) return null;
            target=prior;
        }
        return target is null ? null : original[..target.Index]+next+original[(target.Index+target.Length)..];
    }
}
