using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

/// <summary>
/// Supplies the product-owned empty-state copy for the current display language.
/// A saved override always wins, even if it happens to match a built-in value.
/// </summary>
internal static class UiWorkspaceText
{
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
            _ => preferences.PageTextFor(workspace)
        };
    }
}
