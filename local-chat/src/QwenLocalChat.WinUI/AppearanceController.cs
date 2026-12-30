using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Windows.Storage.Pickers;
using QwenLocalChat.Core;
using Windows.Graphics.Imaging;
using Windows.Storage;
using Windows.Storage.Streams;

namespace QwenLocalChat_WinUI;

// All changes arrive on the UI thread. Publish a selection only after its settings have been saved.
internal static class AppearanceController
{
    private static AppearanceStore? _store;
    private static string? _loadedRoot;
    internal static string? CurrentRoot => _loadedRoot;
    private static AppearanceStore Store => _store ?? throw new InvalidOperationException(UiLanguage.Pick("外观设置尚未加载。", "Appearance settings have not loaded."));

    public static AppearancePreferences Current { get; private set; } = new();
    public static event Action? Changed;
    public static string? Warning { get; private set; }

    public static void Initialize(string localChatRoot, Task<StartupAppearance>? pending = null)
    {
        // The launch surface and MainPage share one read. Workspace recovery can
        // still switch roots or retry a failed read.
        if (string.Equals(_loadedRoot, localChatRoot, StringComparison.OrdinalIgnoreCase)) return;
        var loaded = pending?.GetAwaiter().GetResult() ?? StartupAppearance.Load(localChatRoot);
        _store = loaded.Store;
        Current = loaded.Preferences;
        Warning = loaded.Warning;
        AppearanceTheme.Apply(Current.Colors);
        _loadedRoot = localChatRoot;
        Changed?.Invoke();
    }

    private static void Commit(AppearancePreferences next)
    {
        var previous = Current;
        Store.Save(next);
        Current = next;
        Warning = null;
        if (next.Colors != previous.Colors) AppearanceTheme.Apply(next.Colors);
        Changed?.Invoke();
    }

    internal static IReadOnlyList<AppearanceOption> GalleryStyles(AppearancePreferences preferences)
    {
        var styles = preferences.ManageableAppearances;
        // The initial gallery follows the study. Custom ordering always wins.
        return preferences.StyleOrder.Length != 0 ? styles : styles.OrderBy(style => style.Id switch
        {
            "folio" => 0, "cinema" => 1, "pine" => 2, "orbit" => 3, _ => 4
        }).ToList();
    }

    public static void MoveStyle(string source, string target)
    {
        var preferences = Current;
        if (preferences.StyleOrder.Length == 0)
            preferences = preferences with { StyleOrder = GalleryStyles(preferences).Select(item => item.Id).ToArray() };
        Commit(preferences.MoveStyle(source, target));
    }
    public static void ResetStyleOrder() => Commit(Current with { StyleOrder = [] });
    public static void SelectPreset(string id) => Commit(Current.SelectPreset(id));
    public static void SelectArtwork(string id) => Commit(Current.WithImage(id, Current.Placement));
    public static void SetArtworkVisible(bool visible) => Commit(Current.SetArtworkVisible(visible));
    public static void SetPlacement(string placement) => Commit(Current.WithImage(Current.ArtworkId, placement));
    public static void SetWorkspaceArtwork(string workspace, string artworkId, string placement, double opacity)
        => Commit(Current.SetWorkspaceArtwork(workspace, artworkId, placement, opacity));
    public static void SetPageText(string workspace, WorkspacePageText? text, WorkspaceButtonText buttons)
        => Commit(Current.WithPageText(workspace, text).WithButtonText(workspace, buttons));
    // Save both parts together, so a failed write cannot leave half a home edit applied.
    public static void SaveWorkspaceHome(AppearancePreferences original, AppearancePreferences edited)
    {
        if (!ReferenceEquals(original, Current))
            throw new InvalidOperationException(UiLanguage.Pick("外观已变化，请重新打开编辑。", "Appearance changed. Reopen the editor."));
        Commit(edited);
    }

