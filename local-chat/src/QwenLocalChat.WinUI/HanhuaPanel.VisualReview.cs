using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Imaging;
using QwenLocalChat.Core;
using System.Diagnostics;
using System.Text.Json;
using Windows.Storage;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    private sealed record ImageReviewLocation(string Id, string File, int[] Box, string Source, string Translation,
        int Ordinal, bool NeedsReview);
    private sealed record ImageReviewLookup(IReadOnlyList<ImageReviewLocation> Locations, string? Error);

    private async Task<BitmapImage?> LoadHanhuaImageAsync(string path)
    {
        try
        {
            var file = await StorageFile.GetFileFromPathAsync(path);
            using IRandomAccessStream stream = await file.OpenReadAsync();
            var image = new BitmapImage();
            await image.SetSourceAsync(stream);
            return image;
        }
        catch { return null; }
    }

    private bool _showingResultPreview;

    private async void ResultPreviewButton_Click(object sender, RoutedEventArgs e)
    {
        if (_showingResultPreview) return;
        _showingResultPreview = true;
        try { await ShowResultPreviewAsync(); }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidOperationException
            or ArgumentException or System.Runtime.InteropServices.COMException)
        {
            if (IsLoaded) SetIdleStatus(UiLanguage.Pick("未能打开对照预览。", "Could not open comparison. ") + error.Message);
        }
        finally { _showingResultPreview = false; }
    }

    private async Task ShowResultPreviewAsync()
    {
        var job = DisplayedJob();
        if (job is not { Kind: HanhuaKind.Image, Status: HanhuaJobStatus.Succeeded }) return;
        var rendered = HanhuaImageFiles.FindResult(job.SourcePath, job.OutputPath);
        if (rendered is null)
        {
            SetIdleStatus(MissingImageResult());
            return;
        }
        var reviewWork = ReviewAlbum(job);
        var sourcePath = HanhuaImageFiles.IsSingleImage(job.SourcePath)
            ? job.SourcePath : FindReviewSource(reviewWork, rendered) ?? job.SourcePath;
        var source = await LoadHanhuaImageAsync(sourcePath);
        var translated = await LoadHanhuaImageAsync(rendered);
        if (!IsLoaded || DisplayedJob()?.Id != job.Id) return;
        if (source is null || translated is null)
        {
            SetIdleStatus(UiLanguage.Pick("无法读取原图或译图，仍可点“复核图片”处理。", "Could not read the source or translated image. You can still open image review."));
            return;
        }

        var lookup = _settings is null || reviewWork is null
            ? new ImageReviewLookup(Array.Empty<ImageReviewLocation>(), null) : await LoadImageReviewLocationsAsync(_settings(), reviewWork);
        var locations = lookup.Locations;
        if (!IsLoaded || DisplayedJob()?.Id != job.Id) return;

        var content = new StackPanel { Spacing = 8 };
        content.Children.Add(new TextBlock
        {
            Style = (Style)Application.Current.Resources["DialogBodyTextStyle"],
            Text = UiLanguage.Pick("点击译图中的气泡可直接改译，也可以打开整页复核。",
                "Select a bubble in the translation to revise it, or open the full page in review."),
            TextWrapping = TextWrapping.Wrap,
        });
        if (lookup.Error is { Length: > 0 })
            content.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = lookup.Error, TextWrapping = TextWrapping.Wrap,
                Foreground = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["TextSecondaryBrush"] });
        ContentDialog? dialog = null;
        var nextPending = NextPendingReview(locations, Path.GetFileName(rendered));
        if (nextPending is not null)
        {
            var nextButton = new Button { Content = UiLanguage.Pick("下一处待复核", "Next item to review"),
                Style = (Style)Application.Current.Resources["ToolbarButtonStyle"] };
            var targetLabel = UiLanguage.Pick($"{nextPending.File}，第 {nextPending.Ordinal} 个气泡", $"{nextPending.File}, bubble {nextPending.Ordinal}");
            AutomationProperties.SetAutomationId(nextButton, "HanhuaNextPendingReview");
            AutomationProperties.SetName(nextButton, UiLanguage.Pick($"下一处待复核：{targetLabel}", $"Next item to review: {targetLabel}"));
            ToolTipService.SetToolTip(nextButton, UiLanguage.Pick($"定位到 {targetLabel}；不会自动确认或写回。", $"Locate {targetLabel}; this does not confirm or publish it."));
            nextButton.Click += async (_, _) =>
            {
                dialog?.Hide();
                if (IsLoaded && DisplayedJob()?.Id == job.Id && HanhuaReviewButton is not null)
                    await ReviewGameAsync(HanhuaReviewButton, new RoutedEventArgs(), nextPending.File, nextPending.Id);
            };
            content.Children.Add(nextButton);
        }
        var compare = new Grid { ColumnSpacing = 10 };
        compare.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        compare.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        void AddImage(int column, string caption, BitmapImage bitmap, bool showLocations)
        {
            var stack = new StackPanel { Spacing = 6 };
            stack.Children.Add(new TextBlock { Style = (Style)Application.Current.Resources["DialogBodyTextStyle"], Text = caption, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
            var surface = new Grid { MaxHeight = Math.Max(180, ActualHeight - 330) };
            surface.Children.Add(new Image { Source = bitmap, Stretch = Microsoft.UI.Xaml.Media.Stretch.Uniform });
            if (showLocations)
                AddReviewLocationTargets(surface, bitmap, locations, Path.GetFileName(rendered), async location =>
                {
                    dialog?.Hide();
                    if (IsLoaded && DisplayedJob()?.Id == job.Id && HanhuaReviewButton is not null)
                        await ReviewGameAsync(HanhuaReviewButton, new RoutedEventArgs(), Path.GetFileName(rendered), location.Id);
                });
            stack.Children.Add(surface);
            Grid.SetColumn(stack, column);
            compare.Children.Add(stack);
        }
        AddImage(0, UiLanguage.Pick("原图", "Source"), source, false);
        AddImage(1, UiLanguage.Pick("译图（点气泡改译）", "Translated (select a bubble to revise)"), translated, true);
        content.Children.Add(compare);
        dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = UiLanguage.Pick("原图与译图", "Source and translated image"),
            Content = new ScrollViewer
            {
                Style = (Style)Application.Current.Resources["FormScrollViewerStyle"],
                Content = content,
                MaxHeight = Math.Max(260, ActualHeight - 190)
            },
            PrimaryButtonText = UiLanguage.Pick("定位到此页复核", "Review this page"),
            CloseButtonText = UiLanguage.Pick("关闭", "Close"),
        };
        AutomationProperties.SetAutomationId(dialog, "HanhuaImageCompareDialog");
        if (await DialogAppearance.AllowPreviewDismiss(dialog).ShowAsync() == ContentDialogResult.Primary && IsLoaded && DisplayedJob()?.Id == job.Id && HanhuaReviewButton is not null)
            await ReviewGameAsync(HanhuaReviewButton, new RoutedEventArgs(), Path.GetFileName(rendered));
    }

    private static void AddReviewLocationTargets(Grid surface, BitmapImage bitmap, IReadOnlyList<ImageReviewLocation> locations,
        string page, Func<ImageReviewLocation, Task> select)
    {
        var targets = locations.Where(location => SameReviewPage(location.File, page)).ToArray();
        if (targets.Length == 0 || bitmap.PixelWidth <= 0 || bitmap.PixelHeight <= 0) return;
        var overlay = new Canvas();
        surface.Children.Add(overlay);
        void Layout()
        {
            var scale = Math.Min(overlay.ActualWidth / bitmap.PixelWidth, overlay.ActualHeight / bitmap.PixelHeight);
            if (scale <= 0 || double.IsInfinity(scale)) return;
            var left = (overlay.ActualWidth - bitmap.PixelWidth * scale) / 2;
            var top = (overlay.ActualHeight - bitmap.PixelHeight * scale) / 2;
            overlay.Children.Clear();
            foreach (var location in targets.Where(item => item.Box.Length == 4))
            {
                var button = new Button { Content = "", Padding = new Thickness(0), BorderThickness = new Thickness(0),
                    Background = new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.Transparent), Opacity = 0.01,
                    Width = Math.Max(18, (location.Box[2] - location.Box[0]) * scale), Height = Math.Max(18, (location.Box[3] - location.Box[1]) * scale) };
                ToolTipService.SetToolTip(button, UiLanguage.Pick($"{location.Source} → {location.Translation}\n点此处定位并改译", $"{location.Source} → {location.Translation}\nSelect to locate and revise"));
                AutomationProperties.SetName(button, UiLanguage.Pick($"复核气泡：{location.Source}", $"Review bubble: {location.Source}"));
                AutomationProperties.SetAutomationId(button, "ReviewBubble_" + location.Id);
                button.Click += async (_, _) => await select(location);
                Canvas.SetLeft(button, left + location.Box[0] * scale);
                Canvas.SetTop(button, top + location.Box[1] * scale);
                Canvas.SetZIndex(button, 1);
                overlay.Children.Add(button);
            }
        }
        overlay.SizeChanged += (_, _) => Layout();
        surface.SizeChanged += (_, _) => Layout();
    }

    private static bool SameReviewPage(string actual, string expected)
        => actual.Equals(expected, StringComparison.OrdinalIgnoreCase)
            || Path.GetFileNameWithoutExtension(actual).Equals(Path.GetFileNameWithoutExtension(expected), StringComparison.OrdinalIgnoreCase);

    private static ImageReviewLocation? NextPendingReview(IReadOnlyList<ImageReviewLocation> locations, string currentPage)
    {
        var pending = locations.Where(location => location.NeedsReview)
            .OrderBy(location => location.File, StringComparer.OrdinalIgnoreCase)
            .ThenBy(location => location.Ordinal)
            .ToArray();
        if (pending.Length == 0) return null;
        return pending.FirstOrDefault(location => string.Compare(location.File, currentPage, StringComparison.OrdinalIgnoreCase) > 0)
            ?? pending[0];
    }

    private static string? FindReviewSource(string? work, string rendered)
    {
        if (string.IsNullOrWhiteSpace(work)) return null;
        var folder = Path.Combine(work, "typeset_in");
        if (!Directory.Exists(folder)) return null;
        var stem = Path.GetFileNameWithoutExtension(rendered);
        return Directory.EnumerateFiles(folder).FirstOrDefault(path =>
            Path.GetFileNameWithoutExtension(path).Equals(stem, StringComparison.OrdinalIgnoreCase));
    }

    private static async Task<ImageReviewLookup> LoadImageReviewLocationsAsync(LocalChatSettings settings, string work)
    {
        try
        {
            using var process = Process.Start(HanhuaProcessHost.CreateStartInfo(HanhuaCommand.ReviewImageLocations(settings, work), redirect: true))
                ?? throw new InvalidOperationException("Cannot start image-review location reader.");
            var output = process.StandardOutput.ReadToEndAsync();
            var errors = process.StandardError.ReadToEndAsync();
            var completed = Task.WhenAll(output, errors, process.WaitForExitAsync());
            if (await Task.WhenAny(completed, Task.Delay(TimeSpan.FromSeconds(8))) != completed)
            {
                if (!process.HasExited) process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync();
                return new([], UiLanguage.Pick("读取复核气泡超时，仍可从“复核图片”进入。", "Loading review bubbles timed out. You can still open image review."));
            }
            if (process.ExitCode != 0) return new([], UiLanguage.Pick("读取复核气泡失败：", "Could not load review bubbles: ") + (await errors).Trim());
            using var document = JsonDocument.Parse(await output);
            if (document.RootElement.ValueKind != JsonValueKind.Array) return new([], UiLanguage.Pick("复核气泡格式无效，仍可进入图片复核。", "Invalid review bubble data. You can still open image review."));
            return new(document.RootElement.EnumerateArray().Select(item => new ImageReviewLocation(
                item.GetProperty("id").GetString() ?? "", item.GetProperty("file").GetString() ?? "",
                item.GetProperty("box").EnumerateArray().Select(value => value.GetInt32()).ToArray(),
                item.GetProperty("source").GetString() ?? "", item.GetProperty("translation").GetString() ?? "",
                item.TryGetProperty("ordinal", out var ordinal) && ordinal.TryGetInt32(out var number) ? number : 0,
                item.TryGetProperty("needs_review", out var pending) && pending.ValueKind == JsonValueKind.True))
                .Where(item => item.Id.Length > 0 && item.File.Length > 0).ToArray(), null);
        }
        catch (Exception error) { return new([], UiLanguage.Pick("读取复核气泡失败：", "Could not load review bubbles: ") + error.Message); }
    }
}
