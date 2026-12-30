using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using Windows.Graphics.Imaging;

namespace QwenLocalChat.Core;

public sealed record CreativeRasterTextStyle(
    string? FontFamily = null, float? FontSize = null, uint? ForegroundArgb = null,
    uint? BackgroundArgb = null, float Padding = .08f, bool PreserveBackground = false);

// WIC decodes/encodes straight BGRA. Untouched pixels are copied byte-for-byte from that
// decoded buffer, including RGB values where alpha is zero. No model, file write or UI call.
public static class CreativeRaster
{
    public static byte[] ComposeReferencePng(byte[] originalPng, ImagePoint[][] polygons, byte[] referencePng)
        => ComposeReferencePng(originalPng, new ImageArea(polygons), referencePng);

    internal static byte[] ComposeReferencePng(byte[] originalPng, ImageArea area, byte[] referencePng)
    {
        var original = Decode(originalPng, "原图");
        var reference = Decode(referencePng, "参考图");
        if (original.Width != reference.Width || original.Height != reference.Height)
            throw new InvalidDataException("参考原件必须与原图尺寸一致，才能只合成圈选区域。");
        var selected = area.LocalPixels(original.Width, original.Height);
        var output = original.Pixels.ToArray();
        for (var i = 0; i < selected.Length; i++) if (selected[i])
            Buffer.BlockCopy(reference.Pixels, i * 4, output, i * 4, 4);
        return Encode(original.Width, original.Height, output);
    }

    public static byte[] ReplaceRegionWithTextPng(byte[] originalPng, ImagePoint[][] polygons, string text,
        CreativeRasterTextStyle? style = null)
        => ReplaceRegionWithTextPng(originalPng, new ImageArea(polygons), text, style);

    internal static byte[] ReplaceRegionWithTextPng(byte[] originalPng, ImageArea area, string text,
        CreativeRasterTextStyle? style = null)
    {
        if (string.IsNullOrWhiteSpace(text)) throw new InvalidDataException("请输入要排入选区的文字。");
        style ??= new();
        if (!float.IsFinite(style.Padding) || style.Padding < 0 || style.Padding >= .45f)
            throw new InvalidDataException("文字边距必须在 0 到 0.45 之间。");
        var source = Decode(originalPng, "原图");
        var selected = area.LocalPixels(source.Width, source.Height);
        var bounds = Bounds(selected, source.Width, source.Height);
        var pad = Math.Max(1, (int)Math.Round(Math.Min(bounds.Width, bounds.Height) * style.Padding));
        var target = new Rect(bounds.Left + pad, bounds.Top + pad, bounds.Right - pad, bounds.Bottom - pad);
        if (target.Width < 3 || target.Height < 3) throw new InvalidDataException("圈选区域不足以排字。");
        var output = source.Pixels.ToArray();
        if (!style.PreserveBackground)
        {
            var background = style.BackgroundArgb is { } fixedColor ? Argb(fixedColor) : BoundaryColor(source.Pixels, source.Width, source.Height, bounds);
            for (var i = 0; i < selected.Length; i++) if (selected[i]) Put(output, i, background);
        }
        var overlay = RenderText(text, target, style, source.Width, source.Height);
        var foreground = Argb(style.ForegroundArgb ?? 0xff111111);
        for (var i = 0; i < selected.Length; i++)
        {
            // The DIB is black with white GDI glyphs, so max RGB is coverage at this pixel.
            var coverage = Math.Max(overlay[i * 4], Math.Max(overlay[i * 4 + 1], overlay[i * 4 + 2]));
            if (coverage == 0) continue;
            if (!selected[i]) throw new InvalidDataException("文字会超出圈选区域。请重圈一个完整文字框，或缩短文字。");
            Over(output, i, foreground, coverage);
        }
        return Encode(source.Width, source.Height, output);
    }

