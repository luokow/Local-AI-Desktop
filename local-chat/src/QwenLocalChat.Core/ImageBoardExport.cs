using System.IO.Compression;
using System.Net;
using System.Text;

namespace QwenLocalChat.Core;

/// <summary>Metadata-free, offline exports for an ordered image board.</summary>
public sealed record ImageBoardExportSource(string FileName, string Title, Func<Stream> OpenPng);

public static class ImageBoardExporter
{
    private static readonly byte[] PngSignature = [137,80,78,71,13,10,26,10];
    private static readonly HashSet<string> SafeChunks = ["IHDR","PLTE","IDAT","IEND","tRNS","gAMA","cHRM","sRGB","bKGD"];

    public static void WriteAlbumHtml(Stream output, IReadOnlyList<ImageBoardExportSource> images, string title, bool storyboard)
    {
        Require(images);
        using var writer = new StreamWriter(output, new UTF8Encoding(false), 1024, true);
        var safeTitle = WebUtility.HtmlEncode(title);
        writer.Write("<!doctype html><meta charset=utf-8><title>"); writer.Write(safeTitle);
        writer.Write("""
            </title><meta name="viewport" content="width=device-width, initial-scale=1">
            <style>
            body{font:16px system-ui;margin:clamp(16px,5vw,68px);background:#141618;color:#f2f0ec}
            h1{font:500 1.2rem system-ui;letter-spacing:.08em;margin:0 0 2em}
            main{display:grid;gap:clamp(18px,4vw,48px);margin:auto;max-width:1120px}
            figure{margin:0;break-inside:avoid}
            img{width:100%;max-height:84vh;object-fit:contain;display:block}
            figcaption{padding:12px 0;letter-spacing:.08em;color:#c0c1c3}
            main.board{max-width:none;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr))}
            .board img{aspect-ratio:16/10;background:#08090a;max-height:none}
            @media print{body{background:white;color:black;margin:0}figcaption{color:#444}main:not(.board) figure{break-after:page}}
            </style><h1>
            """);
        writer.Write(safeTitle);
        writer.Write(storyboard ? "</h1><main class=board>" : "</h1><main>");
        for (var i = 0; i < images.Count; i++)
        {
            using var source = images[i].OpenPng(); using var clean = new MemoryStream(); CopyPngPixelsOnly(source, clean);
            writer.Write("<figure><img alt=\""); writer.Write(WebUtility.HtmlEncode(images[i].Title)); writer.Write("\" src=\"data:image/png;base64,");
            writer.Write(Convert.ToBase64String(clean.ToArray())); writer.Write("\"><figcaption>");
            writer.Write(WebUtility.HtmlEncode(images[i].Title)); writer.Write("</figcaption></figure>");
        }
        writer.Write("</main>"); writer.Flush();
    }

    public static void WriteVideoMaterialsZip(Stream output, IReadOnlyList<ImageBoardExportSource> images)
    {
        Require(images);
        using var zip = new ZipArchive(output, ZipArchiveMode.Create, true);
        for (var i = 0; i < images.Count; i++)
        {
            var entry = zip.CreateEntry($"frame-{i + 1:000}.png", CompressionLevel.NoCompression);
            using var source = images[i].OpenPng(); using var target = entry.Open(); CopyPngPixelsOnly(source, target);
        }
    }

    // Preserve rendering chunks only; textual/exif/time chunks and unknown ancillary metadata never leave the workspace.
    public static void CopyPngPixelsOnly(Stream source, Stream target)
    {
        Span<byte> signature = stackalloc byte[8]; ReadExactly(source, signature);
        if (!signature.SequenceEqual(PngSignature)) throw new InvalidDataException("不是 PNG 原图。");
        target.Write(PngSignature);
        var seenHeader = false;
        var seenPixels = false;
        while (true)
        {
            var lengthBytes = new byte[4]; ReadExactly(source, lengthBytes);
            var length = System.Buffers.Binary.BinaryPrimitives.ReadUInt32BigEndian(lengthBytes);
            if (length > 128 * 1024 * 1024) throw new InvalidDataException("PNG 区块过大。");
            var typeBytes = new byte[4]; ReadExactly(source, typeBytes); var type = Encoding.ASCII.GetString(typeBytes);
            var data = new byte[checked((int)length)]; ReadExactly(source, data); var crc = new byte[4]; ReadExactly(source, crc);
            if (type == "IHDR") { if (seenHeader || length != 13) throw new InvalidDataException("PNG 头无效。"); seenHeader = true; }
            if (!seenHeader) throw new InvalidDataException("PNG 缺少图头。");
            if (type == "IDAT" && length > 0) seenPixels = true;
            if (type == "IEND" && (!seenPixels || length != 0)) throw new InvalidDataException("PNG 缺少像素。");
            if (SafeChunks.Contains(type)) { target.Write(lengthBytes); target.Write(typeBytes); target.Write(data); target.Write(crc); }
            if (type == "IEND") return;
        }
    }

    // This Windows picker reserves a new name by creating an empty file.
    // Open it exclusively and check again on the same handle before writing.
    public static async Task PublishAsync(string temporary, string target, DateTime pickerOpenedUtc)
    {
        if (!File.Exists(target))
        {
            File.Move(temporary,target);
            return;
        }
        if (File.GetAttributes(target).HasFlag(FileAttributes.ReparsePoint))
            throw new IOException("请选择一个新文件名。");
        await using var slot = new FileStream(target,FileMode.Open,FileAccess.Write,FileShare.None,81920,true);
        if (slot.Length != 0 || File.GetCreationTimeUtc(slot.SafeFileHandle) < pickerOpenedUtc)
            throw new IOException("该文件已存在，请另存。");
        await using var source = File.OpenRead(temporary);
        try
        {
            await source.CopyToAsync(slot);
            await slot.FlushAsync();
        }
        catch
        {
            slot.SetLength(0);
            throw;
        }
    }

    private static void Require(IReadOnlyList<ImageBoardExportSource> images)
    {
        if (images.Count == 0 || images.Any(x => string.IsNullOrWhiteSpace(x.FileName) || x.OpenPng == null))
            throw new InvalidDataException("请选择至少一张已完成的画组图。");
    }

    private static void ReadExactly(Stream stream, Span<byte> buffer)
    {
        var read = 0; while (read < buffer.Length) { var count = stream.Read(buffer[read..]); if (count == 0) throw new InvalidDataException("PNG 已截断。"); read += count; }
    }
}
