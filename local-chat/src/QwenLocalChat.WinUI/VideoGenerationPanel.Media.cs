using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.Media.Editing;
using Windows.Storage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private readonly HashSet<string> _soundtrackPaths = new(StringComparer.OrdinalIgnoreCase);
    private CancellationTokenSource? _trackProbe;
    private string _trackKey = "";
    private bool _tracksUnknown;
    private bool AudioTagsReady => _trackProbe is null && !_tracksUnknown;
    internal event Action? VideoReferencesChanged;

    private void VideoMediaSlots_SizeChanged(object sender, SizeChangedEventArgs e)
        => ArrangeFrameSlots(e.NewSize.Width);

    private void ArrangeFrameSlots(double width)
    {
        var pair = _conditioningMode == VideoConditioningMode.FirstLastFrame;
        var stacked = pair && width > 0 && width < (UiLanguage.IsEnglish ? 770 : 626);
        SwapVideoFramesButton.Visibility = pair ? Visibility.Visible : Visibility.Collapsed;
        Grid.SetRow(SwapVideoFramesButton, stacked ? 2 : 1);
        Grid.SetColumnSpan(FirstFrameSlot, pair && !stacked ? 1 : 2);
        Grid.SetColumnSpan(LastFrameSlot, pair && !stacked ? 1 : 2);
        Grid.SetColumn(LastFrameSlot, pair && !stacked ? 1 : 0);
        Grid.SetRow(LastFrameSlot, stacked ? 1 : 0);
        // Leave room for the localized file name alongside preview, replace and clear.
        var available = pair && !stacked ? (width - VideoMediaSlots.ColumnSpacing) / 2 : width;
        bool wrap = available > 0 && available < (UiLanguage.IsEnglish ? 370 : 300);
        PlaceFrameActions(FirstFrameSlot, FirstFrameActions, wrap);
        PlaceFrameActions(LastFrameSlot, LastFrameActions, wrap);
    }

    private static void PlaceFrameActions(Grid slot, StackPanel actions, bool wrap)
    {
        slot.RowSpacing = wrap ? 4 : 0;
        Grid.SetRow(actions, wrap ? 1 : 0);
        Grid.SetColumn(actions, wrap ? 0 : 3);
        Grid.SetColumnSpan(actions, wrap ? 4 : 1);
    }

    private static string TrackStamp(string path)
    {
        try
        {
            var file = new FileInfo(path);
            return $"{path}|{file.Length}|{file.LastWriteTimeUtc.Ticks}";
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return path + "|missing";
        }
    }

    private void RefreshAudioSources()
    {
        var videos = VideoMediaCapabilities.IsReferenceFamily(_conditioningMode)
            ? _referenceVideoPaths.ToArray() : [];
        var root = CurrentProfileOrNull()?.Service.ComfyUiRoot;
        var key = videos.Length == 0 ? "" : root + "\n" + string.Join("\n", videos.Select(TrackStamp));
        if (key == _trackKey) return;
        _trackKey = key;
        CancelTrackProbe();
        _soundtrackPaths.Clear();
        _tracksUnknown = false;
        if (videos.Length == 0) return;
        _trackProbe = new CancellationTokenSource();
        _ = ReadVideoTracksAsync(root, videos, _trackProbe);
    }

    private void CancelTrackProbe()
    {
        var old = _trackProbe;
        _trackProbe = null;
        old?.Cancel();
    }

    private async Task ReadVideoTracksAsync(string? root, string[] videos, CancellationTokenSource owner)
    {
        var token = owner.Token;
        var tracks = new List<string>();
        var unknown = false;
        try
        {
            await Task.Yield();
            foreach (var path in videos)
            {
                if (token.IsCancellationRequested) return;
                // Probing uses the selected local backend only. Windows can still read a clip before first setup.
                var hasSound = await Task.Run(() => VideoSoundtrackProbe.InspectAsync(root, path, token), token);
                if (token.IsCancellationRequested) return;
                if (hasSound is null && !File.Exists(Path.Combine(root ?? "", ".venv", "Scripts", "python.exe")))
                {
                    var file = await StorageFile.GetFileFromPathAsync(path);
                    var clip = await MediaClip.CreateFromFileAsync(file);
                    hasSound = clip.EmbeddedAudioTracks.Count > 0;
                }
                if (hasSound is true) tracks.Add(path);
                if (hasSound is null) unknown = true;
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { return; }
        catch (Exception) { unknown = true; } // Missing file/codec: do not guess an audio number.
        finally
        {
            owner.Dispose();
        }
        if (!ReferenceEquals(owner, _trackProbe) || token.IsCancellationRequested) return;
        _trackProbe = null;
        _tracksUnknown = unknown;
        foreach (var path in tracks) _soundtrackPaths.Add(path);
        RebuildReferenceMediaSlots();
        UpdateMentionPopup();
        VideoReferencesChanged?.Invoke();
    }

    private string CurrentReferenceHint()
    {
        if (_trackProbe is not null) return UiLanguage.Pick("正在核对视频原声…", "Checking video audio…");
        if (_tracksUnknown)
            return UiLanguage.Pick("无法核对视频原声。请重新选择视频后再引用音频。", "Unable to verify the video soundtrack. Reselect the video before referencing audio.");
        if (_soundtrackPaths.Count == 0)
            return ReferenceFamilyPromptTagHint(_referenceImagePaths.Count, _referenceVideoPaths.Count, _referenceAudioPaths.Count);
        var sources = MentionCandidates().Where(item => item.Kind == "Audio")
            .Select(item => $"{item.Tag} {item.FileName}{item.LocationHint}");
        return string.Join("   /   ", sources) + UiLanguage.Pick("　输入 @ 插入", "   Type @ to insert");
    }
}
