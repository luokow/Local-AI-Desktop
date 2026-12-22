using System.Text.Json;
using QwenLocalChat.Core;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Media;

namespace QwenLocalChat_WinUI;

public sealed partial class HanhuaPanel
{
    // Read a small local sample only after a deliberate source selection.
    // It never runs translation, modifies a source, or makes up a result.
    private (string Id, string Path, HanhuaKind Kind)? _sampleFor;
    private int _previewRequest;

    private void ShowSourceSample(bool ready)
    {
        var key = (_sessions.Active.Id, SourcePath, SelectedKind);
        bool visible = ready && _sampleFor == key && SourceSampleRows.Children.Count > 0;
        SourceSample.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        SourceSampleCount.Visibility = SourceSample.Visibility;
        if (!visible) return;
        HanhuaIntroduction.Visibility = Visibility.Collapsed;
        int count = SourceSampleRows.Children.Count;
        SourceSampleCount.Text = UiLanguage.Pick($"预览 {count} 条", $"Preview · {count}");
    }

    private async Task PreviewPickedSourceAsync()
    {
        var key = (Id: _sessions.Active.Id, Path: SourcePath, Kind: SelectedKind);
        var request = ++_previewRequest;
        _sampleFor = null;
        SourceSampleRows.Children.Clear();
        if (string.IsNullOrWhiteSpace(key.Path)) return;
        var rows = await Task.Run(() => ReadSourceSample(key.Path, key.Kind));
        if (request != _previewRequest || !IsLoaded || key != (_sessions.Active.Id, SourcePath, SelectedKind)) return;
        _sampleFor = key;
        foreach (var source in rows)
        {
            var row = new Grid { ColumnSpacing = 14, Padding = new Thickness(10, 16, 10, 16),
                BorderThickness = new Thickness(0, 0, 0, 1), BorderBrush = (Brush)Application.Current.Resources["WorkspaceRuleBrush"] };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            var number = new TextBlock { Text = (SourceSampleRows.Children.Count + 1).ToString("00"),
                Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"], VerticalAlignment = VerticalAlignment.Top,
                HorizontalAlignment = HorizontalAlignment.Center };
            ReadingTypography.SetInterfaceSize(number, 14);
            var original = new TextBlock { Text = source, TextWrapping = TextWrapping.Wrap,
                IsTextSelectionEnabled = true, MaxLines = 5, TextTrimming = TextTrimming.CharacterEllipsis,
                Foreground = (Brush)Application.Current.Resources["TextPrimaryBrush"] };
            ReadingTypography.SetInterfaceSize(original, 15);
            AutomationProperties.SetAutomationId(original, "SourceSampleRow" + SourceSampleRows.Children.Count);
            var pending = new TextBlock { Text = UiLanguage.Pick("等待处理", "Pending"),
                Foreground = (Brush)Application.Current.Resources["TextSecondaryBrush"], TextWrapping = TextWrapping.Wrap };
            ReadingTypography.SetInterfaceSize(pending, 14);
            AutomationProperties.SetAutomationId(number, "SourceLineNumber" + SourceSampleRows.Children.Count);
            AutomationProperties.SetAutomationId(pending, "SourcePendingRow" + SourceSampleRows.Children.Count);
            Grid.SetColumn(original, 1);
            Grid.SetColumn(pending, 2);
            row.Children.Add(number);
            row.Children.Add(original);
            row.Children.Add(pending);
            SourceSampleRows.Children.Add(row);
        }
        UpdateLandingTail();
    }

    private static List<string> ReadSourceSample(string path, HanhuaKind kind)
    {
        var result = new List<string>();
        try
        {
            if (!Path.IsPathFullyQualified(path) || path.StartsWith(@"\\", StringComparison.Ordinal)) return result;
            if (kind == HanhuaKind.Image)
            {
                if (File.Exists(path)) result.Add(Path.GetFileName(path));
                else foreach (var file in Directory.EnumerateFiles(path).Take(96))
                {
                    if (HanhuaImageFiles.IsSingleImage(file)) result.Add(Path.GetFileName(file));
                    if (result.Count >= 10) break;
                }
                return result;
            }
            // Only RPG Maker MV/MZ dialogue and scrolling-text commands. Do not
            // traverse unknown projects or treat event scripts as translatable text.
            foreach (var folder in new[] { Path.Combine(path, "www", "data"), Path.Combine(path, "data") })
            {
                if (!Directory.Exists(folder) || new DirectoryInfo(folder).Attributes.HasFlag(FileAttributes.ReparsePoint)) continue;
                foreach (var file in Directory.EnumerateFiles(folder, "Map???.json").Take(8).Order())
                {
                    var info = new FileInfo(file);
                    if (info.Attributes.HasFlag(FileAttributes.ReparsePoint) || info.Length > 2_000_000) continue;
                    using var stream = File.OpenRead(file);
                    using var data = JsonDocument.Parse(stream);
                    if (data.RootElement.ValueKind != JsonValueKind.Object ||
                        !data.RootElement.TryGetProperty("events", out var events) || events.ValueKind != JsonValueKind.Array) continue;
                    foreach (var item in events.EnumerateArray())
                    {
                        if (item.ValueKind != JsonValueKind.Object || !item.TryGetProperty("pages", out var pages)) continue;
                        foreach (var page in pages.EnumerateArray())
                        foreach (var entry in page.GetProperty("list").EnumerateArray())
                        {
                            if (!entry.TryGetProperty("code", out var code) || !code.TryGetInt32(out int value)
                                || value is not (401 or 405)) continue;
                            if (!entry.TryGetProperty("parameters", out var args) || args.ValueKind != JsonValueKind.Array ||
                                args.GetArrayLength() == 0 || args[0].ValueKind != JsonValueKind.String) continue;
                            if (args[0].GetString() is { Length: > 0 and < 1000 } text) result.Add(text);
                            if (result.Count >= 10) return result;
                        }
                    }
                }
                if (result.Count > 0) break;
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException
            or InvalidOperationException or KeyNotFoundException or ArgumentException or NotSupportedException)
        {
            // The regular editor and translation pipeline remain available without a preview.
        }
        return result;
    }
}
