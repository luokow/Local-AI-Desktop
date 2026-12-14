using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>
/// Selects a per-request Qwen4 reasoning effort when the profile owner explicitly opted in.
/// A null result leaves the profile's existing manual service setting untouched.
/// </summary>
public static partial class ChatThinkingPolicy
{
    public static string? Decide(TextModelProfile profile, TextModelSettingsCard card, string? prompt)
    {
        if (!card.AutoReasoning || !card.Support.Reasoning || !SupportsAutoReasoning(profile)) return null;

        var text = prompt?.Trim() ?? "";
        if (DoNotThinkPattern().IsMatch(text)) return "off";
        if (ExplicitReasoningPattern().IsMatch(text)) return "low";
        if (DialogueFormattingPattern().IsMatch(text)) return "off";
        return NeedsReasoning(text) ? "low" : "off";
    }

    public static bool SupportsAutoReasoning(TextModelProfile profile)
    {
        var alias = profile.Service.ModelAlias ?? "";
        return alias.Contains("qwen4-35b-a3b-uncensored", StringComparison.OrdinalIgnoreCase)
            || (string.Equals(profile.Id, "qwen-local", StringComparison.OrdinalIgnoreCase)
                && alias.Contains("qwen4", StringComparison.OrdinalIgnoreCase)
                && alias.Contains("a3b", StringComparison.OrdinalIgnoreCase));
    }

    private static bool NeedsReasoning(string prompt)
    {
        if (string.IsNullOrWhiteSpace(prompt)) return false;
        if (TranslationPattern().IsMatch(prompt)) return false;
        if (IsMultiStepArithmetic(prompt)) return true;
        return SequencingPattern().IsMatch(prompt) && ConstraintPattern().IsMatch(prompt);
    }

    [GeneratedRegex(@"(?:翻译|译成|翻成|translate)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex TranslationPattern();

    [GeneratedRegex(@"(?:仔细思考|先思考|思考后|开启思考|请(?:你)?推理|推理过程|一步步|逐步(?:分析|计算|推导)|reason\s+step|think\s+carefully)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ExplicitReasoningPattern();

    [GeneratedRegex(@"(?:\d|[零一二三四五六七八九十百千万两])\s*(?:加|减|乘以?|除以?|×|÷|\+|\-|\*|/)\s*(?:\d|[零一二三四五六七八九十百千万两])", RegexOptions.CultureInvariant)]
    private static partial Regex ArithmeticPattern();

    [GeneratedRegex(@"(?<!\d)\d{4}[-/]\d{1,2}[-/]\d{1,2}(?!\d)", RegexOptions.CultureInvariant)]
    private static partial Regex DatePattern();

    [GeneratedRegex(@"(?:不要|无需|不必|别|禁止).{0,8}(?:思考|推理)|直接回答", RegexOptions.CultureInvariant)]
    private static partial Regex DoNotThinkPattern();

    [GeneratedRegex(@"(?:两句(?:中文)?对白|舞台对白|第[一二三四].{0,8}句)", RegexOptions.CultureInvariant)]
    private static partial Regex DialogueFormattingPattern();

    [GeneratedRegex(@"(?:顺序|排序|先后|紧跟|之前|之后|中间|依次|第[一二三四五六七八九十\d]+)", RegexOptions.CultureInvariant)]
    private static partial Regex SequencingPattern();

    [GeneratedRegex(@"(?:每.{0,12}(?:分钟|小时|步|项)|共有|至少|至多|必须|不能|开始|结束|间隔|条件)", RegexOptions.CultureInvariant)]
    private static partial Regex ConstraintPattern();

    private static bool IsMultiStepArithmetic(string prompt)
    {
        prompt = DatePattern().Replace(prompt, " ");
        var matches = ArithmeticPattern().Matches(prompt);
        if (matches.Count > 1) return true;
        if (matches.Count == 0) return false;
        var operators = prompt.Count(character => character is '+' or '-' or '*' or '/' or '×' or '÷')
            + prompt.Count(character => character is '加' or '减' or '乘' or '除');
        return operators > 1 || prompt.Contains("再", StringComparison.Ordinal) || prompt.Contains("多步", StringComparison.Ordinal);
    }
}
