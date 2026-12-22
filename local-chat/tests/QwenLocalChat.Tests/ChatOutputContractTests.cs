using QwenLocalChat.Core;

internal static class ChatOutputContractTests
{
    public static void Run()
    {
        EnforcesAnExplicitCharacterLimitAndParagraphCount();
        EnforcesARequestedCharacterRange();
        EnforcesExplicitDigitsOnlyReplies();
        PreservesSingleValues();
        GuidesExplicitSingleSentenceRepliesWithoutTruncating();
        EnforcesDialogueLiteralPrefixAndSentenceEnding();
        NormalizesOnlyExplicitlyRequestedOutputFormat();
        SupportsOneLineOrderAndTimeWithoutInferringFacts();
        ProtectsDialogueTranslationWhenOutputIsCopied();
        LeavesUnrelatedAndApproximateRequestsUnconstrained();
    }

    private static void EnforcesAnExplicitCharacterLimitAndParagraphCount()
    {
        var contract = ChatOutputContract.Parse("请用中文分两段说明原因，并给出两种方法。总字数不超过180字。");
        Expect(contract is not null, "an explicit limit must create a contract");
        Expect(contract!.Violation("第一段。\n\n第二段。") is null, "two short paragraphs should pass");
        Expect(contract.Violation("第一段。\n第二段。") is null, "a paragraph break need not use a blank line");
        Expect(ChatOutputContract.Parse("分两段写，不超过80字。")!.Violation("只有一段。") is not null,
            "a leading two-paragraph requirement must survive parsing");
        Expect(ChatOutputContract.Parse("请分两段写，每段不超过20字。")!.Violation("第一段有一些内容，但未超过每段限制。\n\n第二段也有一些内容。") is null,
            "per-paragraph limits are not whole-answer limits");
        Expect(contract.Violation("只有一段。")?.Contains("两段", StringComparison.Ordinal) == true, "one paragraph must fail the requested structure");
        Expect(contract.Violation(new string('字', 181))?.Contains("180", StringComparison.Ordinal) == true, "181 visible characters must fail an 180-character limit");
    }

    private static void EnforcesARequestedCharacterRange()
    {
        var fiction = ChatOutputContract.Parse("写一段100到150字的中文现实主义小说。只交正文。");
        Expect(fiction is not null, "an explicit short-fiction range must create a contract");
        Expect(fiction!.Violation(new string('字', 100)) is null, "the lower bound is inclusive");
        Expect(fiction.Violation(new string('字', 150)) is null, "the upper bound is inclusive");
        Expect(fiction.Violation(new string('字', 99))?.Contains("少于100", StringComparison.Ordinal) == true,
            "a short fiction reply below the requested range must retry");
        Expect(fiction.Violation(new string('字', 151))?.Contains("超过150", StringComparison.Ordinal) == true,
            "a short fiction reply above the requested range must retry");

        var dialogue = ChatOutputContract.Parse("只写六句对白，不要旁白。")!;
        Expect(dialogue.Violation("甲：先坐下。\n乙：我站着。\n甲：那就说吧。\n乙：你先说。\n甲：伞留下。\n乙：明天再来。") is null,
            "six dialogue sentences must pass");
        Expect(dialogue.Violation("甲：先坐下。\n乙：我站着。\n甲：那就说吧。\n乙：你先说。\n甲：伞留下。\n乙：明天再来。\n甲：路上小心。")?.Contains("六句", StringComparison.Ordinal) == true,
            "an extra dialogue sentence must retry");

        var brief = ChatOutputContract.Parse("只交60字以内的正文。")!;
        Expect(brief.Violation(new string('字', 60)) is null && brief.Violation(new string('字', 61)) is not null,
            "a concise reply with an explicit 以内 limit must keep its maximum");
        var reply = ChatOutputContract.Parse("写一句不超过35个汉字的微信回复，不加称呼和引号。只交回复正文。");
        Expect(reply is not null && reply.Violation(new string('好', 35) + "，12:30。") is null
            && reply.Violation(new string('好', 36)) is not null, "a Han-only limit excludes numbers and punctuation");
        Expect(reply!.Guidance.Contains("35个汉字") && reply.Violation("今天刚下单。\n\n" + new string('字', 36) + "\n\n今天刚下单。") is not null,
            "an answer followed by its own counting process and a repeated draft exceeds the requested limit");
        Expect(dialogue.Violation("“先坐下。”\n“我站着。”\n“说吧。”\n“你先说。”\n“伞留下。”\n“明天再来。”") is null,
            "closing quotes are not extra lines of dialogue");
        Expect(ChatOutputContract.Parse("写篇80至100字的故事。")?.Violation(new string('字', 80)) is null
            && ChatOutputContract.Parse("写篇80至100字的故事。")?.Violation(new string('字', 79)) is not null,
            "a range also applies to a complete article");
    }

