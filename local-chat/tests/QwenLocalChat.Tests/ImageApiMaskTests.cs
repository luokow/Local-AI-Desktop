using QwenLocalChat.Core;

internal static class ImageApiMaskTests
{
    public static void Run()
    {
        // Precise selection stores both corner pixel indices, normalized by the last index.
        // Off-centre rectangles expose an error hidden by a box across the middle.
        foreach (var (x,y) in new[] { (60,80), (810,728), (500,500) })
        {
            ImagePoint Point(int col, int row) => new(col / 1023d, row / 1023d);
            ImagePoint[] rectangle = [Point(x,y), Point(x+36,y), Point(x+36,y+22), Point(x,y+22)];
            foreach (bool protect in new[] { false, true })
            {
                var area = new ImageArea([rectangle], protect, Strokes: [new(rectangle,false)]);
                Verify(area, 1024, 1024, (col,row) =>
                    (col >= x && col < x+37 && row >= y && row < y+23) != protect);
            }
        }

        // Same coordinates, different provenance. The local text/paste tool also uses cell edges.
        ImagePoint[] box = [new(0,0), new(.25,0), new(.25,.25), new(0,.25)];
        var old = new ImageArea([box]);
        Verify(old, 8, 8, (x,y) => x <= 2 && y <= 2);
        Verify(old with { Strokes = [new(box,false) { PixelEdges = true }] }, 8, 8, (x,y) => x < 2 && y < 2);
        if (!old.LocalPixels(8,8).SequenceEqual(Enumerable.Range(0,64).Select(p => p%8 < 2 && p/8 < 2)))
            throw new Exception("Lettering and pasting changed their pixel boundaries.");

        ImagePoint[] patch = [new(1d/7,1d/7), new(6d/7,1d/7), new(6d/7,6d/7), new(1d/7,6d/7)];
        ImagePoint[] gap = [new(.25,.25), new(.75,.25), new(.75,.75), new(.25,.75)];
        ImagePoint[] repaint = [new(3d/7,3d/7), new(4d/7,3d/7), new(4d/7,4d/7), new(3d/7,4d/7)];
        var mixed = new ImageArea([patch,repaint], ExcludedPolygons: [gap], Strokes:
            [new(patch,false), new(gap,true) { PixelEdges = true }, new(repaint,false)]);
        Verify(mixed, 8, 8, (x,y) =>
            x is >= 1 and <= 6 && y is >= 1 and <= 6 &&
            (x is 1 or 6 || y is 1 or 6 || (x is 3 or 4 && y is 3 or 4)));
        Verify(new ImageArea([patch], ExcludedPolygons: [gap]), 8, 8,
            (x,y) => x is >= 1 and <= 6 && y is >= 1 and <= 6 && (x is 1 or 6 || y is 1 or 6));

        // ImageHost/reference.py make_mask, hand-drawn concave polygon, 13 x 10.
        ImagePoint[] outline = [new(1d/12,6d/9), new(11d/12,1d/9), new(8d/12,5d/9), new(9d/12,8d/9), new(4d/12,7d/9)];
        string[] local = [".............", "...........#.", ".........##..", ".......###...", ".....#####...",
                          "...######....", ".########....", "....######...", ".........#...", "............."];
        Verify(new ImageArea([outline]), 13, 10, (x,y) => local[y][x] == '#');
    }

    private static void Verify(ImageArea area, int width, int height, Func<int,int,bool> canChange)
    {
        var (upload, proof) = ImageProtectedEdit.Masks(area, width, height);
        for (int i = 0; i < width*height; i++)
        {
            bool edit = canChange(i % width, i / width);
            if (upload[i*4+3] != (edit ? 0 : 255) || proof[i*4] != (edit ? 255 : 0))
                throw new Exception($"Image repair has the wrong write boundary at ({i % width},{i / width}).");
        }
    }
}
