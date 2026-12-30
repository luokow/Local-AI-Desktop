using System.Security.Cryptography;

namespace QwenLocalChat.Core;

public sealed partial class ImageSessionStore
{
    private readonly string _assets = Path.Combine(localChatRoot, "data", "image-materials");

    public string AssetPath(string hash)
    {
        if (hash is not { Length: 64 } || !hash.All(char.IsAsciiHexDigit)) throw new InvalidDataException();
        return Path.Combine(_assets, hash.ToLowerInvariant() + ".png");
    }

    public string KeepAsset(byte[] png)
    {
        var hash = Convert.ToHexStringLower(SHA256.HashData(png));
        Directory.CreateDirectory(_assets);
        var path = AssetPath(hash);
        if (File.Exists(path))
        {
            if (!File.ReadAllBytes(path).AsSpan().SequenceEqual(png))
                throw new InvalidDataException("素材副本已被改动，请先恢复原文件。");
            return hash;
        }
        var part = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllBytes(part, png);
            File.Move(part, path);
        }
        finally { File.Delete(part); }
        return hash;
    }

    // Keep the same read-only handle (FileShare.Read) from verification to
    // import. Reopening the path after a preview could pick up a replacement.
    public async Task<byte[]?> ReadOriginalAsync(ImageSession picture)
    {
        var hash = picture.PictureHash;
        if (picture.State != ImageState.Completed || hash == null) return null;
        try
        {
            using var file = File.OpenRead(Output(picture.Id));
            if (file.Length > Array.MaxLength || !string.Equals(
                Convert.ToHexString(await SHA256.HashDataAsync(file)), hash, StringComparison.OrdinalIgnoreCase)) return null;
            file.Position = 0;
            var png = new byte[(int)file.Length];
            await file.ReadExactlyAsync(png);
            return png;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }

    public static bool Matches(string path, string hash)
    {
        try
        {
            using var file = File.OpenRead(path);
            return string.Equals(Convert.ToHexString(SHA256.HashData(file)), hash, StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return false; }
    }
}