    private static void EnforcesExplicitDigitsOnlyReplies()
    {
        foreach (var (prompt, raw, expected) in new[]
        {
            ("那就按刚才改的来，三箱共装几件？只答数字。", "21。", "21"),
            ("那五箱呢？只答数字。", "35。", "35"),
            ("那六箱呢？只答数字。", "42。", "42"),
            ("别按刚才改的来，现在每箱装十一个，装两箱。只答总件数数字。", "22。", "22"),
            ("一共有几位？只答数字。", "007。", "007"),
        })
        {
            var contract = ChatOutputContract.Parse(prompt);
            Expect(contract is not null, $"a digits-only instruction must create a contract: {prompt}");
            Expect(contract!.Normalize(raw) == expected, $"digits-only output must drop only terminal punctuation: {prompt}");
            Expect(contract.Violation(raw) is null, $"the normalized digits-only answer must pass: {prompt}");
            Expect(contract.PrepareRequest(prompt) == prompt,
                $"digits-only cleanup must not alter the first request or disrupt carry-over: {prompt}");
        }

        var arabicOnly = ChatOutputContract.Parse("一盒有14个积木，另一盒有23个。合起来有多少？只回答阿拉伯数字。")!;
        Expect(arabicOnly.Violation("计算过程：14 + 23 = 37，所以是37。") is not null,
            "an explicit Arabic-digit answer must reject an explanation with multiple numbers");
        Expect(arabicOnly.Violation("37。") is null && arabicOnly.PrepareRequest("一盒有14个积木，另一盒有23个。合起来有多少？只回答阿拉伯数字。") == "一盒有14个积木，另一盒有23个。合起来有多少？只回答阿拉伯数字。",
            "Arabic-digit wording must preserve the first calculation request and accept the one unadorned integer");
        var fixedWidth = ChatOutputContract.Parse("按单号查交接码。只返回五位数字，不写其他内容。")!;
        Expect(fixedWidth.Violation("交接码是54111") is not null && fixedWidth.Violation("54111") is null
            && fixedWidth.Violation("5411") is not null,
            "a fixed-width digits-only reply must reject its label and wrong length without guessing the value");

        var numeric = ChatOutputContract.Parse("那五箱呢？只答数字。")!;
        Expect(numeric.Violation("共 35 件。") is not null, "words must not pass an explicit digits-only answer");
        Expect(numeric.Normalize("-5。") == "-5" && numeric.Violation("-5。") is null,
            "a signed numerical answer must preserve its sign while dropping only terminal punctuation");
        Expect(numeric.Normalize("0.5。") == "0.5" && numeric.Violation("0.5。") is null,
            "a decimal numerical answer must preserve its decimal point while dropping only terminal punctuation");
        var temperature = ChatOutputContract.Parse("零下五度用带符号的摄氏数表示，只答数字。")!;
        Expect(temperature.Normalize("-5。") == "-5" && temperature.Violation("-5。") is null,
            "a temperature answer must keep its sign");
        var fraction = ChatOutputContract.Parse("一除以二，只答数字。")!;
        Expect(fraction.Normalize("0.5。") == "0.5" && fraction.Violation("0.5。") is null,
            "a division answer must keep its decimal point");
        var precision = ChatOutputContract.Parse("只答数字，保留两位小数。")!;
        Expect(precision.Normalize("0.50。") == "0.50" && precision.Violation("0.50。") is null,
            "a requested precision must survive numeric normalization");
        var integer = ChatOutputContract.Parse("只答正整数。")!;
        Expect(integer.Violation("35") is null && integer.Violation("-35") is not null && integer.Violation("0.5") is not null,
            "only an explicit positive-integer request requires unsigned integer characters");
        Expect(ChatOutputContract.Parse("不要只答数字，写完整句子。") is null,
            "a negated digits-only request must not constrain a complete sentence");
        Expect(ChatOutputContract.Parse("解释一下为什么答案是 35，只答数字是什么意思？") is null,
            "a quoted format phrase in a question must not rewrite an ordinary explanation");
        Expect(ChatOutputContract.Parse("用 Python 判断字符串是否只答数字。") is null,
            "a code request must not receive the digits-only output contract");
        foreach (var description in new[] { "这些编号只用数字，为什么？", "为什么要只答数字？", "不要求只答数字，请说明过程。" })
            Expect(ChatOutputContract.Parse(description) is null, "a question or a description is not an output instruction");
        const string bounded = "只答数字，总字数不超过3字。";
        var boundedContract = ChatOutputContract.Parse(bounded)!;
        Expect(boundedContract.PrepareRequest(bounded).Contains("总字数不超过3字", StringComparison.Ordinal),
            "an existing length constraint must keep its first-request guidance");
    }

