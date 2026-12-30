namespace QwenLocalChat.Core;

public sealed record ImageProof(ImageBox? Focus, int Protected, int InsideChanged, int OutsideChanged)
{
    // Compare the saved, full-resolution pixels. A model receipt alone cannot
    // tell us which part of the user's actual picture should be enlarged.
    public static ImageProof Inspect(byte[] before, byte[] after, byte[] mask, int width, int height)
    {
        if (width < 1 || height < 1 || (long)width*height > 16_777_216 ||
            before.Length != width*height*4 || after.Length != before.Length || mask.Length != before.Length)
            throw new InvalidDataException("对照图尺寸不一致。");
        int left = width, top = height, right = -1, bottom = -1, protectedCount = 0, inside = 0, outside = 0;
        for (int i = 0; i < before.Length; i += 4)
        {
            if (mask[i] is not (0 or 255) || mask[i+1] != mask[i] || mask[i+2] != mask[i] || mask[i+3] != 255)
                throw new InvalidDataException("选区不是黑白原件。");
            bool keep = mask[i] == 0;
            if (keep) protectedCount++;
            if (before.AsSpan(i,4).SequenceEqual(after.AsSpan(i,4))) continue;
            if (keep) outside++; else inside++;
            int x = i/4%width, y = i/4/width;
            left = Math.Min(left,x);
            right = Math.Max(right,x);
            top = Math.Min(top,y);
            bottom = Math.Max(bottom,y);
        }
        ImageBox? focus = null;
        if (right >= left && bottom >= top)
        {
            double padding = Math.Max(4,Math.Max(right-left,bottom-top)*.16);
            focus = new(Math.Max(0,(left-padding)/width),Math.Max(0,(top-padding)/height),
                Math.Min(1,(right+1+padding)/width),Math.Min(1,(bottom+1+padding)/height));
        }
        return new(focus,protectedCount,inside,outside);
    }
}
