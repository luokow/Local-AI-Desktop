using System.Text.Json.Serialization;

namespace QwenLocalChat.Core;

// `excludedPolygons` and `feather` are optional so existing saved area data
// (which only has polygons/protect) reopens unchanged.
public sealed record ImageArea(ImagePoint[][] Polygons, bool Protect = false,
    ImagePoint[][]? ExcludedPolygons = null, double? Feather = null, ImageMaskStroke[]? Strokes = null)
{
    public bool IsValid(bool allowEmpty = false) =>
        (allowEmpty || Polygons is { Length: > 0 }) && Polygons is { Length: <= 128 } &&
        Valid(Polygons) && (ExcludedPolygons == null || ExcludedPolygons is { Length: <= 128 } && Valid(ExcludedPolygons)) &&
        (Strokes == null || Strokes is { Length: <= 256 } && MatchesStrokes()) &&
        Feather is null or >= 0 and <= .1;

    // Local lettering and compositing sample pixel centres. Replay strokes in
    // order so that repainting part of an erased area restores only that part.
    public bool[] LocalPixels(int width, int height) => Rasterize(width, height, repair: false);

    internal bool[] RepairPixels(int width, int height) => Rasterize(width, height, repair: true);

    private bool[] Rasterize(int width, int height, bool repair)
    {
        if (width <= 0 || height <= 0 || (long)width * height > 100_000_000 || !IsValid())
            throw new InvalidDataException("选区无效，请重新圈选原图。");
        var mask = new bool[width * height];
        var sequence = Strokes ?? Polygons.Select(p => new ImageMaskStroke(p,false))
            .Concat((ExcludedPolygons ?? []).Select(p => new ImageMaskStroke(p,true))).ToArray();
        foreach (var stroke in sequence)
        {
            if (repair && !stroke.PixelEdges)
            {
                ImageRepairRaster.Paint(mask, width, height, stroke);
                continue;
            }
            var points = stroke.Polygon.Select(p => (X: p.X * width, Y: p.Y * height)).ToArray();
            if (Math.Abs(Area(points)) < .5) throw new InvalidDataException("选区面积不足，请重新圈选原图。");
            int left = (int)Math.Floor(points.Min(p => p.X)), right = (int)Math.Ceiling(points.Max(p => p.X));
            int top = (int)Math.Floor(points.Min(p => p.Y)), bottom = (int)Math.Ceiling(points.Max(p => p.Y));
            for (int y = top; y < bottom; y++)
                for (int x = left; x < right; x++)
                    if (Contains(points,x + .5,y + .5)) mask[y * width + x] = !stroke.Subtract;
        }
        if (Protect)
            for (int i = 0; i < mask.Length; i++) mask[i] = !mask[i];
        if (!mask.Contains(true)) throw new InvalidDataException("选区没有覆盖原图像素。");
        return mask;
    }

    private static double Area((double X, double Y)[] p)
    {
        double value = 0;
        for (var i = 0; i < p.Length; i++) { var next = p[(i + 1) % p.Length]; value += p[i].X * next.Y - next.X * p[i].Y; }
        return value / 2;
    }

    private static bool Contains((double X, double Y)[] polygon, double x, double y)
    {
        var inside = false;
        for (int i = 0, j = polygon.Length - 1; i < polygon.Length; j = i++)
            if ((polygon[i].Y > y) != (polygon[j].Y > y) && x < (polygon[j].X - polygon[i].X) * (y - polygon[i].Y) / (polygon[j].Y - polygon[i].Y) + polygon[i].X) inside = !inside;
        return inside;
    }

    private bool MatchesStrokes()
    {
        int add = 0, remove = 0;
        foreach (var stroke in Strokes!)
        {
            if (stroke?.Polygon == null) return false;
            var points = stroke.Subtract ? ExcludedPolygons : Polygons;
            int index = stroke.Subtract ? remove++ : add++;
            if (points == null || index >= points.Length || !points[index].SequenceEqual(stroke.Polygon)) return false;
        }
        return add == Polygons.Length && remove == (ExcludedPolygons?.Length ?? 0);
    }

    private static bool Valid(ImagePoint[][] polygons) => polygons.All(poly => poly is { Length: >= 3 and <= 4096 } &&
        poly.All(p => p is { X: >= 0 and <= 1, Y: >= 0 and <= 1 }) &&
        poly.Max(p => p.X) > poly.Min(p => p.X) && poly.Max(p => p.Y) > poly.Min(p => p.Y));
}

// Sequence is significant: a later additive stroke may restore a small part
// of an earlier protected stroke.  Omitted by legacy area JSON.
public sealed record ImageMaskStroke(ImagePoint[] Polygon, bool Subtract)
{
    // Only new connected-color strokes describe cell edges. A manual or saved
    // polygon can have exactly the same coordinates and still include endpoints.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool PixelEdges { get; init; }
}
