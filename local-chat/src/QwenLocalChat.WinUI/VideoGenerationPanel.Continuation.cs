using QwenLocalChat.Core;
using Windows.Graphics.Imaging;
using Windows.Media.Editing;
using Windows.Storage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    internal bool CanContinueDraft(string id) => _sessions.Find(id) is { } session &&
        !HasPendingVideoWork(id) && WorkspaceHistoryPolicy.HasVideoWork(session);

    // Use the same Windows decoder as output verification. A remote-only user
    // may have no local video model or Python environment installed.
    private static async Task<string> CopyClosingFrameAsync(string path, string? expected, string output)
    {
        using var held = File.OpenRead(path);
        if (held.Length == 0 || !string.IsNullOrWhiteSpace(expected) &&
            !string.Equals(expected, await VideoVersionFiles.DigestAsync(path), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException();
        var clip = await MediaClip.CreateFromFileAsync(await StorageFile.GetFileFromPathAsync(path));
        var props = clip.GetVideoEncodingProperties();
        if (clip.OriginalDuration <= TimeSpan.Zero || props.Width == 0 || props.Height == 0 ||
            (long)props.Width * props.Height > 33_177_600) throw new InvalidDataException();
        var composition = new MediaComposition();
        composition.Clips.Add(clip);
        var rate = props.FrameRate;
        var half = rate.Numerator == 0 ? .001 : Math.Max(.0001, .5 * rate.Denominator / rate.Numerator);
        var at = clip.OriginalDuration - TimeSpan.FromSeconds(Math.Min(half, clip.OriginalDuration.TotalSeconds));
        using var frame = await composition.GetThumbnailAsync(at, (int)props.Width, 0, VideoFramePrecision.NearestFrame);
        if (frame.Size == 0) throw new InvalidDataException();
        var decoder = await BitmapDecoder.CreateAsync(frame);
        using var bitmap = await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Premultiplied);
        using (var stream = new FileStream(output, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
        using (var random = stream.AsRandomAccessStream())
        {
            var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, random);
            encoder.SetSoftwareBitmap(bitmap);
            await encoder.FlushAsync();
        }
        return await VideoVersionFiles.DigestAsync(output);
    }

    internal async Task ContinueDraftAsync(string id, Func<bool> current)
    {
        if (_sessionStore is null || !CanContinueDraft(id)) throw new InvalidOperationException();
        FlushPendingTransferSource();
        var previous = ActiveSession;
        var source = _sessions.Find(id)!;
        var selected = source.SelectedVersion;
        var path = selected?.OutputPath ?? source.LastOutputPath;
        var updated = source.UpdatedAt;
        var originalText = ComposerText;
        string? pending = null, digest = null;
        try
        {
            if (!string.IsNullOrWhiteSpace(path))
            {
                pending = Path.Combine(StudioFolder(), $"next-{Guid.NewGuid():N}.png");
                digest = await CopyClosingFrameAsync(path, selected?.OutputSha256, pending);
            }
            if (!current() || _detaching || previous != ActiveSession || originalText != ComposerText) return;
            if (_sessions.Find(id) != source || source.SelectedVersion != selected || updated != source.UpdatedAt
                || !CanContinueDraft(id)) throw new InvalidOperationException();
            FlushPendingTransferSource();
            var draft = CreateTransferredDraft(target =>
            {
                target.Title = UiLanguage.Pick("接拍  ", "Next  ") + WorkspaceHistoryPolicy.VideoTitle(source);
                if (pending is null) target.UseDraftFrom(source);
                else
                {
                    target.SetTransferredImages([(pending, digest!)], firstFrame: true);
                    target.JobOverrides = source.JobOverrides;
                }
            }, null);
            pending = null;
            _watchRequestedFor = null;
            _studioEntrySessions.Add(draft.Id);
            SetJobParametersExpanded(false, focus: false);
            await ApplySessionToUiAsync(draft);
            SessionsChanged?.Invoke(this, EventArgs.Empty);
        }
        finally
        {
            if (pending != null) DiscardStudioTemp(pending);
        }
    }
}
