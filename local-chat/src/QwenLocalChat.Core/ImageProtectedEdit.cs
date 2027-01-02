namespace QwenLocalChat.Core;

/// <summary>Exact binary write boundary shared by the transport mask and local composition.</summary>
public static class ImageProtectedEdit
{
    public static (byte[] UploadMask, byte[] ProofMask) Masks(ImageArea area, int width, int height)
    {
        var pixels = area.RepairPixels(width, height);
        if (!pixels.Contains(false)) throw new InvalidDataException("选区覆盖整张图，请使用整图重画。");
        var upload = new byte[pixels.Length * 4];
        var proof = new byte[upload.Length];
        for (int p = 0; p < pixels.Length; p++)
        {
            int i = p * 4;
            // OpenAI mask: transparent pixels denote the editable region.
            upload[i+3] = pixels[p] ? (byte)0 : (byte)255;
            proof[i] = proof[i+1] = proof[i+2] = pixels[p] ? (byte)255 : (byte)0;
            proof[i+3] = 255;
        }
        return (upload, proof);
    }

    public static byte[] Compose(byte[] original, byte[] candidate, byte[] proofMask, int width, int height, int feather = 0)
    {
        // This validates lengths and the binary mask before any write.
        _ = ImageProof.Inspect(original, candidate, proofMask, width, height);
        if (feather < 0 || feather > (int)Math.Ceiling(Math.Min(width, height) * .1)) throw new InvalidDataException("羽化范围无效。");
        var final = (byte[])original.Clone();
        int[]? distance = null;
        if (feather > 0)
        {
            int cap = feather + 1;
            distance = new int[width * height];
            for (int p = 0; p < distance.Length; p++) distance[p] = proofMask[p * 4] == 0 ? 0 : cap;
            for (int y = 0; y < height; y++) for (int x = 0; x < width; x++)
            {
                int p = y * width + x;
                if (x > 0) distance[p] = Math.Min(distance[p], distance[p-1]+1);
                if (y > 0) distance[p] = Math.Min(distance[p], distance[p-width]+1);
                if (x > 0 && y > 0) distance[p] = Math.Min(distance[p], distance[p-width-1]+1);
                if (x+1 < width && y > 0) distance[p] = Math.Min(distance[p], distance[p-width+1]+1);
            }
            for (int y = height-1; y >= 0; y--) for (int x = width-1; x >= 0; x--)
            {
                int p = y * width + x;
                if (x+1 < width) distance[p] = Math.Min(distance[p], distance[p+1]+1);
                if (y+1 < height) distance[p] = Math.Min(distance[p], distance[p+width]+1);
                if (x+1 < width && y+1 < height) distance[p] = Math.Min(distance[p], distance[p+width+1]+1);
                if (x > 0 && y+1 < height) distance[p] = Math.Min(distance[p], distance[p+width-1]+1);
            }
        }
        for (int i = 0; i < final.Length; i += 4)
        {
            if (proofMask[i] != 255) continue;
            int weight = distance == null ? 255 : Math.Min(255, distance[i/4] * 255 / (feather + 1));
            for (int channel = 0; channel < 4; channel++)
                final[i+channel] = (byte)((candidate[i+channel]*weight + original[i+channel]*(255-weight)+127)/255);
        }
        if (ImageProof.Inspect(original, final, proofMask, width, height).OutsideChanged != 0)
            throw new InvalidDataException("保护区像素不一致。");
        return final;
    }
}
