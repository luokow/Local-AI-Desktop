namespace QwenLocalChat.Core;

// Compatibility reference: https://github.com/python-pillow/Pillow/blob/12.3.0/src/libImaging/Draw.c
// Attribution and license: installer/licenses/Pillow-12.3.0-MIT-CMU.txt
// Manual repair points identify pixels, including both ends (ImageHost/reference.py,
// make_mask, and Pillow ImageDraw.polygon). Connected-colour outlines identify cell
// edges instead. Local lettering and pasting also use cell edges.
internal static class ImageRepairRaster
{
    private readonly record struct Segment(int X, int Y, int Top, int Bottom, float Slope)
    {
        public float At(int row) => X + (row - Y) * Slope;
    }

    public static void Paint(bool[] pixels, int width, int height, ImageMaskStroke stroke)
    {
        var vertices = stroke.Polygon.Select(p =>
            (X: (int)Math.Round(p.X * (width - 1)), Y: (int)Math.Round(p.Y * (height - 1)))).ToArray();
        var edges = new List<Segment>(vertices.Length);
        void Fill(int row, int left, int right)
        {
            left = Math.Max(0, left);
            right = Math.Min(width - 1, right);
            if (left <= right) pixels.AsSpan(row * width + left, right - left + 1).Fill(!stroke.Subtract);
        }

        for (int i = 0; i < vertices.Length; i++)
        {
            var a = vertices[i];
            var b = vertices[(i + 1) % vertices.Length];
            if (a.Y == b.Y) Fill(a.Y, Math.Min(a.X, b.X), Math.Max(a.X, b.X));
            else edges.Add(new(a.X, a.Y, Math.Min(a.Y, b.Y), Math.Max(a.Y, b.Y),
                (float)(b.X - a.X) / (b.Y - a.Y)));
        }
        if (edges.Count == 0) return;

        int last = edges.Max(e => e.Bottom);
        var crossings = new List<float>(edges.Count * 2);
        var tips = new Dictionary<int, float>();
        for (int row = edges.Min(e => e.Top); row <= last; row++)
        {
            crossings.Clear();
            tips.Clear();
            foreach (var edge in edges)
            {
                if (row < edge.Top || row > edge.Bottom) continue;
                float x = edge.At(row);
                if (row == edge.Bottom && row != last)
                {
                    // Include the lower endpoint without changing the parity of the rest of the row.
                    crossings.Add(x);
                }
                else if (edge.Slope != 0 && (row == edge.Top || row == edge.Bottom))
                {
                    // Link a sharp corner to the nearer span on the adjacent row. The
                    // two sloping sides can otherwise leave a detached one-pixel tip.
                    int column = (int)MathF.Round(x, MidpointRounding.AwayFromZero);
                    float next = edge.At(row == last ? row - 1 : row + 1);
                    if (!tips.TryAdd(column, next))
                    {
                        float other = tips[column];
                        if (MathF.Max(next, other) < x - 1)
                            x = MathF.Round(MathF.Max(next, other), MidpointRounding.AwayFromZero) + 1;
                        else if (MathF.Min(next, other) > x + 1)
                            x = MathF.Round(MathF.Min(next, other), MidpointRounding.AwayFromZero) - 1;
                    }
                }
                crossings.Add(x);
            }
            crossings.Sort();
            for (int i = 1; i < crossings.Count; i += 2)
            {
                // A crossing halfway between two pixel indices rounds into the span.
                int left = (int)MathF.Floor(crossings[i - 1] + .5f);
                int right = (int)MathF.Ceiling(crossings[i] - .5f);
                Fill(row, left, right);
            }
        }
    }
}
