using Microsoft.UI.Xaml;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private async void HanhuaCoverage_Click(object sender, RoutedEventArgs e)
    {
        var job = DisplayedJob();
        if (job is null || _settings is null || IsBusy) return;
        var unavailable = UiLanguage.Pick("此任务没有可核对的分项统计。", "No verified breakdown is available for this task.");
        var note = UiLanguage.Pick("\n\n以下范围尚未确认：图片和贴图文字、运行时生成文字、未走过的分支，以及游戏画面的实际显示。请在中文副本中检查。",
            "\n\nNot verified: text in images, runtime-generated text, unvisited branches, and what the game actually displays. Check the translated copy.");
        var report = await HanhuaCoverage.ReadAsync(job, _settings());
        if (IsBusy || DisplayedJob() is not { } current || current.Id != job.Id || current.CoverageRunId != job.CoverageRunId)
            return;
        var message = unavailable;
        if (report is not null)
        {
            string Zh(int? n, string unit) => n.HasValue ? $"{n} {unit}" : "未知";
            string En(int? n, string unit = "") => n.HasValue ? n + unit : "Unknown";
            var when = report.BeforeReview ? UiLanguage.Pick("（复核前的译表）", " (before review)") : "";
            var writes = report.BeforeReview ? UiLanguage.Pick("\n同一位置可能处理过多次。", "\nA location may have been processed more than once.") : "";
            message = UiLanguage.Pick(
                $"发现的全部游戏文字：未知\n已提取：{report.Extracted} 条不同原文\n已有译文：{Zh(report.Translated, "条")}{when}\n写入处理：{Zh(report.WriteKeys, "条")}，位置：{Zh(report.Locations, "处")}",
                $"All game text discovered: unknown\nExtracted: {report.Extracted} distinct source strings\nTranslated: {En(report.Translated)}{when}\nWrite operations: {En(report.WriteKeys, " keys")}, locations: {En(report.Locations)}") + writes;
        }
        await GameDialogAsync(UiLanguage.Pick("覆盖范围", "Coverage"), message + note);
    }
}
