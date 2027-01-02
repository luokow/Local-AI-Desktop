using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private async void ApiReferenceVideoButton_Click(object sender, RoutedEventArgs e)
    {
        if (!IsApiVideoDraft || ActiveSession.ApiPending != null || HasPendingWork || _preparingTake || XamlRoot == null) return;
        var owner = ActiveSession;
        var scope = owner.ApiScopeId;
        var existing = _apiVideoOptions.GetValueOrDefault((owner.Id, scope!));
        var url = new TextBox { Header = Pick("公开视频 HTTPS 地址", "Public video HTTPS URL"), Text = existing?.Url ?? "", TextWrapping = TextWrapping.Wrap };
        var seconds = new TextBox { Header = Pick("原视频时长（向上取整秒）", "Source duration (round up to whole seconds)"), Text = existing?.Seconds.ToString() ?? "" };
        var audio = new TextBox { Header = Pick("公开音频 HTTPS 地址（可选）", "Public audio HTTPS URL (optional)"), Text = existing?.AudioUrl ?? "", TextWrapping = TextWrapping.Wrap };
        var audioSeconds = new TextBox { Header = Pick("音频时长（向上取整秒）", "Audio duration (round up to whole seconds)"), Text = existing?.AudioSeconds.ToString() ?? "" };
        var adaptive = new CheckBox { Content = Pick("自适应比例", "Adaptive aspect ratio"), IsChecked = existing?.Adaptive == true };
        var smart = new CheckBox { Content = Pick("智能时长（由服务决定）", "Smart duration (provider chooses)"), IsChecked = existing?.SmartDuration == true };
        AutomationProperties.SetAutomationId(url, "ApiReferenceVideoUrl");
        AutomationProperties.SetAutomationId(seconds, "ApiReferenceVideoSeconds");
        AutomationProperties.SetAutomationId(audio, "ApiReferenceAudioUrl");
        AutomationProperties.SetAutomationId(audioSeconds, "ApiReferenceAudioSeconds");
        AutomationProperties.SetAutomationId(adaptive, "ApiAdaptiveRatio");
        AutomationProperties.SetAutomationId(smart, "ApiSmartDuration");
        var hint = new TextBlock { TextWrapping = TextWrapping.Wrap, Text = Pick(
            "仅万相 3.0；参考素材限文字模式。视频须为 MP4/MOV、1–15 秒、至少 16 帧/秒、每边 240–4096 像素、比例不超过 8、最多 100 MB；音频须为 WAV/MP3、1–15 秒、最多 15 MB。原片与新片总长不超过 30 秒。地址仅保留在本次运行内；留空清除。智能时长由服务决定，成片长短及费用事先未知。",
            "Wan 3.0 only; references require text mode. Video: MP4/MOV, 1–15 seconds, at least 16 fps, 240–4096 px per side, aspect at most 8 and at most 100 MB. Audio: WAV/MP3, 1–15 seconds, at most 15 MB. Input video plus output must be at most 30 seconds. URLs stay in memory only; leave blank to clear. Smart duration is chosen by the provider, so length and cost are unknown in advance.") };
        var body = new StackPanel { Spacing = 10, Children = { hint, url, seconds, audio, audioSeconds, adaptive, smart } };
        var dialog = new ContentDialog { XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Title = Pick("本次视频参考", "Video reference for this request"),
            Content = new ScrollViewer { Content = body, MaxHeight = Math.Clamp(XamlRoot.Size.Height - 230, 130, 490) },
            PrimaryButtonText = Pick("应用", "Apply"), CloseButtonText = Pick("取消", "Cancel"), DefaultButton = ContentDialogButton.Close };
        AutomationProperties.SetAutomationId(dialog, "ApiReferenceVideoDialog");
        dialog.PrimaryButtonClick += (_, args) =>
        {
            bool Bad(TextBox address, TextBox duration) => !string.IsNullOrWhiteSpace(address.Text) &&
                (!MediaApiClient.ValidPublicVideoReference(address.Text.Trim()) || !int.TryParse(duration.Text, out var n) || n is < 1 or > 15);
            if (Bad(url, seconds) || Bad(audio, audioSeconds))
            {
                args.Cancel = true;
                hint.Text = Pick("请填写公开 HTTPS 地址及 1–15 的整数秒；或留空地址清除。", "Enter a public HTTPS URL and 1–15 whole seconds, or leave the URL blank to clear.");
            }
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || _detaching || ActiveSession != owner ||
            owner.ApiPending != null || owner.ApiScopeId != scope || !IsApiVideoDraft || HasPendingWork) return;
        string? video = string.IsNullOrWhiteSpace(url.Text) ? null : url.Text.Trim();
        string? sound = string.IsNullOrWhiteSpace(audio.Text) ? null : audio.Text.Trim();
        ApiVideoOptions? updated = video == null && sound == null && adaptive.IsChecked != true && smart.IsChecked != true ? null :
            new(owner.Id, scope!, video, video == null ? null : int.Parse(seconds.Text), sound,
                sound == null ? null : int.Parse(audioSeconds.Text), adaptive.IsChecked == true, smart.IsChecked == true);
        if (updated == null) _apiVideoOptions.Remove((owner.Id, scope!));
        else _apiVideoOptions[(owner.Id, scope!)] = updated;
        ShowVersionMessage(updated == null ? Pick("已清除本次云端选项。", "Cloud options cleared.") :
            Pick("云端选项仅保留在本次运行内，生成前还会确认。", "Cloud options stay in memory and will be confirmed before sending."));
    }
}
