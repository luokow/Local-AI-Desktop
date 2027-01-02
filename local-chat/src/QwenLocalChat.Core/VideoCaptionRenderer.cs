using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using QwenLocalChat.Core;

namespace QwenLocalChat.Captions;

/// <summary>One explicitly approved subtitle only; source media is opened read-only and never overwritten.</summary>
public sealed record TrustedCaptionRenderSettings(string ComfyUiRoot, string OutputDirectory);
public sealed record ConfirmedCaption(double StartSeconds, double EndSeconds, string Text);
public sealed record CaptionRenderResult(string OutputPath, string OutputSha256, VideoMetadata Metadata, string? SrtPath);

public sealed record EditableCaptionTrack(VideoFilmPlan Film, VideoInput[] Sources, VideoCue[] Cues, VideoCue[] Prior)
{
    // Rebuild only a simple, fully sourced track. A changed sentence boundary
    // or duration must never silently move a neighbouring cue.
    public static EditableCaptionTrack? Replace(VideoSession owner, VideoClipVersion version, VideoCue original, string text)
    {
        if (version.Edit?.Film is not { } film || film.Next >= 0 || string.IsNullOrWhiteSpace(text)) return null;
        var primary = film.Finish;
        VideoFinish? layer = null;
        bool inFinish = false;
        if (IsExplicitCaptions(primary) && film.Subsequent is not { Length: > 0 })
        {
            layer = primary;
            inFinish = true;
        }
        else if (!primary.HasEffects && !primary.KeepLevel && film.Subsequent is [var only] && IsExplicitCaptions(only))
            layer = only;
        if (layer?.Captions is not { Length: > 0 } written) return null;
        var prior = film.DisplayedCaptions();
        int position = 0;
        int target = Array.FindIndex(prior,c => c == original);
        if (target < 0) return null;
        for (int i=0;i<=target;i++)
        {
            position = written.IndexOf(prior[i].Text,position,StringComparison.Ordinal);
            if (position < 0) return null;
            if (i < target) position += prior[i].Text.Length;
        }
        var caption = written[..position] + text.Trim() + written[(position+original.Text.Length)..];
        // Preserve the original guard against moving neighbouring sentences,
        // but export the times actually baked into the saved movie.
        var authored = film.Cues(written);
        if (!film.Cues(caption).SequenceEqual(authored.Select((cue,i) =>
            i == target ? cue with { Text = text.Trim() } : cue))) return null;
        var updated = prior.ToArray();
        updated[target] = original with { Text = text.Trim() };
        var sources = new List<VideoInput>();
        foreach (var scene in film.Scenes)
        {
            var clip = owner.Versions.SingleOrDefault(s => s.Id == scene.ClipId);
            if (clip == null || !File.Exists(clip.OutputPath) || scene.Sha256 is not { Length:64 } ||
                !scene.Sha256.Equals(clip.OutputSha256,StringComparison.OrdinalIgnoreCase)) return null;
            sources.Add(new(clip.OutputPath,scene.Sha256,scene.Seconds));
        }
        var replacement = layer! with { Captions=caption, AutoCaptions=false };
        var changed = inFinish
            ? film with { Id=Guid.NewGuid().ToString("N"), ParentId=version.Id, Finish=replacement }
            : film with { Id=Guid.NewGuid().ToString("N"), ParentId=version.Id, Subsequent=[replacement] };
        if (changed.Rendered is { } timing)
            changed = changed with { Rendered = timing with { Captions = updated.ToArray() } };
        return new(changed,sources.ToArray(),updated,prior);
    }

    private static bool IsExplicitCaptions(VideoFinish finish) =>
        finish.Captions is { Length: > 0 } && !finish.AutoCaptions && !finish.KeepLevel &&
        !(finish with { Captions=null, AutoCaptions=false }).HasEffects;
}

