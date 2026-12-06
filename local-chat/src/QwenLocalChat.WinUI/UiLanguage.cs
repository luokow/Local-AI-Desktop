using System.Diagnostics;
using System.Globalization;
using Microsoft.Windows.Globalization;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class UiLanguage
{
    internal const string Chinese = "zh-CN";
    internal const string English = "en-US";
    internal static string Selected { get; private set; } = Chinese;
    internal static bool IsEnglish { get; private set; }
    internal static string Pick(string chinese, string english) => IsEnglish ? english : chinese;

    private static string PreferencePath() =>
        Path.Combine(AppPaths.Discover().LocalChatRoot, "data", "ui-language.txt");

    internal static void Initialize()
    {
        try
        {
            var path = PreferencePath();
            if (File.Exists(path) && File.ReadAllText(path).Trim() == English)
                Selected = English;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            Trace.WriteLine($"Cannot read interface language: {error.Message}");
        }
        IsEnglish = Selected == English;
        ApplicationLanguages.PrimaryLanguageOverride = Selected;
        CultureInfo.DefaultThreadCurrentUICulture = CultureInfo.GetCultureInfo(Selected);
    }

    internal static void Save(string language)
    {
        if (language is not (Chinese or English)) throw new ArgumentOutOfRangeException(nameof(language));
        if (language == Selected) return;
        var path = PreferencePath();
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temporary, language);
            File.Move(temporary, path, overwrite: true);
            Selected = language;
        }
        finally
        {
            File.Delete(temporary);
        }
    }
}
