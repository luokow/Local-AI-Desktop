using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;
using Windows.Media.FaceAnalysis;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private readonly Dictionary<string, Task<VideoReview?>> _reviewWork = new();
    private readonly SemaphoreSlim _reviewSlot = new(1,1);
    private readonly CancellationTokenSource _reviewStop = new();
    private bool _showingReview;

    private static string ReviewKey(VideoSession owner, VideoClipVersion clip)
        => ReviewCacheKey(owner, clip, "review6");

    private static string ReviewCacheKey(VideoSession owner, VideoClipVersion clip, string revision)
        => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(
            $"{revision}\n{owner.Id}\n{clip.Id}\n{clip.OutputSha256 ?? TrackStamp(clip.OutputPath)}")));

    private static async Task<VideoReview?> ReadReviewAsync(string path, CancellationToken token)
    {
        if (!File.Exists(path)) return null;
        try
        {
            var saved = JsonSerializer.Deserialize<VideoReview>(await File.ReadAllTextAsync(path,token));
            return saved is { Frames: > 0, Issues: not null, DurationSeconds: > 0 } ? saved : null;
        }
        catch (Exception e) when (e is JsonException or IOException or UnauthorizedAccessException) { return null; }
    }

    private static VideoReviewRequest ReviewRequest(VideoSession owner, VideoClipVersion clip)
    {
        var generated = owner.GenerationFor(clip);
        var review = clip.Edit?.Film is { } film
            ? VideoReviewRequest.ForFilm(film)
            : VideoReviewRequest.ForText(generated?.Request?.Origin?.Editor.Text ?? "");
        var audio = clip.Edit?.HasAudio ?? (generated?.Request != null && review.Audio == null ? true : review.Audio);
        return review with { Audio = audio };
    }

    private void BeginReview(VideoSession owner, VideoClipVersion clip, bool fresh = false)
    {
        if (_detaching || _sessionStore == null || _reviewStop.IsCancellationRequested || CurrentProfileOrNull() is not { } profile) return;
        var key = ReviewKey(owner,clip);
        if (_reviewWork.ContainsKey(key)) return;
        var request = ReviewRequest(owner,clip);
        var reviews = Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!,"video-reviews");
        var path = Path.Combine(reviews,key+".json");
        var previous = Path.Combine(reviews,ReviewCacheKey(owner,clip,"review5")+".json");
        // Never export a new version when the user merely reopens a clip.
        var destination = fresh && request.Subject is ("person" or "dog" or "cat") && !request.SkipMotionBreak
            ? Path.Combine(Path.GetDirectoryName(_sessionStore.Path)!,"video-clips",$"motion-{Guid.NewGuid():N}.mp4")
            : null;
        var studio = new VideoStudio(profile.Service.ComfyUiRoot);
        var token = _reviewStop.Token;
        var task = Task.Run(async () =>
        {
            try
            {
                await _reviewSlot.WaitAsync(token);
                try
                {
                    if (await ReadReviewAsync(path,token) is { } current) return current;
                    var prior = await ReadReviewAsync(previous,token);
                    if (prior is { HasAudio: false }) return prior;
                    VideoReview report;
                    try { report = await studio.ReviewAsync(clip,request,token,destination); }
                    catch (Exception error) when (prior != null && !token.IsCancellationRequested &&
                        error is not (OperationCanceledException or OutOfMemoryException))
                    {
                        // Keep verified picture notes if the audio check cannot run.
                        // Never cache this partial result or trust the old peak.
                        using var original = await VideoSessionOutputRelocation.OpenOriginalAsync(clip);
                        return prior with { AudioCheckPending=true, Peak=0, AudioPeakSeconds=null,
                            Issues=prior.Issues.Where(x=>x.Code!="quiet").ToArray(), VerifiedRepair=null };
                    }
                    // Only the audio analysis changed. An optional picture detector may
                    // no longer be installed, even for the same byte-identical clip.
                    if (prior != null && report.HasAudio && prior.Width == report.Width &&
                        prior.Height == report.Height && prior.Frames == report.Frames && prior.Fps == report.Fps)
                    {
                        static bool AudioFlag(VideoFlag flag) => flag.Code is "quiet" or "audio-timing";
                        report = prior with
                        {
                            Peak = report.Peak, AudioPeakSeconds = report.AudioPeakSeconds,
                            AudioStart = report.AudioStart, AudioEnd = report.AudioEnd,
                            Issues = prior.Issues.Where(f => !AudioFlag(f)).Concat(report.Issues.Where(AudioFlag))
                                .OrderBy(f => f.Seconds).ToArray(), VerifiedRepair = null
                        };
                    }
                    else report = await AddReviewHintsAsync(report, request, token);
                    if (report.VerifiedRepair is { } repaired)
                        report = report with { VerifiedRepair = await AddReviewHintsAsync(repaired, request, token) };
                    await CacheReviewAsync(path,report,token);
                    return report;
                }
                finally { _reviewSlot.Release(); }
            }
            catch (Exception ex) when (ex is not OutOfMemoryException) { return null; }
        });
        _reviewWork[key] = task;
        _ = FinishReviewAsync(owner,clip,key,task,path,destination);
    }

    private static async Task CacheReviewAsync(string path, VideoReview report, CancellationToken token)
    {
        var tmp = path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            await File.WriteAllTextAsync(tmp,JsonSerializer.Serialize(report with { VerifiedRepair=null }),token);
            File.Move(tmp,path,true);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        finally { DiscardStudioTemp(tmp); }
    }

    private async Task FinishReviewAsync(VideoSession owner, VideoClipVersion clip, string key, Task<VideoReview?> task,
        string cache, string? destination)
    {
        try
        {
            var result = await task;
            bool Attached() => !_detaching && !_reviewStop.IsCancellationRequested && _sessions.Find(owner.Id)==owner;
            if (!Attached()) return;
            // A partial fallback is for display only. Keep the last completed review in run history.
            if (result is { AudioCheckPending: false })
                _filmHistory?.Mark(clip.Id, hints: result.Issues.Count(f => f.Code != "cut"));
            if (IsViewingSession(owner.Id) && owner.SelectedVersion is { } current && ReviewKey(owner,current)==key)
                SetReviewCaption(result);
            if (destination==null || result is not { RepairedFrames: >0, VerifiedRepair: { } verified }
                || !File.Exists(destination)) return;
            var hash = await CheckOutputAsync(destination);
            if (!Attached()) return;
            // Don't steal focus from playback, a selected older take, a dialog or a new job.
            var select = IsViewingSession(owner.Id) && owner.SelectedVersion==clip && !HasPendingWork
                && _clipOperation==null && !_showingReview && !_comparingVersions && _previewOutputPath==clip.OutputPath
                && VideoPreview.MediaPlayer?.PlaybackSession.PlaybackState!=Windows.Media.Playback.MediaPlaybackState.Playing;
            var edit = new VideoClipEdit(clip.Id,new() { MotionRepair=true },verified.Width,verified.Height,
                verified.DurationSeconds,verified.HasAudio,clip.Edit?.Film);
            var child = owner.RecordEdit(clip,destination,hash,edit,select);
            if (child==null) return;
            destination = null;
            var childKey = ReviewKey(owner,child);
            _reviewWork[childKey] = Task.FromResult<VideoReview?>(verified);
            PersistSessions();
            if (IsViewingSession(owner.Id))
            {
                if (select) ClearVideoPreview();
                UpdateVideoResultPresentation();
                if (select)
                {
                    ShowVersionMessage(Pick($"已轻量修复 {result.RepairedFrames} 帧，原片保留在版本列表中。",
                        $"Light repair applied to {result.RepairedFrames} frames. Original kept in Versions."));
                    await TryOpenVersionAsync(child.OutputPath,owner.Id);
                }
            }
            await CacheReviewAsync(Path.Combine(Path.GetDirectoryName(cache)!,childKey+".json"),verified,_reviewStop.Token);
        }
        catch (Exception e) when (e is not OutOfMemoryException) { }
        finally { if (destination!=null && File.Exists(destination)) DiscardStudioTemp(destination); }
    }

    private static async Task<VideoReview> AddReviewHintsAsync(VideoReview review, VideoReviewRequest request, CancellationToken token)
    {
        var flags = review.Issues.ToList();
        var at = review.MotionPeak > .1 ? review.MotionAt : review.DurationSeconds/2;
        if (request.Hands) flags.Add(new("hands",at));
        if (request.Occlusion) flags.Add(new("occlusion",request.MidpointOcclusion ? review.DurationSeconds/2 : at));
        int? maxFaces = null;
        int sampled = 0;
        if (request.Faces > 0)
        {
            try
            {
                if (FaceDetector.IsSupported && FaceDetector.IsBitmapPixelFormatSupported(BitmapPixelFormat.Bgra8))
                {
                    var detector = await FaceDetector.CreateAsync().AsTask(token);
                    VideoFlag? least = null;
                    foreach (var sample in review.Samples ?? [])
                    {
                        token.ThrowIfCancellationRequested();
                        using var memory = new MemoryStream(Convert.FromBase64String(sample.Jpeg));
                        using var stream = memory.AsRandomAccessStream();
                        var decoder = await BitmapDecoder.CreateAsync(stream).AsTask(token);
                        using var bitmap = await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,
                            BitmapAlphaMode.Ignore).AsTask(token);
                        var faces = await detector.DetectFacesAsync(bitmap).AsTask(token);
                        sampled++;
                        maxFaces = Math.Max(maxFaces ?? 0, faces.Count);
                        if (faces.Count < request.Faces && (least == null || faces.Count < least.Value))
                            least = new("faces",sample.Seconds,faces.Count);
                    }
                    if (least != null) flags.Add(least);
                }
            }
            catch (Exception e) when (e is not OutOfMemoryException && !token.IsCancellationRequested) { }
            if (sampled == 0) flags.Add(new("face-review",at));
            else if (!flags.Any(f=>f.Code=="faces")) flags.Add(new("appearance",at));
        }
        return review with { Issues = flags.OrderBy(f=>f.Seconds).ToArray(), Samples = null,
            FaceFrames = sampled, MaximumFaces = maxFaces, Subject = request.Subject };
    }

    private void SetReviewCaption(VideoReview? result)
    {
        var count = result?.Issues.Count(f => f.Code!="cut") ?? 0;
        var label = count == 0 ? Pick("检查","Review") : Pick($"回看 {count}",$"Review {count}");
        ReviewVideoButton.Content = label;
        var description = result == null ? Pick("检查当前成片，查看建议回看的位置","Check this take and find points to review")
            : Pick($"已检查 {result.Frames} 帧，打开时间点和建议","Checked {result.Frames} frames. Open review points.");
        AutomationProperties.SetName(ReviewVideoButton,label+" "+description);
        ToolTipService.SetToolTip(ReviewVideoButton,description);
    }

    private void ShowReviewAction(VideoClipVersion? clip, bool ready, bool editing)
    {
        ReviewVideoButton.Visibility = editing ? Visibility.Collapsed : Visibility.Visible;
        ReviewVideoButton.IsEnabled = ready && !_showingReview;
        Task<VideoReview?>? task = null;
        if (clip != null && _sessions.Sessions.Count > 0) _reviewWork.TryGetValue(ReviewKey(ActiveSession,clip),out task);
        SetReviewCaption(task?.IsCompletedSuccessfully == true ? task.Result : null);
    }

    private async void ReviewVideoButton_Click(object sender, RoutedEventArgs e)
    {
        var owner = ActiveSession;
        if (_showingReview || owner.SelectedVersion is not { } clip || clip.OutputPath != _previewOutputPath) return;
        _showingReview = true;
        ReviewVideoButton.IsEnabled = false;
        var key = ReviewKey(owner,clip);
        try
        {
            VideoPreview.MediaPlayer?.Pause();
            if (_reviewWork.GetValueOrDefault(key) is { IsCompletedSuccessfully: true, Result: null or { AudioCheckPending: true } })
                _reviewWork.Remove(key);
            BeginReview(owner,clip);
            if (!_reviewWork.TryGetValue(key,out var task)) return;
            if (!task.IsCompleted) ReviewVideoButton.Content = Pick("检查中","Checking");
            var result = await task;
            if (_detaching || !StillSelected(owner,clip) || _previewOutputPath != clip.OutputPath || !IsLoaded) return;
            if (result == null)
            {
                ShowVersionMessage(Pick("检查暂时不可用。原片可照常播放，请核对本机视频组件后重试。",
                    "Review unavailable. You can still play the clip. Check the video runtime and try again."));
                return;
            }
            var dialog = new VideoReviewDialog(result, clip.Edit?.Film) { XamlRoot = XamlRoot, RequestedTheme = ActualTheme };
            await dialog.ShowAsync();
            if (!string.IsNullOrEmpty(dialog.ReshootPrompt) && !_detaching && StillSelected(owner,clip))
            {
                var parsed = DescribeEdit(dialog.ReshootPrompt);
                if (parsed?.ShotNumber is not int shot || !PrepareSingleShotRetake(clip, shot)) return;
                return;
            }
            if (dialog.Position is { } seconds && !_detaching && StillSelected(owner,clip) && _previewOutputPath == clip.OutputPath
                && VideoPreview.MediaPlayer is { } player)
            {
                player.Pause();
                SeekPreview(player.PlaybackSession, seconds);
                VideoPreview.Focus(FocusState.Programmatic);
                ShowVersionMessage(Pick($"已定位到 {seconds:0.##} 秒。可从这里播放或接拍。", $"At {seconds:0.##} s. Play or continue from here."));
            }
        }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            if (!_detaching && StillSelected(owner,clip)) ShowVersionMessage(Pick("未能打开回看，请重试。","Could not open the review. Try again."));
        }
        finally
        {
            _showingReview = false;
            if (!_detaching) RefreshVersionActions();
        }
    }
}
