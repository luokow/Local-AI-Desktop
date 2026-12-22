using QwenLocalChat.Core;

namespace QwenLocalChat.Tests;

internal static class ChatThinkingPolicyTests
{
    public static void Run()
    {
        var profile = new TextModelProfile(
            "qwen-local",
            "Qwen4",
            "llama.cpp",
            new ModelServiceConfig { ModelAlias = "atomicchat:qwen4-35b-a3b-uncensored" });
        var enabled = new TextModelSettingsCard { AutoReasoning = true };
        Equal("off", ChatThinkingPolicy.Decide(profile, enabled, "请只用一句中文回答：23 加 19 等于多少？"),
            "single operation is a fast turn without a special request");
        Equal("low", ChatThinkingPolicy.Decide(profile, enabled, "乙必须在甲之后，丙不能在首尾。每厅走10分钟，给出顺序。"),
            "a new ordered constraint problem should get reasoning");

        Equal("off", ChatThinkingPolicy.Decide(profile, enabled, "写一段春天的短文"),
            "ordinary writing should explicitly avoid thinking");
        Equal("off", ChatThinkingPolicy.Decide(profile, enabled, "翻译为中文：Hello world"),
            "translation should explicitly avoid thinking");
        Equal("low", ChatThinkingPolicy.Decide(profile, enabled,
            "共有甲乙丙三厅，每厅参观10分钟，中间两次步行各3分钟。丙是第一个，甲紧跟着丙。下午两点开始。只输出顺序和结束时间。"),
            "ordered multi-step timing needs low thinking");
        Equal("low", ChatThinkingPolicy.Decide(profile, enabled, "请逐步计算 (19 乘以 27) 加 5，再减 8"),
            "multi-step calculation needs low thinking");
        Equal("off", ChatThinkingPolicy.Decide(profile, enabled, "23 加 19 等于多少？直接回答"),
            "one-step calculation must stay fast");
        Equal("off", ChatThinkingPolicy.Decide(profile, enabled,
            "第一句必须逐字为“周五之前给我答复。”第二句必须以“我知道，”开头，写两句对白。"),
            "format-constrained dialogue should not spend a reasoning budget");
        Equal("off", ChatThinkingPolicy.Decide(profile, enabled, "2026-12-12 写一篇推理小说"),
            "a date and a fiction genre should not be mistaken for a request to reason");
        Equal("off", ChatThinkingPolicy.Decide(profile, enabled,
            "2026-12-12 写一篇推理小说，不要思考，直接回答。"),
            "a fiction genre and an explicit no-thinking request must stay fast");
        Equal(null, ChatThinkingPolicy.Decide(profile, enabled with { AutoReasoning = false }, "23 加 19 等于多少"),
            "disabled automatic thinking must keep the existing manual behavior");

        var unrelated = profile with { Id = "other", Service = profile.Service with { ModelAlias = "other-local-model" } };
        Equal(null, ChatThinkingPolicy.Decide(unrelated, enabled, "请仔细思考后计算 19 乘以 27"),
            "automatic policy must not change unrelated models");

        var vision = profile with
        {
            Id = "qwen4-35b-vision",
            Service = profile.Service with { ModelAlias = "atomicchat:qwen4-35b-a3b-uncensored-vision" }
        };
        const string copy = "按右侧上方、右侧下方的顺序逐字抄录两处文字。";
        if (!ChatThinkingPolicy.SupportsOutputContract(vision))
            throw new InvalidOperationException("the original output contract must remain active");
        foreach (var variant in new[]
        {
            unrelated with { Service = profile.Service with { ModelAlias = "community:Qwen4-VL-Q4_K_M" } },
            unrelated with { Service = unrelated.Service with { ModelPath = @"D:\models\Custom-Qwen4-35B-A3B-Q5.gguf" } },
            unrelated with { Service = unrelated.Service with { ModelAlias = "local-qwen-4-edition" } }
        })
        {
            Equal("off", ChatThinkingPolicy.Decide(variant, enabled, copy), "a different Qwen4 build can transcribe directly");
            if (ChatThinkingPolicy.SupportsOutputContract(variant))
                throw new InvalidOperationException("thinking support must not opt new models into output rewriting");
            Equal("low", ChatThinkingPolicy.Decide(variant, enabled, copy + "再判断两个选项的排序。"),
                "a different build can still reason about the text");
            Equal(null, ChatThinkingPolicy.Decide(variant, enabled with { AutoReasoning = false }, copy),
                "do not override a manual choice on another build");
            Equal(null, ChatThinkingPolicy.Decide(variant, enabled with { Support = new() { Reasoning = false } }, copy),
                "do not send reasoning controls to an unsupported profile");
        }
        foreach (var alias in new[] { "qwen40-vision", "qwen4.5-test", "notqwen4-vl", "qwen3-vl" })
        {
            var other = unrelated with { Service = unrelated.Service with { ModelAlias = alias, ModelPath = @"D:\qwen4\other.gguf" } };
            Equal(null, ChatThinkingPolicy.Decide(other, enabled, copy), "folder names and similar model names are insufficient");
        }
        foreach (var question in new[]
        {
            "四本书红、蓝、绿、白从左到右排成一行。绿在红左边，白紧挨在蓝右边，红在蓝左边。只答从左到右的四个颜色字。",
            "十进制从1写到120（含首尾），数字1总共出现多少次？只答数字。",
            "某天是星期六，再过100天是星期几？只答星期几。",
            "有2个红球、3个蓝球，依次不放回随机抽两个球，两球同色的概率是多少？只答最简分数。",
            "今天是周三，往前推二十天是周几？",
            "从23:47开始，完成3段各18分钟的工作，段与段之间休息7分钟，最后一段结束就停止。结束时是次日几点几分？",
            "甲在乙之前，丙紧跟在甲后面，丁排最后。请给出出场顺序。",
            "原价先提高25%，再打八折，实付240元，原价多少元？",
            "所有梨都是水果。有些水果在冷库里。能否必然推出有些梨在冷库里？",
            "五张牌里抽两张，恰好一张是红色的可能性有多大？",
            "甲、乙、丙三人各选一张票。甲不选红票，乙选的票在丙之前，丙不选蓝票。红、蓝、绿三张票每张只被一人选。请判断三人分别选哪张票，只答顺序。",
            "三个人各带一种水果。小李不带苹果，小王不带梨也不带苹果，每种只能选一次。谁带香蕉？",
            "今天是周三，45天之后周几？不用解释，只答星期。",
            "每满20元得1分，满100元再加5分，买了两件各60元的商品，最后有多少积分？",
            "配一杯饮料需要果汁和苏打水按三比五混合。现有果汁二百一十毫升，最多能配出多少毫升饮料？只答数字。",
            "金色和银色彩纸的数量之比为 2∶7，共有 63 张。银色彩纸有几张？",
            "用 4:1 的比例混合，总共需要 250 克，分别要多少克？",
            "我在方格中心面朝北，前进两格，右转，前进一格，再左转，最后在哪个位置？",
            "从第12页到第38页，页码里一共有几个数字2？"
        })
        {
            Equal("low", ChatThinkingPolicy.Decide(vision, enabled, question), question);
            Equal("low", ChatThinkingPolicy.Decide(profile, enabled, question), question);
            Equal("off", ChatThinkingPolicy.Decide(vision, enabled, "直接回答。" + question), question);
            Equal(null, ChatThinkingPolicy.Decide(vision, enabled with { AutoReasoning = false }, question), question);
        }
        foreach (var ordinary in new[]
        {
            "今天星期几？", "我下周三有空，帮我写一段确认时间的短信。",
            "用通俗的话解释什么是概率。", "那第二个呢？", "从 1 到 100 随便选一个数。",
            "不用推理，周三过45天是周几？", "我只有一次机会，怎么办？", "2026-12-12 有几次会议？",
            "把每满20元得1分、满100元再加5分的规则改写成两句广告语。",
            "从车站左转，再右转。帮我翻成日文。", "写一段带有左转、右转和前进的舞台对白。",
            "三比五是什么意思？", "这场比赛比分三比五，帮我写一句鼓励的话。",
            "活动海报是 3:5 的比例，请给它写个标题。",
            "翻译成英文：今天周三，45天后是星期几？", "用两句话写一个有关概率和抽球的故事。",
            "把“甲在乙左边，丙在丁右边”改写得通顺一些。", "第一段介绍背景，第二段写至少两个建议。",
            "写一篇100到150字的故事，主人公从周一忙到周五。", "我存了两个文件，放在桌面左边的是哪一个？",
            "刚才那份清单最后说备用钥匙放在哪儿？只答具体位置，找不到就说不知道。"
        })
            Equal("off", ChatThinkingPolicy.Decide(vision, enabled, ordinary), ordinary);

        Equal("off", ChatThinkingPolicy.Decide(vision, enabled,
            "按左下姓名、底部对白、右侧上方选项、右侧下方选项的顺序逐字抄录四处文字。保持原语言，每行一处，不加字段名。"),
            "reading out text in a specified spatial order should use direct mode");
        Equal("off", ChatThinkingPolicy.Decide(vision, enabled,
            "按左上和右下的顺序原样抄录两处文字，每行一处。"),
            "a variant visual transcription remains a direct response");
        Equal("low", ChatThinkingPolicy.Decide(vision, enabled,
            "先逐字抄录左下姓名和右侧两个选项，再判断右侧选项从上到下的排序。"),
            "transcription followed by an ordering inference still needs reasoning");
        Equal("low", ChatThinkingPolicy.Decide(vision, enabled,
            "逐字抄录右侧两个选项，再计算它们的分数相差多少。"),
            "transcription followed by a calculation still needs reasoning");
        Equal("off", ChatThinkingPolicy.Decide(vision, enabled,
            "收件人已经回复，之后再确定时间。"),
            "an ordinary follow-up phrase must not gain reasoning from the transcription rule");
        Equal("off", ChatThinkingPolicy.Decide(vision, enabled,
            "逐字抄录左下姓名后不要判断，只保留原文。"),
            "a transcription that explicitly forbids a follow-up inference remains direct");
        Equal("low", ChatThinkingPolicy.Decide(vision, enabled,
            "逐字抄录图片里的日期。今天周三，45天后是周几？"),
            "a separate calendar question still needs reasoning");
        Equal("off", ChatThinkingPolicy.Decide(vision, enabled,
            "请按右侧上方和右侧下方的顺序逐字抄录两句原文，每行一句。"),
            "two positions determine how to read the text");
    }

    private static void Equal(string? expected, string? actual, string message)
    {
        if (!string.Equals(expected, actual, StringComparison.Ordinal))
            throw new InvalidOperationException($"{message}. Expected '{expected ?? "<null>"}', got '{actual ?? "<null>"}'.");
    }
}
