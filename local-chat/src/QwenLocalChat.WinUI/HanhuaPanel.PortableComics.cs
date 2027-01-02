using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private string _comicLibraryRoot = "";
    private CancellationTokenSource? _comicCheck;
    private sealed record ComicView(HanhuaJob Job, string Image, bool Reviewable);
    private ComicView? _comicView;

    // Imported folders use numbered storage slots. Keep the source title with the unchanged
    // form, while the path and picker always show the actual destination.
    private string SourceCaption(string path)
    {
        if (_sessions.Sessions.Count != 0 && _comicLibraryRoot.Length > 0
            && _sessions.Active is { Kind: HanhuaKind.Image } active
            && !string.IsNullOrWhiteSpace(active.Title) && active.Title != HanhuaSession.DraftTitle
            && path.StartsWith(Path.Combine(_comicLibraryRoot, "data", "portable-pages") + Path.DirectorySeparatorChar,
                StringComparison.OrdinalIgnoreCase) && HanhuaCatchUp.SameSource(active.SourcePath, path))
            return active.Title;
        return HanhuaSession.TitleFor(path);
    }

    private static bool ImageResult([System.Diagnostics.CodeAnalysis.NotNullWhen(true)] HanhuaJob? job)
        => job is { Kind: HanhuaKind.Image, Status: HanhuaJobStatus.Succeeded }
            or { Kind: HanhuaKind.Image, HistoryOnly: true,
                Status: HanhuaJobStatus.Interrupted or HanhuaJobStatus.Cancelled or HanhuaJobStatus.Failed };

    private static string HistoryNotice(HanhuaJob job) => job.Status == HanhuaJobStatus.Succeeded ? "" :
        UiLanguage.Pick("这是历史副本，不能续跑原任务。", "This copy cannot resume the job. ");

    private static string ComicResultOnly() => UiLanguage.Pick(
        "可打开已有译图，单张可另存。原图或校对资料缺失或不匹配，请在原库核对后重新打包。",
        "Open available translations or save a single image. Check missing or mismatched originals and review files in the original library, then export again.");

    private static string MissingComicImage(HanhuaJob job) => HistoryNotice(job) + UiLanguage.Pick(
        "副本缺少译图。请在原库补齐译图和校对资料后重新打包。",
        "No translated image in this copy. Restore the images and review files in the original library, then export again.");

    private string? ComicSourceImage(HanhuaJob job, string rendered, string? album)
    {
        if (job.HistoryOnly && !VerifiedComic(job)) return null;
        return HanhuaImageFiles.IsSingleImage(job.SourcePath) ? job.SourcePath :
            FindReviewSource(album ?? (job.HistoryOnly ? job.WorkPath : null), rendered);
    }

    private string ComicReviewStatus(HanhuaJob job)
    {
        if (ComicImage(job) == null) return MissingComicImage(job);
        if (!VerifiedComic(job)) return HistoryNotice(job) + ComicResultOnly();
        return HistoryNotice(job) + (ReviewAlbum(job) is null
            ? UiLanguage.Pick("可打开已有译图，单张可另存。请配置本机汉化工具包和 Python 后再校对。",
                "Open available translations or save a single image. Configure the local translation tools and Python to edit.")
            : UiLanguage.Pick("可在副本中复核图片。只修改副本，原任务不会重发。",
                "Review images in this copy without resubmitting."));
    }

    private static LocalChatSettings ComicToolSettings(LocalChatSettings settings, HanhuaJob? job)
        => job is { Kind: HanhuaKind.Image, HistoryOnly: true } ? settings with { HanhuaApiPack = null } : settings;

    private string? ComicImage(HanhuaJob job) => !job.HistoryOnly
        ? HanhuaImageFiles.FindResult(job.SourcePath, job.OutputPath)
        : _comicView is { } view && view.Job == job && File.Exists(view.Image) ? view.Image : null;

    private bool VerifiedComic(HanhuaJob job) => _comicView is { Reviewable: true } view && view.Job == job;

    private static ComicView? ReadComicView(string root, HanhuaJob job, CancellationToken stop)
    {
        var (image, reviewable) = PortableArchive.InspectComicCopy(root, job, stop);
        return image == null ? null : new(job, image, reviewable);
    }

    // A true result means this is still the requested view. An incomplete copy
    // keeps the image viewer but never opens a guessed work folder.
    private async Task<bool> CheckComicViewAsync(HanhuaJob job)
    {
        if (!job.HistoryOnly || job.Kind != HanhuaKind.Image) return true;
        _comicCheck?.Cancel();
        using var check = _comicCheck = new CancellationTokenSource();
        var session = _sessions.Active.Id;
        var root = _comicLibraryRoot;
        try
        {
            _comicView = null;
            if (!IsBusy)
                SetIdleStatus(HistoryNotice(job) + UiLanguage.Pick("正在核对副本的原图、译图和校对稿…", "Checking the original images, translations and review files…"));
            var view = await Task.Run(() => ReadComicView(root, job, check.Token), check.Token);
            if (check.IsCancellationRequested || _comicLibraryRoot != root || session != _sessions.Active.Id
                || DisplayedJob() != job || SelectedKind != HanhuaKind.Image) return false;
            _comicView = view;
            if (view == null)
            {
                ResultPreviewButton.Visibility = Visibility.Collapsed;
                ResultPreview.Source = SourcePreview.Source = null;
            }
            else if (!view.Reviewable)
            {
                SourcePreview.Source = null;
                DescribeComicPreview(false, false);
            }
            if (!IsBusy) SetIdleStatus(ComicReviewStatus(job));
            else UpdateButtons();
            return view != null;
        }
        catch (OperationCanceledException) when (check.IsCancellationRequested) { return false; }
        finally { if (ReferenceEquals(_comicCheck, check)) _comicCheck = null; }
    }

    private void DescribeComicPreview(bool hasSource, bool editable)
    {
        if (SourcePreview.Parent is FrameworkElement left)
            left.Visibility = hasSource ? Visibility.Visible : Visibility.Collapsed;
        var label = hasSource ? UiLanguage.Pick("放大查看原图和译图", "View source and translated image")
            : UiLanguage.Pick("放大查看译图", "View translated image");
        AutomationProperties.SetName(ResultPreviewButton, label);
        ToolTipService.SetToolTip(ResultPreviewButton, editable
            ? UiLanguage.Pick("查看原图与译图，并进入图片复核", "Compare images and open image review") : label);
    }
}
