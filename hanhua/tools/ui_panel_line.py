"""Read a short control independently of text detection and its outer frame."""

import re
import unicodedata

import cv2
import numpy as np
from PIL import Image

from ui_text_layout import bounds, letter_layer, require


def _background(tile):
    # Estimate each scan line separately, covering solid and shaded buttons.
    # Exact modal colours are deliberate. Textured backgrounds do not qualify.
    h, w = tile.shape[:2]
    colors = np.ascontiguousarray(tile).view(np.uint32).reshape(h, w)
    common = []
    for scanline in colors:
        values, counts = np.unique(scanline, return_counts=True)
        common.append(values[counts.argmax()])
    return np.asarray(common, dtype=np.uint32).view("uint8").reshape(h, 1, 4)


def _groups(tile):
    h, w = tile.shape[:2]
    bg = _background(tile)
    diff = np.any(tile != bg, axis=2)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(diff.astype("uint8"))
    active = np.zeros(n, bool)
    for i, (x, y, dx, dy, count) in enumerate(stats[1:], 1):
        if min(x, y, w - x - dx, h - y - dy) >= 2 and dy < 0.79 * h and dx < 0.9 * w:
            active[i] = True
    candidate = active[labels]
    cols = np.flatnonzero(candidate.any(0))
    if not len(cols):
        return
    for group in np.split(
        cols, np.flatnonzero(np.diff(cols) > max(4, round(h * 0.16))) + 1
    ):
        l, r = int(group[0]), int(group[-1]) + 1
        _, t, _, b = bounds(candidate[:, l:r])
        height = b - t
        if (
            r - l >= height * 1.35
            and 0.18 * h <= height < 0.8 * h
            and abs(t + b - h) <= 0.38 * h
            and min(l, t, w - r, h - b) >= 2
        ):
            yield [l, t, r, b]


