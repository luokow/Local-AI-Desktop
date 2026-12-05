"""Compare the rendered brand to a reference image on the actual sidebar color.

Do not use an exact screenshot hash. Display scaling and filtering vary, while an
old mountain, an empty icon, or a distorted user image should always fail.
"""
from PIL import Image, ImageChops, ImageOps, ImageStat


def compare(screen, asset, box, scale):
    """Allow one pixel of layout rounding. Report color error AND changed area."""
    left, top, w, h = (round(box[k] * scale) for k in ('x','y','w','h'))
    if w < 16 or h < 16 or left < 2 or top < 2 or left+w>=screen.width or top+h>=screen.height:
        raise ValueError('Brand region missing, too small or clipped')
    screen = screen.convert('RGB')
    bg = screen.getpixel((left-2, top+h//2))
    ref = Image.new('RGB', (w,h), bg)
    source = ImageOps.contain(asset.convert('RGBA'), (w,h), Image.Resampling.BILINEAR)
    ref.paste(source, ((w-source.width)//2,(h-source.height)//2), source)
    blank = Image.new('RGB', ref.size, bg)
    reference_contrast = sum(ImageStat.Stat(ImageChops.difference(ref,blank)).mean)/3
    if reference_contrast < 5:
        raise ValueError('Brand reference blank or indistinguishable from sidebar')
    candidates = []
    for dx in (-1,0,1):
        for dy in (-1,0,1):
            x,y = left+dx,top+dy
            actual = screen.crop((x,y,x+w,y+h))
            diff = ImageChops.difference(ref,actual)
            error = sum(ImageStat.Stat(diff).mean)/3
            r,g,b = diff.split()
            histogram = ImageChops.lighter(r,ImageChops.lighter(g,b)).histogram()
            fraction = sum(histogram[49:])/(w*h)
            candidates.append((error,fraction))
    error, fraction = min(candidates)
    # Account for the thin strokes of a dark icon on a dark background.
    # An entirely blank crop scores 100% of reference_contrast.
    matched = error <= min(14, reference_contrast*.45) and fraction < .16
    return dict(matched=matched, meanError=round(error,3),
                changedFraction=round(fraction,4), contrast=round(reference_contrast,2))
