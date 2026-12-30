using System.Text.Json;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

// The editor still needs the original source lengths and full narration windows.
// The completed movie has a separate frame clock and may display shorter captions.
public sealed record VideoRenderTiming(double Fps, int[] Boundaries, VideoCue[]? Captions = null)
{
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? FpsDenominator { get; init; }

    // A free join uses its first input's rate. After interpolation the output
    // rate alone no longer tells us how the original joins were rounded.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public double? FirstPassFps { get; init; }

    // An old movie can have a known end frame but no record of its original joins.
    // Keep estimated times useful in the editor without promoting them on the next pass.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool EstimatedCuts { get; init; }
}

public sealed record VideoShotClock(double[] Seconds, double Fps)
{
    internal int? FpsDenominator { get; init; }
    internal int[]? RecordedEnds { get; init; }
    internal bool HasRecordedCuts(double? sourceSeconds) => RecordedEnds is { Length: > 1 } &&
        (sourceSeconds == null || Math.Abs(Seconds[^1] - sourceSeconds.Value) <= 1e-9);

    // The worker converts frame / Fraction to double only once. Dividing by
    // rounded fps can put an exact cut one ULP before the caption starts.
    internal static double FrameSeconds(double frame, double fps, int? fpsDenominator)
    {
        // Old receipts omitted the divisor. Recover NTSC only on an exact round trip.
        int denominator = fpsDenominator ?? 1001;
        if (denominator > 1 && fps != Math.Truncate(fps))
        {
            double numerator = Math.Round(fps*denominator);
            if (numerator/denominator == fps) return frame*denominator/numerator;
        }
        return frame/fps;
    }

    // A caption can begin between frames. Do not offer it on an earlier shot
    // unless the renderer actually had a frame on which to show it there.
    public bool Shows(int index, VideoCue cue) => FirstVisible(index,cue) != null;

    public double? FirstVisible(int index, VideoCue cue)
    {
        double start = Seconds[index], end = Seconds[index+1];
        if (!(Fps > 0)) return cue.Start < end-.001 && cue.End > start+.001 ? Math.Max(start,cue.Start) : null;
        var frame = Math.Max(Math.Round(start*Fps), Math.Floor(cue.Start*Fps));
        var stamp = FrameSeconds(frame,Fps,FpsDenominator);
        if (stamp < cue.Start) stamp = FrameSeconds(++frame,Fps,FpsDenominator);
        return frame < Math.Round(end*Fps) && stamp < cue.End ? stamp : null;
    }
}

public sealed partial record VideoFilmPlan
{
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    [JsonConverter(typeof(TimingReader))]
    public VideoRenderTiming? Rendered { get; init; }

    // A malformed optional receipt must not make the entire video history unreadable.
    private sealed class TimingReader : JsonConverter<VideoRenderTiming>
    {
        public override VideoRenderTiming? Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options)
        {
            using var value = JsonDocument.ParseValue(ref reader);
            try { return value.Deserialize<VideoRenderTiming>(options); }
            catch (JsonException) { return null; }
        }

