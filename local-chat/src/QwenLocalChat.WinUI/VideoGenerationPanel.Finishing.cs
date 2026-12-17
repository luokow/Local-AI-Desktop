using System.Text.RegularExpressions;
using QwenLocalChat.Core;
using Windows.Media.SpeechSynthesis;
using static QwenLocalChat_WinUI.UiLanguage;

namespace QwenLocalChat_WinUI;

public sealed partial class VideoGenerationPanel
{
    private static VideoFinish ChooseVoice(VideoFinish finish, string? sceneText = null, VideoFilmPlan? source = null)
    {
        if (!finish.HasVoice || finish.VoiceEngine != null) return finish;
        if (source?.HasRecordingFor(finish)==true) return finish with { VoiceEngine=VideoFinish.RecordedH3 };
        var chinese = VideoCue.IsMandarinScript(finish.Narration ?? finish.Captions ?? sceneText);
        return finish with { VoiceEngine = chinese && VideoStudio.MandarinRoot != null
            ? VideoFinish.Neural : VideoFinish.SystemVoice };
    }

    private static string VoiceName(VideoFinish finish) => finish.VoiceEngine switch
    {
        VideoFinish.RecordedH3 => Pick("H3 配音（已录）","Recorded H3 voice-over"),
        VideoFinish.Neural => Pick("中文自然配音","Natural Mandarin voice-over"),
        _ => Pick("系统配音","System voice-over")
    };

    private static string FinishCaption(VideoFinish finish, int[]? versions = null)
    {
        var names = new List<string>();
        if (versions is not null) names.Add(Pick("拼接版本 ", "Join takes ") + string.Join(" → ", versions));
        if (finish.HasVoice) names.Add(VoiceName(finish) + (finish.AutoVoice && !finish.HasText
            ? Pick("（按镜头描述）", " (shot text)") : ""));
        if (finish.HasText) names.Add(finish.AutoCaptions && !finish.HasVoice
            ? Pick("按镜头描述加字幕", "Caption shot text") : Pick("字幕", "Captions"));
        if (finish.MusicPath != null) names.Add($"{Path.GetFileName(finish.MusicPath)} {finish.MusicGain:0%}");
        if (finish.Silent) names.Add(Pick("静音", "Silent"));
        else if (finish.SourceGain != 1 || finish.KeepLevel) names.Add(Pick("原声 ", "Original ") + $"{finish.SourceGain:0%}");
        if (finish.Denoise) names.Add(Pick("画面降噪", "Denoise"));
        if (finish.FrameRate is int fps) names.Add(fps == 0 ? Pick("补帧 2×", "Interpolate 2×") : $"{fps} fps");
        if (finish.Upscale) names.Add(Pick("超分 2×", "Upscale 2×"));
        return string.Join(" · ", names);
    }

    private static string FinishPreview(VideoEditPlan edit, VideoClipVersion selected)
    {
        var finish = ChooseVoice(edit.Finish!,SceneText(selected),edit.JoinVersions==null ? selected.Edit?.Film : null);
        if (edit.VoiceOnly) return VoiceName(finish) + Pick(" · 只换配音，沿用文稿和画面，另存新版",
            " · Keep the script and picture, change the voice in a copy");
        var replace = false;
        if (edit.JoinVersions == null && selected.Edit?.Film is { } film)
        {
            var preview = film.AddPass(film.Id,selected.Id,finish,out replace);
            finish = preview.Subsequent?.LastOrDefault() ?? preview.Finish;
        }
        return FinishCaption(finish,edit.JoinVersions) + (replace
            ? Pick(" · 新版替换原有同类内容，保留旧版", " · Replace matching tracks in a copy")
            : Pick(" · 本地另存，不重拍", " · Local copy, no generation"));
    }