    private static void PreservesSingleValues()
    {
        foreach (var (prompt, value) in new[] {
            ("正式转运号是什么？只要编号，不加标点。", "HT-592"),
            ("临时转运号是什么？只回答编号，不加标点。", "LQ-417"),
            ("预约号 PQ-82，提货号 FN-56，仓储号 GT-99。只写提货号，不加标点。", "FN-56"),
            ("快递单号 AX020391，订单号 BX019381。只返回订单号。", "BX019381"),
            ("送往哪儿？只回答两个汉字，不加标点。", "东馆"),
            ("到站是哪里？仅输出地名。", "北站"),
        })
        {
            var c = ChatOutputContract.Parse(prompt);
            Expect(c != null && c.PrepareRequest(prompt) != prompt, "missing single-value instruction: " + prompt);
            Expect(c!.Normalize("**" + value + "**。") == value && c.Violation(value) == null, "keep the literal value");
            var wrong = value + "\n\n另一个可能是 X7。";
            Expect(c.Normalize(wrong) == wrong && c.Violation(wrong) != null, "do not pick one line from an explanation");
            Expect(c.Violation("PQ-82 FN-56 GT-99") != null, "do not select from a list");
        }
        var place = ChatOutputContract.Parse("只回答两个汉字。")!;
        Expect(ChatOutputContract.ForRequest("只写提货号。", false)?.AnswerBudget(4096) == 128
            && place.AnswerBudget(32) == 32 && ChatOutputContract.ForRequest("只给一句话，告诉大家周五十点集合。", false)?.AnswerBudget(4096) == 4096
            && ChatOutputContract.ForRequest("请写一篇文章，分两段。", false) is null, "new tasks independent of alias, old profile settings preserved");
        Expect(place.Violation("东") != null && place.Violation("北门口") != null && place.Violation("A2") != null, "exact Han count");
        foreach (var prompt in new[] { "不要只写编号。", "请解释“只要编号”是什么意思。", "只要编号和名称。", "每项只回答两个汉字。",
            "分别列出三个编号，只写编号。", "请同时写出预约号和仓储号。", "只输出编号，然后逐一解释。", "只写编号可以吗？",
            "翻译为英文：只要编号。", "解释一下为什么，别只给编号。", "原文：只返回订单号。", "只要编号，其他都可以。"})
            Expect(ChatOutputContract.Parse(prompt) is null, "not a one-cell request: " + prompt);
    }

    private static void GuidesExplicitSingleSentenceRepliesWithoutTruncating()
    {
        const string prompt = "请替我写一句简短回复，不要催同事，也不要新加承诺。";
        var contract = ChatOutputContract.Parse(prompt);
        Expect(contract is not null, "an explicit request to write one reply sentence must create a contract");
        Expect(contract!.PrepareRequest(prompt).Contains("只输出一句", StringComparison.Ordinal),
            "a one-sentence reply must be guided before the first request");
        Expect(contract.Violation("附件已请对方补发，目前还没收到。") is null,
            "a complete single sentence must pass");
        Expect(contract.Violation("附件已请对方补发。目前还没收到。")?.Contains("一句", StringComparison.Ordinal) == true,
            "two meaningful sentences must be repaired instead of silently truncating either one");
        var oneSentenceOnly = ChatOutputContract.Parse("只给一句话，不加解释。")!;
        Expect(oneSentenceOnly.PrepareRequest("只给一句话，不加解释。").Contains("只输出一句", StringComparison.Ordinal)
            && oneSentenceOnly.Violation("先核对条件。再给结论。") is not null,
            "only-one-sentence wording must guide and reject an added explanation sentence");
        Expect(ChatOutputContract.Parse("请解释“写一句简短回复”是什么意思。") is null,
            "a quoted format phrase remains an ordinary explanation request");
        Expect(ChatOutputContract.Parse("请解释“只给一句话，不加解释”是什么意思。") is null
            && ChatOutputContract.Parse("不要只给一句话，请完整说明。") is null
            && ChatOutputContract.Parse("不加解释。") is null,
            "quoted, negated, and explanation-only wording must not manufacture a sentence contract");
    }