    public static void ClearWorkspaceArtwork(string workspace) => Commit(Current.ClearWorkspaceArtwork(workspace));
    public static void SetCustomColors(AppearanceColors colors) => Commit(Current.WithColors(colors));
    public static void SaveCombination(string name) => Commit(Current.SaveCombination(name));
    public static void RemoveCombination(string id) => Commit(Current.RemoveCombination(id));
    public static void UpsertCombination(string? id, string name, AppearanceColors colors, string artworkId, string placement, string iconId)
        => Commit(Current.UpsertCombination(id, name, colors, artworkId, placement, iconId));
    public static void RestoreBuiltIn(string id) => Commit(Current.RestoreBuiltIn(id));

    public static void RemoveArtwork(string id)
    {
        if (Current.Library.FirstOrDefault(i => i.Id == id) is not { } image) return;
        Commit(Current.RemoveImage(id));
        Store.DeleteImage(image);
    }

    public static void SelectIcon(string id) => Commit(Current.WithIcon(id));
    public static void FollowThemeIcon()
        => Commit(Current.WithIcon(Current.DefaultIconId));

    public static void RemoveIcon(string id)
    {
        if (Current.IconLibrary.FirstOrDefault(i => i.Id == id) is not { } icon) return;
        Commit(Current.RemoveIcon(id));
        Store.DeleteIcon(icon);
    }

    public static Uri? ArtworkUri(string id) => ArtworkUri(Current with { ArtworkId = id });

    public static Uri? ArtworkUri(AppearancePreferences preferences)
    {
        if (AppearanceCatalog.Artworks.FirstOrDefault(a => a.Id == preferences.ArtworkId) is { } asset)
            return new Uri("ms-appx:///Assets/" + asset.AssetFile);
        if (preferences.Library.FirstOrDefault(a => a.Id == preferences.ArtworkId) is { } image &&
            _store?.ImagePath(image) is { } path && File.Exists(path))
            return new Uri(path);
        return null;
    }

    public static Uri? IconUri(string id)
    {
        if (id == "auto") id = Current.DefaultIconId;
        if (AppearanceCatalog.BrandIcons.FirstOrDefault(a => a.Id == id) is { } asset)
            return new Uri("ms-appx:///Assets/" + asset.AssetFile);
        if (Current.IconLibrary.FirstOrDefault(a => a.Id == id) is { } icon &&
            _store?.IconPath(icon) is { } path && File.Exists(path))
            return new Uri(path);
        return null;
    }

    // The four hand-painted 2:1 banners use transparent margins as part of their
    // composition. Preserve their complete silhouette in the welcome-stage frame;
    // legacy themes and user images keep their established crop behavior.
    public static Stretch ArtworkStretch(string id) =>
        AppearanceCatalog.Presets.Any(preset => preset.ArtworkId == id)
            ? Stretch.Uniform
            : Stretch.UniformToFill;

    public static BitmapImage? ArtworkBitmap(string id, int decodeWidth)
        => CreateBitmap(ArtworkUri(id), decodeWidth, isIcon: false);

    public static BitmapImage? IconBitmap(string id, int decodeWidth)
        => CreateBitmap(IconUri(id), decodeWidth, isIcon: true);

    internal static event Action? ImageReadFailed;

    private static BitmapImage? CreateBitmap(Uri? uri, int decodeWidth, bool isIcon)
    {
        if (uri is null) return null;
        var bitmap = new BitmapImage { DecodePixelWidth = decodeWidth };
        if (uri.IsFile)
            _ = DecodeLocalAsync(bitmap, uri.LocalPath, isIcon, Current);
        else
            bitmap.UriSource = uri;
        return bitmap;
    }