    private static string FilmTitle(VideoFilmPlan film)
    {
        var names = new List<string>();
        if (film.Scenes.Length > 1) names.Add(Pick($"{film.Scenes.Length} 镜合成", $"{film.Scenes.Length} shots"));
        foreach (var finish in new[] { film.Finish }.Concat(film.Subsequent ?? []))
            if (FinishCaption(finish) is { Length: > 0 } name) names.Add(name);
        return names.Count > 0 ? string.Join(" · ", names) : Pick("成片", "Film");
    }

    private string FinishIssue(VideoFinish finish, VideoFilmPlan? timeline = null)
    {
        if (finish.Upscale && new VideoStudio(CurrentProfile.Service.ComfyUiRoot).WeightsPath.Length == 0)
            return StudioError(new InvalidDataException("no-upscaler"));
        if (finish.VoiceEngine==VideoFinish.RecordedH3 && timeline?.HasRecordingFor(finish)!=true)
            return StudioError(new InvalidDataException("missing-recording"));
        if (finish.VoiceEngine==VideoFinish.Neural)
        {
            if (VideoStudio.MandarinRoot==null) return StudioError(new InvalidDataException("no-natural-voice"));
            if ((finish.Narration ?? finish.Captions) is { Length:>0 } text && !VideoCue.IsMandarinScript(text))
                return StudioError(new InvalidDataException("voice-language"));
        }
        if (finish.FrameRate > 240) return StudioError(new InvalidDataException("bad-frame-rate"));
        if (finish.Silent && (finish.HasVoice || finish.MusicPath is not null))
            return StudioError(new InvalidDataException("audio-conflict"));
        return "";
    }

    private static string StudioError(Exception ex) => ex.Message switch
    {
        _ when ex is RecordedCueException => ex.Message,
        "short-source" => Pick("这一镜短于计划时长，已保留原片。请重拍未完成的镜头。", "This shot is too short. Kept the original. Resume to reshoot it."),
        "source-changed" or "missing-source" or "bad-timeline" =>
            Pick("有镜头缺失、变动或时长不足。请找回原片，已生成的版本都保留。", "A source is missing, changed or too short. Restore it. Saved takes are kept."),
        "missing-script" => Pick("没有可用的镜头文稿。请写明字幕或配音，如 加字幕「雨后」。", "Provide text, e.g. Add captions \"After rain\"."),
        "caption-too-long" => Pick("这段字幕放不下，请缩短或分句。", "The caption does not fit. Shorten it or use shorter sentences."),
        "no-upscaler" => Pick("找不到匹配的本地超分模型。请核对视频工具目录里的 realesr-general-x4v3.pth。", "Check realesr-general-x4v3.pth in the video tools folder."),
        "missing-recording" => Pick("当前版本没有与这份文稿逐句对应的 H3 录音。可以换用自然配音或系统配音。",
            "No matching H3 recording for this script. Choose the Mandarin or system voice."),
        "voice-language" => Pick("自然配音需要中文文稿。英文可用系统配音。","Natural voice-over needs Chinese text. Use the system voice for English."),
        "no-natural-voice" => Pick("中文语音文件缺失或校验失败。请恢复本地语音包或改用系统配音。",
            "The Mandarin voice files are missing or invalid. Restore the local voice pack or choose the system voice."),
        "no-voice" => Pick("本机没有匹配的系统语音。请先添加对应语言的语音。", "Install a system voice for this language."),
        "silent-voice" or "audio-duration" or "audio-sync" => Pick("配音或音画时间未通过检查，已保留原片。", "Voice or timing validation failed. Original kept."),
        "bad-frame-rate" => Pick("补帧目标需高于原片帧率，并且不超过 240 fps。", "Choose a rate above the original and at most 240 fps."),
        "audio-conflict" => Pick("静音和添加声音不能同时执行。请保留一项。", "Choose silence or added audio."),
        "voice-too-long" => Pick("旁白超出这段画面，请缩短文稿或延长画面。语音没有被截断。", "The narration is too long. Shorten the text or allow more time. No speech was cut."),
        "no-runtime" => Pick("请检查视频模型目录中的 Python、PyAV 和图像处理组件。", "Check Python, PyAV and the image libraries in the video model folder."),
        _ when ex is FileNotFoundException or DirectoryNotFoundException => Pick("找不到镜头或素材，请先恢复文件。", "A source is missing. Restore the file first."),
        _ => Pick("处理未完成，已保留原片。", "Processing did not finish. Original kept. ") + ex.Message
    };

