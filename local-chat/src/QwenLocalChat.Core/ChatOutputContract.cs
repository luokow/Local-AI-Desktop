using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>
/// A small, conservative contract extracted from explicit output constraints in one user turn.
/// It ignores approximate limits and does not parse instructions inside source text.
/// </summary>
public sealed class ChatOutputContract
{
    private const string CountUnit = @"\s*(?:个)?(?<han>汉)?字";
    private static readonly Regex MaximumChars = new(
        @"(?:不超过\s*(?<count>\d{1,5})" + CountUnit + @"|(?<!\d)(?<count>\d{1,5})" + CountUnit + @"以内)");
    private static readonly Regex CharacterRange = new(
        @"(?:写(?:一)?[段篇封条]|正文(?:字数)?|(?:总)?字数|限(?:制)?)\s*(?<minimum>\d{1,5})\s*(?:到|至|[-—~～])\s*(?<maximum>\d{1,5})" + CountUnit + @"(?!\s*左右)");
    private static readonly Regex Paragraphs = new(@"(?:^|[，。！？\s]|(?:请|用|写成|说明)[^。！？\r\n]{0,24}?)分(?:成)?(?<count>[一二两三四五六七八九十\d])段", RegexOptions.CultureInvariant);
    private static readonly Regex Sentences = new(@"(?:只(?:输出|写)|仅(?:输出|写))\s*(?<count>[一二两三四五六七八九十\d])句(?:对白)?", RegexOptions.CultureInvariant);
    // An instruction starts a clause. Descriptions such as “这些编号只用数字” must stay ordinary prose.
    private const string NumericInstruction = @"(?:^|[，,。；;！？!?：:
])\s*(?:请|答案|结果)?\s*(?:只答|仅答|只用|仅用|只输出|仅输出)\s*";
    private static readonly Regex DigitsOnly = new(NumericInstruction + @"(?:总(?:件数|数目|数量))?\s*数字(?:作答|回答|输出)?(?=[，,。！？!\s]|$)", RegexOptions.CultureInvariant);
    private static readonly Regex UnsignedIntegerOnly = new(NumericInstruction + @"(?:正整数|无符号整数|阿拉伯数字)(?:作答|回答|输出)?(?=[，,。！？!\s]|$)", RegexOptions.CultureInvariant);
    private static readonly Regex NumericWithTerminalPunctuation = new(@"^(?<number>[+-]?[0-9]+(?:\.[0-9]+)?)[。．.!！？]+$", RegexOptions.CultureInvariant);
    private static readonly Regex Numeric = new(@"^[+-]?[0-9]+(?:\.[0-9]+)?$", RegexOptions.CultureInvariant);
    private static readonly Regex Digits = new(@"^[0-9]+$", RegexOptions.CultureInvariant);
    private static readonly Regex ExactFirstLine = new("第一句必须逐字为\\s*[：:]\\s*[“\\\"](?<value>[^”\\\"\\r\\n]+)[”\\\"]", RegexOptions.CultureInvariant);
    private static readonly Regex SecondPrefix = new("第二句必须以\\s*[“\\\"](?<value>[^”\\\"\\r\\n]+)[”\\\"]\\s*开头", RegexOptions.CultureInvariant);
    private static readonly Regex RequiredPhrase = new("包含原样短语\\s*[“\\\"](?<value>[^”\\\"\\r\\n]+)[”\\\"]", RegexOptions.CultureInvariant);
    private static readonly Regex OutputOnly = new("(?:仅用|只用|只能用|仅输出|只输出)\\s*[“\\\"](?<format>[^”\\\"\\r\\n]+)[”\\\"]\\s*(?:作答|回答|输出)", RegexOptions.CultureInvariant);
    private static readonly Regex OneLineTimedOrderFormat = new(@"(?:只输出|仅输出)一行[，,]?[\s\S]{0,80}?格式为(?<format>[^。\r\n]{1,60})[，,]?(?:禁止解释|不要解释)", RegexOptions.CultureInvariant);
    private static readonly Regex DirectOrderAndTime = new(@"^(?<order>[\p{L}\d、，,→ \-]+)[，,]\s*(?<time>(?:[01]?\d|2[0-3])[:：][0-5]\d)$", RegexOptions.CultureInvariant);
    private static readonly Regex LabeledOrderAndTime = new(@"^\*{0,2}\s*顺序\s*[：:]\s*(?<order>[\p{L}\d、，,→ \-]+)\s*[；;]\s*结束时间\s*[：:]\s*(?<time>(?:[01]?\d|2[0-3])[:：][0-5]\d)\s*\*{0,2}$", RegexOptions.CultureInvariant);

    private readonly int? _minimumCharacters;
    private bool HanOnly { get; }
    private readonly int? _maximumCharacters;
    private readonly int? _paragraphCount;
    private readonly int? _sentenceCount;
    private readonly string? _exactFirstLine;
    private readonly string? _secondPrefix;
    private readonly string? _requiredPhrase;
    private readonly bool _requiresChineseFullStop;
    private readonly bool _requiresNumericOnly;
    private readonly bool _requiresUnsignedInteger;
    private readonly string? _outputOnlyFormat;
    private readonly string? _japaneseSource;
    private readonly Match[] _dialogue = [];
    private static readonly Regex DialogueSpans = new(@"\\(?:[a-zA-Z]+\[[^\]\r\n]*\]|.)|(?<text>[\p{L}\d][^\\\r\n]*)");
    private static readonly Regex Kana = new(@"[ぁ-ゖァ-ヺ]");
    private static readonly Regex ProtectedTokens = new(@"\\(?:[a-zA-Z]+\[[^\]\r\n]*\]|.)|[0-9]+|[、。！？「」，]");

    private ChatOutputContract(string japaneseSource)
    {
        _japaneseSource = japaneseSource;
        _dialogue = DialogueSpans.Matches(japaneseSource).Where(m => m.Groups["text"].Success).ToArray();
        Guidance = "把日语对白完整译为自然的简体中文，不要照抄日语。只让控制符、数字和标点保留原样，不要加解释。";
        _requestGuidance = Guidance;
    }

    private ChatOutputContract(
        int? minimumCharacters,
        int? maximumCharacters,
        bool hanOnly,
        int? paragraphCount,
        int? sentenceCount,
        string? exactFirstLine,
        string? secondPrefix,
        string? requiredPhrase,
        bool requiresChineseFullStop,
        bool requiresNumericOnly,
        bool requiresUnsignedInteger,
        string? outputOnlyFormat)
    {
        _minimumCharacters = minimumCharacters;
        _maximumCharacters = maximumCharacters;
        HanOnly = hanOnly;
        _paragraphCount = paragraphCount;
        _sentenceCount = sentenceCount;
        _exactFirstLine = exactFirstLine;
        _secondPrefix = secondPrefix;
        _requiredPhrase = requiredPhrase;
        _requiresChineseFullStop = requiresChineseFullStop;
        _requiresNumericOnly = requiresNumericOnly;
        _requiresUnsignedInteger = requiresUnsignedInteger;
        _outputOnlyFormat = outputOnlyFormat;
        Guidance = BuildGuidance();
        _requestGuidance = BuildGuidance(includeNumericOnly: false);
    }

    private string? FactSource { get; init; }
    public string? FactWarning(string answer)
        => ChatFactReview.Compare(FactSource,answer).FirstOrDefault()?.Notice;

    public string Guidance { get; }
    private readonly string _requestGuidance;
    // On retry, only the natural-language spans go back to the model. Controls remain local.
    public string? TranslationRetry => _dialogue.Length == 0 ? null :
        "把下面的日语逐行翻译成简体中文。每行只输出对应的中文译文，行数和数字不变，不要编号。\n"
        + string.Join('\n', _dialogue.Select(m => m.Value));
    public string PrepareRequest(string prompt) => _japaneseSource is not null
        ? $"{_requestGuidance}\n{prompt}"
        : string.IsNullOrEmpty(_requestGuidance) ? prompt : $"{prompt}\n\n{_requestGuidance}";

    public static ChatOutputContract? Parse(string prompt)
    {
        if (string.IsNullOrWhiteSpace(prompt)) return null;
        var sourceLabel = Regex.Match(prompt, @"原文\s*[：:]");
        if (sourceLabel.Success && !prompt.Contains("```", StringComparison.Ordinal))
        {
            var instruction = prompt[..sourceLabel.Index];
            var source = prompt[(sourceLabel.Index + sourceLabel.Length)..].Trim();
            if (Regex.IsMatch(instruction, "译[成为](?:简体)?中文") && instruction.Contains("只输出译文")
                && instruction.Contains("保留") && instruction.Contains("控制符")
                && instruction.Contains("数字") && instruction.Contains("标点") && Kana.IsMatch(source))
                return new ChatOutputContract(source);
        }
        if (IsCodeOrTranslationRequest(prompt)) return null;

        // A quoted example, a per-item limit or a negated request must not trigger a rewrite.
        var instructions = Regex.Replace(prompt, """“[^”\r\n]*”|"[^"\r\n]*"|「[^」\r\n]*」""", " ");
        Match WholeAnswer(Regex pattern) => pattern.Matches(instructions).FirstOrDefault(m =>
            !Regex.IsMatch(instructions[Math.Max(0, m.Index - 24)..m.Index],
                @"(?:每(?:个|一)?[段句行条篇项章页封]|分别|能否|是否|大约|约为|大概)[^，。；！？\r\n]{0,14}$|(?:不要|不用|不必|并非|无需|别|不)\s*$")) ?? Match.Empty;
        var range = WholeAnswer(CharacterRange);
        var maximum = WholeAnswer(MaximumChars);
        var paragraphs = Paragraphs.Match(prompt);
        var sentences = WholeAnswer(Sentences);
        var digitsOnly = WholeAnswer(DigitsOnly);
        var unsignedIntegerOnly = WholeAnswer(UnsignedIntegerOnly);
        var first = ExactFirstLine.Match(prompt);
        var prefix = SecondPrefix.Match(prompt);
        var phrase = RequiredPhrase.Match(prompt);
        var outputOnly = OutputOnly.Match(prompt);
        var oneLineFormat = OneLineTimedOrderFormat.Match(prompt);
        var endsWithFullStop = prompt.Contains("以中文句号结束", StringComparison.Ordinal);

        var minimumCharacters = ParseNumber(range, "minimum");
        var maximumCharacters = ParseNumber(range, "maximum") ?? ParseNumber(maximum, "count");
        if (minimumCharacters > maximumCharacters)
        {
            minimumCharacters = null;
            maximumCharacters = null;
        }
        var paragraphCount = ParseCount(paragraphs, "count");
        var sentenceCount = ParseCount(sentences, "count");
        var firstLine = ValueOrNull(first, "value");
        var secondPrefix = ValueOrNull(prefix, "value");
        var requiredPhrase = ValueOrNull(phrase, "value");
        var format = (ValueOrNull(outputOnly, "format") ?? ValueOrNull(oneLineFormat, "format"))?.TrimEnd('，', ',');

        if (minimumCharacters is null && maximumCharacters is null && paragraphCount is null && sentenceCount is null && firstLine is null &&
            secondPrefix is null && requiredPhrase is null && !endsWithFullStop && !digitsOnly.Success && !unsignedIntegerOnly.Success && format is null)
            return null;

        var hanOnly = (range.Success ? range : maximum).Groups["han"].Success;
        return new ChatOutputContract(minimumCharacters, maximumCharacters, hanOnly, paragraphCount, sentenceCount, firstLine, secondPrefix,
            requiredPhrase, endsWithFullStop, digitsOnly.Success || unsignedIntegerOnly.Success, unsignedIntegerOnly.Success, format)
        {
            FactSource = ChatFactReview.IsWriting(prompt) ? prompt : null
        };
    }

    public string Normalize(string answer)
    {
        var normalized = answer.Replace("\r\n", "\n").Trim();
        if (_japaneseSource is not null)
        {
            if (normalized.Contains('\\') || Kana.IsMatch(normalized)) return normalized;
            var lines = normalized.Split('\n', StringSplitOptions.TrimEntries);
            if (lines.Length != _dialogue.Length) return normalized;
            var restored = new System.Text.StringBuilder();
            int position = 0;
            for (int i = 0; i < lines.Length; i++)
            {
                var segment = _dialogue[i];
                if (!Regex.IsMatch(lines[i], @"[\u4e00-\u9fff]") || !SameTokens(segment.Value, lines[i]))
                    return normalized;
                restored.Append(_japaneseSource, position, segment.Index - position).Append(lines[i]);
                position = segment.Index + segment.Length;
            }
            return restored.Append(_japaneseSource.AsSpan(position)).ToString();
        }
        if (!string.IsNullOrEmpty(_outputOnlyFormat) && normalized.Length >= 4 && normalized.StartsWith("**", StringComparison.Ordinal) && normalized.EndsWith("**", StringComparison.Ordinal))
            normalized = normalized[2..^2].Trim();

        // The server often treats a bare number as a sentence and appends a full stop.
        // Preserve its sign and decimal part: this removes presentation punctuation only.
        if (_requiresNumericOnly && NumericWithTerminalPunctuation.Match(normalized) is { Success: true } numeric)
            normalized = numeric.Groups["number"].Value;

        if (IsOrderWithTime(_outputOnlyFormat))
            normalized = ExtractExplicitOrderAndTime(normalized) ?? FinalTimeForRoute(normalized) ?? normalized;
        return normalized;
    }

    public string? Violation(string answer)
    {
        var normalized = Normalize(answer);
        if (_japaneseSource is not null)
        {
            if (Kana.IsMatch(normalized) || !Regex.IsMatch(normalized, @"[\u4e00-\u9fff]"))
                return "日语原文还没有完整译为简体中文";
            if (!SameTokens(_japaneseSource, normalized))
                return "控制符、数字和标点必须按原顺序逐字保留";
            return null;
        }
        if (_maximumCharacters is int maximum)
        {
            var length = HanOnly ? normalized.EnumerateRunes().Count(r => r.Value is >= 0x3400 and <= 0x4dbf
                or >= 0x4e00 and <= 0x9fff or >= 0xf900 and <= 0xfaff or >= 0x20000 and <= 0x323af)
                : CountVisibleCharacters(normalized);
            if (_minimumCharacters is int minimum && length < minimum)
                return $"总字数少于{minimum}{Unit}";
            if (length > maximum) return $"总字数超过{maximum}{Unit}";
        }

        var nonEmptyParagraphs = SplitParagraphs(normalized);
        if (_paragraphCount is int paragraphs && nonEmptyParagraphs.Length != paragraphs)
            return $"必须分{ToChineseCount(paragraphs)}段";

        var sentencesInAnswer = SplitSentences(normalized);
        if (_sentenceCount is int sentences && sentencesInAnswer.Length != sentences)
            return $"必须只输出{ToChineseCount(sentences)}句";
        if (_exactFirstLine is not null && (sentencesInAnswer.Length == 0 || sentencesInAnswer[0] != _exactFirstLine))
            return "第一句必须与要求逐字一致";
        if (_secondPrefix is not null && (sentencesInAnswer.Length < 2 || !sentencesInAnswer[1].StartsWith(_secondPrefix, StringComparison.Ordinal)))
            return "第二句未按要求开头";
        if (_requiredPhrase is not null && !normalized.Contains(_requiredPhrase, StringComparison.Ordinal))
            return "缺少要求保留的原样短语";
        if (_requiresChineseFullStop && (normalized.Length == 0 || normalized[^1] != '。'))
            return "结尾必须使用中文句号";
        if (_requiresNumericOnly && !Numeric.IsMatch(normalized))
            return "只能输出一个数值，不要标点、单位或说明";
        if (_requiresUnsignedInteger && !Digits.IsMatch(normalized))
            return "只能输出无符号整数，不要负号或小数点";
        if (_outputOnlyFormat is not null && !MatchesOutputOnlyFormat(normalized, _outputOnlyFormat))
            return $"只能按“{_outputOnlyFormat}”格式作答";
        return FactWarning(normalized);
    }

    public string RepairInstruction(string violation)
        => $"刚才的回答未满足这项明确要求：{violation}。请只重写最终答案，保留正确事实与原样文本，不要解释。{Guidance}";

    private string Unit => HanOnly ? "个汉字" : "字";

    private string BuildGuidance(bool includeNumericOnly = true)
    {
        var rules = new List<string>();
        if (_maximumCharacters is int maximum)
        {
            rules.Add(_minimumCharacters is int minimum
                ? $"正文共{minimum}到{maximum}{Unit}" : $"总字数不超过{maximum}{Unit}");
            if (HanOnly) rules.Add("只计汉字，不附字数统计或解释");
            else if (_minimumCharacters.HasValue) rules.Add("标点计入字数");
            if (!HanOnly && _paragraphCount is int paragraphTotal && paragraphTotal > 1)
                rules.Add($"含标点，每段写短一些，最多{Math.Max(1, maximum / paragraphTotal)}字");
        }
        if (_paragraphCount is int paragraphs) rules.Add($"只写{ToChineseCount(paragraphs)}段正文，段间空一行，省略段落编号和标题");
        if (_sentenceCount is int sentences) rules.Add($"只输出{ToChineseCount(sentences)}句");
        if (_exactFirstLine is not null) rules.Add("第一句逐字保持原要求");
        if (_secondPrefix is not null) rules.Add("第二句按指定文字开头");
        if (_requiredPhrase is not null) rules.Add("保留指定原样短语");
        if (_requiresChineseFullStop) rules.Add("使用陈述句并以中文句号收尾");
        if (includeNumericOnly && _requiresNumericOnly) rules.Add("只输出一个数值，可保留必要的负号或小数点，不要句末标点、单位或说明");
        if (includeNumericOnly && _requiresUnsignedInteger) rules.Add("只输出无符号整数，不要负号或小数点");
        if (IsOrderWithTime(_outputOnlyFormat))
            rules.Add("只输出一行，顺序中的各项用顿号隔开，随后是一个中文逗号和全部完成时的唯一时间。用半角冒号，不要列中途时间、字段名、标题或理由");
        else if (_outputOnlyFormat is not null) rules.Add($"仅按“{_outputOnlyFormat}”格式作答");
        return string.Join("；", rules);
    }

    private static bool SameTokens(string source, string translation)
        => ProtectedTokens.Matches(source).Select(m => m.Value)
            .SequenceEqual(ProtectedTokens.Matches(translation).Select(m => m.Value));

    private static bool IsCodeOrTranslationRequest(string prompt)
        => prompt.Contains("```", StringComparison.Ordinal) ||
           prompt.Contains("\\N[", StringComparison.Ordinal) ||
           Regex.IsMatch(prompt, @"(?:翻译|译成|翻成|translate\b|代码|C#|\b(?:Python|JavaScript|TypeScript|code)\b)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static int? ParseNumber(Match match, string group)
        => match.Success && int.TryParse(match.Groups[group].Value, out var value) && value > 0 ? value : null;

    private static int? ParseCount(Match match, string group)
    {
        if (!match.Success) return null;
        var value = match.Groups[group].Value;
        if (int.TryParse(value, out var digits) && digits > 0) return digits;
        if (value == "两") return 2;
        var index = "一二三四五六七八九十".IndexOf(value, StringComparison.Ordinal);
        return index >= 0 ? index + 1 : null;
    }

    private static string? ValueOrNull(Match match, string group)
        => match.Success ? match.Groups[group].Value.Trim() : null;

    private static int CountVisibleCharacters(string text)
        => text.Count(character => !char.IsWhiteSpace(character));

    private static string[] SplitParagraphs(string text)
        => Regex.Split(text.Trim(), text.Contains("\n\n", StringComparison.Ordinal) ? @"\n\s*\n" : @"\n")
            .Where(part => !string.IsNullOrWhiteSpace(part)).ToArray();

    private static string[] SplitSentences(string text)
        => Regex.Matches(text, """[^。！？!?\r\n]+[。！？!?]*[”」』"]*""")
            .Select(match => match.Value.Trim())
            .Where(part => part.Length > 0)
            .ToArray();

    private static bool IsOrderWithTime(string? format)
        => format?.Contains("结束时间", StringComparison.Ordinal) == true &&
            (format.Contains("顺序", StringComparison.Ordinal) || format.Contains("名称", StringComparison.Ordinal));

    private static bool MatchesOutputOnlyFormat(string answer, string format)
    {
        if (IsOrderWithTime(format))
        {
            var match = DirectOrderAndTime.Match(answer);
            if (!match.Success) return false;
            var order = match.Groups["order"].Value;
            if (Regex.IsMatch(order, @"顺序|时间|答案|首先|因此|所以|依次|应为|结果|理由|参观完")) return false;
            var requested = Regex.Match(format, @"^(?<count>[一二两三四五六七八九十\d])个.+名称");
            if (ParseCount(requested, "count") is not int expected) return true;
            var names = order.Split(['、', '→', ' ', '-'], StringSplitOptions.RemoveEmptyEntries);
            return names.Length == expected || names.Length == 1 && order.Length == expected;
        }

        var fields = format.Split(['，', ',', '、'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        if (fields.Length < 2 || fields.Length > 3) return true;
        if (answer.Contains('\n') || answer.Contains("：", StringComparison.Ordinal) || answer.Contains(':', StringComparison.Ordinal)) return false;
        var actual = answer.Split(['，', ',', '、'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        return actual.Length == fields.Length && actual.All(part => part.Length > 0);
    }

    private string? FinalTimeForRoute(string answer)
    {
        // Only one time per named stop, in strictly increasing order on the same day.
        // Other lists could be alternatives. Leave those for the normal repair path.
        if (_outputOnlyFormat is null || !_outputOnlyFormat.Contains("中文逗号")
            || _outputOnlyFormat.Contains("各") || _outputOnlyFormat.Contains("分别")) return null;
        var parts = answer.Split('，');
        if (parts.Length != 2) return null;
        var names = parts[0].Split('、', StringSplitOptions.TrimEntries);
        var times = parts[1].Replace('：', ':').Split('、', StringSplitOptions.TrimEntries);
        if (names.Length < 2 || times.Length != names.Length || names.Any(string.IsNullOrEmpty)) return null;
        TimeOnly? previous = null;
        foreach (var time in times)
        {
            if (!TimeOnly.TryParseExact(time, "HH:mm", System.Globalization.CultureInfo.InvariantCulture,
                    System.Globalization.DateTimeStyles.None, out var value) || value <= previous) return null;
            previous = value;
        }
        var candidate = $"{parts[0]}，{times[^1]}";
        return MatchesOutputOnlyFormat(candidate, _outputOnlyFormat) ? candidate : null;
    }

    private static string? ExtractExplicitOrderAndTime(string answer)
    {
        static string Format(Match match)
        {
            var items = Regex.Replace(match.Groups["order"].Value.Trim(), @"\s*[，,]\s*", "、");
            return $"{items}，{match.Groups["time"].Value.Replace('：', ':')}";
        }
        var direct = DirectOrderAndTime.Match(answer);
        if (direct.Success) return Format(direct);

        var candidates = new List<string>();
        foreach (var line in answer.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var labeled = LabeledOrderAndTime.Match(line);
            if (labeled.Success) candidates.Add(Format(labeled));
            else if (DirectOrderAndTime.IsMatch(line.Trim('*'))) return null;
        }
        return candidates.Count == 1 ? candidates[0] : null;
    }

    private static string ToChineseCount(int value)
        => value == 2 ? "两" : value is >= 1 and <= 10 ? "一二三四五六七八九十"[value - 1].ToString() : value.ToString();
}
