namespace QwenLocalChat.Core;

/// <summary>The same ordered clips and scene scripts feed the preview and the local export.</summary>
public sealed record VideoFinishInputs(VideoFinish Finish, (VideoClipVersion Clip, string Text)[] Sources)
{
    public static VideoFinishInputs Resolve(VideoSession owner, VideoClipVersion selected, VideoEditPlan edit,
        bool? mandarinAvailable = null)
    {
        if (edit.Finish is not { } finish || edit.JoinVersions?.Any(n => n < 1 || n > owner.Versions.Count) == true)
            throw new InvalidDataException("bad-timeline");
        var clips = edit.JoinVersions?.Select(n => owner.Versions[n-1]).ToArray() ?? [selected];
        var singleText = edit.JoinVersions == null ? SceneText(selected) : null;
        var sources = clips.Select(clip =>
        {
            var text = singleText ?? SceneText(clip);
            if (text.Length == 0 && owner.GenerationFor(clip) is { } source) text = SceneText(source);
            return (Clip: clip, Text: text);
        }).ToArray();

        // A join has no single take's recording. Keep scene boundaries when
        // checking the language, just as the renderer does for automatic cues.
        var timeline = edit.JoinVersions == null ? selected.Edit?.Film : null;
        var script = string.Join("\n", sources.Select(s => s.Text));
        return new(ChooseVoice(finish, script, timeline, mandarinAvailable), sources);
    }

    public static VideoFinish ChooseVoice(VideoFinish finish, string? sceneText, VideoFilmPlan? source = null,
        bool? mandarinAvailable = null)
    {
        if (!finish.HasVoice || finish.VoiceEngine != null) return finish;
        if (source?.HasRecordingFor(finish)==true) return finish with { VoiceEngine=VideoFinish.RecordedH3 };
        var chinese = VideoCue.IsMandarinScript(finish.Narration ?? finish.Captions ?? sceneText);
        return finish with { VoiceEngine = chinese && (mandarinAvailable ?? VideoStudio.MandarinRoot != null)
            ? VideoFinish.Neural : VideoFinish.SystemVoice };
    }

    public static string SceneText(VideoClipVersion version)
    {
        if (version.Edit?.Film is { } film)
            return string.Join("。", film.Scenes.Select(s => s.Action).Where(s => s.Length > 0));
        if (version.Request?.Origin?.Editor is not { } editor) return "";
        var text = string.IsNullOrWhiteSpace(editor.Template) ? editor.Text : editor.Extras?.Action ?? "";
        if (text.Contains("integrated_multimodal_description:", StringComparison.OrdinalIgnoreCase)
            || text.Contains("detailed_description:", StringComparison.OrdinalIgnoreCase)) return "";
        return VideoStory.Description(text);
    }
}
