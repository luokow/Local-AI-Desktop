namespace QwenLocalChat.Core;

// The marker proposes a connected color region, not an identity or semantic
// judgement. It is deliberately bounded and returns no proposal on ambiguity.
public sealed record ImageSelectionAssist(int Width, int Height, byte[] Bgra)
{
    public ImageMaskStroke? ConnectedStroke(ImagePoint seed, bool subtract) =>
        Connected(seed) is { } polygon ? new ImageMaskStroke(polygon,subtract) { PixelEdges = true } : null;

    public ImagePoint[]? Connected(ImagePoint seed)
    {
        if (Width is < 1 or > 512 || Height is < 1 or > 512 || Bgra.Length != Width*Height*4 ||
            seed is not { X: >= 0 and <= 1, Y: >= 0 and <= 1 }) return null;
        // The contour and pointer both use cell edges. Only the outer edge at
        // exactly one needs to be brought back into the final pixel.
        int sx = Math.Min((int)(seed.X*Width),Width-1), sy = Math.Min((int)(seed.Y*Height),Height-1);
        int origin = sy*Width+sx, at = origin*4;
        var selected = new bool[Width*Height];
        var queue = new Queue<int>();
        queue.Enqueue(origin);
        selected[origin] = true;
        int count = 0, first = origin;
        void Visit(int index)
        {
            if (selected[index]) return;
            int i = index*4;
            if (Math.Abs(Bgra[i]-Bgra[at])+Math.Abs(Bgra[i+1]-Bgra[at+1])+Math.Abs(Bgra[i+2]-Bgra[at+2]) > 54) return;
            selected[index] = true;
            queue.Enqueue(index);
        }
        while (queue.TryDequeue(out int index))
        {
            if (++count > 40_000) return null;
            first = Math.Min(first,index);
            int x = index%Width;
            if (x > 0) Visit(index-1);
            if (x+1 < Width) Visit(index+1);
            if (index >= Width) Visit(index-Width);
            if (index+Width < selected.Length) Visit(index+Width);
        }
        if (count < 4 || count == selected.Length) return null;

        // Walk the exterior boundary clockwise, retaining only turns. A
        // rectangle around the component can also include another subject.
        bool Inside(int x,int y) => x >= 0 && y >= 0 && x < Width && y < Height && selected[y*Width+x];
        bool Edge(int x,int y,int d) => d switch
        {
            0 => Inside(x,y) && !Inside(x,y-1),
            1 => Inside(x-1,y) && !Inside(x,y),
            2 => Inside(x-1,y-1) && !Inside(x-1,y),
            _ => Inside(x,y-1) && !Inside(x-1,y-1)
        };
        int left = first%Width, top = first/Width, cx = left, cy = top, direction = 0, area = 0;
        ImagePoint Point() => new(cx/(double)Width,cy/(double)Height);
        var result = new List<ImagePoint> { Point() };
        for (int i=0; i<4*count; i++)
        {
            cx += direction == 0 ? 1 : direction == 2 ? -1 : 0;
            cy += direction == 1 ? 1 : direction == 3 ? -1 : 0;
            // Sum x * dy on the clockwise grid walk. A single outer contour
            // cannot represent a hole, so reject any extra enclosed pixels.
            area += direction == 1 ? cx : direction == 3 ? -cx : 0;
            if (cx == left && cy == top)
                return area == count && result.Count is >= 3 and <= 4096 ? result.ToArray() : null;
            int next = Edge(cx,cy,(direction+1)%4) ? (direction+1)%4 :
                Edge(cx,cy,direction) ? direction : (direction+3)%4;
            if (next != direction) result.Add(Point());
            direction = next;
        }
        return null;
    }
}
