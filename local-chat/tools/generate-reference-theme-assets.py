from pathlib import Path
import argparse
import math

from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "QwenLocalChat.WinUI" / "Assets"
WIDE = (1536, 1024)
ICON = 256


def rounded_tile(background, draw_content, name):
    image = Image.new("RGBA", (ICON, ICON), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((7, 7, 249, 249), radius=52, fill=background)
    draw_content(image, draw)
    image.save(ASSETS / name)


def folio():
    image = Image.new("RGB", WIDE, "#F6F0E4")
    draw = ImageDraw.Draw(image)
    # Stacked printed pages and a terracotta bookmark. This repeated paper
    # motif is intentionally shared with the small brand mark.
    draw.rounded_rectangle((823, 228, 1359, 807), radius=28, fill="#E7D9C6")
    draw.polygon(((903, 310), (1329, 225), (1377, 668), (951, 752)), fill="#D4C2AA")
    draw.polygon(((870, 361), (1289, 273), (1341, 724), (923, 812)), fill="#FFF9EF")
    draw.polygon(((938, 325), (1316, 246), (1341, 724), (963, 803)), outline="#D5C4AE", width=4)
    draw.rectangle((1173, 244, 1216, 650), fill="#C96B45")
    draw.polygon(((1173, 650), (1194, 690), (1216, 650)), fill="#A94D36")
    for y, end in ((426, 1218), (466, 1267), (506, 1239), (546, 1192)):
        draw.line((979, y, end, y - 59), fill="#36312E", width=10)
    for x, y in ((1020, 706), (1058, 698), (1096, 690)):
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill="#C96B45")
    for y in (850, 876):
        draw.line((873, y, 1339, y), fill="#CDB99F", width=3)
    image.save(ASSETS / "ConversationFolio.png")

    def content(image, draw):
        draw.polygon(((62, 77), (175, 54), (193, 172), (80, 195)), fill="#DECDB7")
        draw.polygon(((53, 95), (168, 70), (187, 188), (72, 213)), fill="#FFF9EF")
        draw.line((85, 127, 160, 111), fill="#36312E", width=8)
        draw.line((91, 151, 166, 135), fill="#36312E", width=8)
        draw.rectangle((136, 68, 153, 164), fill="#C96B45")
        draw.polygon(((136, 164), (144, 179), (153, 164)), fill="#A94D36")
        for x, y in ((87, 184), (107, 180), (127, 176)):
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill="#C96B45")

    rounded_tile("#F7F1E5", content, "BrandFolio.png")


