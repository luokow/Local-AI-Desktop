using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    /// <summary>Lets the owning workspace return to the exact chat that supplied this draft.</summary>
    public event EventHandler<ChatReference>? ChatSourceRequested;

    /// <summary>
    /// Creates a clean video window from an explicitly chosen chat snapshot.  It is
    /// intentionally draft-only: no job is queued and no media or output from the
    /// currently open video window is copied across.
    /// </summary>
    public void CreateChatDraft(ChatReference source, string exactPrompt)
    {
        ArgumentNullException.ThrowIfNull(source);
        if (!source.ValidSnapshot()) throw new ArgumentException("聊天来源不完整。", nameof(source));
        exactPrompt ??= string.Empty;
        if (string.IsNullOrWhiteSpace(exactPrompt)) throw new ArgumentException("视频草稿不能为空。", nameof(exactPrompt));

        // Preserve the current task's visible values, but distinguish an actual
        // manual duration from a legacy record that simply lacked that flag.
        // This is a new draft: a duration explicitly written in the handoff
        // takes effect unless the user explicitly locked the old duration.
        // The panel may have been constructed off-screen by search. A NumberBox
        // that has not been laid out yet can still contain the profile default.
        if (_draftPersistTimer?.IsRunning == true)
        {
            _draftPersistTimer.Stop();
            FlushActiveDraft();
        }
        var carried = ActiveSession.JobOverrides ?? ReadJobOverrides();
        var duration = carried.ApplyTo(CurrentSettings).DurationSeconds;
        var requested = VideoCreationIntent.FindRequestedDuration(exactPrompt);
        var automatic = ActiveSession.JobOverrides?.AutomaticDuration != false && requested.HasValue;
        if (automatic)
            duration = Math.Clamp(requested!.Value, CurrentProfile.Capabilities.MinimumDurationSeconds, CurrentProfile.Capabilities.MaximumDurationSeconds);
        var overrides = carried with { DurationSeconds = duration, AutomaticDuration = automatic };

        // A hidden editor has no uncommitted changes after the pending save above.
        // Do not overwrite the previous draft, media, metadata or timestamp.
        var session = _sessions.CreateAndActivate(static _ => { });
        session.Title = VideoSession.SuggestTitle(exactPrompt);
        session.DraftPrompt = exactPrompt;
        session.DraftChatSource = source;
        session.JobOverrides = overrides;
        session.UpdatedAt = DateTimeOffset.Now;
        SetJobParametersExpanded(false, focus: false);
        _ = ApplySessionToUiAsync(session);
        PersistSessions();
        SessionsChanged?.Invoke(this, EventArgs.Empty);
    }

    private void RefreshChatSourcePresentation(VideoSession session)
    {
        var source = session.DraftChatSource;
        if (source is null)
        {
            VideoChatSourceSurface.Visibility = Visibility.Collapsed;
            return;
        }

        var duration = session.JobOverrides?.ApplyTo(CurrentSettings).DurationSeconds ?? CurrentSettings.DurationSeconds;
        var parts = source.Count > 1
            ? UiLanguage.Pick($"当前稿  {source.Count} 段", $"Draft  {source.Count} sections")
            : UiLanguage.Pick($"摘自「{source.Title}」第 {source.Row / 2 + 1} 轮", $"From “{source.Title}”, turn {source.Row / 2 + 1}");
        var explicitDuration = VideoCreationIntent.FindRequestedDuration(session.DraftPrompt);
        var timing = explicitDuration is null
            ? UiLanguage.Pick($"未指定时长，沿用 {duration} 秒", $"No duration specified  using {duration} s")
            : session.JobOverrides?.AutomaticDuration == false
                ? UiLanguage.Pick($"文字提到 {explicitDuration} 秒，保留手动的 {duration} 秒", $"Text mentions {explicitDuration} s  keeping manual {duration} s")
                : explicitDuration != duration
                    ? UiLanguage.Pick($"文字指定 {explicitDuration} 秒，当前使用 {duration} 秒", $"Text requests {explicitDuration} s  using {duration} s")
                : UiLanguage.Pick($"文字指定 {duration} 秒", $"Text requests {duration} s");
        VideoChatSourceText.Text = timing + "  " + parts;
        ToolTipService.SetToolTip(VideoChatSourceText, VideoChatSourceText.Text);
        AutomationProperties.SetName(VideoChatSourceText, VideoChatSourceText.Text);
        var open = UiLanguage.Pick("回原会话", "Open chat");
        OpenVideoChatSourceButton.Content = open;
        AutomationProperties.SetName(OpenVideoChatSourceButton, open);
        ToolTipService.SetToolTip(OpenVideoChatSourceButton, open);
        VideoChatSourceSurface.Visibility = Visibility.Visible;
    }

    private void OpenVideoChatSourceButton_Click(object sender, RoutedEventArgs e)
    {
        if (_sessions.Sessions.Count == 0 || _sessions.Active.DraftChatSource is not { } source) return;
        ChatSourceRequested?.Invoke(this, source);
    }
}
