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

    public int BodyFontSize { get; init; } = 17;
    public int InputFontSize { get; init; } = 15;
    public int UiFontSize { get; init; } = 14;
    public double? ManualInputRatio { get; init; }

    // Read only for migration.  A composer height is shared by all workspaces,
    // so new saves use ManualInputRatio as the one persisted source of truth.
    public double? VideoInputRatio { get; init; }
    public double? HanhuaInputRatio { get; init; }
    public bool VideoPreviewActualSize { get; init; }
    public bool LogWrap { get; init; } = true;
    public bool LogFollow { get; init; } = true;
    public bool CompactDensity { get; init; }
    // The workspace shell owns the actual placement.  This normalized value is
    // shared by chat, video and translation so a theme or page switch cannot
    // silently move the navigation back to a different edge.
    public string NavigationDock { get; init; } = "top";
    public bool PinHistory { get; init; }
    public bool InterfaceMotion { get; init; } = true;
    public bool ShowStatusBadges { get; init; } = true;
    public int LineSpacingPercent { get; init; } = 114;
    // Zero uses the available width of the workspace.
    public int ChatReadingWidth { get; init; } = 1040;
    public bool WrapCode { get; init; } = true;
    public bool WideSettings { get; init; }
    // A stable, comma-separated list keeps record equality meaningful while
    // allowing old preference files to gain the new navigation order safely.
    public string SettingsSectionOrder { get; init; } = DefaultSettingsSectionOrder;
    public WorkspacePreferences Workspaces { get; init; } = new();

    public const string DefaultSettingsSectionOrder = "general,text,video,hanhua,reading,appearance,starter,image";

    public static string NormalizeSettingsSectionOrder(string? value)
    {
        var known = DefaultSettingsSectionOrder.Split(',');
        var selected = new List<string>();
        foreach (var candidate in (value ?? string.Empty).Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var key = candidate.ToLowerInvariant();
            if (known.Contains(key, StringComparer.Ordinal) && !selected.Contains(key, StringComparer.Ordinal)) selected.Add(key);
        }

        selected.AddRange(known.Where(key => !selected.Contains(key, StringComparer.Ordinal)));
        return string.Join(',', selected);
    }

    public ReadingLayoutPreferences ResetWorkspace(string key) => key switch
    {
        "chat" => this with { ManualInputRatio = null, VideoInputRatio = null, HanhuaInputRatio = null, ChatReadingWidth = 1040, WrapCode = true },
        "video" => this with { ManualInputRatio = null, VideoInputRatio = null, HanhuaInputRatio = null, VideoPreviewActualSize = false },
        "hanhua" => this with { ManualInputRatio = null, VideoInputRatio = null, HanhuaInputRatio = null, LogWrap = true, LogFollow = true },
        "image" => this with { ManualInputRatio = null, VideoInputRatio = null, HanhuaInputRatio = null },
        "settings" => this with { WideSettings = false },
        _ => this,
    };

    private static double? NormalizeRatio(double? value) =>
        value is double ratio && double.IsFinite(ratio)
            ? Math.Clamp(ratio, MinimumManualInputRatio, MaximumManualInputRatio)
            : null;

    public static string NormalizeNavigationDock(string? value)
    {
        var dock = value?.Trim().ToLowerInvariant();
        return dock is "top" or "bottom" or "left" or "right" ? dock : "top";
    }

    public static ReadingLayoutPreferences SafeDefaults { get; } = new();

    public static ReadingLayoutPreferences WithDefaults(ReadingLayoutPreferences? value)
        => (value ?? SafeDefaults).Normalize();

    public ReadingLayoutPreferences Normalize()
    {
        // Files written before shared composer sizing can contain three independent
        // ratios.  Their write order is unknowable, so retain the first declared
        // valid value rather than guessing which page was adjusted most recently.
        var sharedComposerRatio = NormalizeRatio(ManualInputRatio)
            ?? NormalizeRatio(VideoInputRatio)
            ?? NormalizeRatio(HanhuaInputRatio);

        return this with
        {
            Workspaces = (Workspaces ?? new()).Normalize(),
            BodyFontSize = Math.Clamp(BodyFontSize, MinimumBodyFontSize, MaximumBodyFontSize),
            InputFontSize = Math.Clamp(InputFontSize, MinimumInputFontSize, MaximumInputFontSize),
            UiFontSize = Math.Clamp(UiFontSize, MinimumUiFontSize, MaximumUiFontSize),
            LineSpacingPercent = Math.Clamp(LineSpacingPercent, 85, 135),
            ChatReadingWidth = ChatReadingWidth switch { 0 => 0, 720 => 720, _ => 1040 },
            NavigationDock = NormalizeNavigationDock(NavigationDock),
            SettingsSectionOrder = NormalizeSettingsSectionOrder(SettingsSectionOrder),
            ManualInputRatio = sharedComposerRatio,
            VideoInputRatio = null,
            HanhuaInputRatio = null,
        };
    }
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
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull,
    };

    public string Path { get; } = path;

    private bool _readPending;

    public ReadingLayoutLoadResult Load()
    {
        try
        {
            var preferences = JsonSerializer.Deserialize<ReadingLayoutPreferences>(File.ReadAllText(Path), JsonOptions)
                ?? throw new JsonException("阅读布局文件内容为空");
            _readPending = false;
            return new(preferences.Normalize(), null, null);
        }
        catch (Exception error) when (!_readPending && error is (FileNotFoundException or DirectoryNotFoundException))
        {
            return new(ReadingLayoutPreferences.SafeDefaults, null, null);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            _readPending = true;
            return new(ReadingLayoutPreferences.SafeDefaults, $"阅读布局文件暂时无法读取，已保留原文件。请重新打开应用后再保存。{error.Message}", null);
        }
        catch (JsonException error)
        {
            var backup = $"{Path}.corrupt-{DateTime.Now:yyyyMMdd-HHmmss}";
            try
            {
                File.Move(Path, backup, overwrite: false);
                _readPending = false;
                return new(ReadingLayoutPreferences.SafeDefaults, $"阅读布局文件损坏，已恢复默认：{error.Message}", backup);
            }
            catch (Exception backupError) when (backupError is IOException or UnauthorizedAccessException)
            {
                _readPending = true;
                return new(ReadingLayoutPreferences.SafeDefaults, $"阅读布局文件无法读取且备份失败：{backupError.Message}", null);
            }
        }
    }

    public void Save(ReadingLayoutPreferences preferences)
    {
        if (_readPending) throw new IOException("阅读布局文件未能读取，已保留原文件。请重新打开应用后再保存。");
        ArgumentNullException.ThrowIfNull(preferences);
        var directory = System.IO.Path.GetDirectoryName(Path)
            ?? throw new InvalidOperationException("阅读布局路径缺少目录");
        Directory.CreateDirectory(directory);
        AtomicTextFile.Write(Path, JsonSerializer.Serialize(preferences.Normalize(), JsonOptions));
    }
}
