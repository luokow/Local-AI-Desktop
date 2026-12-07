using QwenLocalChat.Core;

internal static class HanhuaImageFileTests
{
    public static void SingleImageRoundTrip()
    {
        var root = Directory.CreateTempSubdirectory("local-ai-image-");
        try
        {
            var source = Path.Combine(root.FullName, "选中 图片.webp");
            File.WriteAllText(source, "original");
            File.WriteAllText(Path.Combine(root.FullName, "neighbor.png"), "neighbor");
            var work = Path.Combine(root.FullName, "job");
            var staged = HanhuaImageFiles.PrepareOcrInput(source, work);
            var selected = Directory.GetFiles(staged).Single();
            if (File.ReadAllText(selected) != "original" || Path.GetFileName(selected) != Path.GetFileName(source))
                throw new InvalidOperationException("OCR must receive just the chosen image, with its original name and bytes.");
            var batch = Directory.CreateDirectory(Path.Combine(root.FullName, "book.png")).FullName;
            if (!HanhuaImageFiles.SourceExists(HanhuaKind.Image, source) || HanhuaImageFiles.SourceExists(HanhuaKind.Game, source)
                || HanhuaImageFiles.PrepareOcrInput(batch, work) != batch || HanhuaImageFiles.IsSingleImage(batch))
                throw new InvalidOperationException("Game, image file and batch directory inputs have different contracts.");
            var output = Directory.CreateDirectory(Path.Combine(work, "out")).FullName;
            File.WriteAllText(Path.Combine(output, "other.png"), "wrong");
            if (HanhuaImageFiles.FindResult(source, output) != null)
                throw new InvalidOperationException("An unrelated output cannot complete a single-image translation.");
            var rendered = Path.Combine(output, "选中 图片.png");
            File.WriteAllText(rendered, "translated");
            File.Delete(source);
            if (HanhuaImageFiles.FindResult(source, output) != rendered)
                throw new InvalidOperationException("The translated image stays exportable after moving its source.");
            var dest = Path.Combine(root.FullName, "另存 译图.png");
            File.WriteAllText(dest, "old export");
            HanhuaImageFiles.SaveCopy(rendered, dest);
            try { HanhuaImageFiles.SaveCopy(Path.Combine(output, "missing.png"), dest); }
            catch (FileNotFoundException) { }
            if (File.ReadAllText(dest) != "translated" || Directory.GetFiles(root.FullName, ".*.tmp").Length != 0)
                throw new InvalidOperationException("Failed exports must preserve the previous file and remove temporary files.");
        }
        finally { root.Delete(recursive: true); }
    }
}
