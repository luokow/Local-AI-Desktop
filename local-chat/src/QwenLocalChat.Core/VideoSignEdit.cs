namespace QwenLocalChat.Core;

public sealed record VideoSignBox(double X, double Y, double Width, double Height)
{
    public static VideoSignBox? FromPixels(string input, int width, int height)
    {
        if (width <= 0 || height <= 0 || input.Length > 80) return null;
        var parts = input.Replace(',', ' ').Replace('，', ' ').Split(' ', StringSplitOptions.RemoveEmptyEntries);
        Span<int> values = stackalloc int[4];
        if (parts.Length != values.Length) return null;
        for (var i = 0; i < parts.Length; i++)
            if (!int.TryParse(parts[i], System.Globalization.NumberStyles.None,
                    System.Globalization.CultureInfo.InvariantCulture, out values[i])) return null;
        int x = values[0], y = values[1], w = values[2], h = values[3];
        if (w <= 0 || h <= 0 || x > width - w || y > height - h) return null;
        double left = (double)x / width, top = (double)y / height;
        return new(left, top, Math.Min(1 - left, (double)w / width), Math.Min(1 - top, (double)h / height));
    }

    public bool Valid => double.IsFinite(X) && double.IsFinite(Y) && double.IsFinite(Width) && double.IsFinite(Height)
        && X >= 0 && Y >= 0 && Width > 0 && Height > 0 && X + Width <= 1 && Y + Height <= 1;
}

public sealed record VideoSignKey(double Seconds, VideoSignBox Box, VideoSignBox? Occlusion = null);

/// <summary>Manual placement, not an automatic tracker. Source coordinates are normalized.</summary>
public sealed record VideoSignEdit(string? Text, string? LogoPath, string? LogoSha256,
    double Start, double End, bool Backplate, VideoSignKey[] Keys)
{
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? SourceVersionId { get; init; }
    public bool Valid(double duration) => double.IsFinite(duration) && duration > 0 &&
        double.IsFinite(Start) && double.IsFinite(End) && Start >= 0 && End > Start && End <= duration + .001 &&
        (string.IsNullOrWhiteSpace(Text) != string.IsNullOrWhiteSpace(LogoPath)) &&
        (Text == null || Text.Length <= 80 && !Text.Any(char.IsControl)) &&
        (LogoPath == null || Path.IsPathFullyQualified(LogoPath) && LogoSha256 is { Length: 64 } && LogoSha256.All(char.IsAsciiHexDigit)) &&
        Keys is { Length: >= 1 and <= 32 } && Keys.All(k => k != null && double.IsFinite(k.Seconds) &&
            k.Seconds >= Start && k.Seconds <= End && k.Box is { Valid: true } && (k.Occlusion == null || k.Occlusion.Valid)) &&
        Keys.Zip(Keys.Skip(1)).All(pair => pair.First.Seconds < pair.Second.Seconds);
}
