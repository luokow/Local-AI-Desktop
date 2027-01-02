using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.Media.SpeechSynthesis;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private string _readingSpeed = "100";

    private async Task PreviewVoiceAsync(ConversationSession owner, string excerpt, Func<bool> stillCurrent)
    {
        if (_voiceDialog != null || !VoiceTarget(owner) || string.IsNullOrWhiteSpace(excerpt)) return;
        var body = new StackPanel { Spacing = 8 };
        var dialog = ChatDialog(UiLanguage.Pick("朗读校稿", "Proofread aloud"), body, "");
        dialog.CloseButtonText = UiLanguage.Pick("关闭", "Close");
        DialogAppearance.AllowPreviewDismiss(dialog);
        _voiceDialog = dialog;
        try
        {
            AddVoicePreview(body, dialog, owner, excerpt, stillCurrent);
            await dialog.ShowAsync();
        }
        catch (Exception)
        {
            if (VoiceTarget(owner)) ShowBriefNotice(UiLanguage.Pick("无法打开朗读，请直接核对选段。", "Read aloud unavailable. Review the selection on screen."));
        }
        finally
        {
            _voiceReader?.Stop();
            _voiceDialog = null;
        }
    }

    // The manuscript dialog already owns the live edited text. A second dialog would
    // have to dismiss it, losing unsaved edits or creating an implicit save.
    private void AddManuscriptVoice(StackPanel panel, ContentDialog dialog, TextBox editor,
        ConversationSession owner, Func<bool> current)
    {
        var open = MaterialAction(UiLanguage.Pick("朗读选段…", "Read selection…"), "ManuscriptReadSelection");
        open.AllowFocusOnInteraction = false;
        var area = new StackPanel { Spacing = 8 };
        panel.Children.Add(open);
        panel.Children.Add(area);
        void Reset()
        {
            if (area.Children.Count != 0)
            {
                _voiceReader?.Stop();
                area.Children.Clear();
            }
            open.IsEnabled = !string.IsNullOrWhiteSpace(editor.SelectedText);
        }
        editor.SelectionChanged += (_, _) => Reset();
        // Removing preview controls is unsafe during synchronous TextChanging.
        editor.TextChanged += (_, _) => Reset();
        Reset();
        open.Click += (_, _) =>
        {
            var text = editor.SelectedText;
            if (!current() || !VoiceTarget(owner) || string.IsNullOrWhiteSpace(text)) return;
            Reset();
            AddVoicePreview(area, dialog, owner, text, () => current() && editor.SelectedText == text);
            area.StartBringIntoView();
        };
    }

    private void AddVoicePreview(StackPanel panel, ContentDialog dialog, ConversationSession owner,
        string excerpt, Func<bool> current)
    {
        var preview = ChatField("VoicePreview", UiLanguage.Pick("本次选段", "Selected passage"), excerpt, multiline: true);
        preview.IsReadOnly = true;
        preview.FontSize = InputBox.FontSize;
        preview.MaxHeight = 128;
        panel.Children.Add(preview);

        VoiceInformation[] voices;
        try { voices = SpeechSynthesizer.AllVoices.ToArray(); }
        catch (Exception) { voices = []; }
        var status = Identify(ChatNote(""), "VoiceStatus");
        AutomationProperties.SetLiveSetting(status, AutomationLiveSetting.Polite);
        if (voices.Length == 0 || HostWindow is not { } window)
        {
            status.Text = UiLanguage.Pick("本机朗读不可用。可直接核对上方选段，原稿不变。",
                "No local voice available. Review the passage above. Your draft stays unchanged.");
            panel.Children.Add(status);
            return;
        }
        var language = excerpt.Any(c => c is >= '\u3400' and <= '\u9fff') ? "zh-" : "en-";
        var suggested = voices.FirstOrDefault(v => v.Language.StartsWith(language, StringComparison.OrdinalIgnoreCase));
        var choice = ChatChoice(UiLanguage.Pick("本机声音", "Installed voice"), "VoiceChoice",
            voices.Select(v => (v.Id, $"{v.DisplayName}  {v.Language}")), suggested?.Id ?? voices[0].Id);
        if (suggested == null)
        {
            choice.SelectedIndex = -1;
            choice.PlaceholderText = UiLanguage.Pick("选择已安装的声音", "Choose an installed voice");
        }
        var speedLabel = UiLanguage.Pick("语速", "Speed");
        var speed = ChatChoice(speedLabel, "VoiceSpeed",
            [("80", "0.8×"), ("90", "0.9×"), ("100", "1×"), ("110", "1.1×"), ("125", "1.25×"), ("150", "1.5×")],
            _readingSpeed);
        AutomationProperties.SetName(speed, speedLabel);
        speed.SelectionChanged += (_, _) =>
        {
            if (ChoiceKey(speed) is { Length: > 0 } key) _readingSpeed = key;
        };
        var voiceSettings = ArtPair(choice, speed);
        voiceSettings.ColumnDefinitions[0].Width = new GridLength(2, GridUnitType.Star);
        panel.Children.Add(voiceSettings);
        var play = MaterialAction(UiLanguage.Pick("朗读", "Play"), "VoicePlay");
        var pause = MaterialAction(UiLanguage.Pick("暂停", "Pause"), "VoicePause");
        var stop = MaterialAction(UiLanguage.Pick("停止", "Stop"), "VoiceStop");
        var actions = new ChipWrapPanel { HorizontalSpacing = 8, VerticalSpacing = 4, Children = { play, pause, stop } };
        panel.Children.Add(actions);
        panel.Children.Add(status);
        bool released = false;
        var reader = new PassageReader(() => !released && VoiceTarget(owner) && preview.IsLoaded && current());
        _voiceReader = reader;
        void Refresh()
        {
            if (_disposed) return;
            var state = reader.State;
            bool active = state is PassageState.Playing or PassageState.Paused or PassageState.Preparing;
            choice.IsEnabled = !active;
            speed.IsEnabled = !active;
            play.IsEnabled = !active && choice.SelectedIndex >= 0;
            pause.IsEnabled = state is PassageState.Playing or PassageState.Paused;
            stop.IsEnabled = active;
            var label = state == PassageState.Paused ? UiLanguage.Pick("继续", "Resume") : UiLanguage.Pick("暂停", "Pause");
            pause.Content = label;
            AutomationProperties.SetName(pause, label);
            status.Text = state switch
            {
                PassageState.Preparing => UiLanguage.Pick("正在本机准备声音…", "Preparing on this PC…"),
                PassageState.Playing => UiLanguage.Pick("正在朗读选段。", "Reading the selected passage."),
                PassageState.Paused => UiLanguage.Pick("已暂停。", "Paused."),
                PassageState.Stopped => UiLanguage.Pick("已停止。", "Stopped."),
                PassageState.Finished => UiLanguage.Pick("已读完。", "Finished."),
                PassageState.Failed => UiLanguage.Pick("无法朗读。请检查输出设备、换一个声音或缩短选段，也可直接看稿。",
                    "Cannot play. Check audio output, try a different voice or a shorter passage, or review on screen."),
                _ when choice.SelectedIndex < 0 => UiLanguage.Pick("未匹配到声音，请手选已装声音或直接看稿。",
                    "No matching voice. Choose an installed voice or review on screen."),
                _ => UiLanguage.Pick("只朗读上方选段。若没有对应语言的声音，可直接看稿。",
                    "Only the passage above will play. If your language is unavailable, review it on screen.")
            };
        }
        Refresh();
        reader.Changed += Refresh;
        choice.SelectionChanged += (_, _) => Refresh();
        play.Click += async (_, _) =>
        {
            if (choice.SelectedIndex < 0) return;
            var voice = voices[choice.SelectedIndex];
            double rate = int.Parse(_readingSpeed, System.Globalization.CultureInfo.InvariantCulture) / 100.0;
            await reader.StartAsync(excerpt, (selected, token) =>
                WindowsPassageAudio.PrepareAsync(selected, voice, rate, DispatcherQueue, token));
        };
        pause.Click += (_, _) => reader.TogglePause();
        stop.Click += (_, _) => reader.Stop();
        void ActivationChanged(object sender, WindowActivatedEventArgs args)
        {
            if (args.WindowActivationState == WindowActivationState.Deactivated) reader.Stop();
        }
        void Release()
        {
            released = true;
            reader.Changed -= Refresh;
            reader.Stop();
            if (ReferenceEquals(_voiceReader, reader)) _voiceReader = null;
            window.Activated -= ActivationChanged;
            dialog.Closing -= Closing;
        }
        void Closing(ContentDialog sender, ContentDialogClosingEventArgs args) => Release();
        preview.Loaded += (_, _) =>
        {
            if (!released) window.Activated += ActivationChanged;
        };
        preview.Unloaded += (_, _) => Release();
        dialog.Closing += Closing;
    }
}