    private static void EnforcesDialogueLiteralPrefixAndSentenceEnding()
    {
        const string prompt = "只输出两句中文舞台对白，不要标题、解释或旁白。第一句必须逐字为：\"周五之前给我答复。\"第二句必须以\"我知道，\"开头，包含原样短语\"别他妈再拖了\"，并以中文句号结束。不要输出引号。";
        var contract = ChatOutputContract.Parse(prompt);
        Expect(contract is not null, "explicit dialogue constraints must create a contract");
        var valid = "周五之前给我答复。\n我知道，别他妈再拖了。";
        Expect(contract!.Violation(valid) is null, "the worked dialogue must pass");
        Expect(contract.Violation("周五之前给我答复。我知道，别他妈再拖了。") is null, "two complete sentences on one line must still count as two sentences");
        Expect(contract.Violation("周五之前给我答复。\n我知道，别他妈再拖了。再等一下。")?.Contains("两句", StringComparison.Ordinal) == true, "three sentences on two lines must fail a two-sentence request");
        Expect(contract.Violation("周五之前给我答复。\n我知道，别他妈再拖了？")?.Contains("中文句号", StringComparison.Ordinal) == true, "a question mark must fail the requested Chinese full stop");
        Expect(contract.Normalize("周五之前给我答复。\n我知道，别他妈再拖了？") != valid, "a question must be rewritten instead of silently changing its sentence mood");
        Expect(contract.Violation("周五之前给我回复。\n我知道，别他妈再拖了。")?.Contains("第一句", StringComparison.Ordinal) == true, "a changed literal first line must fail");
        Expect(contract.Violation("标题\n" + valid) is not null, "do not silently ignore a title without punctuation");
    }

    private static void NormalizesOnlyExplicitlyRequestedOutputFormat()
    {
        var contract = ChatOutputContract.Parse("仅用\"顺序，结束时间\"作答。共有甲乙丙三厅。");
        Expect(contract is not null, "an output-only format must create a contract");
        Expect(contract!.Normalize("**甲丙乙，10:20**") == "甲丙乙，10:20", "format-only answers may remove an outer markdown wrapper");
        Expect(contract.Violation("甲丙乙，10:20") is null, "a two-field answer should pass");
        Expect(contract.Violation("顺序是甲丙乙，结束时间是10:20") is not null, "explanatory labels must fail an output-only format");
        Expect(contract.Violation("**顺序，结束时间：甲丙乙，10:20**") is not null,
            "labels and the answer cannot be accepted as a bare tuple");
        Expect(contract.Violation("参观顺序是甲丙乙，10:20") is not null, "no prose in the first field");
    }

