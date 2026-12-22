using System.Text.Json;
using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>
/// Selects a per-request reasoning effort when the profile owner explicitly opted in.
/// A null result leaves the profile's existing manual service setting untouched.
/// </summary>
public static partial class ChatThinkingPolicy
{
    public static string? Decide(TextModelProfile profile, TextModelSettingsCard card, string? prompt, bool? liveSupport = null)
    {
        if (!card.AutoReasoning || !card.Support.Reasoning || !SupportsAutoReasoning(profile, liveSupport)) return null;

        var text = prompt?.Trim() ?? "";
        if (DoNotThinkPattern().IsMatch(text)) return "off";
        if (ExplicitReasoningPattern().IsMatch(text)) return "low";
        if (DialogueFormattingPattern().IsMatch(text)) return "off";
        return NeedsReasoning(text) ? "low" : "off";
    }

    public static bool? ReadAutoReasoning(JsonElement props)
    {
        if (props.ValueKind != JsonValueKind.Object || !props.TryGetProperty("chat_template_caps", out var caps)
            || caps.ValueKind != JsonValueKind.Object || !caps.TryGetProperty("supports_reasoning_effort", out var flag)
            || flag.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) return null;
        // The client sends enable_thinking=false for off, and enable_thinking=true + low otherwise.
        return flag.ValueKind == JsonValueKind.True && caps.TryGetProperty("reasoning_effort_levels", out var levels)
            && levels.ValueKind == JsonValueKind.Array && levels.EnumerateArray().Any(level =>
                level.ValueKind == JsonValueKind.String && level.ValueEquals("low"))
            && props.TryGetProperty("chat_template", out var template) && template.ValueKind == JsonValueKind.String
            && template.GetString()!.Contains("enable_thinking", StringComparison.Ordinal);
    }

    public static bool SupportsAutoReasoning(TextModelProfile profile, bool? liveSupport = null)
        => liveSupport ?? (Qwen4Family().IsMatch(profile.Service.ModelAlias ?? "")
            || Qwen4Family().IsMatch(Path.GetFileName(profile.Service.ModelPath) ?? ""));

