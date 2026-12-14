"""Optional single-line recognition for isolated sprites. No filenames or peer images."""

import re
import unicodedata

import cv2
import numpy as np
from PIL import Image, ImageFilter

from ui_text_layout import bounds, letter_layer, require


def solids(a):
    # Separate neutral lettering from saturated adjacent art. Recheck the
    # extracted strokes separately; a colour mask alone is not evidence of text.
    opaque = a[:, :, 3] > 220
    return (a[:, :, :3].max(2) < 72) & opaque


def inspect_bands(a, visible, detected, reader):
    """Split real transparent gutters only. Never slice through a shadow or ink."""
    from ui_panel_line import read_line

    L, T, R, B = visible
    tile = a[T:B, L:R]
    h, w = tile.shape[:2]
    if min(h, w) < 24 or w < h or (tile[:, :, 3] > 0).mean() > 0.70:
        return None
    active = np.flatnonzero(tile[:, :, 3].any(1))
    bands = np.split(active, np.flatnonzero(np.diff(active) > 3) + 1)
    if not 2 <= len(bands) <= 6:
        return None
    results = []
    for band in bands:
        y, Y = T + int(band[0]), T + int(band[-1]) + 1
        cols = np.flatnonzero(a[y:Y, :, 3].any(0))
        x, X = int(cols[0]), int(cols[-1]) + 1
        if Y - y < 9 or not 1.42 <= (X - x) / (Y - y) <= 23:
            return None
        crop = a[y:Y, x:X]
        # Two mattes plus native colours. An English caption is a protected
        # neighbour, even when the game otherwise contains only Japanese.
        reads = [read_line(crop, reader, shade) for shade in (24, 255, 128)]
        word, score = max(reads, key=lambda pair: pair[1])
        votes = [s for text, s in reads if text == word and s >= 0.87]
        if len(votes) < 2 or not re.fullmatch(
            r"[A-Za-z0-9ぁ-んァ-ヺ一-鿿ー・ .!?'-]{2,36}", word
        ):
            return None
        same_band = [d for d in detected if y <= sum(d["box"][1::2]) / 2 < Y]
        if any(d["confidence"] >= 0.9 and d["text"] != word for d in same_band):
            return None
        results.append(
            {
                "text": word,
                "box": [x, y, X, Y],
                "quad": [[x, y], [X, y], [X, Y], [x, Y]],
                "confidence": score,
                "method": "alpha_band",
                "line_reads": reads,
                "alternates": same_band,
                "reasons": [] if min(votes) >= 0.9 else ["uncertain_read"],
            }
        )
    return results


def inspect_line(a, visible, detected, reader):
    l, t, r, b = visible
    tile = a[t:b, l:r]
    h, w = tile.shape[:2]
    if not (h >= 12 and 1.55 <= w / h <= 18 and np.any(a[:, :, 3] < 100)):
        return None

    # No combining different baselines or treating a menu as a single control.
    if any(
        abs(y + Y - b - t) > h * 0.6 or Y - y < h * 0.35
        for z in detected
        for x, y, X, Y in [z["box"]]
        if z["confidence"] >= 0.8 and re.search("[ぁ-んァ-ヺ一-鿿]", z["text"])
    ):
        return None
    alpha = tile[:, :, 3:] / 255.0
    coverage = float((alpha > 0.86).mean())
    if coverage < 0.045 or not (tile[:, :, 3] > 215).any():
        return None
    foreground = solids(tile)

    def read_variant(rgb, bg, *, tight=False):
        px = max(2, round(0.09 * h))
        py = max(2, round(0.05 * h))
        if tight:
            px = py = 0
        rgb = cv2.copyMakeBorder(
            rgb.astype("uint8"), py, py, px, px, cv2.BORDER_CONSTANT, value=(bg,) * 3
        )
        obs = reader(rgb[:, :, ::-1].copy(), use_det=False, use_cls=False, use_rec=True)
        if not obs.txts:
            return "", 0.0
        word = unicodedata.normalize("NFKC", obs.txts[0]).strip()
        return re.sub(r"^[^\wぁ-んァ-ヺ一-鿿]+", "", word), float(obs.scores[0])

    readings = [
        read_variant(tile[:, :, :3] * alpha + shade * (1 - alpha), shade)
        for shade in (255, 0)
    ]
    if coverage < 0.64:
        # A binary dark mask keeps only the outline on coloured text. Require
        # the original, uncropped colours on another matte and a tight resize.
        readings.append(
            read_variant(tile[:, :, :3] * alpha + 128 * (1 - alpha), 128, tight=True)
        )
    elif foreground.any():
        readings.append(
            read_variant(np.repeat((~foreground)[:, :, None] * 255, 3, 2), 255)
        )
    word = readings[0][0]
    if not re.fullmatch(r"[ぁ-んァ-ヺ一-鿿ー・·]{2,30}", word):
        return None
    if readings[1][0] != word or min(readings[0][1], readings[1][1]) < 0.90:
        return None
    if not 0.34 <= w / (len(word) * h) <= 1.7:
        return None
    reasons = []
    if coverage < 0.64:
        kind = "letter_layer"
        # Disallow arbitrary decoration beside the main body of the line.
        x, y, X, Y = bounds(tile[:, :, 3] > 215)
        if (
            X - x < w * 0.62
            or Y - y < h * 0.43
            or not 0.37 <= (X - x) / ((Y - y) * len(word)) <= 1.55
        ):
            return None
        if readings[2][0] != word:
            reasons.append("conflicting_reads")
        if sorted(score for _, score in readings)[1] < 0.94 or readings[2][1] < 0.90:
            reasons.append("uncertain_read")
    elif (
        coverage > 0.76
        and len(readings) == 3
        and readings[2][0] == word
        and readings[2][1] >= 0.91
    ):
        kind = "contrast_label"
        x, y, X, Y = bounds(foreground)
        if not 0.35 < (X - x) / ((Y - y) * len(word)) < 1.4 or Y - y < h * 0.32:
            return None
    else:
        return None
    return {
        "text": word,
        "box": [l, t, r, b],
        "quad": [[l, t], [r, t], [r, b], [l, b]],
        "method": kind,
        "confidence": min(readings[0][1], readings[1][1]),
        "line_reads": readings,
        "alternates": detected,
        "reasons": reasons,
    }


