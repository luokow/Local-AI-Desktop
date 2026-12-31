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
    private static readonly Regex Sentences = new(@"(?:(?:只|仅)(?:输出|写|给|用|答|回|回答)|(?:请|帮我|替我)(?:替我|帮我)?写)\s*(?<count>[一二两三四五六七八九十\d])句(?:话|对白)?", RegexOptions.CultureInvariant);
    private static readonly Regex Explanation = new(
        @"(?:^|[，,。！？\r\n])\s*(?:请)?用\s*(?<count>[一二两三四五六七八九十\d])句(?:话|大白话)?(?:向[^。！？\r\n]{1,12})?(?:解释|说明|概括|总结|说清)", RegexOptions.CultureInvariant);
    // An instruction starts a clause. Descriptions such as “这些编号只用数字” must stay ordinary prose.
    private const string NumericInstruction = @"(?:^|[，,。；;！？!?：:
])\s*(?:请|答案|结果)?\s*(?:只答|仅答|只用|仅用|只输出|仅输出|只回答|仅回答|只返回|仅返回|只给|仅给|只写|仅写)\s*";
    private static readonly Regex DigitsOnly = new(NumericInstruction + @"(?:总(?:件数|数目|数量)|(?:应(?:退|付|找回|找零|收)|剩余|最终)?的?金额)?(?:(?<width>[一二两三四五六七八九十]|\d{1,4})位|一个)?\s*数字(?:作答|回答|输出)?(?=[，,。！？!\s]|$)", RegexOptions.CultureInvariant);
    private static readonly Regex UnsignedIntegerOnly = new(NumericInstruction + @"(?:一个\s*)?(?:正整数|无符号整数|阿拉伯数字)(?:作答|回答|输出)?(?=[，,。！？!\s]|$)", RegexOptions.CultureInvariant);
    private static readonly Regex PresentedNumber = new(@"^(?<number>[+−-]?[0-9]+(?:\.[0-9]+)?)[。．.!！？]*$", RegexOptions.CultureInvariant);
    private const string Counter = @"(?<unit>[个件本张台辆位人盒箱袋支条份只册页枚把套瓶包块朵颗])";
    private static readonly Regex CountQuestion = new(@"(?:几|多少)" + Counter + @"[呢了？?。！!，,\s]*$");
    private static readonly Regex CountAnswer = new(@"^(?<number>[0-9]+)[ \t]*" + Counter + @"[。．.!！？]*$");
    private const string ChineseDigit = @"[零〇一二两三四五六七八九十百千万亿]";
    private static readonly Regex ChineseCountRequest = new(
        @"(?:(?:几|多少)" + Counter + @"[呢了]?|(?:[0-9]|" + ChineseDigit + @")" + Counter + @"呢)" +
        @"[？?。！!，,]\s*(?:请)?(?:仍然?|还是)?(?:只|仅)(?:答|回答|输出|写|给|返回|用)\s*中文数字(?:作答|回答|输出)?[。！!\s]*\z");
    private static readonly Regex ChineseCountAnswer = new(
        @"^(?<number>" + ChineseDigit + @"+)(?:[ \t]*" + Counter + @")?[。．.!！]*\z");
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
    private readonly int? _requiredDigitCount;
    private readonly string? _outputOnlyFormat;
    private readonly SingleValue? _single;
    private readonly bool _preservePrecision;
    private enum BriefDraft { None, Notice, Pending, StatusOnly }
    private readonly BriefDraft _draft;
    // A request for one short code or place must not spend the entire long-form
    // budget repeating a list. Keep any model thinking allowance separate.
    public int AnswerBudget(int requested) => _single is null ? requested : Math.Min(requested, 128);
    public bool IsSingleValue => _single is not null;

    internal bool RepeatedSingleValue(string answer)
    {
        if (_single is null) return false;
        var lines = answer.Split(['\n', '\r'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        // At a token boundary the last repeated line may be incomplete.
        return lines.Length >= 3 && lines[0] == lines[1] && lines[1] == lines[2];
    }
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
        int? requiredDigitCount,
        string? outputOnlyFormat,
        BriefDraft draft, bool plainExplanation, SingleValue? single, bool preservePrecision)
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
        _requiredDigitCount = requiredDigitCount;
        _outputOnlyFormat = outputOnlyFormat;
        _single = single;
        _preservePrecision = preservePrecision;
        _draft = draft;
        var detail = draft == BriefDraft.StatusOnly ? "；直接告诉提问人目前的状态，不添加其他动作、判断或承诺"
            : draft == BriefDraft.Pending ? "；保留我做过的事和还没发生的事，尽量用原文，不增加判断、数量或承诺"
            : preservePrecision && sentenceCount == 1 ? "能直接发送的话，照原文保留时间、金额和已确认或待定的说法，不补充其他内容。"
            : preservePrecision ? " 只写可直接发送的正文，照原文保留时间、金额和已确认或待定的说法，不补充其他内容。"
            : draft == BriefDraft.Notice ? "能直接发送的话，只转达已给的信息，不补充原因、时间或承诺。"
            : plainExplanation ? "完整的话，不加标题、列表或总结" : "";
        Guidance = BuildGuidance() + detail;
        // Numeric instructions can be follow-ups that depend on a revised value in history.
        // Keep that user turn unchanged; the completed reply is still normalized or repaired once.
        _requestGuidance = BuildGuidance(firstRequest: true) + detail;
    }

    private string? FactSource { get; init; }
    private string? CountUnitRequested { get; init; }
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

    // The new literal and precision checks do not require a particular chat template.
    // Keep older translation and free-form rewrites on their previously tested profiles.
    public static ChatOutputContract? ForRequest(string prompt, bool allowLegacy)
    {
        var rule = Parse(prompt);
        return allowLegacy || rule is { _single: not null } or { _preservePrecision: true } or { _draft: not BriefDraft.None } ? rule : null;
    }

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
        var instructions = Regex.Replace(prompt, """“[^”\r\n]*”|"[^"\r\n]*"|「[^」\r\n]*」|『[^』\r\n]*』|‘[^’\r\n]*’|\x60[^\x60\r\n]*\x60""", " ");
        Match WholeAnswer(Regex pattern) => pattern.Matches(instructions).FirstOrDefault(m =>
            !Regex.IsMatch(instructions[Math.Max(0, m.Index - 24)..m.Index],
                @"(?:每(?:个|一)?[段句行条篇项章页封]|分别|能否|是否|大约|约为|大概)[^，。；！？\r\n]{0,14}$|(?:不要|不用|不必|并非|无需|别|不)\s*$")) ?? Match.Empty;
        var range = WholeAnswer(CharacterRange);
        var maximum = WholeAnswer(MaximumChars);
        var paragraphs = Paragraphs.Match(prompt);
        var sentences = WholeAnswer(Sentences);
        if (!sentences.Success)
            sentences = Regex.Match(instructions, @"^\s*写\s*(?<count>一|1)句(?:话)?(?:通知|短信|微信|回复|简讯|提醒)(?=[，,：:。！!\s]|$)");
        var explanation = !sentences.Success ? WholeAnswer(Explanation) : Match.Empty;
        if (explanation.Success) sentences = explanation;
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
        var requiredDigitCount = ParseCount(digitsOnly, "width");
        var format = (ValueOrNull(outputOnly, "format") ?? ValueOrNull(oneLineFormat, "format"))?.TrimEnd('，', ',');
        var single = sentenceCount is null && paragraphCount is null && format is null && !digitsOnly.Success && !unsignedIntegerOnly.Success
            ? SingleValue.Read(instructions, prompt) : null;
        var preservePrecision = single is null && !digitsOnly.Success && !unsignedIntegerOnly.Success && format is null
            && ChatFactReview.NeedsPrecision(instructions);

        if (single is null && !preservePrecision && minimumCharacters is null && maximumCharacters is null && paragraphCount is null && sentenceCount is null && firstLine is null &&
            secondPrefix is null && requiredPhrase is null && !endsWithFullStop && !digitsOnly.Success && !unsignedIntegerOnly.Success && format is null)
            return null;

        var hanOnly = (range.Success ? range : maximum).Groups["han"].Success;
        var draft = BriefDraft.None;
        if (sentenceCount == 1 && !explanation.Success && instructions.Length <= 16000 &&
            !Regex.IsMatch(instructions, "怎么写|如何写|举例|假设|虚构|由你来拟|什么意思|编造|自拟|随便写"))
        {
            if (Regex.IsMatch(instructions, "回复|回信|回一句|回个|微信") && Regex.IsMatch(instructions, "还没|暂时没|尚未|暂未|仍未|还未"))
                draft = Regex.IsMatch(instructions, "已经|已[将把请发交送联系]|提交了|发给了|我[^。！？\\r\\n]{1,16}了")
                    ? BriefDraft.Pending : BriefDraft.StatusOnly;
            else if (Regex.IsMatch(instructions, "通知|简讯|提醒") && ChatFactReview.IsWriting(instructions))
                draft = BriefDraft.Notice;
        }
        return new ChatOutputContract(minimumCharacters, maximumCharacters, hanOnly, paragraphCount, sentenceCount, firstLine, secondPrefix,
            requiredPhrase, endsWithFullStop, digitsOnly.Success || unsignedIntegerOnly.Success, unsignedIntegerOnly.Success, requiredDigitCount, format,
            draft,
            plainExplanation: explanation.Success && instructions.Contains("大白话")
                && !Regex.IsMatch(instructions, "标题|列表|总结|格式|分段|分行|结尾|开头|以内|不超过|每句|原样|逐字"),
            single, preservePrecision)
        {
            FactSource = draft != BriefDraft.None || preservePrecision || single is null && ChatFactReview.IsWriting(prompt) ? prompt : null,
            CountUnitRequested = digitsOnly.Success && requiredDigitCount is null
                ? ValueOrNull(CountQuestion.Match(instructions[..digitsOnly.Index]), "unit") : null
        };
    }

    // Safe for any model. No prompting, guessing, truncating or extra generation.
    public static string NormalizeLiteral(string prompt, string answer)
    {
        var raw = answer.Trim();
        if (raw.Length is 0 or > 128) return answer;
        // Keep the literal numeral. Only drop an echoed counter from the final count question.
        if (ChineseCountAnswer.Match(raw) is { Success: true } count)
        {
            var request = ChineseCountRequest.Match(prompt);
            if (request.Success && !IsCodeOrTranslationRequest(prompt) &&
                (!count.Groups["unit"].Success || count.Groups["unit"].Value == request.Groups["unit"].Value))
                return count.Groups["number"].Value;
            return answer;
        }
        if (Regex.Match(raw, @"^\*\*(?<value>[\p{L}0-9_-]{1,48})\*\*$") is { Success: true } bold)
        {
            var value = bold.Groups["value"].Value;
            if (!IsCodeOrTranslationRequest(prompt) && prompt.Contains($"“{value}”", StringComparison.Ordinal)
                && Regex.IsMatch(prompt, @"(?:^|[。！？，,\r\n])\s*(?:请)?(?:只|仅)(?:写|返回|输出)(?:该|此|这个)?(?:状态|标签|选项|编号)[。！!\s]*$"))
                return value;
            if (!Digits.IsMatch(value)) return answer;
        }
        else if (!CountAnswer.IsMatch(raw) && (!PresentedNumber.IsMatch(raw) || Numeric.IsMatch(raw))) return answer;
        var format = Parse(prompt);
        if (format is not { _requiresNumericOnly: true }) return answer;
        var clean = format.Normalize(answer);
        return format.Violation(clean) is null ? clean : answer;
    }

    public string Normalize(string answer)
    {
        var normalized = answer.Replace("\r\n", "\n").Trim();
        if (_single is not null) return _single.Normalize(normalized);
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
        if (_requiresNumericOnly && normalized.Length > 4 && normalized.StartsWith("**", StringComparison.Ordinal)
            && normalized.EndsWith("**", StringComparison.Ordinal) && Numeric.IsMatch(normalized[2..^2].Trim()))
            normalized = normalized[2..^2].Trim();
        if (_requiresNumericOnly && PresentedNumber.Match(normalized) is { Success: true } numeric)
            normalized = numeric.Groups["number"].Value.Replace('−', '-');
        // Only remove the exact counter named by the question, never a scale,
        // conversion, different unit, partial match or number embedded in prose.
        else if (CountUnitRequested is not null && CountAnswer.Match(normalized) is { Success: true } count
            && count.Groups["unit"].Value == CountUnitRequested)
            normalized = count.Groups["number"].Value;

        if (IsOrderWithTime(_outputOnlyFormat))
            normalized = ExtractExplicitOrderAndTime(normalized) ?? FinalTimeForRoute(normalized) ?? normalized;
        return normalized;
    }

    public string? Violation(string answer)
    {
        var normalized = Normalize(answer);
        if (_single is not null && !_single.Accepts(normalized)) return _single.Guidance.TrimEnd('。');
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
        if (_requiredDigitCount is int digits && (normalized.Length != digits || !Digits.IsMatch(normalized)))
            return $"只能输出{digits}位数字";
        if (_outputOnlyFormat is not null && !MatchesOutputOnlyFormat(normalized, _outputOnlyFormat))
            return $"只能按“{_outputOnlyFormat}”格式作答";
        const string nextDay = "明[天日早晚晨]|次日|翌日|第二天";
        if (_draft == BriefDraft.Notice && Regex.IsMatch(FactSource!, "今[天日]") &&
            !Regex.IsMatch(FactSource!, nextDay) && Regex.IsMatch(normalized, nextDay))
            return "原文未提及次日安排，请只转达原文已有的信息";
        if (_draft is BriefDraft.StatusOnly or BriefDraft.Pending &&
            Regex.IsMatch(FactSource!, @"(?:还没(?:有)?|暂时没(?:有)?|暂未|尚未|仍未|还未)(?:收到)?(?:对方的?)?(?:回复|答复|回信|回应)") &&
            !Regex.IsMatch(normalized, @"(?:没|未|暂无)[^，。！？\r\n]{0,10}(?:回|答复)"))
            return "请保留尚未收到回复这一状态";
        return FactWarning(normalized) ?? (_preservePrecision ? ChatFactReview.PrecisionIssue(FactSource!, normalized) : null);
    }

    public string RepairInstruction(string violation)
        => _single is { Form: ValueForm.LowercaseWord }
            ? "Keep the original meaning. " + Guidance
            : $"刚才的回答未满足这项明确要求：{violation}。请只重写最终答案，保留正确事实与原样文本，不要解释。{Guidance}";

    private string Unit => HanOnly ? "个汉字" : "字";

    private string BuildGuidance(bool firstRequest = false)
    {
        var rules = new List<string>();
        if (_single is not null)
        {
            // For a fixed-width answer, state the positive stopping condition on
            // the first pass. Keep the detailed checks and retry unchanged.
            rules.Add(firstRequest && _single.HanCount is { } count
                ? $"答案只能有{count}个汉字，直接写出这{count}个字后结束。"
                : _single.Guidance);
        }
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
        if (!firstRequest && _requiresNumericOnly) rules.Add("只输出一个数值，可保留必要的负号或小数点，不要句末标点、单位或说明");
        if (!firstRequest && _requiresUnsignedInteger) rules.Add("只输出无符号整数，不要负号或小数点");
        if (!firstRequest && _requiredDigitCount is int digits) rules.Add($"数字必须恰好{digits}位");
        if (IsOrderWithTime(_outputOnlyFormat))
            rules.Add("只输出一行，顺序中的各项用顿号隔开，随后是一个中文逗号和全部完成时的唯一时间。用半角冒号，不要列中途时间、字段名、标题或理由");
        else if (_outputOnlyFormat is not null) rules.Add($"仅按“{_outputOnlyFormat}”格式作答");
        return string.Join("；", rules);
    }

    // Opt in only at the end of a direct instruction, never via words in a quoted example.
    private enum ValueForm { Identifier, Place, HanCharacters, LowercaseWord, QuotedReply }
    private sealed record SingleValue(ValueForm Form, string? HanCount = null, string? ExactText = null)
    {
        private static readonly Regex Request = new(
            @"(?:^|[，,。；;！？!?\r\n])\s*(?:请)?(?:只|仅)(?:给出|给|答|回答|返回|输出|写|要)\s*(?:一个)?" +
            @"(?:(?<n>[一二两三四五六七八九十]|[1-9]\d?)个?汉字|(?<place>地名|地点名|站名|城市名)|(?:正式|临时|最终|新的?|当前的?)?(?:编号|号码|单号|序列号|[提取发]货[号码]|订单号|预约号|转运号|运单号|快递单号|票号|货号|工单号|批次号|档案号|房间号|座位号|验证码|提取码|取件码))" +
            @"(?:[，,。；;\s]*(?:不加标点(?:符号)?|不带标点|不要标点|不加解释|不要解释|无需解释|不要说明|不要其他内容))*[。！!\s]*$",
            RegexOptions.NonBacktracking);
        private static readonly Regex Identifier = new(@"^[a-zA-Z0-9]+(?:[-_./][a-zA-Z0-9]+)*$", RegexOptions.NonBacktracking);
        private static readonly Regex WordRequest = new(
            @"(?:^|[.?!\r\n])\s*(?:please\s+)?(?:answer|reply|respond|return|output|give)(?:\s+(?:with|in))?" +
            @"\s+(?:only\s+)?(?:exactly\s+)?(?:one|a single)\s+lower-?case\s+word(?:\s+only)?[.!]?\s*\z",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
        private static readonly Regex Lowercase = new(@"^\p{Ll}+(?:['’-]\p{Ll}+)*\z", RegexOptions.NonBacktracking);
        // Preserve direct final instructions such as a short quoted acknowledgement.
        // A condition, an alternative, or a quoted example is not a fixed reply.
        private static readonly Regex Quoted = new(
            """(?:^|[。！？!?\r\n])\s*(?:请)?(?:只|仅)(?:回复|回|答复)\s*(?:“(?<value>[^”\r\n]+)”|"(?<value>[^"\r\n]+)")[。！!\s]*\z""",
            RegexOptions.NonBacktracking);
        public static SingleValue? Read(string text, string original)
        {
            if (WordRequest.IsMatch(text)) return new(ValueForm.LowercaseWord);
            if (Quoted.Match(original) is { Success: true } literal &&
                !Regex.IsMatch(text, @"如果|假如|若|否则|除非|是否|能否|只有|每(?:一)?[行条项]|分别|原文\s*[:：]|示例|举例|例如|请解释|并解释"))
            {
                var expected = literal.Groups["value"].Value;
                if (Regex.IsMatch(expected, @"^[\p{L}\p{N}][\p{L}\p{N}_-]{0,47}\z") && !expected.Contains('或'))
                    return new(ValueForm.QuotedReply, ExactText: expected);
            }
            var m = Request.Match(text);
            if (!m.Success || Regex.IsMatch(text, @"分别|逐[一条个项]|每(?:一)?[行项条个]|(?:所有的?|全部|多个|各自|哪些|(?:列出|返回|写出|给出|输出)[两二三四五六七八九十\d]个)\w{0,4}(?:编号|号码|单号|地名)|原文\s*[:：]|(?:请|并|要|还需)解释|(?:不用|不要|别)只(?:给|写|答|输出)"))
                return null;
            var n = m.Groups["n"].Success ? m.Groups["n"].Value : null;
            return new(n is not null ? ValueForm.HanCharacters :
                m.Groups["place"].Success ? ValueForm.Place : ValueForm.Identifier, n);
        }

        public string Guidance => Form == ValueForm.QuotedReply
            ? $"只写“{ExactText}”这段文字，写完立即结束。不要引号、标点、换行或后续建议。"
            : Form == ValueForm.LowercaseWord
            ? "Return just one lowercase word. Stop after that word, without punctuation, formatting or explanation."
            : "只返回所问的单个值，" + (HanCount is not null ? $"恰好{HanCount}个汉字"
                : Form == ValueForm.Place ? "只写地名原文" : "原样保留编号中的字母、数字和连接符") + "。不要加粗、标题、依据或换行。";

        public bool Accepts(string value)
        {
            if (Form == ValueForm.QuotedReply) return value == ExactText;
            if (Form == ValueForm.Identifier) return Identifier.IsMatch(value);
            if (Form == ValueForm.LowercaseWord) return Lowercase.IsMatch(value);
            var count = 0;
            foreach (var rune in value.EnumerateRunes())
            {
                if (rune.Value is not (>= 0x3400 and <= 0x4dbf or >= 0x4e00 and <= 0x9fff or >= 0xf900 and <= 0xfaff or >= 0x20000 and <= 0x323af))
                    return false;
                count++;
            }
            return count > 0 && (HanCount is null || count == (int.TryParse(HanCount, out var n) ? n :
                HanCount == "两" ? 2 : "一二三四五六七八九十".IndexOf(HanCount, StringComparison.Ordinal) + 1));
        }

        public string Normalize(string raw)
        {
            // Unwrap a complete value. Never extract one match from prose or a list.
            var bare = raw.TrimEnd('。', '！', '!', '.').TrimEnd();
            if (bare.Length > 4 && bare.StartsWith("**", StringComparison.Ordinal) && bare.EndsWith("**", StringComparison.Ordinal))
                bare = bare[2..^2].Trim();
            if (Form == ValueForm.LowercaseWord) bare = bare.ToLowerInvariant();
            return Accepts(bare) ? bare : raw;
        }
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
        if (string.IsNullOrEmpty(value)) return null;
        if (int.TryParse(value, out var digits) && digits > 0) return digits;
        if (value == "两") return 2;
        if (value.Length != 1) return null;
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