public sealed class VideoCaptionRenderer(TrustedCaptionRenderSettings settings)
{
    private string Runtime => RequireDirectory(settings.ComfyUiRoot, "no-runtime");
    private readonly string _outputs = RequireDirectory(settings.OutputDirectory, "missing-output-directory");

    public async Task<CaptionRenderResult> RenderAsync(string sourcePath, string sourceSha256,
        ConfirmedCaption caption, string outputFileName, bool writeSrt, CancellationToken token = default)
    {
        if (!Path.IsPathFullyQualified(sourcePath) || !File.Exists(sourcePath) || sourceSha256.Length != 64)
            throw new InvalidDataException("missing-source");
        Validate(caption, writeSrt);
        var source = Path.GetFullPath(sourcePath);
        var digest = await VideoVersionFiles.DigestAsync(source, token).ConfigureAwait(false);
        if (!string.Equals(digest, sourceSha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("source-changed");
        var destination = NewOutputPath(outputFileName);
        var studio = new VideoStudio(Runtime);
        var metadata = (await studio.ProbeAsync([new(source, digest)], token).ConfigureAwait(false)).Single();
        if (caption.EndSeconds > metadata.DurationSeconds + .001)
            throw new InvalidDataException("bad-cue");
        // Zero keeps the source stream's exact frame rate, including rates such as 24000/1001.
        var film = new VideoFilmPlan(Guid.NewGuid().ToString("N"), "", [
            new VideoScene("source", "source", metadata.DurationSeconds, "source", digest)], new VideoFinish(), Fps: 0);
        var cue = new VideoCue(caption.Text.Trim(), caption.StartSeconds, caption.EndSeconds);
        var rendered = await studio.RenderAsync([new VideoInput(source, digest, metadata.DurationSeconds)], film,
            destination, [cue], [], allowGpu: false, token).ConfigureAwait(false);
        var outputHash = await VideoVersionFiles.DigestAsync(destination, token).ConfigureAwait(false);
        var srt = writeSrt ? await WriteCuesAsync(film.CuesForMovie([cue],rendered.DurationSeconds),
            Path.ChangeExtension(destination, ".srt"), token).ConfigureAwait(false) : null;
        return new(destination, outputHash, rendered, srt);
    }

    public async Task<CaptionRenderResult> RenderTrackAsync(EditableCaptionTrack track, VideoInput master, string outputName,
        CancellationToken token = default)
    {
        // An invalid subtitle must fail before a rendered copy is created.
        ValidateSrt(track.Cues);
        var destination = NewOutputPath(outputName);
        var studio = new VideoStudio(Runtime);
        var metadata = await studio.RenderAsync(track.Sources,track.Film,destination,track.Cues,[],false,token,master,track.Prior)
            .ConfigureAwait(false);
        var hash = await VideoVersionFiles.DigestAsync(destination,token).ConfigureAwait(false);
        var srt = await WriteCuesAsync(track.Film.CuesForMovie(track.Cues,metadata.DurationSeconds),
            Path.ChangeExtension(destination,".srt"),token).ConfigureAwait(false);
        return new(destination,hash,metadata,srt);
    }

    public Task<string> WriteSrtAsync(VideoCue cue, string outputPath, CancellationToken token = default)
        => WriteCuesAsync([cue],outputPath,token);

    private async Task<string> WriteCuesAsync(VideoCue[] cues,string outputPath,CancellationToken token)
    {
        ValidateSrt(cues);
        var destination = EnsureOutput(outputPath, ".srt");
        token.ThrowIfCancellationRequested();
        var content = string.Join("\r\n",cues.Select((cue,i) =>
            $"{i+1}\r\n{SrtTime(cue.Start)} --> {SrtTime(cue.End)}\r\n{SrtText(cue.Text)}\r\n"));
        return await PublishSrtAsync(destination, Encoding.UTF8.GetBytes(content), token).ConfigureAwait(false);
    }

    public Task<string> WriteTrackSrtAsync(SubtitleReview review, string outputPath, CancellationToken token = default,
        DateTime? pickerOpenedUtc = null)
    {
        var destination = EnsureOutput(outputPath, ".srt", pickerOpenedUtc);
        token.ThrowIfCancellationRequested();
        return PublishSrtAsync(destination, review.Export(), token, pickerOpenedUtc);
    }

    private static async Task<string> PublishSrtAsync(string destination, byte[] bytes, CancellationToken token, DateTime? pickerOpenedUtc = null)
    {
        var temporary = Path.Combine(Path.GetDirectoryName(destination)!, $".caption-{Guid.NewGuid():N}.tmp");
        // Only clean up a file this attempt created. Publish after the last buffered write has succeeded.
        var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None, 4096, true);
        try
        {
            await using (stream)
            {
                await stream.WriteAsync(bytes, token).ConfigureAwait(false);
            }
            token.ThrowIfCancellationRequested();
            if (pickerOpenedUtc is { } opened)
            {
                await PickedFile.PublishNewAsync(temporary, destination, opened, token).ConfigureAwait(false);
                File.Delete(temporary);
            }
            else File.Move(temporary, destination, overwrite: false);
            return destination;
        }
        catch
        {
            try { File.Delete(temporary); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            throw;
        }
    }

    // A blank line ends an SRT cue. Keep every nonblank line, including its indentation, in this cue.
    private static string SrtText(string text) =>
        string.Join("\r\n", text.Split(['\r', '\n']).Where(line => !string.IsNullOrWhiteSpace(line)));

    private static void ValidateSrt(VideoCue[] cues)
    {
        foreach (var cue in cues) Validate(new ConfirmedCaption(cue.Start, cue.End, cue.Text), writeSrt: true);
    }

    public static bool CanRepresentSrtInterval(double start, double end)
    {
        // Match the writer's rounding. Two distinct times can become the same millisecond.
        var to = SrtMilliseconds(end);
        return start >= 0 && to < long.MaxValue && SrtMilliseconds(start) < to;
    }

    private static void Validate(ConfirmedCaption caption, bool writeSrt)
    {
        if (!double.IsFinite(caption.StartSeconds) || !double.IsFinite(caption.EndSeconds) || caption.StartSeconds < 0 ||
            caption.EndSeconds <= caption.StartSeconds || string.IsNullOrWhiteSpace(caption.Text) ||
            (writeSrt && !CanRepresentSrtInterval(caption.StartSeconds, caption.EndSeconds)))
            throw new InvalidDataException("bad-cue");
    }

    private string NewOutputPath(string fileName)
    {
        if (string.IsNullOrWhiteSpace(fileName) || Path.GetExtension(fileName) is not ".mp4")
            throw new InvalidDataException("bad-output");
        return EnsureOutput(Path.Combine(_outputs, fileName), ".mp4");
    }

    private string EnsureOutput(string candidate, string extension, DateTime? pickerOpenedUtc = null)
    {
        var full = Path.GetFullPath(candidate);
        var root = _outputs.EndsWith(Path.DirectorySeparatorChar) ? _outputs : _outputs + Path.DirectorySeparatorChar;
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase) || !string.Equals(Path.GetExtension(full), extension, StringComparison.OrdinalIgnoreCase)
            || pickerOpenedUtc == null && File.Exists(full)) throw new InvalidDataException("bad-output");
        return full;
    }

    private static string RequireDirectory(string value, string reason)
    {
        if (!Path.IsPathFullyQualified(value) || !Directory.Exists(value)) throw new InvalidDataException(reason);
        return Path.GetFullPath(value);
    }

    private static double SrtMilliseconds(double seconds) => Math.Round(seconds * 1000, MidpointRounding.AwayFromZero);

    private static string SrtTime(double seconds)
    {
        var total = (long)SrtMilliseconds(seconds);
        return string.Create(CultureInfo.InvariantCulture, $"{total / 3600000:00}:{total / 60000 % 60:00}:{total / 1000 % 60:00},{total % 1000:000}");
    }
}
