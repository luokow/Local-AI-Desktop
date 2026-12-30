using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>Normal window bounds, measured in physical pixels.</summary>
public sealed record WindowPlacementPreferences
{
    // The compact workspace is exercised at 540 DIP. Keep a lower physical
    // bound for manually narrowed windows without accepting unusable geometry.
    public const int MinimumWidth = 320;
    public const int MinimumHeight = 240;
    public const int MaximumDimension = 16_384;

    public int X { get; init; }
    public int Y { get; init; }
    public int Width { get; init; } = 960;
    public int Height { get; init; } = 740;
    public uint Dpi { get; init; } = 96;
    public bool IsMaximized { get; init; }

    public bool HasUsableNormalBounds =>
        Width is >= MinimumWidth and <= MaximumDimension
        && Height is >= MinimumHeight and <= MaximumDimension
        && Dpi is >= 96 and <= 960;

    public WindowPlacementPreferences ScaleForDpi(uint targetDpi)
    {
        if (!HasUsableNormalBounds || targetDpi is < 96 or > 960) return this;
        var scale = targetDpi / (double)Dpi;
        return this with
        {
            Width = Math.Clamp((int)Math.Round(Width * scale), MinimumWidth, MaximumDimension),
            Height = Math.Clamp((int)Math.Round(Height * scale), MinimumHeight, MaximumDimension),
            Dpi = targetDpi,
        };
    }
}

public readonly record struct WindowWorkArea(int X, int Y, int Width, int Height)
{
    public bool HasReachableCaption(WindowPlacementPreferences placement)
    {
        if (Width <= 0 || Height <= 0) return false;
        var left = Math.Max((long)X, placement.X);
        var top = Math.Max((long)Y, placement.Y);
        var right = Math.Min((long)X + Width, (long)placement.X + placement.Width);
        var captionHeight = Math.Min(placement.Height, (int)Math.Ceiling(32 * placement.Dpi / 96.0));
        var bottom = Math.Min((long)Y + Height, (long)placement.Y + captionHeight);
        return right - left >= 160 && bottom - top >= Math.Min(12, captionHeight);
    }

    public WindowPlacementPreferences Center(int width, int height, uint dpi) => new()
    {
        X = X + Math.Max(0, (Width - width) / 2),
        Y = Y + Math.Max(0, (Height - height) / 2),
        Width = width,
        Height = height,
        Dpi = dpi,
    };
}

public static class WindowPlacementPolicy
{
    public static WindowPlacementPreferences ResolveUnscaled(
        WindowPlacementPreferences? saved,
        IReadOnlyList<WindowWorkArea> workAreas,
        WindowWorkArea primaryWorkArea,
        int defaultWidth,
        int defaultHeight,
        uint dpi)
    {
        var maximize = false;
        if (saved is { HasUsableNormalBounds: true })
        {
            if (workAreas.Any(area => area.HasReachableCaption(saved))) return saved;
            // A missing display invalidates the normal rectangle, not the presenter choice.
            maximize = saved.IsMaximized;
        }

        return primaryWorkArea.Center(
            FitDimension(defaultWidth, primaryWorkArea.Width),
            FitDimension(defaultHeight, primaryWorkArea.Height),
            dpi) with { IsMaximized = maximize };
    }

    public static WindowPlacementPreferences ScaleAndFit(
        WindowPlacementPreferences placement,
        IReadOnlyList<WindowWorkArea> workAreas,
        WindowWorkArea primaryWorkArea,
        uint targetDpi)
    {
        var scaled = placement.ScaleForDpi(targetDpi);
        // A window can deliberately span displays. Its title bar remains reachable
        // when any work area has enough of the window visible, so preserve its
        // original location instead of snapping it to the first matching display.
        if (workAreas.Any(candidate => candidate.HasReachableCaption(scaled))) return scaled;

        var area = workAreas.FirstOrDefault(candidate => candidate.HasReachableCaption(placement));
        if (area.Width <= 0 || area.Height <= 0) area = primaryWorkArea;
        var width = FitDimension(scaled.Width, area.Width);
        var height = FitDimension(scaled.Height, area.Height);
        var maximumX = (long)area.X + Math.Max(0, area.Width - width);
        var maximumY = (long)area.Y + Math.Max(0, area.Height - height);
        return scaled with
        {
            X = (int)Math.Clamp((long)scaled.X, area.X, maximumX),
            Y = (int)Math.Clamp((long)scaled.Y, area.Y, maximumY),
            Width = width,
            Height = height,
            Dpi = targetDpi,
        };
    }

    private static int FitDimension(int requested, int available)
    {
        if (available <= 0) return Math.Max(1, requested);
        return Math.Min(Math.Max(1, requested), available);
    }
}

/// <summary>Crash-safe, isolated persistence for window geometry.</summary>
public sealed class WindowPlacementStore(string path)
{
    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true, PropertyNameCaseInsensitive = true };
    public string Path { get; } = path;
    private bool _readPending;

    public WindowPlacementPreferences? Load()
    {
        try
        {
            var placement = JsonSerializer.Deserialize<WindowPlacementPreferences>(File.ReadAllText(Path), Json);
            _readPending = false;
            return placement is { HasUsableNormalBounds: true } ? placement : null;
        }
        catch (Exception error) when (!_readPending && error is (FileNotFoundException or DirectoryNotFoundException))
        {
            return null;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            // Closing a temporarily centered window must not erase unread bounds.
            _readPending = true;
            return null;
        }
        catch (JsonException)
        {
            return null;
        }
    }

    public void Save(WindowPlacementPreferences placement)
    {
        ArgumentNullException.ThrowIfNull(placement);
        if (!placement.HasUsableNormalBounds) return;
        if (_readPending) throw new IOException("窗口位置未能读取，已保留原文件。");
        var directory = System.IO.Path.GetDirectoryName(Path)
            ?? throw new InvalidOperationException("窗口位置路径缺少目录");
        Directory.CreateDirectory(directory);
        AtomicTextFile.Write(Path, JsonSerializer.Serialize(placement, Json));
    }
}