    private static async Task DecodeLocalAsync(BitmapImage bitmap, string path, bool isIcon, AppearancePreferences selection)
    {
        // SetSource can pump a nested XAML layout while the gallery is loading.
        // Each request owns its bitmap, so a late completion can't replace a newer selection.
        try
        {
            using var file = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            using var source = file.AsRandomAccessStream();
            await bitmap.SetSourceAsync(source);
        }
        catch (OperationCanceledException) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException
            or System.Runtime.InteropServices.COMException or InvalidOperationException or NotSupportedException)
        {
            if (!ReferenceEquals(Current, selection)) return;
            Warning = isIcon
                ? UiLanguage.Pick("标识无法读取，请重新上传。", "Could not read the icon. Import it again.")
                : UiLanguage.Pick("图片无法读取，请重新上传。", "Could not read the image. Import it again.");
            ImageReadFailed?.Invoke();
        }
    }

    public static async Task<bool> PickLocalArtworkAsync(XamlRoot root)
    {
        var picker = new FileOpenPicker(root.ContentIslandEnvironment.AppWindowId);
        foreach (string extension in new[] { ".png", ".jpg", ".jpeg", ".bmp", ".webp" })
            picker.FileTypeFilter.Add(extension);
        var file = await picker.PickSingleFileAsync();
        if (file == null) return false;

        var store = Store;
        var image = await Task.Run(async () =>
        {
            var png = await ReadArtworkAsync(file.Path);
            return store.StoreImage(Path.GetFileName(file.Path), png);
        });
        try
        {
            Commit(Current.AddImage(image));
        }
        catch
        {
            if (!Current.Library.Any(i => i.Id == image.Id)) store.DeleteImage(image);
            throw;
        }
        return true;
    }

    public static async Task<bool> PickLocalIconAsync(XamlRoot root)
    {
        var picker = new FileOpenPicker(root.ContentIslandEnvironment.AppWindowId);
        foreach (string extension in new[] { ".png", ".jpg", ".jpeg", ".bmp", ".webp" })
            picker.FileTypeFilter.Add(extension);
        var file = await picker.PickSingleFileAsync();
        if (file == null) return false;

        var store = Store;
        var icon = await Task.Run(async () =>
        {
            var png = await ReadArtworkAsync(file.Path, 1024);
            return store.StoreIcon(Path.GetFileName(file.Path), png);
        });
        try
        {
            Commit(Current.AddIcon(icon));
        }
        catch
        {
            if (!Current.IconLibrary.Any(i => i.Id == icon.Id)) store.DeleteIcon(icon);
            throw;
        }
        return true;
    }

    private static Task<byte[]> ReadArtworkAsync(string path) => ReadArtworkAsync(path, 2560);

    private static async Task<byte[]> ReadArtworkAsync(string path, int maximumDimension)
    {
        using var input = await (await StorageFile.GetFileFromPathAsync(path)).OpenReadAsync();
        try
        {
            var decoder = await BitmapDecoder.CreateAsync(input);
            // Keep the full aspect ratio and EXIF orientation. Bound the copy used for the background.
            double scale = Math.Min(1, maximumDimension / (double)Math.Max(decoder.PixelWidth, decoder.PixelHeight));
            uint Scaled(uint extent) => Math.Max(1u, (uint)Math.Round(extent * scale));
            var transform = new BitmapTransform
            {
                ScaledWidth = Scaled(decoder.PixelWidth), ScaledHeight = Scaled(decoder.PixelHeight),
                InterpolationMode = BitmapInterpolationMode.Fant
            };
            var pixels = await decoder.GetPixelDataAsync(
                BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight, transform,
                ExifOrientationMode.RespectExifOrientation, ColorManagementMode.ColorManageToSRgb);
            using var output = new InMemoryRandomAccessStream();
            var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, output);
            encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
                Scaled(decoder.OrientedPixelWidth), Scaled(decoder.OrientedPixelHeight), 96, 96, pixels.DetachPixelData());
            await encoder.FlushAsync();
            output.Seek(0);
            var bytes = new byte[checked((int)output.Size)];
            using var reader = new DataReader(output.GetInputStreamAt(0));
            await reader.LoadAsync((uint)bytes.Length);
            reader.ReadBytes(bytes);
            return bytes;
        }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            throw new InvalidDataException(UiLanguage.Pick("无法解码这张图片，请选择有效的 PNG、JPEG、BMP 或系统支持的 WebP。", "Choose a valid PNG, JPEG, BMP or supported WebP image."), ex);
        }
    }
}
