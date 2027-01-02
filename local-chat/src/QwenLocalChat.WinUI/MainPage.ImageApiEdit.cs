using System.Security.Cryptography;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static async Task<byte[]> EncodeApiPngAsync(byte[] pixels, int width, int height)
    {
        using var output = new MemoryStream();
        using var stream = output.AsRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, stream);
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight, (uint)width, (uint)height, 96, 96, pixels);
        await encoder.FlushAsync();
        return output.ToArray();
    }

    private async Task<(byte[] Upload, byte[] Proof)> ApiEditMaskAsync(ImageInput input, ImageGenerationSettings settings, CancellationToken token)
    {
        if (input.Area == null || input.SourceId == null || input.References.Length == 0) throw new InvalidDataException();
        var original = await ProofPixelsAsync(_imageStore!.Output(input.SourceId), input.References[0]);
        if (original.Width != settings.Width || original.Height != settings.Height) throw new InvalidDataException();
        var (upload, proof) = await Task.Run(() => ImageProtectedEdit.Masks(input.Area, original.Width, original.Height), token);
        return (await EncodeApiPngAsync(upload, original.Width, original.Height), proof);
    }

    private async Task<ImageResult> SaveApiProtectedEditAsync(ImageSession task, ImageInput input, byte[] proofMask, byte[] png,
        string path, double elapsed, CancellationToken token)
    {
        if (input.Area == null || input.SourceId == null || input.References.Length == 0) throw new InvalidDataException();
        string suffix = "." + Guid.NewGuid().ToString("N") + ".tmp";
        string raw = Path.ChangeExtension(path, ".raw.png"), mask = Path.ChangeExtension(path, ".mask.png");
        string rawTmp = raw + suffix, maskTmp = mask + suffix, finalTmp = path + suffix;
        bool rawMoved = false, maskMoved = false;
        try
        {
            if (File.Exists(raw) || File.Exists(mask) || File.Exists(path)) throw new IOException("输出文件已存在。");
            await File.WriteAllBytesAsync(rawTmp, png, token);
            var rawFile = await ImageGenerationClient.VerifyAsync(rawTmp, null, task.Settings) ?? throw new InvalidDataException("云端图片尺寸或格式不匹配。");
            var original = await ProofPixelsAsync(_imageStore!.Output(input.SourceId), input.References[0]);
            var candidate = await ProofPixelsAsync(rawTmp, rawFile.Digest);
            if (original.Width != task.Settings.Width || original.Height != task.Settings.Height ||
                candidate.Width != original.Width || candidate.Height != original.Height) throw new InvalidDataException();
            var rawProof = ImageProof.Inspect(original.Pixels, candidate.Pixels, proofMask, original.Width, original.Height);
            int shorter = Math.Min(original.Width, original.Height);
            int feather = input.Area.Feather is { } ratio ? (int)Math.Round(ratio * shorter) : 2;
            var composed = await Task.Run(() => ImageProtectedEdit.Compose(original.Pixels, candidate.Pixels, proofMask, original.Width, original.Height, feather), token);
            await File.WriteAllBytesAsync(maskTmp, await EncodeApiPngAsync(proofMask, original.Width, original.Height), token);
            await File.WriteAllBytesAsync(finalTmp, await EncodeApiPngAsync(composed, original.Width, original.Height), token);
            var finalFile = await ImageGenerationClient.VerifyAsync(finalTmp, null, task.Settings) ?? throw new InvalidDataException();
            var saved = await ProofPixelsAsync(finalTmp, finalFile.Digest);
            var finalProof = ImageProof.Inspect(original.Pixels, saved.Pixels, proofMask, original.Width, original.Height);
            if (finalProof.OutsideChanged != 0) throw new InvalidDataException("保护区像素不一致。");
            var maskHash = Convert.ToHexStringLower(SHA256.HashData(await File.ReadAllBytesAsync(maskTmp, token)));
            var savedMask = await ProofPixelsAsync(maskTmp, maskHash);
            if (savedMask.Width != original.Width || savedMask.Height != original.Height ||
                !savedMask.Pixels.AsSpan().SequenceEqual(proofMask)) throw new InvalidDataException("保存的选区与原选区不一致。");
            token.ThrowIfCancellationRequested();
            File.Move(rawTmp, raw); rawMoved = true;
            File.Move(maskTmp, mask); maskMoved = true;
            File.Move(finalTmp, path);
            return new ImageResult(-1, elapsed, finalFile.Digest, finalFile.Length, File.GetLastWriteTimeUtc(path).Ticks)
            { ApiEditProof = new(maskHash, rawFile.Digest, finalProof.Protected, finalProof.InsideChanged, rawProof.OutsideChanged) };
        }
        catch
        {
            if (maskMoved) File.Delete(mask);
            if (rawMoved) File.Delete(raw);
            throw;
        }
        finally { File.Delete(rawTmp); File.Delete(maskTmp); File.Delete(finalTmp); }
    }
}
