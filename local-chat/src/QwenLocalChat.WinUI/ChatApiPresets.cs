using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal sealed record ChatApiPreset(string Name, ChatApiProtocol Protocol, string Address);

internal static class ChatApiPresets
{
    // Presets fill editable fields only. Stored requests depend on protocol + URI, never an index or service name.
    internal static IReadOnlyList<ChatApiPreset> All => UiLanguage.IsEnglish ? English : Chinese;

    private static readonly ChatApiPreset[] Chinese = Build(false);
    private static readonly ChatApiPreset[] English = Build(true);

    private static ChatApiPreset[] Build(bool en) =>
    [
        new(en ? "Custom Chat (Bearer)" : "自定义 Chat（Bearer）", ChatApiProtocol.ChatCompletions, ""),
        new("OpenAI Chat Completions", ChatApiProtocol.OpenAIChat, "https://api.openai.com/v1"),
        new("OpenAI Responses", ChatApiProtocol.Responses, "https://api.openai.com/v1"),
        new("Anthropic Claude Messages", ChatApiProtocol.Anthropic, "https://api.anthropic.com/v1"),
        new("Google Gemini", ChatApiProtocol.Gemini, "https://generativelanguage.googleapis.com/v1beta"),
        new("Azure OpenAI v1 (api-key)", ChatApiProtocol.AzureOpenAI, ""),
        new(en ? "Custom Chat (x-api-key)" : "自定义 Chat（x-api-key）", ChatApiProtocol.XApiKeyChat, ""),
        new("DeepSeek", ChatApiProtocol.ChatCompletions, "https://api.deepseek.com"),
        new(en ? "Kimi (China)" : "Kimi（中国大陆）", ChatApiProtocol.ChatCompletions, "https://api.moonshot.cn/v1"),
        new(en ? "Kimi (International)" : "Kimi（国际）", ChatApiProtocol.ChatCompletions, "https://api.moonshot.ai/v1"),
        new(en ? "Qwen (Beijing, shared)" : "通义千问（百炼北京公共地址）", ChatApiProtocol.ChatCompletions, "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        new(en ? "Zhipu GLM" : "智谱 GLM", ChatApiProtocol.ChatCompletions, "https://open.bigmodel.cn/api/paas/v4"),
        new(en ? "SiliconFlow (China)" : "硅基流动（中国大陆）", ChatApiProtocol.ChatCompletions, "https://api.siliconflow.cn/v1"),
        new("OpenRouter", ChatApiProtocol.ChatCompletions, "https://openrouter.ai/api/v1"),
        new("xAI Grok Responses", ChatApiProtocol.Responses, "https://api.grok.com/v1")
    ];
}
