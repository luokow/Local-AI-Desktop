namespace QwenLocalChat.Core;

/// <summary>
/// User-authored storyboard metadata. It is deliberately separate from legacy
/// prompt text: a missing storyboard means the original draft is still the
/// authoritative source and is never rewritten on load.
/// </summary>
public sealed record VideoStoryboardShot(string Action, int Seconds, string? Camera = null,
    string? Transition = null, string? Reference = null)
{
    public VideoStoryboardShot Normalize(int minimumSeconds, int maximumSeconds)
        => this with
        {
            Action = (Action ?? "").Trim(),
            Seconds = Math.Clamp(Seconds, minimumSeconds, maximumSeconds),
            Camera = Empty(Camera), Transition = Empty(Transition), Reference = Empty(Reference)
        };

    private static string? Empty(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();
}

public sealed record VideoStoryboardDraft(VideoStoryboardShot[] Shots, string? PostProduction = null, string? SharedDirections = null)
{
    public static VideoStoryboardDraft FromStory(VideoStory story) =>
        new(story.Scenes.Select(scene => new VideoStoryboardShot(scene.Action, (int)Math.Round(scene.Seconds))).ToArray(),
            story.FinishingDirections, story.SharedDirections);

    public VideoStoryboardDraft? Normalize(VideoGenerationCapabilities caps)
    {
        if (Shots is not { Length: > 1 and <= 1000 } || caps.ValidateDefinition().Count > 0
            || Shots.Any(shot => shot is null || string.IsNullOrWhiteSpace(shot.Action))) return null;
        var clean = Shots.Select(shot => shot.Normalize(caps.MinimumDurationSeconds, caps.MaximumDurationSeconds)).ToArray();
        return this with { Shots = clean, PostProduction = PostProduction?.Trim(), SharedDirections = SharedDirections?.Trim() };
    }

    public bool Matches(string text) => Shots is { Length: > 1 and <= 1000 }
        && !Shots.Any(shot => shot is null || shot.Seconds is < 1 or > 300 || string.IsNullOrWhiteSpace(shot.Action))
        && (text == ToPrompt() || text == ToPrompt(true));

    /// <summary>Creates ordinary numbered prompt text so the existing story planner,
    /// request receipt and old workflows consume the exact user edits.</summary>
    public string ToPrompt(bool english = false)
    {
        var duration = Shots.Sum(shot => shot.Seconds);
        var header = english ? $"Make a {duration}-second video, " : $"做一个 {duration} 秒的视频，";
        if (!string.IsNullOrWhiteSpace(SharedDirections)) header += SharedDirections.Trim() + "，";
        var parts = Shots.Select((shot, index) =>
        {
            var details = new[] { shot.Action, shot.Camera, shot.Transition, shot.Reference }
                .Where(value => !string.IsNullOrWhiteSpace(value));
            return english ? $"Shot {index + 1}: {string.Join("; ", details)}" : $"第 {index + 1} 镜：{string.Join("；", details)}";
        }).ToList();
        if (!string.IsNullOrWhiteSpace(PostProduction)) parts.Add(PostProduction.Trim());
        return header + string.Join("。", parts);
    }

    public VideoStory? ToStory(VideoGenerationCapabilities caps, bool english = false, string? audioPath = null)
    {
        var prompt = ToPrompt(english);
        var parsed = VideoStory.Plan(prompt, caps, audioPath: audioPath);
        if (parsed is { Error: not VideoEditReason.None }) return parsed;
        if (parsed is null || parsed.Scenes.Length != Shots.Length || Shots.Any(shot =>
                shot.Seconds < caps.MinimumDurationSeconds || shot.Seconds > caps.MaximumDurationSeconds))
            return new VideoStory(prompt, [], new(), VideoEditReason.InvalidTimeline);
        var scenes = parsed.Scenes.Select((scene, index) => scene with
        {
            Action = Shots[index].Action.Trim(),
            Seconds = Shots[index].Seconds
        }).ToArray();
        return parsed with { Scenes = scenes };
    }
}
