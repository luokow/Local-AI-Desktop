using System.Text.Json;

namespace QwenLocalChat.Core;

/// <summary>Independent reading and composer-layout preferences; never part of model settings.</summary>
public sealed record ReadingLayoutPreferences
{
    public const int MinimumBodyFontSize = 12;
    public const int MaximumBodyFontSize = 24;
    public const int MinimumInputFontSize = 12;
    public const int MaximumInputFontSize = 24;
    public const int MinimumUiFontSize = 12;
    public const int MaximumUiFontSize = 22;
    public const double MinimumManualInputRatio = 0.15;
    public const double MaximumManualInputRatio = 0.75;

    public int BodyFontSize { get; init; } = 14;
    public int InputFontSize { get; init; } = 15;
    public int UiFontSize { get; init; } = 14;
    public double? ManualInputRatio { get; init; }

    public double? VideoInputRatio { get; init; }
    public double? HanhuaInputRatio { get; init; }
    public bool VideoPreviewActualSize { get; init; }
    public bool LogWrap { get; init; } = true;
    public bool LogFollow { get; init; } = true;
    public bool CompactDensity { get; init; }
    public bool ShowStatusBadges { get; init; } = true;
    public int LineSpacingPercent { get; init; } = 100;
    // Zero uses the available width of the workspace.
    public int ChatReadingWidth { get; init; } = 1040;
    public bool WrapCode { get; init; } = true;
    public bool WideSettings { get; init; }

    public ReadingLayoutPreferences ResetWorkspace(string key) => key switch
    {
        "chat" => this with { ManualInputRatio = null, ChatReadingWidth = 1040, WrapCode = true },
        "video" => this with { VideoInputRatio = null, VideoPreviewActualSize = false },
        "hanhua" => this with { HanhuaInputRatio = null, LogWrap = true, LogFollow = true },
        "settings" => this with { WideSettings = false },
        _ => this,
    };

    private static double? NormalizeRatio(double? value) =>
        value is double ratio && double.IsFinite(ratio)
            ? Math.Clamp(ratio, MinimumManualInputRatio, MaximumManualInputRatio)
            : null;

    public static ReadingLayoutPreferences SafeDefaults { get; } = new();

    public static ReadingLayoutPreferences WithDefaults(ReadingLayoutPreferences? value)
        => (value ?? SafeDefaults).Normalize();

    public ReadingLayoutPreferences Normalize()
        => this with
        {
            BodyFontSize = Math.Clamp(BodyFontSize, MinimumBodyFontSize, MaximumBodyFontSize),
            InputFontSize = Math.Clamp(InputFontSize, MinimumInputFontSize, MaximumInputFontSize),
            UiFontSize = Math.Clamp(UiFontSize, MinimumUiFontSize, MaximumUiFontSize),
            LineSpacingPercent = Math.Clamp(LineSpacingPercent, 85, 135),
            ChatReadingWidth = ChatReadingWidth switch { 0 => 0, 720 => 720, _ => 1040 },
            ManualInputRatio = NormalizeRatio(ManualInputRatio),
            VideoInputRatio = NormalizeRatio(VideoInputRatio),
            HanhuaInputRatio = NormalizeRatio(HanhuaInputRatio),
        };
}

public sealed record ReadingLayoutLoadResult(
    ReadingLayoutPreferences Preferences,
    string? Warning,
    string? CorruptBackupPath);

/// <summary>Crash-safe store kept separate so reading changes cannot rewrite model settings.</summary>
public sealed class ReadingLayoutStore(string path)
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNameCaseInsensitive = true,
    };

    public string Path { get; } = path;

    public ReadingLayoutLoadResult Load()
    {
        if (!File.Exists(Path)) return new(ReadingLayoutPreferences.SafeDefaults, null, null);
        try
        {
            var preferences = JsonSerializer.Deserialize<ReadingLayoutPreferences>(File.ReadAllText(Path), JsonOptions)
                ?? throw new JsonException("阅读布局文件内容为空");
            return new(preferences.Normalize(), null, null);
        }
        catch (Exception error) when (error is JsonException or IOException or UnauthorizedAccessException)
        {
            var backup = $"{Path}.corrupt-{DateTime.Now:yyyyMMdd-HHmmss}";
            try
            {
                File.Move(Path, backup, overwrite: false);
                return new(ReadingLayoutPreferences.SafeDefaults, $"阅读布局文件损坏，已恢复默认：{error.Message}", backup);
            }
            catch (Exception backupError) when (backupError is IOException or UnauthorizedAccessException)
            {
                return new(ReadingLayoutPreferences.SafeDefaults, $"阅读布局文件无法读取且备份失败：{backupError.Message}", null);
            }
        }
    }

    public void Save(ReadingLayoutPreferences preferences)
    {
        ArgumentNullException.ThrowIfNull(preferences);
        var directory = System.IO.Path.GetDirectoryName(Path)
            ?? throw new InvalidOperationException("阅读布局路径缺少目录");
        Directory.CreateDirectory(directory);
        var temporary = $"{Path}.{Guid.NewGuid():N}.tmp";
        try
        {
            File.WriteAllText(temporary, JsonSerializer.Serialize(preferences.Normalize(), JsonOptions));
            File.Move(temporary, Path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }
}