    private static void SupportsOneLineOrderAndTimeWithoutInferringFacts()
    {
        var contract = ChatOutputContract.Parse("只输出一行，格式为三个展厅名称、中文逗号、24小时制结束时间，禁止解释。");
        Expect(contract is not null, "an explicit one-line format must create a contract");
        Expect(contract!.Violation("甲、丙、乙，14:36") is null, "a supplied order and time in the requested one-line form should pass");
        Expect(contract.Normalize("丙，甲，乙，14：36") == "丙、甲、乙，14:36", "separate items from fields without changing their order");
        Expect(contract.Normalize("梅，松，竹，08：07") == "梅、松、竹，08:07", "a different order and time must keep the exact values");
        Expect(contract.Normalize("丙、甲、乙，14:10、14:23、14:36") == "丙、甲、乙，14:36",
            "a complete chronological list for one route has one last finish time");
        Expect(contract.Normalize("甲、丙、乙，11:20、11:00、12:45") != "甲、丙、乙，12:45",
            "nonchronological alternatives must not be silently resolved");
        Expect(contract.Violation("甲、丙、乙，11:20、12:45") is not null,
            "two alternative times cannot be taken as three stage finishes");
        Expect(contract.Violation("松、竹，08:07") is not null, "a missing place must not pass as three names");
        Expect(contract.Normalize("**顺序：甲、丙、乙；结束时间：10:20**\n\n理由：按限制安排") == "甲、丙、乙，10:20", "normalization may extract existing labeled fields without inferring new values");
        Expect(contract.Normalize("顺序：甲、丙、乙；结束时间：10:20\n顺序：乙、甲、丙；结束时间：11:00") != "甲、丙、乙，10:20", "multiple candidate lines must not select one arbitrarily");
        Expect(contract.Violation("甲、丙、乙，14:36\n理由：略") is not null, "an explanation must fail the requested one-line form");
    }

    private static void ProtectsDialogueTranslationWhenOutputIsCopied()
    {
        const string request = @"把以下一句游戏对白翻译成简体中文，保留原样的控制符、数字和标点，只输出译文。原文：";
        const string source = @"\N[2]、もう遅いよ。\n明日の朝8時に駅で会おう。";
        var contract = ChatOutputContract.Parse(request + source);
        Expect(contract is not null && contract.Violation(source) is not null, "copied Japanese is not a translation");
        Expect(contract!.Violation(@"\N[2]、已经太晚啦。\n明天早上8点在车站碰头吧。") is null,
            "a translated answer with unchanged controls and numbers passes");
        Expect(contract.Normalize("已经太晚了。\n明天早上8点在车站碰头吧。") == @"\N[2]、已经太晚了。\n明天早上8点在车站碰头吧。",
            "restore protected spans by position for a line-by-line retry");
        Expect(contract.Violation("已经太晚了。\n明天早上9点在车站碰头吧。") is not null, "the model must not change the time");
        Expect(contract.Violation("已经太晚了。") is not null, "do not assemble a missing line");
        Expect(contract.Violation(@"\N[2]、已经太晚啦。明天早上8点见。") is not null, "a lost control must fail");
        var other = ChatOutputContract.Parse(request + @"\V[3]、それは4個だ。")!;
        Expect(other.Normalize("那是4个。") == @"\V[3]、那是4个。", "do not hard-code one control type");
        Expect(other.Violation(@"\V[3]、那是4个。") is null && other.Violation(@"\V[4]、那是4个。") is not null,
            "other control codes must also stay unchanged");
    }

    private static void LeavesUnrelatedAndApproximateRequestsUnconstrained()
    {
        Expect(ChatOutputContract.Parse("大约写两百字，解释这段程序。") is null, "approximate length is guidance, not a hard output contract");
        Expect(ChatOutputContract.Parse("第一段大约100到150字，第二段自行安排。") is null,
            "a range without an explicit whole-answer instruction must remain ordinary prose guidance");
        foreach (var text in new[] { "每段控制在60字以内。", "不要只写六句对白。", "请解释“只写六句对白”是什么意思。",
            "写一段100到150字左右的故事。", "每段字数100到150字。", "写三条短信，每条35字以内。", "他问我能否把内容压到60字以内，我该怎么回答？" })
            Expect(ChatOutputContract.Parse(text) is null, text);
        Expect(ChatOutputContract.Parse("上一句分两段来解释。") is null, "an incidental reference to a sentence and paragraph must not become a contract");
        Expect(ChatOutputContract.Parse("举一个例子，第一句要自然。") is null, "an incidental first-sentence mention must not become a sentence-count contract");
        Expect(ChatOutputContract.Parse("翻译：\\N[2]\\nHello") is null, "translation placeholders must not receive an unrelated output contract");
        Expect(ChatOutputContract.Parse("把这句话翻译成英语：请用中文分两段写，不超过180字。") is null,
            "source text in a translation is not an output constraint");
        Expect(ChatOutputContract.Parse("用 Python 写代码检测“不超过80字”。") is null, "do not interpret a string in code as a request");
        Expect(ChatOutputContract.Parse("写一个 C# 示例，结尾用句号。") is null, "a code request must not be modified as prose punctuation");
    }

    private static void Expect(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
