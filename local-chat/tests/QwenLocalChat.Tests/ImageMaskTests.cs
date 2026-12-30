using QwenLocalChat.Core;

internal static class ImageMaskTests
{
    private static void Check(bool value, string reason)
    {
        if (!value) throw new Exception(reason);
    }

    public static void Run()
    {
        var colors = new byte[10*10*4];
        for (int row=1; row<9; row++)
            for (int col=1; col<9; col++)
                if (row>=7 || col<3) colors[(row*10+col)*4] = 188;
        colors[4*7+40] = 188;
        var assist = new ImageSelectionAssist(10,10,colors);
        var mark = assist.Connected(new(.13,.2));
        Check(mark is { Length:6 } && mark.Any(p => p.X==.3 && p.Y==.7),"marker used a box instead of following the elbow");
        Check(assist.Connected(new(.78,.12))==null && assist.Connected(new(-.3,1))==null,"invented a marker for an isolated point");
        // Each outside column is a separate five-pixel run. A click well inside
        // that column must not jump to the adjoining background.
        var edges = new byte[9*5*4];
        for (int y = 0; y < 5; y++)
            edges[y*9*4] = edges[(y*9+8)*4] = 188;
        var edgeAssist = new ImageSelectionAssist(9,5,edges);
        var left = edgeAssist.Connected(new(.1,.5));
        var right = edgeAssist.Connected(new(.9,.5));
        Check(left is { Length:4 } && left.All(p => p.X <= 1d/9) && left.Any(p => p.X == 0),
            "marker jumped out of the left edge pixel");
        Check(right is { Length:4 } && right.All(p => p.X >= 8d/9) &&
            right.SequenceEqual(edgeAssist.Connected(new(1,1)) ?? []), "marker lost the last column");
        EnclosedPixels();
        var before = new byte[32*32*4];
        var after = before.ToArray();
        var pixels = before.ToArray();
        for (int i = 3; i < pixels.Length; i+=4) pixels[i] = 255;
        var at = (32*10+11)*4;
        Array.Fill(pixels,(byte)255,at,4);
        after[at+2] = 44;
        var diff = ImageProof.Inspect(before,after,pixels,32,32);
        Check(diff is { Protected:1023, InsideChanged:1, OutsideChanged:0, Focus:{ Left:>0, Right:<1 } } &&
            diff.Focus.Left <= 11d/32 && diff.Focus.Right >= 12d/32,"did not focus on actual change");
        after[0] = 77;
        Check(ImageProof.Inspect(before,after,pixels,32,32).OutsideChanged==1,"proof concealed protected change");
        Check(ImageProof.Inspect(before,before,pixels,32,32).Focus==null,"invented change");
        var outer = new[] { new ImagePoint(0.1,0.1), new(0.9,0.1), new(0.9,0.9), new(0.1,0.9) };
        var face = new[] { new ImagePoint(0.4,0.2), new(0.6,0.2), new(0.6,0.4), new(0.4,0.4) };
        Check(new ImageArea([outer],false,[face],.03).IsValid(),"subtractive selection or feather rejected");
        LocalPixels();
        Check(new ImageArea([outer,face],false,[face],.03,[new(outer,false),new(face,true),new(face,false)]).IsValid(),
            "ordered erase/refill strokes rejected");
        Check(new ImageArea([outer]).IsValid(),"legacy polygons/protect data rejected");
        Check(!new ImageArea([outer],Strokes:[new(face,false)]).IsValid(), "inconsistent ordered mask allowed a different write area");
        Check(!new ImageArea([outer],false,[face],.11).IsValid(),"unsafe feather accepted");
        Check(!new ImageArea([new[] { new ImagePoint(-.1,0), new(1,0), new(0,1) }]).IsValid(),"out-of-range point accepted");
        Check(!new ImageArea([],false,null,0).IsValid() && new ImageArea([],false,null,0).IsValid(true),"empty-mode validation changed");
    }

    private static void EnclosedPixels()
    {
        const int width = 97, height = 63;
        var pixels = new byte[width*height*4];
        for (int i = 0; i < pixels.Length; i += 4) pixels[i] = pixels[i+3] = 255;
        void Red(int x,int y)
        {
            int i = (y*width+x)*4;
            pixels[i] = 0;
            pixels[i+2] = 255;
        }
        for (int y = 30; y < 33; y++)
            for (int x = 47; x < 50; x++) Red(x,y);
        var assist = new ImageSelectionAssist(width,height,pixels);
        Check(assist.Connected(new(.1,.2)) == null,
            "the blue contour would also paint the nine unselected red pixels");
        var center = assist.Connected(new(.5,.5));
        Check(center is { Length:4 } && new ImageArea([center]).LocalPixels(width,height).Count(p => p) == 9,
            "a solid selection inside the surrounding color was rejected");
        // A notch touching the border is representable by one contour.
        for (int y = 0; y < 30; y++) Red(48,y);
        var notched = assist.Connected(new(1,1));
        Check(notched != null && new ImageArea([notched]).LocalPixels(width,height)
            .SequenceEqual(Enumerable.Range(0,width*height).Select(i => pixels[i*4] == 255)),
            "an open notch was filled or rejected as an enclosed region");
        Red(93,55);
        Check(assist.Connected(new(1,1)) == null,"a single off-center hole was silently filled");
    }

    private static void LocalPixels()
    {
        // The right and bottom canvas edges include the last pixel. Only the
        // part painted back after erasing may take pixels from the other photo.
        ImagePoint[] box = [new(.25,.2), new(1,.2), new(1,1), new(.25,1)];
        ImagePoint[] hole = [new(.5,.4), new(1,.4), new(1,1), new(.5,1)];
        ImagePoint[] refill = [new(.75,.6), new(1,.6), new(1,1), new(.75,1)];
        var area = new ImageArea([box,refill], ExcludedPolygons:[hole],
            Strokes:[new(box,false),new(hole,true),new(refill,false)]);
        static string Grid(ImageArea a) => new string(a.LocalPixels(8,5).Select(v => v ? '#' : '.').ToArray());
        Check(Grid(area) == "........" + "..######" + "..##...." + "..##..##" + "..##..##",
            "local edit overwrote an erased pixel or lost a later refill");
        Check(Grid(area with { Protect=true }) == "########" + "##......" + "##..####" + "##..##.." + "##..##..",
            "inversion ran before the last edit");
        Check(Grid(area with { Strokes=null }) == "........" + "..######" + "..##...." + "..##...." + "..##....",
            "legacy exclusions were not applied last");
        Check(Grid(new ImageArea([box])) == "........" + "..######" + "..######" + "..######" + "..######",
            "ordinary local rectangle changed");
        try { new ImageArea([box],ExcludedPolygons:[box]).LocalPixels(8,5); throw new Exception("fully erased edit produced a version"); }
        catch (InvalidDataException) { }
    }
}
