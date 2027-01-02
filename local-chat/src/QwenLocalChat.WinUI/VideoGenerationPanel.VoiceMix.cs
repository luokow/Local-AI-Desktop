using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private async void VideoVoiceMixButton_Click(object sender, RoutedEventArgs e)
    {
        if (_checkingVersion || _clipOperation != null || _detaching || _preparingTake || IsActiveSessionGenerating ||
            IsActiveSessionQueued || _sessionStore == null || _sessions.Sessions.Count == 0) return;
        var owner = ActiveSession;
        var picture = owner.SelectedVersion;
        var profile = CurrentProfileOrNull();
        if (picture == null || profile == null || picture.OutputPath != _previewOutputPath) return;
        var serial = _previewLoadVersion;
        bool Current() => !_detaching && _previewLoadVersion == serial && StillSelected(owner,picture) &&
            ActiveSession == owner && CurrentProfileOrNull()?.Id == profile.Id && !IsActiveSessionGenerating && !IsActiveSessionQueued;
        var candidates = owner.Versions.Where(v => v.Id != picture.Id && v.Edit?.Film is { } film &&
            film.LastVoice is { VoiceEngine: VideoFinish.RecordedH3 } voice && film.HasRecordingFor(voice)).ToArray();
        if (candidates.Length == 0)
        {
            ShowVersionMessage(Pick("没有另一版可独立取出的 H3 朗读。混在成片里的声音无法安全拆出。", "No other take has a separate H3 recording. Mixed audio cannot be separated safely."));
            return;
        }
        var picker = new ComboBox { Header = Pick("独立朗读来自哪一版", "Version containing the separate voice"), HorizontalAlignment = HorizontalAlignment.Stretch };
        AutomationProperties.SetAutomationId(picker,"VideoVoiceMixSource");
        foreach (var candidate in candidates)
            picker.Items.Add(new ComboBoxItem { Tag = candidate.Id, Content = TakeLabel(owner.Versions.ToList().IndexOf(candidate)+1) });
        picker.SelectedIndex = 0;
        var note = new TextBlock { TextWrapping = TextWrapping.Wrap, Text = Pick(
            "保留当前画面及其原声，叠加所选版单独留存的 H3 朗读。原声若已混有人声或音乐，这些声音仍会保留，无法自动拆分。只接受时长与朗读时间吻合的版本；若叠加过载则停止，原片不变。",
            "Keep the current picture and its original soundtrack, and add the chosen take's separately retained H3 voice. Speech or music already mixed into the original will remain; it cannot be separated automatically. Timing must match. If the mix clips, processing stops and the originals remain.") };
        var dialog = new ContentDialog { XamlRoot = XamlRoot, RequestedTheme = ActualTheme,
            Title = Pick("选画面与独立朗读", "Choose picture and separate voice"),
            Content = new StackPanel { Spacing = 10, Children = { note,picker } },
            PrimaryButtonText = Pick("另存新版", "Save new version"), CloseButtonText = Pick("取消", "Cancel"), DefaultButton = ContentDialogButton.Close };
        AutomationProperties.SetAutomationId(dialog,"VideoVoiceMixDialog");
        if (await dialog.ShowAsync() != ContentDialogResult.Primary || !Current() ||
            picker.SelectedItem is not ComboBoxItem { Tag: string voiceId }) return;
        var voiceVersion = owner.Versions.FirstOrDefault(v => v.Id == voiceId);
        if (voiceVersion == null) return;
        using var operation = new CancellationTokenSource();
        _clipOperation = operation;
        string? pending = null;
        try
        {
            VideoPreview.MediaPlayer?.Pause(); FlushActiveDraft(); RefreshVersionActions(); StartVideoButton.IsEnabled = false;
            ShowVersionMessage(Pick("正在核对原声和独立朗读…", "Checking the original audio and separate voice…"));
            var studio = new VideoStudio(profile.Service.ComfyUiRoot);
            var meta = (await studio.ProbeAsync([new(picture.OutputPath,picture.OutputSha256)],operation.Token))[0];
            if (!Current()) return;
            var plan = VideoVoiceMix.Prepare(owner,picture,voiceVersion,meta.DurationSeconds,meta.HasAudio);
            var folder = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!,"video-clips");
            Directory.CreateDirectory(folder); pending = Path.Combine(folder,$"voice-mix-{Guid.NewGuid():N}.mp4");
            var result = await RenderCutAsync(studio,owner,plan,pending,plan,operation.Token);
            var hash = await CheckOutputAsync(pending);
            operation.Token.ThrowIfCancellationRequested();
            if (!Current()) return;
            var changes = new VideoClipChanges { VoiceSourceVersionId = voiceVersion.Id };
            var saved = owner.RecordEdit(picture,pending,hash,new(picture.Id,changes,result.Width,result.Height,
                result.DurationSeconds,result.HasAudio,plan with { Rendered = result.Rendered }));
            if (saved == null) return;
            pending = null; MarkChoice(owner,picture,"used"); PersistSessions(); SessionsChanged?.Invoke(this,EventArgs.Empty);
            ClearVideoPreview(); UpdateVideoResultPresentation(); await TryOpenVersionAsync(saved.OutputPath,owner.Id);
            ShowVersionMessage(Pick("已另存画面与独立朗读，原片及原声保留。", "Saved a new picture and voice version. The original clip and audio remain."));
        }
        catch (OperationCanceledException) { if (Current()) ShowVersionMessage(Pick("已取消，原片保留。", "Cancelled. The original is kept.")); }
        catch (Exception error)
        {
            if (Current()) ShowVersionMessage(error.Message switch
            {
                "voice-mix-embedded" => Pick("当前画面或其中一段已加过配音或换过音轨。请选保留原声的画面版。",
                    "This movie or one of its clips already has narration or replacement audio. Choose a picture with its original sound."),
                "voice-mix-source" => Pick("当前原声不可用或版本记录不完整。", "The original audio or version record is unavailable."),
                "voice-mix-streams" => Pick("只支持一条画面和一条原声音轨，无法确定要保留哪一条。原片已保留。",
                    "Choose a version with one video stream and one original audio track. Original kept."),
                "audio-duration" => Pick("独立朗读版与当前画面的时长不一致。请选择同长的版本，原片已保留。",
                    "The recorded take and this picture have different durations. Choose a matching version. Original kept."),
                "audio-sync" => Pick("两版的分镜切点或朗读时段不一致，或缺少可靠的时间记录。请选用同一时间轴的版本。",
                    "Shot boundaries or narration times differ, or timing records are incomplete. Choose a take with matching timing."),
                "audio-clipping" => Pick("声音叠加会过载，已停止并保留原片。请先调整独立录音。", "The mix would clip. Processing stopped; adjust the separate recording."),
                _ => StudioError(error),
            });
        }
        finally
        {
            if (pending != null) DiscardStudioTemp(pending);
            _clipOperation = null;
            if (!_detaching) { StartVideoButton.IsEnabled = !_preparingTake; RefreshVersionActions(); UpdateVideoResultLayout(); }
        }
    }
}
