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
    }

    private static void Equal(string? expected, string? actual, string message)
    {
        if (!string.Equals(expected, actual, StringComparison.Ordinal))
            throw new InvalidOperationException($"{message}. Expected '{expected ?? "<null>"}', got '{actual ?? "<null>"}'.");
    }
}
