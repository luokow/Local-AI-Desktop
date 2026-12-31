using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

/// <summary>
/// Supplies the product-owned empty-state copy for the current display language.
/// A saved override always wins, even if it happens to match a built-in value.
/// </summary>
internal static class UiWorkspaceText
{
    internal static string DefaultAction(string workspace) => workspace switch
    {
        "video" => UiLanguage.Pick("生成视频", "Generate video"),
        "hanhua" => UiLanguage.Pick("开始汉化", "Start translation"),
        "image" => UiLanguage.Pick("生成图片", "Generate"),
        _ => UiLanguage.Pick("发送", "Send")
    };

    internal static string DefaultEntry(string workspace) => workspace == "video"
        ? UiLanguage.Pick("进入创作", "Open studio") : UiLanguage.Pick("选择目录", "Choose folder");

    internal static string ActionLabel(string workspace)
        => AppearanceController.Current.ButtonTextFor(workspace).Action is { Length: > 0 } custom
            ? custom : DefaultAction(workspace);

    internal static string EntryLabel(string workspace, WorkspaceButtonText buttons)
        => buttons.Entry.Length > 0 ? buttons.Entry : DefaultEntry(workspace);

    internal static string HomeLabel(string workspace, WorkspaceButtonText buttons)
        => workspace is "video" or "hanhua"
            ? EntryLabel(workspace, buttons) + "  →"
            : (buttons.Action.Length > 0 ? buttons.Action : DefaultAction(workspace));

    public static WorkspacePageText For(AppearancePreferences preferences, string workspace)
    {
        if (!UiLanguage.IsEnglish || preferences.PageTextOverrides.ContainsKey(workspace))
            return preferences.PageTextFor(workspace);

        return workspace switch
        {
            "chat" => new WorkspacePageText("CONVERSATION", "What would you like to discuss today?",
                "Start with a question, or attach a file.", "Ready"),
            "video" => new WorkspacePageText("VIDEO", "What would you like to create?",
                "Describe the scene, camera, and sound. Your video will appear here.", "Ready"),
            "hanhua" => new WorkspacePageText("TRANSLATION", "From source text to translation",
                "Select a game or image folder to start translating.", "Ready"),
            "image" => new WorkspacePageText("IMAGE", "What would you like to create?",
                "Describe the subject, lighting, and composition. Your image will appear here.", "Ready"),
            _ => preferences.PageTextFor(workspace)
        };
    }
}
