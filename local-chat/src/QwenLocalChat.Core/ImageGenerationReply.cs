using System.Text.Json;

namespace QwenLocalChat.Core;

public sealed record ImageResult(int Seed, double Elapsed, string? Sha256 = null, long Length = 0, long ModifiedTicks = 0,
    ImageReceipt? Conditioning = null)
{
    public ImageApiEditProof? ApiEditProof { get; init; }
}

public sealed record ImageApiEditProof(string MaskSha256, string RawSha256, int Protected, int Changed, int RawOutside)
{
    public bool Valid(int pixels) => MaskSha256 is { Length: 64 } && MaskSha256.All(char.IsAsciiHexDigit) &&
        RawSha256 is { Length: 64 } && RawSha256.All(char.IsAsciiHexDigit) && Protected > 0 && Protected < pixels &&
        Changed >= 0 && Changed <= pixels - Protected && RawOutside >= 0 && RawOutside <= Protected;
}

/// <summary>Receipts refer to the requested original only. A file on its own is never a receipt.</summary>
public sealed class ImageGenerationReply(string output, ImageGenerationSettings? expected = null,
    ImageInput? input = null, string? requestHash = null)
{
    private readonly ImageGenerationSettings? _expected = expected is { IsValid: false }
        ? throw new ArgumentOutOfRangeException(nameof(expected)) : expected;
    private ImageResult? _done;
    private string? _error;

    public string? Read(string line)
    {
        if (_error != null) return null;
        const string invalid = "生图程序返回了无效的任务信息。";
        try
        {
            using var json = JsonDocument.Parse(line);
            var value = json.RootElement;
            switch (value.GetProperty("type").GetString())
            {
                case "progress" when _done == null:
                    return value.GetProperty("message").GetString();
                case "error":
                    var reason = value.GetProperty("message").GetString();
                    _error = string.IsNullOrWhiteSpace(reason) ? invalid : reason;
                    break;
                case "done" when _done == null:
                    var actual = value.GetProperty("output").GetString();
                    var seed = value.GetProperty("seed").GetInt32();
                    var seconds = value.GetProperty("elapsed").GetDouble();
                    var receipt = value.TryGetProperty("conditioning", out var proof)
                        ? proof.Deserialize<ImageReceipt>(JsonSerializerOptions.Web) : null;
                    if ((input == null ? receipt != null : _expected == null || receipt == null
                            || !receipt.Matches(input, requestHash, _expected.Width * _expected.Height))
                        || seed < 0 || !double.IsFinite(seconds) || seconds < 0
                        || !Path.IsPathFullyQualified(actual ?? "")
                        || !string.Equals(Path.GetFullPath(actual!), output, StringComparison.OrdinalIgnoreCase)
                        || !MatchesExpected(value, seed))
                        _error = "生图结果与当前请求不符。";
                    else
                        _done = new(seed, seconds, value.TryGetProperty("sha256", out var hash) ? hash.GetString() : null, Conditioning: receipt);
                    break;
                default:
                    _error = invalid;
                    break;
            }
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException or KeyNotFoundException
            or FormatException or ArgumentException or IOException)
        {
            _error = invalid;
        }
        return null;
    }

    private bool MatchesExpected(JsonElement value, int seed)
    {
        if (_expected is not { } expected) return true;
        return value.TryGetProperty("width", out var width) && width.TryGetInt32(out var actualWidth)
            && value.TryGetProperty("height", out var height) && height.TryGetInt32(out var actualHeight)
            && value.TryGetProperty("steps", out var steps) && steps.TryGetInt32(out var actualSteps)
            && value.TryGetProperty("cfg", out var cfg) && cfg.TryGetDouble(out var actualCfg)
            && double.IsFinite(actualCfg)
            && value.TryGetProperty("adapter", out var adapter) && adapter.ValueKind == JsonValueKind.String
            && actualWidth == expected.Width && actualHeight == expected.Height && actualSteps == expected.Steps
            && actualCfg == expected.Cfg && string.Equals(adapter.GetString(), expected.Adapter, StringComparison.Ordinal)
            && (expected.Seed < 0 || seed == expected.Seed);
    }

    public ImageResult Complete(int exitCode)
    {
        if (_error != null) throw new InvalidDataException(_error);
        if (exitCode != 0) throw new InvalidDataException($"生图程序异常退出（{exitCode}）。");
        return _done ?? throw new InvalidDataException("未收到生图完成信息。");
    }
}
