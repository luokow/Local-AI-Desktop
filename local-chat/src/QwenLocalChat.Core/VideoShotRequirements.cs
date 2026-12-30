using System.Text.RegularExpressions;

namespace QwenLocalChat.Core;

/// <summary>A lossless view of what the workflow receives. No model inference or rewriting in the preview.</summary>
public sealed record VideoShotRequirements(string Prompt, string Picture, string Sound, string Music, string Alignment)
{
    private static readonly Regex Tag = new(@"<(?:Picture|Video|Audio) \d+>", RegexOptions.CultureInvariant | RegexOptions.Compiled);

    public static IEnumerable<string> Tags(string text)
        => Tag.Matches(text).Select(match => match.Value).Distinct(StringComparer.Ordinal);

    public bool HasCameraConflict => VideoShotNotes.HasCameraConflict(Picture);

    // Use the frozen sound field, never a substring from the picture, dialogue, or a later draft.
    public bool RequiresSilentOutput => VideoShotNotes.RequestsSilence(Sound)
        && (Music.Length == 0 || Music.Equals("N/A", StringComparison.OrdinalIgnoreCase));

    // The user can resume editing the slots after clearing a template body. Keep
    // their source identities, but never substitute this text into a submission.
    public static string BindingText(string input, string? template, string? fullEdit)
        => string.IsNullOrWhiteSpace(fullEdit) ? template + "\n" + input : fullEdit;

    public static void RememberSources(Dictionary<string, string> sources, string authored,
        IReadOnlyList<VideoPromptMention> media, bool confirmChanges = false)
    {
        var requested = Tags(authored).ToHashSet(StringComparer.Ordinal);
        foreach (var tag in sources.Keys.Where(tag => !requested.Contains(tag)).ToArray())
            sources.Remove(tag);
        foreach (var item in media.Where(item => requested.Contains(item.Tag)))
        {
            if (confirmChanges) sources[item.Tag] = item.SourcePath;
            else sources.TryAdd(item.Tag, item.SourcePath);
        }
    }

    public VideoTagConflict? FindConflict(IReadOnlyList<VideoPromptMention> media, IReadOnlyDictionary<string, string> sources)
        => FindConflict(Prompt, media, sources);

    public static VideoTagConflict? FindOpeningConflict(string? prompt, string path,
        IReadOnlyDictionary<string, string>? sources = null, string? changes = null)
    {
        var media = VideoPromptMentions.ForMedia(new(VideoConditioningMode.FirstFrame, path));
        // A new direction is written for the chosen opening. Only the original
        // shot's own tags can carry a binding from the earlier script.
        var conflict = string.IsNullOrEmpty(prompt) ? null : FindConflict(prompt, media, sources);
        if (conflict is { Current: null } || string.IsNullOrEmpty(changes)) return conflict;
        return FindConflict(changes, media, null) ?? conflict;
    }

    private static VideoTagConflict? FindConflict(string prompt, IReadOnlyList<VideoPromptMention> media,
        IReadOnlyDictionary<string, string>? sources)
    {
        VideoTagConflict? changed = null;
        foreach (var tag in Tags(prompt))
        {
            var active = media.FirstOrDefault(m => m.Tag == tag);
            var original = sources?.GetValueOrDefault(tag);
            if (active is null) return new(tag, original, null);
            if (!string.IsNullOrWhiteSpace(original) && !string.Equals(original, active.SourcePath, StringComparison.OrdinalIgnoreCase))
                changed ??= new(tag, original, active.SourcePath);
        }
        return changed;
    }
}

public sealed record VideoTagConflict(string Tag, string? Original, string? Current);
