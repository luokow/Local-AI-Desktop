using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>All offsets address the user's edited draft. Only explicitly selected replacements can be applied.</summary>
public sealed record ChatRelatedChange(int Start, string Before, string? After, string Reason, string Kind)
{
    public bool CanApply => After is not null && Kind is "linked" or "suggestion";
}

public sealed partial record ChatRevisionPlan(string Original, string Draft, string Trigger, string Instruction, string Reason,
    IReadOnlyList<ChatRelatedChange> Changes)
{
    private static readonly Regex Clock = new(@"(?<!\d)(?<h>[01]?\d|2[0-3])[:：](?<m>[0-5]\d)(?!\d)");
    private static readonly Regex Lead = new(@"提前\s*(?<n>\d{1,3})\s*(?<unit>分钟|分(?!钟)|小时)");
    private static readonly Regex Day = new(@"(?:周|星期)[一二三四五六日天]|\d{1,2}月\d{1,2}日|今天|明天|后天");
    private const string Money = @"(?<amount>\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)";
    private static readonly Regex Quantity = new(@"(?<![\d.,])(?<amount>\d{1,8})(?=\s*(?:台|件|套|个|箱|只|组|份|册|本|支|包|瓶|张|人|米|公斤|千克|kg))");
    private static readonly Regex Price = new(@"(?:单价|每(?:台|件|套|个|箱|只|组|份|册|本|支|包|瓶|张|人|米|公斤|千克))\s*[:：为]?\s*[¥￥]?\s*" + Money + @"(?![\d.,])");
    private static readonly Regex Total = new(@"(?:小计|合计|总价|总额|总计)\s*[:：为]?\s*[¥￥]?\s*" + Money + @"(?![\d.,])");
    private static readonly Regex ProjectName = new(@"[\p{L}\p{N}_-]{1,16}项目", RegexOptions.NonBacktracking);
    private static readonly string[] Subjects = ["现场检查","方案评审","评审会","设备检查","回访","访谈","采访","检查","评审","讨论","培训","答辩","签到","演示","例会","会议","会面","交付"];
    private static readonly string[] Tasks = ["周报","月报","报价","简报","会议通知","通知","提醒","会议纪要","纪要","报告","邮件","邀约","回信","回复","总结","摘要","文案","方案","翻译","润色"];
    private static bool Has(string s, params string[] terms) => terms.Any(t => s.Contains(t, StringComparison.OrdinalIgnoreCase));

    public string Apply(IEnumerable<int> accepted)
    {
        var byStart = accepted.ToHashSet();
        var edits = Changes.Where(c => c.CanApply && byStart.Contains(c.Start)).OrderBy(c => c.Start);
        var text = new StringBuilder(Draft.Length);
        var offset = 0;
        foreach (var edit in edits)
        {
            if (edit.Before.Length == 0 || edit.Start < offset || edit.Start > Draft.Length - edit.Before.Length
                || !Draft.AsSpan(edit.Start, edit.Before.Length).SequenceEqual(edit.Before.AsSpan()))
                throw new InvalidOperationException("原文位置已变化，请重新预览。");
            text.Append(Draft, offset, edit.Start - offset).Append(edit.After);
            offset = edit.Start + edit.Before.Length;
        }
        return text.Append(Draft, offset, Draft.Length - offset).ToString();
    }

    public string Context(ChatRelatedChange change)
    {
        var (offset, line) = Line(Draft, change.Start);
        var left = Math.Max(0, change.Start - offset - 36);
        return ConversationSession.ShortTitle(line[left..], 96);
    }

    private static (int Start, string Text) Line(string text, int position)
    {
        var left = position <= 0 ? 0 : text.LastIndexOfAny(['\r','\n'], position - 1) + 1;
        var right = text.IndexOfAny(['\r','\n'], position);
        return (left, text[left..(right < 0 ? text.Length : right)]);
    }

    private static (int Start, string Text) Sentence(string text, int position)
    {
        char[] separators = ['\r','\n','。','！','？','；',';'];
        var left = position <= 0 ? 0 : text.LastIndexOfAny(separators, position - 1) + 1;
        var right = text.IndexOfAny(separators, position);
        return (left, text[left..(right < 0 ? text.Length : right)]);
    }

    // A fixed room or unit price is independent of the start time or quantity.
    // Keep that field immutable, but allow a confirmed unit price as evidence.
    private static readonly Regex FixedField = new(
        @"(?:^|[，,])\s*(?:(?:地址|地点|位置|场地|会场|会议室|房间)[^，,。；\r\n]{0,30}?|[A-Za-z0-9-]{1,12}\s*(?:室|会议室|教室|厅)|(?<price>单价\s*[:：为]?\s*[¥￥]?[\d.,]*\s*元?))\s*(?:保持不变|不变|不改|勿改|不动)(?=$|[，,])");

    public static bool Protected(string draft, int start, bool readingPrice = false)
    {
        var (offset, line) = Line(draft, start);
        var (left,sentence) = Sentence(draft,start);
        if (line.TrimStart().StartsWith('>') || Has(sentence, "原话","原文","原句","旧稿","旧版","旧报","历史","上次报价","原计划","原定","已归档",
            "例外","独立","其他项目","另一项目","另一个项目","已签","另行约定","仅供参考"))
            return true;
        if (Has(sentence,"不变","不改","勿改","不动","保持","不要修改"))
        {
            var otherGuards = FixedField.Replace(sentence, m =>
                start >= left + m.Index && start < left + m.Index + m.Length && !(readingPrice && m.Groups["price"].Success)
                    ? m.Value : "");
            if (Has(otherGuards,"不变","不改","勿改","不动","保持","不要修改")) return true;
        }
        var before = draft.AsSpan(0,offset);
        if (Regex.Count(before, @"(?m)^[ \t]*(?:\x60{3}|~{3})") % 2 != 0) return true;
        var prefix = draft.AsSpan(0,start);
        if ((line[..(start - offset)].Count(ch => ch == '"' || ch == (char)96) % 2) == 1) return true;
        foreach (var (open,close) in new[] { ('“','”'), ('「','」'), ('『','』'), ('‘','’') })
            if (prefix.LastIndexOf(open) > prefix.LastIndexOf(close)) return true;
        return false;
    }

    public static string[] EarlierQuestions(ConversationSession session, string turnId)
    {
        var index = session.Transcript.FindIndex(t => t.TurnId == turnId);
        if (index <= 0) return [];
        return session.Transcript.Take(index).Where(t => TranscriptPresentationPolicy.CanEdit(t.Label))
            .Select(t => t.Text).ToArray();
    }

    private static bool Cancelled(string row)
        => Has(row,"不用提醒","不要提醒","不再提醒","取消提醒","取消会前提醒","撤销提醒","不提醒","不提前","取消闹钟","提醒取消","取消提前","不调提醒","提醒不动","提醒不变","提醒照旧")
            || Regex.IsMatch(row,@"(?:取消|撤销|不用|不要|不再|暂停|别再)[^。；;，,\r\n]{0,18}(?:提醒|闹钟)|提醒[^。；;，,\r\n]{0,12}(?:取消|撤销|不用改|保留原样)");

    // The words after an explicit lead describe a preparation, not
    // necessarily the event. Only match the same action in the actual text.
    private static string? LeadAction(string phrase,int end)
    {
        var task=phrase[end..].Split(['，',','],2)[0].Trim();
        return task.Length is >=3 and <=36 && !Clock.IsMatch(task) && !Day.IsMatch(task) && !Lead.IsMatch(task)
            ? task : null;
    }

    private static string PriorReminder(IReadOnlyList<string>? earlier, string? subject, string day, string project, out bool cancelled)
    {
        cancelled = false;
        if (earlier is null || subject is null) return "";
        foreach (var question in earlier.Reverse())
        {
            foreach (var row in Regex.Split(question, @"[。；;\r\n]").Reverse())
            {
                if (!row.Contains(subject) || OtherSubject(row,subject,day,project)
                    || Has(row,"其他项目","另一个项目","原话","历史","如果","假如","要不要","是否","？","?")) continue;
                if (Cancelled(row) || Has(row,"不用","不要","不再","取消","撤销","作废"))
                {
                    cancelled = true;
                    return "";
                }
                if (Lead.IsMatch(row)) return row;
            }
        }
        return "";
    }

    // A phrase recurring elsewhere in the original is not evidence that the user
    // left that particular occurrence unchanged. Do not offer rewrites inside
    // the edited span, even if an instruction or a previous draft suggests it.
    internal static (int Prefix, int Tail) UnchangedEdges(string original, string draft)
    {
        var prefix = 0;
        var limit = Math.Min(original.Length,draft.Length);
        while (prefix < limit && original[prefix] == draft[prefix]) prefix++;
        var tail = 0;
        while (tail < limit - prefix && original[^(tail+1)] == draft[^(tail+1)]) tail++;
        if (prefix > 0 && char.IsHighSurrogate(original[prefix-1])) prefix--;
        if (tail > 0 && char.IsLowSurrogate(original[^tail])) tail--;
        return (prefix,tail);
    }

    public static ChatRevisionPlan? QuickAdjustment(string original, string draft, string question, IReadOnlyList<string> earlier)
    {
        var (prefix,tail)=UnchangedEdges(original,draft);
        if (!original[prefix..(original.Length-tail)].Any(char.IsDigit)
            && !draft[prefix..(draft.Length-tail)].Any(char.IsDigit)) return null;
        var plan=Analyze(original,draft,question,earlier:earlier);
        var linked=plan.Changes.Where(c=>c.CanApply && c.Kind=="linked").ToArray();
        return linked.Length==0 ? null : plan with { Changes=linked };
    }

    public static ChatRevisionPlan Analyze(string original, string draft, string question, string? note = null,
        IReadOnlyList<string>? earlier = null)
    {
        if (string.IsNullOrWhiteSpace(draft) || draft == original) throw new ArgumentException("请先在原稿中修改一处。");
        var (prefix,tail) = UnchangedEdges(original,draft);
        var before = original[prefix..(original.Length-tail)];
        var after = draft[prefix..(draft.Length-tail)];
        var changedRow = Line(draft, prefix);
        var changes = new List<ChatRelatedChange>();
        var reason = note?.Trim() ?? "";
        var trigger = Tasks.FirstOrDefault(question.Contains) ?? "";
        var instruction = reason;
        bool ChangedToken(Regex pattern, out Group oldValue, out Group newValue)
        {
            var oldToken = pattern.Matches(original).Select(m => pattern == Clock ? (Group)m : m.Groups["amount"])
                .FirstOrDefault(g => g.Index <= prefix && g.Index + g.Length >= original.Length-tail);
            var newToken = pattern.Matches(draft).Select(m => pattern == Clock ? (Group)m : m.Groups["amount"])
                .FirstOrDefault(g => g.Index <= prefix && g.Index + g.Length >= draft.Length-tail);
            oldValue = oldToken ?? Match.Empty;
            newValue = newToken ?? Match.Empty;
            return oldToken is not null && newToken is not null && oldValue.Index == newValue.Index
                && oldValue.Value != newValue.Value && !Protected(draft, newValue.Index);
        }
        void Add(int index, string from, string? to, string explain, string kind = "linked")
        {
            if (changes.Count >= 24 || changes.Any(c => c.Start == index)) return;
            if (Protected(draft, index))
                changes.Add(new(index, from, null, "原话、旧版、代码或明确保留的内容", "keep"));
            else changes.Add(new(index, from, to, explain, kind));
        }
        if (ChangedToken(Clock, out var oldClock, out var newClock))
        {
            var changedEvent = Sentence(draft, newClock.Index).Text;
            var day = Day.Match(changedEvent).Value;
            var subject = Subjects.FirstOrDefault(changedEvent.Contains);
            var project = ProjectName.Match(Day.Replace(changedEvent,"")).Value;
            trigger = subject ?? (trigger.Length > 0 ? trigger : "提醒");
            var explicitEvidence = string.Join("\n", question, reason);
            var revoked = false;
            var prior = Lead.IsMatch(explicitEvidence) ? "" : PriorReminder(earlier,subject,day,project,out revoked);
            var cancelled = revoked || Regex.Split(explicitEvidence, @"[。；;\r\n]")
                .Any(s => Cancelled(s) && !OtherSubject(s,subject,day,project));
            var evidence = string.Join("\n", explicitEvidence, draft, prior);
            var leads = new HashSet<int>();
            var actions = new HashSet<string>(StringComparer.Ordinal);
            // Keep the context before a comma: a training reminder elsewhere
            // in the draft cannot establish an interval for this meeting.
            foreach (Match match in Lead.Matches(evidence))
            {
                var (offset,phrase) = Sentence(evidence,match.Index);
                var at = match.Index - offset;
                var context = phrase[..at];
                if (Has(context,"不用","不要","否定","原来","不再","取消","撤销","作废","不提前","要不要","假如","如果")
                    || Has(phrase,"？","?") || OtherSubject(context,subject,day,project)
                    || Protected(evidence,match.Index)) continue;
                leads.Add(Digits(match.Groups["n"].Value) * (match.Groups["unit"].Value == "小时" ? 60 : 1));
                // The action after an interval may include another verb such as
                // 检查. Match that action separately from the appointment name.
                if (LeadAction(phrase,at+match.Length) is { } task) actions.Add(task);
            }
            var lead = !cancelled && leads.Count == 1 ? leads.Single() : 0;
            var oldMinutes = Minutes(oldClock.Value);
            var newMinutes = Minutes(newClock.Value);
            foreach (Match m in Clock.Matches(draft))
            {
                if (m.Index == newClock.Index) continue;
                var row = Sentence(draft,m.Index).Text;
                var same = Minutes(m.Value) == oldMinutes;
                var task = actions.FirstOrDefault(a => row.Contains(a,StringComparison.Ordinal));
                var reminder = (task is not null || Has(row,"提醒","提前","闹钟","会前")) && !same;
                if (!reminder && !same) continue;
                var eventText = task is null ? row : row.Replace(task,"",StringComparison.Ordinal);
                if (OtherSubject(eventText, subject, day, project))
                    Add(m.Index,m.Value,null,"不同日期或其他事项，保留原安排","keep");
                else if (reminder && cancelled)
                    Add(m.Index,m.Value,null,"已有取消或保留提醒的说明","keep");
                else if (reminder && lead > 0 && oldMinutes - lead == Minutes(m.Value) && newMinutes >= lead)
                {
                    var adjusted = TimeOnly.FromTimeSpan(TimeSpan.FromMinutes(newMinutes - lead)).ToString("HH:mm",CultureInfo.InvariantCulture);
                    var basis = prior.Length > 0 ? $"前文「{ConversationSession.ShortTitle(prior,58)}」。" : "原提醒相符。";
                    Add(m.Index,m.Value,adjusted,$"{basis}{newClock.Value} 提前 {lead} 分钟");
                }
                else if (same && subject is not null && row.Contains(subject) && !Has(row,"提醒","提前"))
                    Add(m.Index,m.Value,newClock.Value,"同一事项再次写到原时间，请核对日期","suggestion");
                else
                    Add(m.Index,m.Value,null,reminder
                        ? "提前量缺失、冲突、与原提醒不符或涉及跨日，需核对"
                        : "相同时间，尚不能确认是同一事项","review");
            }
            if (instruction.Length == 0)
                instruction = lead > 0 && changes.Any(c => c.Kind == "linked")
                    ? $"为{subject ?? "该事项"}写提醒时，以本次开始时间提前 {lead} 分钟计算。其他事项、原话和旧记录保持原样。"
                    : "调整时间时，一并核对同一事项的提醒。提前量不明确时先询问，保留其他事项和原话。";
            if (reason.Length == 0) reason = $"将 {oldClock.Value} 改为 {newClock.Value}，核对同一事项的时间。";
        }

        else if (ChangedToken(Quantity, out var oldQty, out var newQty))
        {
            trigger = trigger.Length > 0 ? trigger : "报价";
            var (offset, item) = changedRow;
            // A single item can span rows. Never take a price or a total from
            // another item, even when the quantities happen to match.
            if (!Total.IsMatch(item) && Quantity.Count(draft) == 1 && Total.Count(draft) == 1 && Price.Count(draft) == 1)
            {
                var priceRow = Line(draft,Price.Match(draft).Index);
                var totalRow = Line(draft,Total.Match(draft).Index);
                // Only adjacent labelled continuation fields belong to this
                // item. A second title can have a coincidentally fitting total.
                var parts = draft[changedRow.Start..].Split(['\r','\n'],StringSplitOptions.RemoveEmptyEntries)
                    .Where(line => !string.IsNullOrWhiteSpace(line)).Skip(1).Take(2).ToArray();
                if (priceRow.Start >= changedRow.Start && totalRow.Start >= priceRow.Start
                    && (priceRow == changedRow || (parts.Length > 0 && parts[0] == priceRow.Text
                        && Price.Match(priceRow.Text.TrimStart()).Index == 0))
                    && (totalRow == priceRow || (parts.ElementAtOrDefault(priceRow == changedRow ? 0 : 1) == totalRow.Text
                        && Total.Match(totalRow.Text.TrimStart()).Index == 0)))
                    (offset, item) = (changedRow.Start, draft[changedRow.Start..(totalRow.Start + totalRow.Text.Length)]);
            }
            var unit = Price.Match(item).Groups["amount"];
            var subtotal = Total.Match(item).Groups["amount"];
            var valid = unit.Success && subtotal.Success && Price.Count(item) == 1
                && Quantity.Count(item) == 1 && Total.Count(item) == 1 && !Protected(draft,offset + unit.Index,readingPrice:true)
                && !Has(item,"折扣","折后","另计","优惠","另加","附加费","另收","运费","税率","减免","赠送");
            string? computed = null;
            if (valid && decimal.TryParse(unit.Value,NumberStyles.Number,CultureInfo.InvariantCulture,out var price)
                && decimal.TryParse(subtotal.Value,NumberStyles.Number,CultureInfo.InvariantCulture,out var value)
                && price is > 0 and < 1_000_000_000_000m && price * Digits(oldQty.Value) == value)
            {
                var digits = subtotal.Value.Contains('.') ? subtotal.Value.Split('.')[1].Length : 0;
                var amount = price * Digits(newQty.Value);
                if (decimal.Round(amount, digits) != amount) digits = 2;
                computed = amount.ToString((subtotal.Value.Contains(',') ? "N" : "F") + digits, CultureInfo.InvariantCulture);
            }
            if (subtotal.Success)
                Add(offset+subtotal.Index, subtotal.Value, computed, computed is not null
                    ? $"原小计核算一致。{newQty.Value} × {unit.Value} = {computed}，单价保持不变"
                    : "单价、计费条件或原小计依据不足，请核对金额",computed is null ? "review" : "linked");
            foreach (Match other in Total.Matches(draft))
            {
                var amount = other.Groups["amount"];
                if (amount.Index != offset + subtotal.Index)
                    Add(amount.Index,amount.Value,null,"其他项目的小计不随本条调整","keep");
            }
            if (subtotal.Success)
                foreach (Match other in Regex.Matches(draft,Regex.Escape(subtotal.Value)).Take(24))
                    if (Protected(draft,other.Index)) Add(other.Index,other.Value,null,"保留旧报价","keep");
            if (instruction.Length == 0) instruction = "数量调整后，按本次已确认的单价复核对应小计。折扣或计费依据不清时先询问，保留单价和历史报价。";
            if (reason.Length == 0) reason = $"数量由 {oldQty.Value} 改为 {newQty.Value}，核对对应小计。";
        }
        else
        {
            if (before.Length is >= 2 and <= 140 && after.Length is >= 1 and <= 140
                && !Has(before,"\r","\n") && !Has(after,"\r","\n") && before.Any(char.IsLetter)
                && !Protected(draft, prefix))
            {
                var index = 0;
                while ((index = draft.IndexOf(before,index,StringComparison.Ordinal)) >= 0 && changes.Count < 24)
                {
                    if (index + before.Length <= prefix || index >= prefix + after.Length)
                        Add(index, before, after, "有相同措辞，核对说话人和语境后再改", "suggestion");
                    index += before.Length;
                }
            }
            if (instruction.Length == 0)
            {
                if (Has(before, "现将","特此","兹","敬请","谨请","鉴于","烦请","望悉知","予以"))
                    instruction = "用自然直接的表达，减少公文套话。保留事实、原话、表格和署名。";
                else if (before.Length > after.Length + 3)
                    instruction = "优先用简短的句子表达相同意思。保留具体条件、例外、数据和原话。";
                else if (before.Length > 1 && before.Length < 24 && after.Length is > 1 and < 24
                    && !Has(before + after,"\r","\n","《","》","@") && !(before+after).Any(char.IsDigit))
                    instruction = $"语境相同才将「{before}」写成「{after}」。原话、示例和独立约定不套用。";
            }
            if (reason.Length == 0) reason = "按这次改稿检查相似表达，保留其他位置。";
        }
        return new(original, draft, trigger, instruction, reason, changes.OrderBy(c => c.Start).ToArray());
    }

    // The bounded \d captures include full-width digits entered by an IME.
    // Parsing these with int.Parse would throw during the TextChanged event.
    private static int Digits(string text)
    {
        int number=0;
        foreach (var c in text) number=number*10+CharUnicodeInfo.GetDecimalDigitValue(c);
        return number;
    }

    private static int Minutes(string token)
    {
        var time = Clock.Match(token);
        return Digits(time.Groups["h"].Value) * 60 + Digits(time.Groups["m"].Value);
    }

    private static bool OtherSubject(string row, string? subject, string day, string project)
    {
        if (project.Length > 0 && ProjectName.IsMatch(row) && !row.Contains(project)) return true;
        if (day.Length > 0 && Day.Matches(row).Any(m => m.Value != day)) return true;
        return subject is not null && Subjects.Any(other => row.Contains(other) && !subject.Contains(other)
            && !other.Contains(subject) && !row.Contains(subject));
    }
}
