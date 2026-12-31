using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private bool _editingHomeVideo;

    private void RefreshVideoHomeParameters()
    {
        if (_disposed || SelectedWorkspace != VideoModeItem || VideoPanel?.HomeParameters() is not { } draft) return;
        var settings = draft.Values;
        var frame = $"{settings.Width} × {settings.Height}";
        if (draft.Remote && settings.Width > 0 && settings.Height > 0)
        {
            var actual = VideoApiPlan.Frame(settings.Width, settings.Height);
            frame = $"{actual.Resolution}  {actual.Ratio}";
        }
        var automatic = draft.SupportsTuning && draft.Displayed.UsesAutomaticDuration();
        var duration = UiLanguage.Pick($"{settings.DurationSeconds} 秒", $"{settings.DurationSeconds} s");
        if (automatic) duration = UiLanguage.Pick("自动 ", "Auto ") + duration;
        var seed = settings.RandomSeed ? UiLanguage.Pick("随机种子", "Random seed")
            : UiLanguage.Pick($"种子 {settings.Seed}", $"Seed {settings.Seed}");
        var sampling = draft.Remote ? "" : UiLanguage.Pick($"{settings.Steps} 步  ", $"{settings.Steps} steps  ");
        var summary = $"{frame}  {duration}\n{sampling}{seed}";
        if (VideoHomeNext.Text != summary) VideoHomeNext.Text = VideoCompactSettings.Text = summary;
        var help = UiLanguage.Pick("本稿视频参数", "Video parameters for this draft") + "\n" + summary;
        foreach (var button in new[] { VideoHomeParameters, VideoCompactParameters })
        {
            button.IsEnabled = draft.CanEdit;
            AutomationProperties.SetName(button, help);
            ToolTipService.SetToolTip(button, help);
        }
    }

    private async void VideoHomeParameters_Click(object sender, RoutedEventArgs args)
    {
        if (_editingHomeVideo || _disposed || !IsStudioHome || SelectedWorkspace != VideoModeItem ||
            VideoPanel?.HomeParameters() is not { CanEdit: true } draft) return;
        _editingHomeVideo = true;
        try { await EditHomeVideoAsync(draft); }
        catch (Exception error)
        {
            if (!_disposed) SetNotice(UiLanguage.Pick("无法编辑视频参数。", "Could not edit video parameters. ") + error.Message, ErrorText);
        }
        finally { _editingHomeVideo = false; }
    }

    private async Task EditHomeVideoAsync(VideoGenerationPanel.HomeDraft draft)
    {
        var caps = draft.Limits;
        var current = draft.Values;
        bool remote = draft.Remote, tune = draft.SupportsTuning;
        var body = new StackPanel { Spacing = 10 };
        var dialog = ParameterDialog(UiLanguage.Pick("本稿视频参数", "Video parameters for this draft"), "video-home-parameters", body);
        var width = ImageField("VideoHomeWidth", remote ? UiLanguage.Pick("参考宽度", "Width hint") : UiLanguage.Pick("宽度 (px)", "Width (px)"));
        var height = ImageField("VideoHomeHeight", remote ? UiLanguage.Pick("参考高度", "Height hint") : UiLanguage.Pick("高度 (px)", "Height (px)"));
        var seconds = ImageField("VideoHomeDuration", UiLanguage.Pick("时长（秒）", "Duration (s)"));
        var steps = ImageField("VideoHomeSteps", UiLanguage.Pick("采样步数", "Steps"));
        var seed = ImageField("VideoHomeSeed", UiLanguage.Pick("种子", "Seed"));
        var strength = ImageField("VideoHomeStrength", UiLanguage.Pick("LoRA 强度", "LoRA strength"));
        var resources = Application.Current.Resources;
        CheckBox Toggle(string id, string label)
        {
            var toggle = Identify(new CheckBox
            {
                Content = label, Style = (Style)resources["StableCheckBoxStyle"],
                MinWidth = 0, VerticalAlignment = VerticalAlignment.Bottom
            }, id);
            ReadingTypography.SetInterfaceSize(toggle, 14);
            AutomationProperties.SetName(toggle, label);
            return toggle;
        }
        var random = Toggle("VideoHomeRandom", UiLanguage.Pick("每次随机", "Randomize"));
        var autoTime = Toggle("VideoHomeAutoDuration", UiLanguage.Pick("自动时长", "Auto duration"));
        var autoQuality = Toggle("VideoHomeAutoQuality", UiLanguage.Pick("自动画质", "Auto quality"));
        var lora = Toggle("VideoHomeLora", UiLanguage.Pick("启用 LoRA", "Use LoRA"));
        var hint = Identify(new TextBlock { TextWrapping = TextWrapping.Wrap, Style = (Style)resources["DialogBodyTextStyle"] }, "VideoHomeHint");
        AutomationProperties.SetLiveSetting(hint, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
        var actions = new ChipWrapPanel { HorizontalSpacing = 6, VerticalSpacing = 6 };
        foreach (var (key, label) in new[] { ("landscape", "16:9"), ("portrait", "9:16"), ("square", "1:1") })
        {
            actions.Children.Add(ParameterCommand("VideoHome_" + key, label, () =>
            {
                int edge = int.TryParse(width.Text, out int w) && int.TryParse(height.Text, out int h)
                    ? Math.Clamp(Math.Max(w, h), caps.MinimumDimension, caps.MaximumDimension) : Math.Max(current.Width, current.Height);
                var frame = VideoGenerationPanel.FitVideoAspect(key, edge, caps, remote);
                width.Text = frame.Width.ToString();
                height.Text = frame.Height.ToString();
                autoQuality.IsChecked = false;
            }));
        }
        actions.Children.Add(ParameterCommand("VideoHomeSwap", UiLanguage.Pick("交换宽高", "Swap sides"), () =>
        {
            (width.Text, height.Text) = (height.Text, width.Text);
        }));
        body.Children.Add(actions);
        body.Children.Add(ParameterPair(width, height));
        body.Children.Add(remote ? seconds : ParameterPair(seconds, steps));
        if (tune) body.Children.Add(ParameterPair(autoTime, autoQuality));
        body.Children.Add(ParameterPair(seed, random));
        if (tune) body.Children.Add(ParameterPair(strength, lora));
        body.Children.Add(hint);

        bool filling = false, reset = false;
        VideoGenerationSettings? pending = null;
        string quality = draft.Displayed.QualityMode ?? VideoQuality.Manual;
        void Validate()
        {
            if (filling) return;
            seed.IsEnabled = random.IsChecked != true;
            strength.IsEnabled = lora.IsChecked == true;
            int.TryParse(width.Text, out var w);
            int.TryParse(height.Text, out var h);
            int.TryParse(seconds.Text, out var sec);
            int.TryParse(steps.Text, out var count);
            bool validSeed = int.TryParse(seed.Text, out var fixedSeed) && fixedSeed >= 0;
            bool validLora = double.TryParse(strength.Text, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture,
                out var factor) && factor is >= 0 and <= 1;
            string? problem = null;
            bool Size(int n) => n >= caps.MinimumDimension && n <= caps.MaximumDimension && n % caps.DimensionStep == 0;
            if (!Size(w) || !Size(h))
                problem = remote ? UiLanguage.Pick($"参考宽高范围为 {caps.MinimumDimension}–{caps.MaximumDimension}。", $"Use {caps.MinimumDimension}–{caps.MaximumDimension} for each size hint.")
                    : UiLanguage.Pick($"宽高须为 {caps.MinimumDimension}–{caps.MaximumDimension} 之间的 {caps.DimensionStep} 的倍数。",
                        $"Use multiples of {caps.DimensionStep} from {caps.MinimumDimension} to {caps.MaximumDimension}.");
            else if ((long)w * h > caps.MaximumPixels)
                problem = UiLanguage.Pick($"总像素不能超过 {caps.MaximumPixels:N0}。", $"Use at most {caps.MaximumPixels:N0} pixels.");
            else if (sec < caps.MinimumDurationSeconds || sec > caps.MaximumDurationSeconds)
                problem = UiLanguage.Pick($"时长须为 {caps.MinimumDurationSeconds}–{caps.MaximumDurationSeconds} 秒。",
                    $"Enter {caps.MinimumDurationSeconds}–{caps.MaximumDurationSeconds} seconds.");
            else if (!remote && (count < caps.MinimumSteps || count > caps.MaximumSteps))
                problem = UiLanguage.Pick($"步数须为 {caps.MinimumSteps}–{caps.MaximumSteps}。",
                    $"Enter {caps.MinimumSteps}–{caps.MaximumSteps} steps.");
            else if (seed.IsEnabled && !validSeed)
                problem = UiLanguage.Pick("固定种子请填 0–2147483647 的整数。", "Use a whole seed from 0 to 2147483647.");
            else if (tune && strength.IsEnabled && !validLora)
                problem = UiLanguage.Pick("LoRA 强度须在 0 到 1 之间。", "Use a LoRA strength from 0 to 1.");
            dialog.IsPrimaryButtonEnabled = problem == null;
            if (problem != null)
            {
                hint.Text = problem;
                pending = null;
                return;
            }
            if (remote)
            {
                var actual = VideoApiPlan.Frame(w, h);
                hint.Text = UiLanguage.Pick($"本稿将提交 {actual.Resolution} · {actual.Ratio}，时长 {sec} 秒。", $"This draft will send {actual.Resolution} · {actual.Ratio}, {sec} s.");
            }
            else hint.Text = tune && (autoQuality.IsChecked == true || autoTime.IsChecked == true)
                ? UiLanguage.Pick("自动项随描述和素材调整。改宽高或步数会固定画质，改秒数会固定时长。", "Automatic values follow the prompt and media. Editing size or steps fixes quality. Editing seconds fixes duration.")
                : UiLanguage.Pick("只修改当前稿。新稿默认值可在视频模型设置中调整。", "Only this draft changes. Set defaults in Video models.");
            pending = current with
            {
                Width = w, Height = h, DurationSeconds = sec, Steps = remote ? current.Steps : count,
                RandomSeed = !seed.IsEnabled, Seed = seed.IsEnabled ? fixedSeed : current.Seed,
                LoraEnabled = tune ? strength.IsEnabled : current.LoraEnabled,
                LoraStrength = tune && strength.IsEnabled ? factor : current.LoraStrength
            };
        }

        void Fill(VideoGenerationSettings source, bool defaults)
        {
            filling = true;
            width.Text = source.Width.ToString();
            height.Text = source.Height.ToString();
            seconds.Text = source.DurationSeconds.ToString();
            steps.Text = source.Steps.ToString();
            seed.Text = source.Seed.ToString();
            strength.Text = source.LoraStrength.ToString("G", CultureInfo.InvariantCulture);
            random.IsChecked = source.RandomSeed;
            lora.IsChecked = source.LoraEnabled;
            var standard = VideoGenerationSettings.SafeDefaults;
            autoTime.IsChecked = tune && defaults ? source.DurationSeconds == standard.DurationSeconds : draft.Displayed.UsesAutomaticDuration();
            autoQuality.IsChecked = tune && defaults
                ? source.Width == standard.Width && source.Height == standard.Height && source.Steps == standard.Steps
                : quality != VideoQuality.Manual;
            reset = defaults;
            filling = false;
            Validate();
        }
        body.Children.Add(ParameterCommand("VideoHomeReset", UiLanguage.Pick("恢复模型默认值", "Use model defaults"), () => Fill(draft.Defaults, true)));
        foreach (var field in new[] { width, height, seconds, steps, seed, strength })
            field.TextChanging += (sender, _) =>
            {
                if (filling) return;
                reset = false;
                if (sender == seconds) autoTime.IsChecked = false;
                if (sender == width || sender == height || sender == steps) autoQuality.IsChecked = false;
                Validate();
            };
        foreach (var toggle in new[] { random, autoTime, autoQuality, lora })
        {
            toggle.Checked += (_, _) => { if (!filling) reset = false; Validate(); };
            toggle.Unchecked += (_, _) => { if (!filling) reset = false; Validate(); };
        }
        Fill(current, false);
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || pending == null ||
            _disposed || SelectedWorkspace != VideoModeItem || !IsStudioHome) return;
        if (autoQuality.IsChecked != true) quality = VideoQuality.Manual;
        else if (quality == VideoQuality.Manual || reset && tune) quality = VideoQuality.Auto;
        var warning = VideoPanel.CommitHomeParameters(draft, pending, autoTime.IsChecked == true, quality, reset);
        if (warning != null) SetNotice(warning, ErrorText);
        RefreshVideoHomeParameters();
    }
}
