using QwenLocalChat.Core;
using Windows.Data.Pdf;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

// Only the explicitly requested page is rendered. Never install a recognizer,
// launch Office or pass a document, path or bitmap to a chat service.
internal static class LocalDocumentOcr
{
    internal static async Task<string> ReadPageAsync(LibraryItem item, int index, CancellationToken token)
    {
        var pageNumber = item.Parts[index].Page ?? throw new InvalidDataException();
        var engine = OcrEngine.TryCreateFromUserProfileLanguages() ?? throw new NotSupportedException();
        var bytes = DocumentLibrary.Verify(item);
        token.ThrowIfCancellationRequested();
        using var input = new MemoryStream(bytes,writable:false);
        using var stream = input.AsRandomAccessStream();
        using var rendered = new InMemoryRandomAccessStream();
        uint bound = Math.Min(2600u,OcrEngine.MaxImageDimension);
        var pdf = PdfAttachmentText.IsPdf(item.Path);
        if (pdf)
        {
            var document = await PdfDocument.LoadFromStreamAsync(stream);
            using var page = document.GetPage(checked((uint)(pageNumber - 1)));
            var ratio = Math.Min(2.5, bound / Math.Max(page.Size.Width,page.Size.Height));
            var options = new PdfPageRenderOptions
            {
                DestinationWidth = Math.Max(1u,(uint)(page.Size.Width * ratio)),
                DestinationHeight = Math.Max(1u,(uint)(page.Size.Height * ratio))
            };
            await page.RenderToStreamAsync(rendered,options);
            rendered.Seek(0);
        }
        else if (!LocalDocumentReader.IsScan(item.Path)) throw new InvalidDataException();
        token.ThrowIfCancellationRequested();
        var decoder = await BitmapDecoder.CreateAsync(pdf ? rendered : stream);
        if ((double)decoder.PixelWidth*decoder.PixelHeight is < 1 or > 100_000_000) throw new InvalidDataException();
        double scale = Math.Min(1d,(double)bound / Math.Max(decoder.PixelWidth,decoder.PixelHeight));
        var transform = new BitmapTransform
        {
            ScaledWidth = Math.Max(1u,(uint)(decoder.PixelWidth*scale)),
            ScaledHeight = Math.Max(1u,(uint)(decoder.PixelHeight*scale))
        };
        using var bitmap = await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Premultiplied,
            transform,ExifOrientationMode.RespectExifOrientation,ColorManagementMode.ColorManageToSRgb);
        token.ThrowIfCancellationRequested();
        var result = await engine.RecognizeAsync(bitmap);
        token.ThrowIfCancellationRequested();
        var text = string.Join("\n",result.Lines.Select(line => line.Text));
        if (string.IsNullOrWhiteSpace(text)) throw new InvalidDataException();
        return text;
    }
}
