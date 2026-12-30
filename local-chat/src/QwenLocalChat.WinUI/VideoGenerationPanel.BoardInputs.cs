using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    // Board frames are user-owned image artifacts.  They are never staging files and
    // must therefore not enter the video-clips cleanup path.
    private static async Task<VideoContinuation?> ResolveOpeningFrameAsync(VideoScene scene,
        CancellationToken token)
    {
        var opening = scene.OpeningFrame;
        if (opening is null) return null;
        if (!opening.Valid || !File.Exists(opening.Path))
            throw new InvalidDataException("source-changed");
        var hash = await VideoVersionFiles.DigestAsync(opening.Path, token);
        if (!string.Equals(hash, opening.Sha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("source-changed");
        return new VideoContinuation(opening.Path, hash, 0, 0);
    }

    private static async Task CheckBoardInputsAsync(IEnumerable<VideoOpeningFrame?> frames, Dictionary<string,string> hashes)
    {
        foreach (var frame in frames.OfType<VideoOpeningFrame>())
        {
            if (!frame.Valid) throw new InvalidDataException("source-changed");
            if (!hashes.TryGetValue(frame.Path,out var hash))
                hashes[frame.Path] = hash = await VideoVersionFiles.DigestAsync(frame.Path);
            if (!hash.Equals(frame.Sha256,StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("source-changed");
        }
    }

    private static VideoMediaInputs OpeningFrameMedia(VideoContinuation frame)
        => new(VideoConditioningMode.FirstFrame, FirstFramePath: frame.FramePath);

    private static string OpeningFrameLabel(VideoScene scene)
    {
        var opening = scene.OpeningFrame;
        if (opening is null) return "";
        var name = "#" + opening.ImageId[..Math.Min(7,opening.ImageId.Length)];
        var caption = opening.Caption?.Trim();
        return string.IsNullOrWhiteSpace(caption) ? name : $"{caption} · {name}";
    }
}