    // Imports derive an alias from the GGUF name, but users can rename it.
    // A parent folder, a longer model number or a different minor family is insufficient.
    [GeneratedRegex(@"(?<![a-z0-9])qwen[-_. ]?4(?![a-z0-9]|\.\d)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Qwen4Family();

    // Keep automatic output corrections limited to the previously tested profiles.
    public static bool SupportsOutputContract(TextModelProfile profile)
    {
        var alias = profile.Service.ModelAlias ?? "";
        return alias.Contains("qwen4-35b-a3b-uncensored", StringComparison.OrdinalIgnoreCase)
            || (string.Equals(profile.Id, "qwen-local", StringComparison.OrdinalIgnoreCase)
                && alias.Contains("qwen4", StringComparison.OrdinalIgnoreCase)
                && alias.Contains("a3b", StringComparison.OrdinalIgnoreCase));
    }

    [GeneratedRegex(@"(?:^|[。！？\r\n])\s*(?:请)?(?:只|仅)(?:把|将|修改|改)(?:最后一|第[一二三四五六七八九十\d]+)(?:个|处|次)[^\r\n。！？]{0,42}(?:换成|替换为|改成|改为)")]
    private static partial Regex PositionalEdit();

    [GeneratedRegex(@"(?:余款|尾款|应退|应补|应付|应找回|找零|找回|还[差剩欠])[^\r\n。！？]{0,10}(?:金额|数值|数字|多少|几元)|(?:多少|几元).{0,6}(?:余款|找零|退款)")]
    private static partial Regex BalanceQuestion();

    [GeneratedRegex(@"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百千万两]+)\s*(?:元|块钱)")]
    private static partial Regex Money();

    [GeneratedRegex(@"(?:不要|不用|无需|不必|别|禁止).{0,6}(?:计算|算钱|推算)|(?:只|仅)(?:摘录|抄录|照抄|提取)")]
    private static partial Regex NoCalculation();

    private static bool NeedsReasoning(string prompt)
    {
        if (string.IsNullOrWhiteSpace(prompt)) return false;
        if (TranslationPattern().IsMatch(prompt) || WritingTask().IsMatch(prompt)) return false;
        if (PositionalEdit().IsMatch(prompt)) return true;
        if (BalanceQuestion().IsMatch(prompt) && !NoCalculation().IsMatch(prompt)
            && Money().Count(prompt) >= 2 && Quantity().Count(prompt) >= 3) return true;
        // A requested reading order describes the layout. Other questions in the
        // same message (dates, arithmetic, etc.) still use their normal checks.
        var transcribing = TranscriptionPattern().IsMatch(prompt);
        if (transcribing && IsTranscriptionFollowedByReasoning(prompt)) return true;
        if (IsMultiStepArithmetic(prompt)) return true;
        if (!transcribing && SequencingPattern().IsMatch(prompt) && ConstraintPattern().IsMatch(prompt)) return true;

        // A topic alone ("概率", "周三") is insufficient. Look for an operation and
        // its requested result so ordinary conversation doesn't spend a thinking budget.
        if (Deduction().IsMatch(prompt)) return true;
        if (CalendarQuestion().IsMatch(prompt) && Offset().IsMatch(prompt)) return true;
        if (ProbabilityQuestion().IsMatch(prompt) && (Quantity().IsMatch(prompt) || Sampling().IsMatch(prompt))) return true;
        if (TallyQuestion().IsMatch(prompt) && Range().IsMatch(DatePattern().Replace(prompt, " "))) return true;
        if (OrderingQuestion().IsMatch(prompt) && ((!transcribing && Position().Count(prompt) >= 2)
            || AssignmentConstraint().Count(prompt) >= 2 || Movement().Count(prompt) >= 3))
            return true;
        if (!NumericQuestion().IsMatch(prompt)) return false;
        var quantities = Quantity().Count(prompt);
        if (quantities >= 3 && Ratio().IsMatch(prompt)) return true;
        return quantities >= 2 && (Change().Count(prompt) >= 2
            || TimeOrRate().IsMatch(prompt) || Constraints().Count(prompt) >= 2);
    }

    [GeneratedRegex(@"(?:改写|润色|校对|转述|复述|摘抄|照抄|第[一二三四五六七八九十\d]+段(?:写|介绍|说明)|写(?:一篇|一段|出一篇|个故事|一封|两句)|写.{0,15}(?:小说|故事|文案|对白|短信|邮件|通知|短文|诗歌)|写成|概括这段|总结以下)")]
    private static partial Regex WritingTask();

    [GeneratedRegex(@"(?:能否|是否|可以|能不能|可否).{0,6}(?:推出|推得|推断出|推导出|必然成立)|(?:恰有|只有|恰好).{1,6}(?:真话|说谎|为真|为假)")]
    private static partial Regex Deduction();

    [GeneratedRegex(@"(?:星期几|周几|礼拜几|几月几|几号|哪一天|哪天|哪一日|几点|什么时间|何时|多长时间|多久|相隔几天|多少天|几时|什么时候)")]
    private static partial Regex CalendarQuestion();

    [GeneratedRegex(@"(?:\d{1,6}|[一二三四五六七八九十百千万两半]{1,8})\s*(?:个半|个)?(?:天|日|周|星期|个月|小时|钟头|分钟|分半|秒)(?:[以之]?[前后内]|[，,。？\s]|$)|(?:再过|往[前后]推|提前|推迟|加上|经过|延后|倒推|持续|耗时|过了|相隔|跨过|时长).{0,8}(?:天|日|周|月|小时|分钟)")]
    private static partial Regex Offset();

    [GeneratedRegex(@"(?:概率|几率|可能性|胜算|机率).{0,10}(?:几|多[少大高]|求|[?？])|(?:求|计算|算出|算算).{0,36}(?:概率|几率)")]
    private static partial Regex ProbabilityQuestion();

    [GeneratedRegex(@"(?:随机|不放回|放回后|抛掷|抽取|抽中|掷出|摸出|抽出|抽到)")]
    private static partial Regex Sampling();

    [GeneratedRegex(@"(?:出现|多少次|几次|几个|多少个|多少种|几种|有多少|统计|计数|数一数|数一下)")]
    private static partial Regex TallyQuestion();

    [GeneratedRegex(@"(?:\d{1,10}|[一二三四五六七八九十百千万两]{1,10})\s*(?:页|号|个|位)?\s*(?:写到|数到|到|至|[-—~～])\s*第?\s*(?:\d+|[一二三四五六七八九十百千万两]+)")]
    private static partial Regex Range();

    [GeneratedRegex(@"(?:排列|顺序|排序|先后|次序|排在|排第|排成|排队|站位|从左到右|从右到左|从前到后|谁|哪(?:一)?个|哪位|几号|位置|所在|最[前后左右]|怎么排|如何排|分别[选带拿住])")]
    private static partial Regex OrderingQuestion();

    [GeneratedRegex(@"(?:左转|右转|转向|前进|后退|向[东南西北]走)")]
    private static partial Regex Movement();

    [GeneratedRegex(@"(?:各[选带拿住分]|不[选带拿住]|每.{1,4}只[能被]|不能重复|互不相同)")]
    private static partial Regex AssignmentConstraint();

    [GeneratedRegex(@"(?:[左右前后](?:侧|面|边|方|端)|之[前后]|紧[跟挨邻]|相邻|挨着|左邻|右邻|早于|晚于|高于|低于|排在|排第|先于|迟于|在.{1,6}[左右前后](?:[，,。；;？！\s]|$))")]
    private static partial Regex Position();

    [GeneratedRegex(@"(?:多少|几[个件本次元米天点时分种位张份克]|求出|算出|算一算|计算|剩下几|还剩几|答案是|只答数|只输出数)")]
    private static partial Regex NumericQuestion();

    [GeneratedRegex(@"[零一二三四五六七八九十百千万两\d]\s*(?:比|∶|[:：])\s*[零一二三四五六七八九十百千万两\d]")]
    private static partial Regex Ratio();

    [GeneratedRegex(@"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百千万两]+(?:分之[一二三四五六七八九十]+)?)")]
    private static partial Regex Quantity();

    [GeneratedRegex(@"(?:先|再|随后|然后|又|剩余|增加|减少|降低|提高|涨价|降价|打.{1,4}折|翻倍|分之|百分之|%|[得加扣减]\s*\d+\s*分)")]
    private static partial Regex Change();

    [GeneratedRegex(@"(?:\d{1,2}[:：]\d\d|每(?:小时|分钟|秒|天|公里|千米)|时速|速度|速率|顺流|逆流|间隔|休息|耗时)")]
    private static partial Regex TimeOrRate();

    [GeneratedRegex(@"(?:至少|至多|最多|恰好|恰有|不得|必须|不能|满足|仅当|不少于|不超过)")]
    private static partial Regex Constraints();

    [GeneratedRegex(@"(?:翻译|译成|翻成|translate)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex TranslationPattern();

    [GeneratedRegex(@"(?:逐字|原样|按原文).{0,8}抄录|抄录.{0,8}(?:文字|原文|内容)")]
    private static partial Regex TranscriptionPattern();

    [GeneratedRegex(@"(?:再|然后|并|后).{0,16}(?:判断|推断|排序|排列|计算|比较|选出|确定|分析|排好)")]
    private static partial Regex TranscriptionFollowUpReasoningPattern();

    [GeneratedRegex(@"(?:再|然后|并|后).{0,8}(?:不要|不用|无需|不必|别).{0,8}(?:判断|推断|排序|排列|计算|比较|选出|确定|分析|排好)")]
    private static partial Regex TranscriptionNoReasoningFollowUpPattern();

    [GeneratedRegex(@"(?:仔细思考|先思考|思考后|开启思考|请(?:你)?推理|推理过程|一步步|逐步(?:分析|计算|推导)|reason\s+step|think\s+carefully)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ExplicitReasoningPattern();

    [GeneratedRegex(@"(?:\d|[零一二三四五六七八九十百千万两])\s*(?:加|减|乘以?|除以?|×|÷|\+|\-|\*|/)\s*(?:\d|[零一二三四五六七八九十百千万两])", RegexOptions.CultureInvariant)]
    private static partial Regex ArithmeticPattern();

    [GeneratedRegex(@"(?<!\d)\d{4}[-/]\d{1,2}[-/]\d{1,2}(?!\d)", RegexOptions.CultureInvariant)]
    private static partial Regex DatePattern();

    [GeneratedRegex(@"(?:不要|不用|无需|不必|别|禁止).{0,8}(?:思考|推理)|直接回答", RegexOptions.CultureInvariant)]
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

    private static bool IsTranscriptionFollowedByReasoning(string prompt)
        => TranscriptionFollowUpReasoningPattern().IsMatch(prompt)
            && !TranscriptionNoReasoningFollowUpPattern().IsMatch(prompt);
}
