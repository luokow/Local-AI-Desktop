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

    private static string TranslationActivityState(HanhuaSession session, bool running, bool queued)
    {
        if (running) return UiLanguage.Pick("正在汉化", "Translating");
        if (queued) return UiLanguage.Pick("排队中", "Queued");
        if (!IsTranslationResultCurrent(session)) return UiLanguage.Pick("尚未提交", "Not submitted");
        return session.ResultStatus switch
        {
            HanhuaJobStatus.Succeeded when TranslationResults.Exists(session.ResultOutputPath)
                => UiLanguage.Pick("已完成，可打开结果", "Complete  Open result"),
            HanhuaJobStatus.Succeeded => TranslationResults.Missing,
            HanhuaJobStatus.Cancelled => UiLanguage.Pick("已取消", "Cancelled"),
            HanhuaJobStatus.Interrupted => UiLanguage.Pick("已中断，请查看日志", "Interrupted  See log"),
            HanhuaJobStatus.Failed => UiLanguage.Pick("汉化失败，请查看日志", "Translation failed  See log"),
            _ => UiLanguage.Pick("请查看任务记录", "Check task history"),
        };
    }

    private static string VideoActivityState(VideoSession session, bool running, bool queued)
    {
        if (running) return UiLanguage.Pick("正在生成", "Generating");
        if (queued) return UiLanguage.Pick("排队中", "Queued");
        var failed = !string.IsNullOrWhiteSpace(session.LastError);
        var clip = string.IsNullOrWhiteSpace(session.LastOutputPath) ? ""
            : VideoSessionOutputRelocation.NeedsRelocation(session.LastOutputPath)
                ? UiLanguage.Pick("找不到成片，可重新定位", "Clip missing  Locate file")
                : UiLanguage.Pick("已有成片", "Clip ready");
        if (failed) return UiLanguage.Pick("上次任务失败", "Last task failed") + (clip.Length == 0 ? "" : "  " + clip);
        return clip.Length > 0 ? clip : UiLanguage.Pick("视频草稿", "Video draft");
    }
}
