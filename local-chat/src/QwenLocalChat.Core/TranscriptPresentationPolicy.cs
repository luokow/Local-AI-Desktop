namespace QwenLocalChat.Core;

public static class TranscriptPresentationPolicy
{
    public const string AssistantLabel = "AI";

    public static bool IsAssistant(string label)
        => string.Equals(label, AssistantLabel, StringComparison.OrdinalIgnoreCase)
           || string.Equals(label, "Qwen", StringComparison.OrdinalIgnoreCase);

    public static bool CanCopy(string label)
        => IsAssistant(label) || CanEdit(label);

    public static bool CanEdit(string? label)
        => string.Equals(label, "你", StringComparison.Ordinal);

}