        public override void Write(Utf8JsonWriter writer, VideoRenderTiming value, JsonSerializerOptions options)
            => JsonSerializer.Serialize(writer, value, options);
    }

    // Include zero and the final exclusive boundary. A session without a receipt may
    // still specify the exact output rate of its original multi-shot composition.
    public VideoShotClock ShotClock()
    {
        var times = new double[Scenes.Length + 1];
        for (int i = 0; i < Scenes.Length; i++) times[i+1] = times[i] + Scenes[i].Seconds;
        var fps = Finish.FrameRate switch { > 0 => Finish.FrameRate.Value, 0 => 2d*Fps, _ => Fps };
        if (Rendered is { Fps: > 0, Boundaries: { } ends } saved && double.IsFinite(saved.Fps)
            && ends.Length == Scenes.Length)
        {
            // Each separate rate conversion can round by half a frame. A plain
            // join or audio pass has only the original rounding, even at a cut.
            double expectedRate = fps, tolerance = .500001;
            if (expectedRate == 0 && saved.FirstPassFps is double first && first > 0 && first <= saved.Fps)
                expectedRate = first;
            foreach (var pass in Subsequent ?? [])
            {
                if (pass.FrameRate is not int rate) continue;
                tolerance += expectedRate > 0 ? .5*saved.Fps/expectedRate : .5;
                expectedRate = rate == 0 ? 2*expectedRate : rate;
            }
            bool valid = expectedRate == 0 || saved.Fps == expectedRate;
            for (int i = 0; i < ends.Length; i++)
            {
                if (ends[i] <= (i == 0 ? 0 : ends[i-1]) || Math.Abs(times[i+1]*saved.Fps - ends[i]) > tolerance)
                {
                    valid = false;
                    break;
                }
            }
            if (valid)
            {
                for (int i = 0; i < ends.Length; i++)
                    times[i+1] = VideoShotClock.FrameSeconds(ends[i],saved.Fps,saved.FpsDenominator);
                return new(times, saved.Fps)
                    { FpsDenominator=saved.FpsDenominator, RecordedEnds=saved.EstimatedCuts ? null : ends };
            }
        }
        if (Next >= 0) return new(times, 0);
        if (fps > 0)
        {
            var quantized = times.Select(t => Math.Round(t*fps)/fps).ToArray();
            if (quantized.Zip(quantized.Skip(1)).All(pair => pair.Second > pair.First)) return new(quantized, fps);
        }
        return new(times, 0);
    }

    // Later passes read a single assembled movie. Its receipt describes one input,
    // so carry the earlier cuts forward instead of replacing them with the end alone.
    public VideoRenderTiming RenderTiming(VideoMetadata result, VideoCue[]? captions, bool onMovie = false,
        double? sourceSeconds = null)
    {
        if (result.Boundaries is not { Length: > 0 } ends || !(result.Fps > 0) || !double.IsFinite(result.Fps) ||
            ends[^1] != result.Frames || ends.Length != (onMovie ? 1 : Scenes.Length) ||
            ends.Where((end, i) => end <= (i == 0 ? 0 : ends[i-1])).Any())
            throw new InvalidDataException("bad-timeline");
        bool estimated = false;
        if (onMovie && Scenes.Length > 1)
        {
            var clock = ShotClock();
            estimated = !clock.HasRecordedCuts(sourceSeconds);
            var times = clock.Seconds;
            ends = times[1..].Select(t => checked((int)Math.Round(t*result.Fps))).ToArray();
            ends[^1] = result.Frames;
        }
        var endTime = VideoShotClock.FrameSeconds(result.Frames,result.Fps,result.FpsDenominator);
        var firstRate = onMovie && Fps == 0 && Rendered != null
            ? Rendered.FirstPassFps ?? (Subsequent?.Any(p => p.FrameRate != null) == true ? (double?)null : Rendered.Fps)
            : null;
        return new(result.Fps, ends.ToArray(), captions == null ? null : CuesForMovie(captions,endTime))
            { FpsDenominator=result.FpsDenominator, FirstPassFps=firstRate, EstimatedCuts=estimated };
    }

    // A frame-rate conversion may round the final cut down. Only the last
    // authored endpoint follows it. Keep speech-shortened and earlier cues intact.
    public VideoCue[] CuesForMovie(VideoCue[] cues, double seconds)
    {
        var copy = cues.ToArray();
        if (copy.Length > 0 && copy[^1] is { } last && last.Start < seconds && seconds < last.End &&
            (Math.Abs(last.End-Duration) <= 1e-9 || Math.Abs(last.End-ShotClock().Seconds[^1]) <= 1e-9))
            copy[^1] = last with { End=seconds };
        return copy;
    }

    // Reuse an existing track only when this is the same script at the same
    // position. Do not grant new narration the short display time of the subtitles.
    public VideoCue[]? SavedCaptionsFor(VideoFinish? layer = null)
    {
        layer ??= Subsequent?.LastOrDefault(f => f.HasText) ?? Finish;
        if (!layer.HasText || Rendered?.Captions is not { Length: > 0 } saved) return null;
        VideoCue[] written;
        try { written = Cues(layer.Captions ?? layer.Narration); }
        catch (InvalidDataException) { return null; }
        if (written.Length != saved.Length) return null;
        for (int i = 0; i < written.Length; i++)
        {
            if (saved[i] is not { Path: null } cue || cue.Text != written[i].Text ||
                cue.Start != written[i].Start || !(cue.End > cue.Start && cue.End <= written[i].End)) return null;
        }
        return saved.ToArray();
    }

    public VideoCue[] DisplayedCaptions()
    {
        var layer = Subsequent?.LastOrDefault(f => f.HasText) ?? Finish;
        return SavedCaptionsFor(layer) ?? (string.IsNullOrWhiteSpace(layer.Captions) ? [] : Cues(layer.Captions));
    }
}
