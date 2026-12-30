using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

internal static class TranslationResults
{
    internal static bool SameWork(HanhuaKind kind, string source, HanhuaKind resultKind, string resultSource)
        => kind == resultKind && (HanhuaCatchUp.SameSource(source, resultSource)
            || kind == HanhuaKind.Game && source.Length > 0
                && HanhuaCommand.ResolveUnityRoot(source) is { } root
                && HanhuaCatchUp.SameSource(root, resultSource));

    internal static bool IsCurrent(HanhuaSession session)
        => session.ResultStatus is not null
            && SameWork(session.Kind, session.SourcePath, session.ResultKind ?? session.Kind,
                session.ResultSourcePath ?? session.SourcePath);

    internal static bool Exists(string? path) => Directory.Exists(path) || File.Exists(path);

    internal static string Missing => UiLanguage.Pick("找不到汉化结果，请检查输出位置", "Translation missing. Check the output location.");
}

public sealed partial class MainPage
{
    private static bool IsTranslationResultCurrent(HanhuaSession session) => TranslationResults.IsCurrent(session);

    // Derive the task list and the label from the same observation. A result
    // whose file disappeared still needs action, even after a successful run.
    private readonly record struct ActivityStatus(string Text, ActivityKind Kind = ActivityKind.History);

    private static ActivityStatus TranslationActivityState(HanhuaSession session, bool running, bool queued)
    {
        if (running) return new(UiLanguage.Pick("正在汉化", "Translating"), ActivityKind.Running);
        if (queued) return new(UiLanguage.Pick("排队中", "Queued"), ActivityKind.Queued);
        if (!IsTranslationResultCurrent(session)) return new(UiLanguage.Pick("尚未提交", "Not submitted"));
        return session.ResultStatus switch
        {
            HanhuaJobStatus.Succeeded when TranslationResults.Exists(session.ResultOutputPath)
                => new(UiLanguage.Pick("已完成，可打开结果", "Complete  Open result")),
            HanhuaJobStatus.Succeeded => new(TranslationResults.Missing, ActivityKind.Attention),
            HanhuaJobStatus.Cancelled => new(UiLanguage.Pick("已取消", "Cancelled")),
            HanhuaJobStatus.Interrupted => new(UiLanguage.Pick("已中断，请查看日志", "Interrupted  See log"), ActivityKind.Attention),
            HanhuaJobStatus.Failed => new(UiLanguage.Pick("汉化失败，请查看日志", "Translation failed  See log"), ActivityKind.Attention),
            _ => new(UiLanguage.Pick("请查看任务记录", "Check task history"), ActivityKind.Attention),
        };
    }

    private static ActivityStatus VideoActivityState(VideoSession session, bool running, bool queued)
    {
        if (running) return new(UiLanguage.Pick("正在生成", "Generating"), ActivityKind.Running);
        if (queued) return new(UiLanguage.Pick("排队中", "Queued"), ActivityKind.Queued);
        var failed = !string.IsNullOrWhiteSpace(session.LastError);
        var missing = VideoSessionOutputRelocation.NeedsRelocation(session.LastOutputPath);
        var clip = string.IsNullOrWhiteSpace(session.LastOutputPath) ? ""
            : missing ? UiLanguage.Pick("找不到成片，可重新定位", "Clip missing  Locate file")
                      : UiLanguage.Pick("已有成片", "Clip ready");
        if (failed) return new(UiLanguage.Pick("上次任务失败", "Last task failed")
            + (clip.Length == 0 ? "" : "  " + clip), ActivityKind.Attention);
        return new(clip.Length > 0 ? clip : UiLanguage.Pick("视频草稿", "Video draft"),
            missing ? ActivityKind.Attention : ActivityKind.History);
    }
}