    private static async Task<VideoFinish> BindFinishAsync(VideoFinish finish, CancellationToken token)
    {
        if (finish.MusicPath is not { } music) return finish;
        var hash = await VideoVersionFiles.DigestAsync(music, token);
        if (finish.MusicSha256 is { } original && !string.Equals(original, hash, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("source-changed");
        return finish with { MusicSha256 = hash };
    }

    private static string SceneText(VideoClipVersion version)
    {
        if (version.Edit?.Film is { } film)
            return string.Join("。", film.Scenes.Select(s => s.Action).Where(s => s.Length > 0));
        if (version.Request?.Origin?.Editor is not { } editor) return "";
        var text = string.IsNullOrWhiteSpace(editor.Template) ? editor.Text : editor.Extras?.Action ?? "";
        if (text.Contains("integrated_multimodal_description:", StringComparison.OrdinalIgnoreCase)
            || text.Contains("detailed_description:", StringComparison.OrdinalIgnoreCase)) return "";
        return VideoStory.Description(text);
    }

    private async Task<(VideoFilmPlan, VideoClipInfo)> FinishLocalAsync(VideoSession owner, VideoClipVersion selected,
        VideoEditPlan edit, string root, string target, CancellationToken token)
    {
        var studio = new VideoStudio(root);
        if (edit.VoiceOnly)
        {
            if (selected.Edit?.Film is not { LastVoice: not null } timeline || edit.Finish?.VoiceEngine is not { } engine)
                throw new InvalidDataException("missing-script");
            var changed = timeline.WithVoice(Guid.NewGuid().ToString("N"),selected.Id,engine);
            return (changed,await RenderTimelineAsync(studio,owner,changed,target,token));
        }
        var finish = await BindFinishAsync(ChooseVoice(edit.Finish!,SceneText(selected),edit.JoinVersions==null ? selected.Edit?.Film : null), token);
        var clips = edit.JoinVersions?.Select(n => owner.Versions[n-1]).ToArray() ?? [selected];
        var inputs = new List<VideoInput>();
        foreach (var clip in clips)
            inputs.Add(new(clip.OutputPath, clip.OutputSha256 ?? await VideoVersionFiles.DigestAsync(clip.OutputPath, token)));
        var metadata = await studio.ProbeAsync(inputs.ToArray(), token);
        var scenes = clips.Select((v,i) =>
        {
            var source = owner.GenerationFor(v);
            var text = SceneText(v);
            if (text.Length == 0 && source is not null) text = SceneText(source);
            return new VideoScene(text, text, metadata[i].DurationSeconds, v.Id, inputs[i].Sha256);
        }).ToArray();
        var plan = new VideoFilmPlan(Guid.NewGuid().ToString("N"), "", scenes, finish, 0, selected.Id);
        var prior = edit.JoinVersions is null ? selected.Edit?.Film : null;
        if (prior == null)
            return (plan, await RenderCutAsync(studio,owner,plan,target,plan,token));
        var saved = prior.AddPass(plan.Id,selected.Id,finish,out var rebuild);
        var result = rebuild
            ? await RenderTimelineAsync(studio,owner,saved,target,token)
            : await RenderCutAsync(studio,owner,plan,target,prior,token);
        return (saved, result);
    }

    private static VideoClipVersion Source(VideoSession owner, VideoScene scene)
        => owner.Versions.FirstOrDefault(v => v.Id == scene.ClipId)
            ?? throw new InvalidDataException("missing-source");

    private async Task<VideoClipInfo> RenderTimelineAsync(VideoStudio studio, VideoSession owner,
        VideoFilmPlan film, string target, CancellationToken token)
    {
        var intermediates = new List<string>();
        var passes = film.Subsequent ?? [];
        string Destination(bool final)
        {
            if (final) return target;
            var temp = Path.Combine(Path.GetDirectoryName(target)!, $"film-pass-{Guid.NewGuid():N}.mp4");
            intermediates.Add(temp);
            return temp;
        }
        try
        {
            var output = Destination(passes.Length==0);
            var info = await RenderCutAsync(studio,owner,film,output,film,token);
            for (int i=0;i<passes.Length;i++)
            {
                var source = new VideoInput(output,await VideoVersionFiles.DigestAsync(output,token),info.DurationSeconds);
                var pass = film with { Fps=0, Finish=passes[i], Scenes=[new("","",info.DurationSeconds,film.Id,source.Sha256)] };
                output = Destination(i==passes.Length-1);
                info = await RenderCutAsync(studio,owner,pass,output,film,token,[source]);
            }
            return info;
        }
        finally
        {
            foreach (var path in intermediates) DiscardStudioTemp(path);
        }
    }

    private async Task<VideoClipInfo> RenderCutAsync(VideoStudio studio, VideoSession owner, VideoFilmPlan plan,
        string target, VideoFilmPlan script, CancellationToken token, VideoInput[]? alternate = null)
    {
        var sources = alternate ?? plan.Scenes.Select(s => new VideoInput(Source(owner,s).OutputPath, s.Sha256, s.Seconds)).ToArray();
        var finish = plan.Finish;
        var voices = finish.HasVoice ? script.Cues(finish.Narration ?? finish.Captions) : [];
        var subtitles = finish.HasText ? script.Cues(finish.Captions ?? finish.Narration) : [];
        var scratch = new List<string>();
        try
        {
            byte[][]? narration = null;
            if (voices.Length!=0 && finish.VoiceEngine==VideoFinish.RecordedH3 && !script.HasRecordingFor(finish))
                throw new InvalidDataException("missing-recording");
            if (voices.Length!=0 && finish.VoiceEngine==VideoFinish.Neural)
            {
                if (voices.Any(c=>!VideoCue.IsMandarinScript(c.Text))) throw new InvalidDataException("voice-language");
                narration = await studio.MandarinAsync(voices,token);
            }
            for (int i=0; i<voices.Length; i++)
            {
                token.ThrowIfCancellationRequested();
                var path = Path.Combine(Path.GetDirectoryName(target)!, $"voice-{Guid.NewGuid():N}.wav");
                var bytes = finish.VoiceEngine==VideoFinish.RecordedH3
                    ? await ReadRecordedCueAsync(script.H3Recordings![i],voices[i],i+1,token)
                    : narration==null ? await SpeakCueAsync(voices[i],token) : narration[i];
                await using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None, 65536, true);
                scratch.Add(path);
                await output.WriteAsync(bytes, token);
                if (i < subtitles.Length && subtitles[i] == voices[i])
                    subtitles[i] = subtitles[i].TimedToSpeech(WaveSeconds(bytes));
                voices[i] = voices[i] with { Path = path };
            }
            var result = await studio.RenderAsync(sources, plan, target, subtitles, voices,
                !IsGenerating || owner.Id == _runningSessionId, token);
            return new(result.Width, result.Height, result.DurationSeconds, result.HasAudio);
        }
        finally
        {
            foreach (var path in scratch) DiscardStudioTemp(path);
        }
    }

    private static void DiscardStudioTemp(string path)
    {
        try { File.Delete(path); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }

    // Keep a recording error distinct from the source video or music changing.
    private sealed class RecordedCueException(int line, string zh, string en, Exception? cause = null)
        : IOException(Pick($"第 {line} 句 H3 录音{zh}。请恢复录音或换用其他配音。成片已保留。",
            $"H3 recording for line {line} {en}. Restore it or choose another voice. Saved videos are unchanged."), cause)
    {
    }

    private static async Task<byte[]> ReadRecordedCueAsync(VideoVoiceLine take, VideoCue cue, int line, CancellationToken token)
    {
        if (!Path.IsPathFullyQualified(take.Path) || take.Path[1]!=':' ||
            !string.Equals(Path.GetExtension(take.Path),".wav",StringComparison.OrdinalIgnoreCase))
            throw new RecordedCueException(line, "路径无效", "has an invalid path");

        // Read and verify the same bytes. Original recordings never enter the scratch collection.
        byte[] bytes;
        try
        {
            bytes = await File.ReadAllBytesAsync(take.Path, token);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
        {
            throw new RecordedCueException(line, "无法读取", "could not be read", error);
        }
        var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes));
        if (!hash.Equals(take.Sha256, StringComparison.OrdinalIgnoreCase))
            throw new RecordedCueException(line, "已变动", "has changed");
        double seconds;
        try { seconds = WaveSeconds(bytes); }
        catch (InvalidDataException error)
        {
            throw new RecordedCueException(line, "格式无效", "is not a valid WAV file", error);
        }
        if (seconds > cue.End-cue.Start+.00001)
            throw new RecordedCueException(line, "超出这段画面的时长", "is longer than the available time");
        return bytes;
    }

    private static async Task<byte[]> SpeakCueAsync(VideoCue cue, CancellationToken token)
    {
        var locale = Regex.IsMatch(cue.Text, @"[\u3400-\u9fff]") ? "zh-CN" : "en-US";
        var voice = SpeechSynthesizer.AllVoices.FirstOrDefault(v => v.Language.Equals(locale, StringComparison.OrdinalIgnoreCase))
            ?? SpeechSynthesizer.AllVoices.FirstOrDefault(v => v.Language.StartsWith(locale[..3], StringComparison.OrdinalIgnoreCase));
        if (voice == null) return await VideoDesktopNarration.SpeakAsync(cue, locale, token);
        using var synth = new SpeechSynthesizer { Voice = voice };
        synth.Options.AppendedSilence = SpeechAppendedSilence.Min;
        var allotted = cue.End - cue.Start;
        double rate = 1;
        for (int i=0; i<3; i++)
        {
            synth.Options.SpeakingRate = rate;
            using var wave = await synth.SynthesizeTextToStreamAsync(cue.Text).AsTask(token);
            using var audio = wave.AsStreamForRead();
            using var memory = new MemoryStream();
            await audio.CopyToAsync(memory, token);
            var bytes = memory.ToArray();
            // Windows returns PCM WAVE. Do not play through a device or cut off an overlong sentence.
            double length = WaveSeconds(bytes);
            if (length <= allotted) return bytes;
            if (rate >= 1.45) break;
            rate = Math.Min(1.45, rate*length/allotted*1.04);
        }
        throw new InvalidDataException("voice-too-long");
    }

    private static double WaveSeconds(byte[] data)
    {
        if (data.Length < 44 || !data.AsSpan(0,4).SequenceEqual("RIFF"u8)
            || !data.AsSpan(8,4).SequenceEqual("WAVE"u8)) throw new InvalidDataException("audio-duration");
        int bps = 0;
        for (int i=12; i+8<=data.Length;)
        {
            var count = BitConverter.ToInt32(data, i+4);
            if (count < 0 || count > data.Length-i-8) break;
            if (data.AsSpan(i,4).SequenceEqual("fmt "u8) && count>=16) bps=BitConverter.ToInt32(data,i+16);
            if (data.AsSpan(i,4).SequenceEqual("data"u8) && bps>0 && count>0) return (double)count/bps;
            i += 8+count+(count & 1);
        }
        throw new InvalidDataException("audio-duration");
    }
}
