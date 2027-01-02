using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

internal static class HanhuaApiApproval
{
    internal static async Task<HanhuaApiPolicy?> AskAsync(FrameworkElement owner, string detail, bool qwen, int previousLimit = 10)
    {
        if (owner.XamlRoot is null) return null;
        var limit = new TextBox { Header = Pick("本任务累计最多请求数（续做不清零）", "Maximum total requests for this task (includes earlier attempts)"), Text = previousLimit.ToString(System.Globalization.CultureInfo.InvariantCulture) };
        var domain = new TextBox { Header = Pick("领域提示（可选，请用英文，将发送给服务）", "Domain hint in English (optional, sent to provider)"), AcceptsReturn = true, TextWrapping = TextWrapping.Wrap };
        var examples = new TextBox { Header = Pick("例句（可选，每行用 | 分开原文和译文）", "Examples (optional: source | translation, one per line)"), AcceptsReturn = true, TextWrapping = TextWrapping.Wrap };
        AutomationProperties.SetAutomationId(limit, "HanhuaApiRequestLimit");
        AutomationProperties.SetAutomationId(domain, "HanhuaApiDomain");
        AutomationProperties.SetAutomationId(examples, "HanhuaApiExamples");
        var error = new TextBlock { TextWrapping = TextWrapping.Wrap };
        var content = new StackPanel { Spacing = 10 };
        content.Children.Add(new TextBlock { Text = detail, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true });
        content.Children.Add(limit);
        if (qwen) { content.Children.Add(domain); content.Children.Add(examples); }
        content.Children.Add(error);
        var dialog = new ContentDialog
        {
            XamlRoot = owner.XamlRoot, RequestedTheme = owner.ActualTheme,
            Tag = new FloatingPanel.Purpose("HanhuaApiSend"), Title = Pick("使用汉化 API？", "Use the translation API?"),
            Content = new ScrollViewer { Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                MaxHeight = Math.Clamp(owner.XamlRoot.Size.Height - 230, 130, 490), Content = content },
            PrimaryButtonText = Pick("允许本次翻译", "Allow translation"), CloseButtonText = Pick("取消", "Cancel"),
            DefaultButton = ContentDialogButton.Close,
        };
        AutomationProperties.SetAutomationId(dialog, "HanhuaApiSend");
        HanhuaApiPolicy? result = null;
        dialog.PrimaryButtonClick += (_, args) =>
        {
            var rows = new List<HanhuaApiExample>();
            if (!int.TryParse(limit.Text, out var max) || max < 1 || max > 100000 || domain.Text.Length + examples.Text.Length > 12000)
            {
                error.Text = Pick("请填写 1 至 100000 的请求上限；例句和提示合计不超过 12000 字。", "Enter a limit from 1 to 100000 and at most 12000 characters of examples and hints.");
                args.Cancel = true; return;
            }
            foreach (var line in examples.Text.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
            {
                var parts = line.Split('|');
                if (parts.Length != 2 || string.IsNullOrWhiteSpace(parts[0]) || string.IsNullOrWhiteSpace(parts[1]))
                {
                    error.Text = Pick("每条例句请用 | 分开原文和译文。", "Separate each source and translation with |.");
                    args.Cancel = true; return;
                }
                rows.Add(new(parts[0], parts[1]));
            }
            result = new(max, qwen ? domain.Text : "", qwen ? rows : []);
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary ? result : null;
    }
}