    private static Raster Decode(byte[] png, string label)
    {
        if (png is not { Length: > 8 }) throw new InvalidDataException(label + "不是有效 PNG 数据。");
        try
        {
            using var input = new MemoryStream(png, writable: false);
            using var random = input.AsRandomAccessStream();
            var decoder = BitmapDecoder.CreateAsync(BitmapDecoder.PngDecoderId, random).AsTask().GetAwaiter().GetResult();
            var data = decoder.GetPixelDataAsync(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight,
                new BitmapTransform(), ExifOrientationMode.IgnoreExifOrientation, ColorManagementMode.DoNotColorManage).AsTask().GetAwaiter().GetResult();
            if (decoder.PixelWidth is 0 || decoder.PixelHeight is 0 || decoder.PixelWidth > int.MaxValue || decoder.PixelHeight > int.MaxValue)
                throw new InvalidDataException(label + "尺寸无效。");
            return new((int)decoder.PixelWidth, (int)decoder.PixelHeight, data.DetachPixelData());
        }
        catch (Exception ex) when (ex is ArgumentException or COMException) { throw new InvalidDataException(label + "无法读取为 PNG。", ex); }
    }

    private static byte[] Encode(int width, int height, byte[] pixels)
    {
        using var output = new MemoryStream();
        using var random = output.AsRandomAccessStream();
        var encoder = BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId, random).AsTask().GetAwaiter().GetResult();
        encoder.SetPixelData(BitmapPixelFormat.Bgra8, BitmapAlphaMode.Straight, (uint)width, (uint)height, 96, 96, pixels);
        encoder.FlushAsync().AsTask().GetAwaiter().GetResult();
        return output.ToArray();
    }

    private static Rect Bounds(bool[] mask, int width, int height)
    {
        var left = width; var top = height; var right = -1; var bottom = -1;
        for (var y = 0; y < height; y++) for (var x = 0; x < width; x++) if (mask[y * width + x])
        { left = Math.Min(left, x); top = Math.Min(top, y); right = Math.Max(right, x); bottom = Math.Max(bottom, y); }
        if (right < left) throw new InvalidDataException("选区没有覆盖原图像素。");
        return new(left, top, right + 1, bottom + 1);
    }

    private static byte[] RenderText(string text, Rect box, CreativeRasterTextStyle style, int width, int height)
    {
        var bytes = new byte[checked(width * height * 4)];
        var header = new BitmapInfo { Size = (uint)Marshal.SizeOf<BitmapInfo>(), Width = width, Height = -height, Planes = 1, Bits = 32, Compression = 0 };
        var dc = CreateCompatibleDC(0); if (dc == 0) throw new InvalidOperationException("无法创建本机文字图层。");
        nint bitmap = 0, old = 0, font = 0;
        try
        {
            bitmap = CreateDIBSection(dc, ref header, 0, out var data, 0, 0); if (bitmap == 0 || data == 0) throw new InvalidOperationException("无法创建本机文字图层。");
            // A DIB section is uninitialized. Transparent background means explicit zeroes,
            // not whatever prior process memory happens to contain.
            Marshal.Copy(new byte[bytes.Length], 0, data, bytes.Length);
            old = SelectObject(dc, bitmap); SetBkMode(dc, 1); SetTextColor(dc, 0x00ffffff);
            var max = style.FontSize ?? Math.Min(box.Height, box.Width / Math.Max(1f, text.Length * .52f));
            for (var size = Math.Min(320, max); size >= 2; size -= Math.Max(.5f, max / 24))
            {
                font = CreateFontW(-(int)Math.Ceiling(size), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, style.FontFamily ?? "Microsoft YaHei UI");
                var previous = SelectObject(dc, font);
                var measured = new NativeRect(0, 0, box.Width, box.Height);
                DrawTextW(dc, text, text.Length, ref measured, 0x0400 | 0x0010 | 0x04000000);
                SelectObject(dc, previous);
                if (measured.Width <= box.Width && measured.Height <= box.Height) break;
                DeleteObject(font); font = 0;
            }
            if (font == 0) throw new InvalidDataException("所选区域放不下这段文字；请扩大选区或缩短文字。");
            var held = SelectObject(dc, font); var target = new NativeRect(box.Left, box.Top, box.Right, box.Bottom);
            DrawTextW(dc, text, text.Length, ref target, 0x0001 | 0x0004 | 0x0010 | 0x04000000); SelectObject(dc, held);
            Marshal.Copy(data, bytes, 0, bytes.Length); return bytes;
        }
        finally { if (font != 0) DeleteObject(font); if (old != 0) SelectObject(dc, old); if (bitmap != 0) DeleteObject(bitmap); DeleteDC(dc); }
    }

    private static Bgra BoundaryColor(byte[] p, int width, int height, Rect b)
    {
        long b0 = 0, g = 0, r = 0, a = 0; var count = 0;
        void Add(int x, int y) { var i = (y * width + x) * 4; b0 += p[i]; g += p[i + 1]; r += p[i + 2]; a += p[i + 3]; count++; }
        for (var x = Math.Max(0, b.Left - 1); x < Math.Min(width, b.Right + 1); x++) { Add(x, Math.Max(0, b.Top - 1)); Add(x, Math.Min(height - 1, b.Bottom)); }
        return count == 0 ? new(0, 0, 0, 0) : new((byte)(b0 / count), (byte)(g / count), (byte)(r / count), (byte)(a / count));
    }
    private static Bgra Argb(uint value) => new((byte)value, (byte)(value >> 8), (byte)(value >> 16), (byte)(value >> 24));
    private static void Put(byte[] p, int i, Bgra c) { i *= 4; p[i] = c.B; p[i + 1] = c.G; p[i + 2] = c.R; p[i + 3] = c.A; }
    private static void Over(byte[] p, int i, Bgra fg, byte coverage)
    {
        i *= 4; var fa = fg.A * coverage / 255d; var ba = p[i + 3]; var oa = fa + ba * (1 - fa / 255d); if (oa <= 0) return;
        p[i] = (byte)Math.Round((fg.B * fa + p[i] * ba * (1 - fa / 255d)) / oa); p[i + 1] = (byte)Math.Round((fg.G * fa + p[i + 1] * ba * (1 - fa / 255d)) / oa); p[i + 2] = (byte)Math.Round((fg.R * fa + p[i + 2] * ba * (1 - fa / 255d)) / oa); p[i + 3] = (byte)Math.Round(oa);
    }

    private sealed record Raster(int Width, int Height, byte[] Pixels); private readonly record struct Rect(int Left, int Top, int Right, int Bottom) { public int Width => Right - Left; public int Height => Bottom - Top; } private readonly record struct Bgra(byte B, byte G, byte R, byte A);
    [StructLayout(LayoutKind.Sequential)] private struct BitmapInfo { public uint Size; public int Width; public int Height; public ushort Planes; public ushort Bits; public uint Compression; public uint SizeImage; public int XPels; public int YPels; public uint ClrUsed; public uint ClrImportant; }
    [StructLayout(LayoutKind.Sequential)] private struct NativeRect { public int Left, Top, Right, Bottom; public NativeRect(int l, int t, int r, int b) { Left=l; Top=t; Right=r; Bottom=b; } public int Width => Right-Left; public int Height => Bottom-Top; }
    [DllImport("gdi32.dll", SetLastError=true)] private static extern nint CreateCompatibleDC(nint dc); [DllImport("gdi32.dll", SetLastError=true)] private static extern bool DeleteDC(nint dc); [DllImport("gdi32.dll", SetLastError=true)] private static extern nint CreateDIBSection(nint dc, ref BitmapInfo info, uint usage, out nint bits, nint section, uint offset); [DllImport("gdi32.dll")] private static extern nint SelectObject(nint dc, nint obj); [DllImport("gdi32.dll")] private static extern bool DeleteObject(nint obj); [DllImport("gdi32.dll")] private static extern uint SetTextColor(nint dc, uint color); [DllImport("gdi32.dll")] private static extern int SetBkMode(nint dc, int mode); [DllImport("gdi32.dll", CharSet=CharSet.Unicode)] private static extern nint CreateFontW(int h,int w,int e,int o,int weight,uint italic,uint underline,uint strike,uint charset,uint output,uint clip,uint quality,uint pitch,string name); [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int DrawTextW(nint dc,string text,int length,ref NativeRect rect,uint format);
}
