using QwenLocalChat.Core;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

/// <summary>Use the queued bytes, not a path that may now point at a different file.</summary>
internal static class ChatImageEncoder
{
    public static async Task<IReadOnlyList<byte[]>> PrepareAsync(
        IReadOnlyList<ChatAttachment>? attachments, CancellationToken token)
    {
        if (attachments is null || !attachments.Any(a => a.HasImageForModel)) return [];
        var images = new List<byte[]>();
        foreach (var file in attachments.Where(a => a.HasImageForModel))
        {
            token.ThrowIfCancellationRequested();
            try
            {
                images.Add(await EncodeAsync(file.ImageBytes!, token));
            }
            catch (Exception error) when (error is not OperationCanceledException)
            {
                throw new InvalidOperationException(UiLanguage.IsEnglish
                    ? $"Could not decode {file.FileName}. Please select a readable PNG or JPEG."
                    : $"图片 {file.FileName} 解码失败，请重选可读的 PNG 或 JPG。", error);
            }
        }
        return images;
    }

    private static async Task<byte[]> EncodeAsync(byte[] bytes, CancellationToken token)
    {
        using var input = new InMemoryRandomAccessStream();
        using (var writer = new DataWriter(input.GetOutputStreamAt(0)))
        {
            writer.WriteBytes(bytes);
            await writer.StoreAsync();
        }
        input.Seek(0);
        var decoder = await BitmapDecoder.CreateAsync(input);
        // Limit both dimensions and area before allocation. Respect phone photo rotation and
        // produce a metadata-free first frame. The user's file always stays where it was.
        double area = (double)decoder.PixelWidth * decoder.PixelHeight;
        if (area is < 1 or > 100_000_000) throw new InvalidDataException();
        double scale = Math.Min(1, Math.Min(2048d / Math.Max(decoder.PixelWidth, decoder.PixelHeight),
            Math.Sqrt(1_700_000d / area)));
        uint Size(uint px) => Math.Max(1u, (uint)Math.Round(px * scale));
        var transform = new BitmapTransform
        {
            ScaledWidth = Size(decoder.PixelWidth), ScaledHeight = Size(decoder.PixelHeight),
            InterpolationMode = BitmapInterpolationMode.Fant
        };
        var pixels = await decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
            transform, ExifOrientationMode.RespectExifOrientation, ColorManagementMode.ColorManageToSRgb);
        token.ThrowIfCancellationRequested();
        using var output = new InMemoryRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, output);
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
            Size(decoder.OrientedPixelWidth), Size(decoder.OrientedPixelHeight), 96, 96, pixels.DetachPixelData());
        await encoder.FlushAsync();
        token.ThrowIfCancellationRequested();
        var png = new byte[checked((int)output.Size)];
        using var reader = new DataReader(output.GetInputStreamAt(0));
        if (await reader.LoadAsync((uint)png.Length) != png.Length) throw new EndOfStreamException();
        reader.ReadBytes(png);
        return png;
    }
}
