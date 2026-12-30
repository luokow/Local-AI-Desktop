using System.Security.Cryptography;
using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

[JsonConverter(typeof(JsonStringEnumConverter<ImageOrigin>))]
public enum ImageOrigin { Disk, Frame, Artwork, Typeset, Composite, Resized, Selected }

public sealed record ImageLocalSource(ImageOrigin Origin, string Sha256, long Length, long ModifiedTicks)
{
    public string? SelectedImageId { get; init; }
    public bool Valid(ImageGenerationSettings settings) => Enum.IsDefined(Origin) && Length > 0 &&
        Sha256 is { Length: 64 } && Sha256.All(char.IsAsciiHexDigit) &&
        settings.Width > 0 && settings.Height > 0 && (long)settings.Width * settings.Height <= 100_000_000;

    // Model constraints apply to a new working copy only. Local retouching
    // always uses the original pixel grid, including odd dimensions.
    public static ImageGenerationSettings WorkingSize(int width, int height)
    {
        if (width <= 0 || height <= 0) throw new ArgumentException();
        var size = new ImageGenerationSettings(width,height);
        if (size.IsValid) return size;
        var scale = Math.Min(2048d / Math.Max(width,height),
            Math.Sqrt(ImageGenerationSettings.MaximumPixels / ((double)width * height)));
        scale = Math.Min(scale, Math.Max(1, 256d / Math.Min(width,height)));
        int Fit(int value) => Math.Clamp((int)(value * scale) / 16 * 16, 256, 2048);
        return new(Fit(width), Fit(height));
    }
}

public sealed partial class ImageSessionStore
{
    public ImageSession Import(ImageWorkspace work, byte[] png, int width, int height, string title,
        ImageOrigin origin, ImageSession? parent = null)
    {
        if (parent != null && parent.State != ImageState.Completed) throw new InvalidOperationException();
        var parentId = parent?.Id;
        var size = new ImageGenerationSettings(width,height);
        if (parent != null && !work.Sessions.Contains(parent))
        {
            // The only detached parent is the retained canvas of this exact
            // repair. Preserve its file ID, never import an absent row's data.
            if (origin != ImageOrigin.Resized || parent.Local == null || !parent.Local.Valid(parent.Settings) ||
                parent.Settings.IsValid || size != ImageLocalSource.WorkingSize(parent.Settings.Width,parent.Settings.Height) ||
                work.Active.DraftPlan.Canvas is not { } canvas || canvas.Id != parent.Id ||
                work.Sessions.Any(s => string.Equals(s.Id,canvas.Id,StringComparison.OrdinalIgnoreCase)) ||
                !string.Equals(canvas.Sha256,parent.PictureHash,StringComparison.OrdinalIgnoreCase) ||
                !Matches(Output(canvas.Id),canvas.Sha256))
                throw new InvalidOperationException();
            parent = null;
        }
        var id = Guid.NewGuid().ToString("N");
        var path = Output(id);
        var hash = Convert.ToHexStringLower(SHA256.HashData(png));
        var info = new ImageLocalSource(origin, hash, png.LongLength, 0);
        if (!info.Valid(size) || string.IsNullOrWhiteSpace(title)) throw new InvalidDataException();
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            output.Write(png);
        var imported = new ImageSession
        {
            Id = id, ParentId = parentId, SeriesId = parent?.Series, FrameId = parent?.Frame,
            ChatSource = parent?.ChatSource, Prompt = title, Draft = "", Settings = size,
            DraftSettings = ImageLocalSource.WorkingSize(width, height), LocalSettings = true,
            State = ImageState.Completed, Local = info with { ModifiedTicks = File.GetLastWriteTimeUtc(path).Ticks },
            Continuity = parent?.NextMaterials, Plan = new ImagePlan { Materials = parent?.Plan.Materials ?? [] }
        };
        imported.Plan = imported.DraftPlan = imported.Plan with { Canvas = new(id,hash) };
        imported.Draft = parent?.Local != null ? parent.Draft : "";
        work.Sessions.Insert(0,imported);
        work.Select(id);
        return imported;
    }
}
