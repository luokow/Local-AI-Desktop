using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

public sealed partial class MainPage
{
    private static async Task<Image> ApiFrozenImagePreviewAsync(byte[] bytes)
    {
        using var stream = new InMemoryRandomAccessStream();
        using (var writer = new DataWriter(stream.GetOutputStreamAt(0)))
        {
            writer.WriteBytes(bytes);
            await writer.StoreAsync();
            await writer.FlushAsync();
            writer.DetachStream();
        }
        stream.Seek(0);
        var bitmap = new BitmapImage();
        await bitmap.SetSourceAsync(stream);
        var view = new Image { Source = bitmap, MaxHeight = 260, Stretch = Stretch.Uniform };
        AutomationProperties.SetAutomationId(view, "ApiSelectedImage");
        AutomationProperties.SetName(view, UiLanguage.Pick("本次发送的图片", "Image to send"));
        return view;
    }
}
