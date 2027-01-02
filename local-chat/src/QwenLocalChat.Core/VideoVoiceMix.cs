namespace QwenLocalChat.Core;

/// <summary>Only a separately retained recording can be placed over another picture.</summary>
public static class VideoVoiceMix
{
    public static VideoFilmPlan Prepare(VideoSession owner, VideoClipVersion picture, VideoClipVersion voice,
        double duration, bool hasAudio)
    {
        if (!owner.Versions.Contains(picture) || !owner.Versions.Contains(voice) || picture.Id == voice.Id ||
            !hasAudio || !double.IsFinite(duration) || duration <= 0 || picture.OutputSha256 is not { Length: 64 })
            throw new InvalidDataException("voice-mix-source");
        // A finished movie with a previous voice mix is not a clean environment track.
        var pictureClock = new VideoShotClock([0, duration], 0);
        var followSourceCuts = true;
        foreach (var input in owner.EditInputs(picture))
        {
            if (input.Edit is not { } edit) continue;
            if (edit.Film?.LastVoice != null || edit.Changes.ReplacesAudio || edit.Changes.VoiceSourceVersionId != null)
                throw new InvalidDataException("voice-mix-embedded");
            if (!followSourceCuts) continue;
            followSourceCuts = !edit.Changes.Trimmed && !edit.Changes.Retimed;
            if (!followSourceCuts || edit.Film is not { } pass) continue;
            pictureClock = Clock(pass, duration);
            // A full-length pass over a signed movie has one physical input.
            // Follow it back to the actual cuts unless it changed the frame clock.
            followSourceCuts = pictureClock.Seconds.Length == 2 && pass.Finish.FrameRate == null &&
                pass.Subsequent?.Any(p => p.FrameRate != null) != true;
        }
        var film = voice.Edit?.Film;
        var previous = film?.LastVoice;
        if (film == null || previous?.VoiceEngine != VideoFinish.RecordedH3 || !film.HasRecordingFor(previous)) throw new InvalidDataException("missing-recording");
        var voiceClock = Clock(film, voice.Edit!.DurationSeconds);
        if (Math.Abs(voice.Edit.DurationSeconds - duration) > .05)
            throw new InvalidDataException("audio-duration");
        var shotLengths = film.VoiceShotSeconds?.ToArray() ?? film.Scenes.Select(s => s.Seconds).ToArray();
        var timing = RecordingTiming(owner, voice, film, voiceClock, shotLengths);
        if (!MatchesCuts(pictureClock, voiceClock, shotLengths, timing))
            throw new InvalidDataException("audio-sync");
        string? script = previous.Narration ?? previous.Captions;
        var finish = new VideoFinish(Narration: script, VoiceGain: previous.VoiceGain, KeepLevel: true,
            VoiceEngine: VideoFinish.RecordedH3) { StrictSourceLevel = true };
        // Carry only the spoken script. Other directions from the voice take do not
        // describe this picture. One physical input must never be replayed per shot.
        var plan = new VideoFilmPlan(Guid.NewGuid().ToString("N"),
            string.IsNullOrWhiteSpace(film.Original) ? "" : script!,
            [new("", "", duration, picture.Id, picture.OutputSha256)], finish, 0, picture.Id,
            H3Recordings: film.H3Recordings!.ToArray())
        {
            VoiceShotSeconds = shotLengths.Length > 1 ? shotLengths : null,
            VoiceTiming = timing
        };
        if (!plan.HasRecordingFor(finish)) throw new InvalidDataException("missing-recording");
        var prior = film.Cues(script);
        var next = plan.Cues(script);
        if (prior.Length != next.Length || prior.Zip(next).Any(p => p.First.Text != p.Second.Text ||
            Math.Abs(p.First.Start-p.Second.Start) > .05 || Math.Abs(p.First.End-p.Second.End) > .05))
            throw new InvalidDataException("audio-sync");
        return plan;
    }