def render_sprite(a, kind, tr):
    H, W = a.shape[:2]
    rgb = a[:, :, :3]
    alpha = a[:, :, 3]
    if kind == "letter_layer":
        x, y, X, Y = bounds(alpha > 215)
        solid = alpha > 230
        require(solid.any(), "no_ink")
        pixels = rgb[solid]
        shade = pixels.mean(1)
        # Sample a high-contrast face plus an optional rim and coloured halo.
        low, high = np.percentile(shade, [8, 92])
        outline = high - low > 130
        if outline:
            inner = cv2.erode(solid.astype("uint8"), np.ones((5, 5), np.uint8)).astype(
                bool
            )
            inner_luma = rgb[inner].mean() if inner.any() else shade.mean()
            light = inner_luma > shade.mean()
            face = pixels[shade >= high] if light else pixels[shade <= low]
            rim = pixels[shade <= low] if light else pixels[shade >= high]
            face = np.median(face, axis=0)
            rim = np.median(rim, axis=0)
        else:
            require(np.max(np.std(pixels, axis=0)) < 75, "mixed_glyph_colours")
            face = rim = np.median(pixels, axis=0)
        stroke = max(1, round((Y - y) * 0.05)) if outline else 0
        # Detached artwork beside a transparent word must not be discarded.
        # Reject solid, filled graphics and wide gaps between ink groups.
        _count, _labels, stats, _ = cv2.connectedComponentsWithStats(
            solid.astype("uint8")
        )
        for sx, sy, sw, sh, area in stats[1:]:
            require(
                not (
                    sh > 0.40 * (Y - y)
                    and sw > 0.30 * (Y - y)
                    and area > 0.80 * sw * sh
                ),
                "graphic_intersection",
            )
        cols = np.flatnonzero(solid.any(axis=0))
        require(
            len(cols) > 1 and np.diff(cols).max() < 0.55 * (Y - y),
            "graphic_intersection",
        )
        clean = Image.new("RGBA", (W, H))
    else:
        ink = solids(a)
        x, y, X, Y = bounds(ink)
        require(min(x, y, W - X, H - Y) >= 2, "touches_edge")
        # The icon, frame and alpha are immutable. Erase only a small bounded
        # neighbourhood that can be verified as a single bright surface.
        region = np.zeros_like(ink)
        region[y - 2 : Y + 2, x - 2 : X + 2] = True
        require(np.all(alpha[region] == 255), "alpha_in_text")
        require(
            np.percentile(np.ptp(rgb[region], axis=1), 99) < 22, "graphic_intersection"
        )
        face = np.median(rgb[ink], axis=0)
        rim = face
        dark = (rgb.max(2) < 195) & region
        m = (
            cv2.dilate(dark.astype("uint8"), np.ones((5, 5), np.uint8)).astype(bool)
            & region
        )
        context = region & ~m
        require(
            context.sum() >= 0.05 * region.sum()
            and np.percentile(rgb[context], 5) > 197,
            "irregular_background",
        )
        repaired = cv2.inpaint(
            rgb.copy(), m.astype("uint8") * 255, 3, cv2.INPAINT_TELEA
        )
        base = a.copy()
        base[m, :3] = repaired[m]
        clean = Image.fromarray(base)
        stroke = max(0, round((Y - y) * 0.038))

    def color(val):
        return tuple(np.round(val).astype(int).tolist()) + (255,)

    glyph = letter_layer(tr, X - x, Y - y, False, color(face), color(rim), stroke)
    u, v = round((x + X - glyph.width) / 2), round((y + Y - glyph.height) / 2)
    if kind == "letter_layer":
        haze = (alpha > 30) & (alpha < 190)
        if haze.sum() > 0.04 * alpha.size:
            tint = tuple(np.median(rgb[haze], axis=0).astype(int).tolist())
            glow = Image.new("RGBA", clean.size, tint + (0,))
            mask = Image.new("L", clean.size)
            mask.paste(glyph.getchannel("A"), (u, v))
            glow.putalpha(
                mask.filter(ImageFilter.GaussianBlur(max(1, (Y - y) * 0.085)))
            )
            clean.alpha_composite(glow)
    clean.alpha_composite(glyph, (u, v))
    out = np.array(clean)
    delta = np.any(out != a, axis=2)
    if kind == "contrast_label":
        require(
            not (delta & ~region).any() and np.array_equal(out[:, :, 3], alpha),
            "protected_pixel",
        )
    require(delta.any(), "empty_change")
    return (
        out,
        delta,
        {
            "mode": kind,
            "ink_box": [x, y, X, Y],
            "draw_box": [u, v, u + glyph.width, v + glyph.height],
            "center_delta": [
                u + (glyph.width - x - X) / 2,
                v + (glyph.height - y - Y) / 2,
            ],
            "vertical": False,
            "alpha_changes": int((alpha != out[:, :, 3]).sum()),
        },
    )