def read_line(tile, reader, shade=255, pad=0):
    alpha = tile[:, :, 3:].astype(np.float32) / 255
    rgb = (tile[:, :, :3] * alpha + shade * (1 - alpha)).astype("uint8")
    if pad:
        rgb = cv2.copyMakeBorder(rgb, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    result = reader(rgb[:, :, ::-1].copy(), use_det=False, use_cls=False, use_rec=True)
    if not result.txts:
        return "", 0.0
    return unicodedata.normalize("NFKC", result.txts[0]).strip(), float(
        result.scores[0]
    )


def inspect_panel(a, visible, hits, reader):
    L, T, R, B = visible
    tile = a[T:B, L:R]
    h, w = tile.shape[:2]
    if not (
        14 <= h <= 260 and 1.6 <= w / h <= 14 and (tile[:, :, 3] > 65).mean() > 0.64
    ):
        return None
    # Never turn a stack of independent labels into one word.
    strong = [
        r
        for r in hits
        if r["confidence"] >= 0.80 and re.search("[ぁ-んァ-ヺ一-鿿]", r["text"])
    ]
    if len(strong) > 1:
        return None
    entire, score = read_line(tile, reader)
    choices = []
    for x, y, X, Y in _groups(tile):
        crop = tile[y - 2 : Y + 2, x - 2 : X + 2]
        word, confidence = read_line(crop, reader)
        if not re.fullmatch(r"[ぁ-んァ-ヺ一-鿿ー・]{2,26}", word):
            continue
        if not 0.48 <= (X - x) / ((Y - y) * len(word)) <= 1.6:
            continue
        if strong and word != strong[0]["text"]:
            continue
        support = max(
            score if entire == word else 0.0, strong[0]["confidence"] if strong else 0.0
        )
        if support < 0.6 or confidence < 0.75:
            continue
        x, y, X, Y = x + L, y + T, X + L, Y + T
        choices.append(
            {
                "text": word,
                "confidence": min(support, confidence),
                "method": "row_fill",
                "box": [x, y, X, Y],
                "quad": [[x, y], [X, y], [X, Y], [x, Y]],
                "line_reads": [[entire, score], [word, confidence]],
                "alternates": hits,
                "panel": list(visible),
                "reasons": []
                if min(confidence, support) >= 0.9
                else ["uncertain_read"],
            }
        )
    return choices[0] if len(choices) == 1 else None


def _ink_model(raw, bg, ink):
    """Fit RGBA paint; accept a shadow only if it repeats the same glyph mask."""
    raw, bg = raw.astype(float), bg.astype(float)
    delta = raw - bg
    radii = np.linalg.norm(delta, axis=1)
    face = raw[radii.argmax()]
    axis = face - bg
    along = (delta * axis).sum(1) / np.maximum(1, (axis * axis).sum(1))
    if (
        abs(delta - along[:, None] * axis).max() < 6
        and along.min() >= -0.03
        and along.max() < 1.1
    ):
        return face, None, (0, 0)

    # Estimate the two endpoints and solve for an unoccluded front mask.
    # The second layer may be brighter than the letters (an embossed button).
    dark = raw[raw[:, :3].mean(1).argmin()]
    light = raw[raw[:, :3].mean(1).argmax()]
    for front, back in ((dark, light), (light, dark)):
        basis = np.stack((front - bg, back - bg), axis=2)
        coeff = (np.linalg.pinv(basis) @ delta[:, :, None])[:, :, 0]
        if coeff.min() < -0.045 or coeff.sum(1).max() > 1.07 or coeff[:, 0].max() < 0.9:
            continue
        mask = np.zeros(ink.shape)
        mask[ink] = coeff[:, 0].clip(0, 1)
        front_values = mask[ink, None]
        for dx in range(-3, 4):
            for dy in range(-3, 4):
                if dx == dy == 0:
                    continue
                shifted = np.roll(mask, (dy, dx), axis=(0, 1))
                if shifted[~ink].max(initial=0) > 0.05:
                    continue
                ref = bg + shifted[ink, None] * (back - bg)
                ref += front_values * (front - ref)
                if np.abs(ref - raw).max() < 8:
                    return front, back, (dx, dy)
    require(False, "mixed_glyph_colours")


def render_panel(a, box, tr):
    x, y, X, Y = box
    bg = _background(a)
    diff = np.any(a != bg, axis=2)
    ring = diff[y - 2 : Y + 2, x - 2 : X + 2].copy()
    ring[2:-2, 2:-2] = False
    require(not ring.any(), "graphic_intersection")
    require((~diff[y:Y]).mean(axis=1).min() > 0.42, "unsampled_background")
    require(bg[y:Y, :, 3].min() > 90, "mixed_opacity")
    require(
        abs(np.diff(bg[y:Y].astype(float), axis=0)).max() < 12, "irregular_background"
    )
    ink = np.zeros_like(diff)
    ink[y:Y, x:X] = diff[y:Y, x:X]
    raw = a[ink]
    background = np.broadcast_to(bg, a.shape)[ink]
    require(len(raw) > 0.025 * (X - x) * (Y - y), "no_ink")
    delta = raw[:, :3].astype(float) - background[:, :3]
    contrast = np.linalg.norm(delta, axis=1)
    require(np.percentile(contrast, 95) > 60, "no_ink")
    face, shadow, (dx, dy) = _ink_model(raw, background, ink[y:Y, x:X])
    white = (255, 255, 255, 255)
    glyph = letter_layer(tr, X - x - abs(dx), Y - y - abs(dy), False, white, white, 0)
    gw, gh = glyph.width + abs(dx), glyph.height + abs(dy)
    u, v = (x + X - gw + 1) // 2, (y + Y - gh + 1) // 2
    U, V = u + gw, v + gh
    clean = a.copy()
    clean[ink] = background
    mask = glyph.getchannel("A")
    im = Image.fromarray(clean)
    if shadow is not None:
        im.paste(
            tuple(shadow.astype(int).tolist()),
            (u + max(dx, 0), v + max(dy, 0), U + min(dx, 0), V + min(dy, 0)),
            mask,
        )
    im.paste(
        tuple(face.astype(int).tolist()),
        (u - min(dx, 0), v - min(dy, 0), U - max(dx, 0), V - max(dy, 0)),
        mask,
    )
    out = np.array(im)
    changed = (out != a).any(2)
    require(
        changed.any() and changed.sum() == changed[y:Y, x:X].sum(), "protected_pixel"
    )
    return (
        out,
        changed,
        {
            "mode": "row_fill" if shadow is None else "offset_shadow",
            "ink_box": box,
            "draw_box": [u, v, U, V],
            "center_delta": [(u + U - x - X) / 2, (v + V - y - Y) / 2],
            "vertical": False,
            "alpha_changes": int((out[:, :, 3] != a[:, :, 3]).sum()),
        },
    )