    // A sign is a picture-only operation. Show the original choice on every such
    // descendant without duplicating a voice track or a recording's file path.
    public static string? SourceVersionId(VideoSession owner, VideoClipVersion selected)
    {
        var current = selected;
        while (current.Edit is { } edit)
        {
            if (edit.Changes.VoiceSourceVersionId is { } id) return id;
            if (edit.Changes.Sign == null || edit.Film != null || !edit.HasAudio) break;
            try { current = owner.EarlierClip(current, edit.ParentId); }
            catch (InvalidDataException) { break; }
        }
        return null;
    }

    private static VideoRenderTiming? RecordingTiming(VideoSession owner, VideoClipVersion voice,
        VideoFilmPlan film, VideoShotClock clock, double[] lengths)
    {
        if (lengths.Length < 2) return null;
        // Older mixes have no separate frame receipt. Follow only their actual
        // recording, without opening the source movie or relying on its path.
        while (film.VoiceShotSeconds != null)
        {
            if (film.VoiceTiming != null) return film.VoiceTiming;
            // A later caption or title pass retains the mix through its parent.
            var id = voice.Edit?.Changes.VoiceSourceVersionId ?? voice.Edit?.ParentId;
            if (id == null) return null;
            try { voice = owner.EarlierClip(voice, id); }
            catch (InvalidDataException) { return null; }
            if (voice.Edit?.Film is not { H3Recordings: { } tracks } earlier ||
                earlier.LastVoice is not { } source || !earlier.HasRecordingFor(source) ||
                !tracks.Select(t => t.Sha256).SequenceEqual(film.H3Recordings!.Select(t => t.Sha256)) ||
                !(earlier.VoiceShotSeconds ?? earlier.Scenes.Select(s => s.Seconds).ToArray()).SequenceEqual(lengths))
                return null;
            film = earlier;
            clock = film.ShotClock();
        }
        return clock.RecordedEnds is { Length: > 1 } ends
            ? new(clock.Fps, ends.ToArray()) { FpsDenominator = clock.FpsDenominator } : null;
    }

    private static bool MatchesCuts(VideoShotClock picture, VideoShotClock voice, double[] shotLengths,
        VideoRenderTiming? timing)
    {
        if (picture.Seconds.Length != voice.Seconds.Length ||
            picture.Seconds.Zip(voice.Seconds).Any(p => Math.Abs(p.First - p.Second) > .05))
            return false;
        if (timing != null && (timing.EstimatedCuts || !double.IsFinite(timing.Fps) || timing.Fps <= 0 ||
            timing.Boundaries == null || timing.Boundaries.Length != shotLengths.Length)) return false;
        var ends = picture.RecordedEnds;
        double at = 0;
        for (var i = 0; i < shotLengths.Length; i++)
        {
            at += shotLengths[i];
            var cut = at;
            if (timing != null)
            {
                var frames = timing.Boundaries;
                if (frames[i] <= (i == 0 ? 0 : frames[i-1])) return false;
                cut = VideoShotClock.FrameSeconds(frames[i],timing.Fps,timing.FpsDenominator);
                if (Math.Abs(cut - at) > .05) return false;
            }
            // The movie end can differ by a final partial frame. Only compare
            // interior cuts, using the recorded cut after any rate conversions.
            if (ends != null && i < ends.Length - 1 && Math.Abs(cut * picture.Fps - ends[i]) > .500001)
                return false;
        }
        return true;
    }

    private static VideoShotClock Clock(VideoFilmPlan film, double duration)
    {
        if (!double.IsFinite(duration) || duration <= 0) throw new InvalidDataException("audio-duration");
        if (film.Scenes is not { Length: > 0 } || film.Scenes.Any(s => s is null || !(s.Seconds > 0) ||
            !double.IsFinite(s.Seconds)) || film.Next >= 0)
            throw new InvalidDataException("audio-sync");
        var clock = film.ShotClock();
        if (Math.Abs(clock.Seconds[^1] - duration) > .05 || Math.Abs(film.Duration - duration) > .05)
            throw new InvalidDataException("audio-duration");
        if (film.Rendered != null && clock.RecordedEnds == null)
            throw new InvalidDataException("audio-sync");
        if (film.VoiceShotSeconds is not { } shots) return clock;
        var times = new double[shots.Length+1];
        for (int i = 0; i < shots.Length; i++) times[i+1] = times[i] + shots[i];
        return new(times, 0);
    }
}
