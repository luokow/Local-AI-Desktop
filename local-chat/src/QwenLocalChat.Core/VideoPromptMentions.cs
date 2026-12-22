namespace QwenLocalChat.Core;

public sealed record VideoPromptMention(string Tag, string Kind, int Index, string FileName = "")
{
    public string SourcePath { get; init; } = "";
    public bool IsSoundtrack { get; init; }
    public string Label => Kind switch
    {
        "Picture" => $"图{Index}",
        "Video" => $"视频{Index}",
        "Audio" => $"音频{Index}",
        _ => $"{Kind} {Index}",
    };

    public string Display => string.IsNullOrWhiteSpace(FileName)
        ? $"{Label}  {Tag}"
        : $"{Label}  {FileName}  {Tag}";
}

/// <summary>
/// `@` completion for MiniMax H3 prompt tags (`&lt;Picture N&gt;`, `&lt;Video N&gt;`, `&lt;Audio N&gt;`).
/// The menu lists chip order plus file name; inserting still writes the official tag.
/// </summary>
public static class VideoPromptMentions
{
    public static IReadOnlyList<VideoPromptMention> ForMedia(
        VideoMediaInputs inputs, IReadOnlySet<string>? videoSoundtracks = null, bool audioKnown = true)
    {
        var media = inputs.ActiveInputs();
        string[] pictures = media.Mode switch
        {
            VideoConditioningMode.FirstFrame => [media.FirstFramePath ?? ""],
            VideoConditioningMode.LastFrame => [media.LastFramePath ?? ""],
            VideoConditioningMode.FirstLastFrame => [media.FirstFramePath ?? "", media.LastFramePath ?? ""],
            _ => media.ResolvedReferenceImages().ToArray(),
        };
        var videos = media.ResolvedReferenceVideos();
        var result = Candidates(media.Mode, pictures, videos, []).ToList();
        // H3 enumerates each video's own soundtrack before all standalone audio.
        // Never guess an external tag while the decoder is still inspecting a reference.
        if (videos.Count > 0 && (!audioKnown || videoSoundtracks is null)) return result;
        int audioIndex = 0;
        foreach (var path in videos)
            if (videoSoundtracks?.Contains(path) == true)
                result.Add(Audio(path, ++audioIndex, true));
        foreach (var path in media.ResolvedReferenceAudios())
            result.Add(Audio(path, ++audioIndex, false));
        return result;

        static VideoPromptMention Audio(string path, int index, bool embedded)
            => new($"<Audio {index}>", "Audio", index, Path.GetFileName(path))
                { SourcePath = path, IsSoundtrack = embedded };
    }

    public static IReadOnlyList<VideoPromptMention> Candidates(
        VideoConditioningMode mode,
        int imageCount,
        int videoCount,
        int audioCount)
        => Candidates(mode, DummyPaths(imageCount), DummyPaths(videoCount), DummyPaths(audioCount));

    public static IReadOnlyList<VideoPromptMention> Candidates(
        VideoConditioningMode mode,
        IReadOnlyList<string>? imagePaths,
        IReadOnlyList<string>? videoPaths,
        IReadOnlyList<string>? audioPaths)
    {
        if (mode is VideoConditioningMode.Text) return [];
        if (!VideoMediaCapabilities.IsReferenceFamily(mode)
            && !VideoMediaCapabilities.IsKeyframeFamily(mode))
            return [];
        if (VideoMediaCapabilities.IsKeyframeFamily(mode))
            return Build("Picture", imagePaths).Where(item =>
                item.Index <= (mode == VideoConditioningMode.FirstLastFrame ? 2 : 1)).ToArray();
        var items = new List<VideoPromptMention>();
        items.AddRange(Build("Picture", imagePaths));
        items.AddRange(Build("Video", videoPaths));
        items.AddRange(Build("Audio", audioPaths));
        return items;
    }

    public static bool TryGetActiveQuery(string? text, int caret, out int atIndex, out string query)
    {
        atIndex = -1;
        query = "";
        if (string.IsNullOrEmpty(text) || caret < 1 || caret > text.Length) return false;

        for (var i = caret - 1; i >= 0; i--)
        {
            var ch = text[i];
            if (ch == '@')
            {
                // "画面参考@图" and "镜头，@" are normal Chinese input.
                // Preserve ordinary email addresses and handles inside words.
                if (i > 0 && (char.IsAsciiLetterOrDigit(text[i - 1])
                    || text[i - 1] is '_' or '.' or '-' or '+' or '@')) return false;
                query = text[(i + 1)..caret];
                if (query.Length > 0 && query.Any(char.IsWhiteSpace)) return false;
                atIndex = i;
                return true;
            }
            if (char.IsWhiteSpace(ch)) return false;
        }

        return false;
    }

    public static IReadOnlyList<VideoPromptMention> Filter(IReadOnlyList<VideoPromptMention> candidates, string? query)
    {
        var items = candidates ?? [];
        if (string.IsNullOrWhiteSpace(query)) return items.ToArray();
        var needle = query.Trim();
        return items
            .Where(item => Matches(item, needle))
            .ToArray();
    }

    public static string Insert(string text, int atIndex, int caret, string tag, out int newCaret)
    {
        text ??= "";
        if (atIndex < 0 || atIndex > text.Length) throw new ArgumentOutOfRangeException(nameof(atIndex));
        if (caret < atIndex || caret > text.Length) throw new ArgumentOutOfRangeException(nameof(caret));

        var prefix = text[..atIndex];
        var suffix = caret < text.Length ? text[caret..] : "";
        var insertion = tag ?? "";
        if (suffix.Length == 0 || !char.IsWhiteSpace(suffix[0]))
            insertion += " ";
        var next = prefix + insertion + suffix;
        newCaret = prefix.Length + insertion.Length;
        return next;
    }

    private static bool Matches(VideoPromptMention item, string needle)
    {
        if (item.Tag.Contains(needle, StringComparison.OrdinalIgnoreCase)) return true;
        if (item.Kind.Contains(needle, StringComparison.OrdinalIgnoreCase)) return true;
        if (item.Label.Contains(needle, StringComparison.OrdinalIgnoreCase)) return true;
        if (item.Index.ToString().Contains(needle, StringComparison.Ordinal)) return true;
        if (!string.IsNullOrWhiteSpace(item.FileName)
            && item.FileName.Contains(needle, StringComparison.OrdinalIgnoreCase))
            return true;
        var stem = Path.GetFileNameWithoutExtension(item.FileName);
        return !string.IsNullOrWhiteSpace(stem)
               && stem.Contains(needle, StringComparison.OrdinalIgnoreCase);
    }

    private static IEnumerable<VideoPromptMention> Build(string kind, IReadOnlyList<string>? paths)
    {
        if (paths is null) yield break;
        for (var i = 0; i < paths.Count; i++)
        {
            if (string.IsNullOrWhiteSpace(paths[i])) continue;
            yield return new VideoPromptMention($"<{kind} {i + 1}>", kind, i + 1, Path.GetFileName(paths[i]))
                { SourcePath = paths[i] };
        }
    }

    private static IReadOnlyList<string> DummyPaths(int count)
        => Enumerable.Range(1, Math.Max(0, count)).Select(i => $"slot-{i}").ToArray();
}