def cinema():
    image = Image.new("RGB", WIDE, "#171717")
    glow = Image.new("RGBA", WIDE, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.polygon(((1110, 414), (1110, 633), (282, 843), (305, 210)), fill=(236, 226, 207, 58))
    glow = glow.filter(ImageFilter.GaussianBlur(28))
    image = Image.alpha_composite(image.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((1140, 329, 1343, 704), radius=14, fill="#252525")
    draw.polygon(((1194, 405), (1322, 371), (1322, 650), (1194, 616)), fill="#E45A4E")
    draw.ellipse((1031, 435, 1156, 560), outline="#9D9D97", width=15)
    draw.ellipse((1060, 463, 1128, 531), outline="#9D9D97", width=10)
    for angle in range(0, 360, 60):
        # A simple six-spoke aperture, intentionally not a studio mark.
        import math
        x = 1094 + int(math.cos(math.radians(angle)) * 38)
        y = 497 + int(math.sin(math.radians(angle)) * 38)
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill="#171717")
    draw.rounded_rectangle((977, 544, 1168, 658), radius=20, fill="#2B2B2B")
    draw.ellipse((955, 570, 1015, 630), fill="#DDD4C4")
    draw.line((1078, 697, 1356, 697), fill="#474747", width=3)
    image.save(ASSETS / "ConversationCinema.png")

    def content(image, draw):
        draw.rounded_rectangle((40, 40, 216, 216), radius=42, fill="#1D1D1D")
        draw.polygon(((65, 155), (189, 91), (189, 165)), fill="#E45A4E")
        draw.ellipse((75, 94, 139, 158), outline="#D7D0C3", width=8)
        draw.ellipse((95, 114, 119, 138), fill="#1D1D1D")
        draw.ellipse((151, 70, 178, 97), fill="#E45A4E")

    rounded_tile("#1D1D1D", content, "BrandCinema.png")


def apricot():
    # The full-size conversation artwork is an approved generated asset, not
    # recreated here. This deterministic companion mark mirrors its palette.
    def content(_, draw):
        draw.rounded_rectangle((36, 36, 220, 220), radius=40, fill="#D8B9D8")
        draw.ellipse((65, 61, 191, 187), fill="#F6EFF7", outline="#4B284E", width=10)
        draw.ellipse((87, 83, 169, 165), fill="#E7D0E5")
        draw.line((127, 102, 127, 158), fill="#4B284E", width=7)
        draw.line((160, 44, 168, 96), fill="#6D3F70", width=5)
        for x, y in ((172, 69), (181, 83), (165, 96), (176, 111)):
            draw.ellipse((x - 8, y - 10, x + 8, y + 10), fill="#A73E70")
        draw.ellipse((176, 57, 194, 75), fill="#F0B467")
        draw.line((75, 195, 181, 195), fill="#8A5B8F", width=5)

    rounded_tile("#F6EFF7", content, "BrandApricot.png")


def tempo():
    # The full-size conversation artwork is an approved generated asset, not
    # recreated here. The mark is deliberately deterministic for repeat builds.
    def content(image, draw):
        # Keep the disc near tile-edge scale: the small sidebar presentation
        # otherwise reduces it to a dark floating dot.
        draw.ellipse((29, 27, 227, 225), fill="#111021", outline="#8F7BD5", width=11)
        draw.ellipse((45, 43, 211, 209), outline="#4B4376", width=6)
        draw.ellipse((73, 71, 183, 181), fill="#F2B35D")
        draw.ellipse((112, 110, 144, 142), fill="#17162C")
        draw.line((153, 191, 214, 162), fill="#D55B9B", width=9)
        draw.line((153, 191, 191, 204), fill="#8F7BD5", width=6)
        draw.rounded_rectangle((197, 150, 220, 166), radius=6, fill="#F2B35D")
        for x, y, height in ((44, 68, 24), (52, 62, 44), (60, 75, 18)):
            draw.rounded_rectangle((x, y, x + 6, y + height), radius=3, fill="#D55B9B")

    rounded_tile("#17162C", content, "BrandTempo.png")


def monotype():
    def arch(draw, center, spring, bottom, radius, stroke, fill):
        def arc(r):
            return [(center + r * math.cos(math.pi * step / 72),
                     spring - r * math.sin(math.pi * step / 72)) for step in range(73)]
        inner = radius - stroke
        outline = [(center - radius, bottom), *reversed(arc(radius)), (center + radius, bottom),
                   (center + inner, bottom), *arc(inner), (center - inner, bottom)]
        draw.polygon(outline, fill=fill)

    image = Image.new("RGB", WIDE, "#FAFAFA")
    draw = ImageDraw.Draw(image)
    draw.polygon([(731, 753), (1113, 752), (1421, 591), (1384, 576), (1125, 674)], fill="#DFDFDF")
    # Repeated arch profiles recede along the same axis as the shadow.
    for depth in range(11, -1, -1):
        shade = 30 + depth * 9
        arch(draw, 893 + depth * 29, 538 - depth * 10, 750 - depth * 11,
             186, 38, (shade, shade, shade))
    image.save(ASSETS / "ConversationMonotype.png")

    def mark(_, draw):
        for depth in range(3, -1, -1):
            shade = 27 + depth * 41
            arch(draw, 114 + depth * 12, 125 - depth * 7, 195 - depth * 7,
                 66, 19, (shade, shade, shade))

    rounded_tile("#F6F6F6", mark, "BrandMonotype.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate reviewed built-in theme artwork and marks.")
    parser.add_argument("--themes", nargs="+", choices=("folio", "cinema", "apricot", "tempo", "monotype"),
                        help="Only regenerate the named themes; omit to regenerate every generated theme.")
    selected = parser.parse_args().themes
    generators = {"folio": folio, "cinema": cinema, "apricot": apricot, "tempo": tempo, "monotype": monotype}
    for theme in selected or generators:
        generators[theme]()
