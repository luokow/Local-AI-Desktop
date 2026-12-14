"""Fit replacement labels to observed ink, preserving unrelated pixels.

An OCR box is a search window, never an erase mask. If the background cannot
be predicted locally, keep the input. RGBA arrays use exclusive right/bottom.
"""

import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = Path(__file__).parent / "vendor/noto-cjk/NotoSansCJKsc-Regular.otf"


class Review(Exception):
    pass


def require(condition, why):
    if not condition:
        raise Review(why)


def bounds(mask):
    y, x = np.where(mask)
    require(len(x), "no_ink")
    return [int(x.min()), int(y.min()), int(x.max() + 1), int(y.max() + 1)]


def plane(a, ring):
    """Recover constant or smoothly shaded opaque panels. Fit only outside the label."""
    h, w = ring.shape
    ys, xs = np.indices((h, w))
    basis = np.stack((np.ones((h, w)), xs / w, ys / h), axis=2)
    keep = ring & (a[:, :, 3] == 255)
    require(keep.sum() >= max(12, 0.65 * ring.sum()), "mixed_opacity")
    cols, count = np.unique(a[keep, :3], axis=0, return_counts=True)
    if count.max() > 0.55 * len(a[keep]):
        return np.broadcast_to(cols[count.argmax()].astype(float), (h, w, 3))
    initial = keep.copy()
    # A line touching a frame can have a border-dominated outer ring. The same
    # flat fill must then be independently present within and outside the box.
    color = cols[count.argmax()]
    if (
        count.max() > 0.25 * keep.sum()
        and np.mean((a[~ring, :3] == color).all(1)) > 0.35
    ):
        return np.broadcast_to(color.astype(float), (h, w, 3))
    for _ in range(4):
        matrix, _, rank, _ = np.linalg.lstsq(basis[keep], a[keep, :3], rcond=None)
        require(rank == 3, "unsampled_background")
        pred = basis @ matrix
        err = np.max(np.abs(a[:, :, :3] - pred), axis=-1)
        keep = initial & (err <= max(3, float(np.percentile(err[initial], 75))))
    require(np.mean(err[initial] <= 6) > 0.83, "irregular_background")
    return pred.clip(0, 255)


def free_components(mask, region):
    """Separate marks crossing the region's edges from self-contained strokes."""
    _, cc, stats, _ = cv2.connectedComponentsWithStats(mask.astype("uint8"))
    crossing = np.unique(cc[~region])
    keep = stats[:, 4] > 0
    keep[crossing] = False
    keep[0] = False
    return keep[cc], mask & ~keep[cc]


def surface_marks(contrast, alpha, region, extent):
    # Remove continuous frame lines before computing connectivity. Otherwise a
    # single anti-aliased pixel can join a character to a wall and leave it behind.
    dark = ((contrast > 18) & (alpha == 255)).astype("uint8")
    size = 2 * round(0.65 * extent) + 1
    rails = (
        cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((size, 1), np.uint8))
        | cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, size), np.uint8))
    ).astype(bool)
    rails &= cv2.dilate(
        (rails & ~region).astype("uint8"), np.ones((size * 2 + 1, 1), np.uint8)
    ).astype(bool) | (
        cv2.dilate(
            (rails & ~region).astype("uint8"), np.ones((1, size * 2 + 1), np.uint8)
        ).astype(bool)
    )
    core, blocked = free_components(
        (dark.astype(bool) & ~rails) | (alpha < 255), region
    )
    blocked |= rails
    if rails.any():
        n, labels, stats, _ = cv2.connectedComponentsWithStats(core.astype("uint8"))
        near = cv2.dilate(rails.astype("uint8"), np.ones((5, 5), np.uint8))
        border = np.bincount(labels[near > 0], minlength=n)
        discard = (border > 0.75 * stats[:, 4]) | (stats[:, 4] < 3)
        discard[0] = False
        core &= ~discard[labels]
    return core, blocked


def letter_layer(text, w, h, vertical, fill, rim, stroke):
    scale = 4
    short = min(w, h)
    base = max(6, short - 2 * stroke)
    lines = list(text) if vertical else [text]
    for size in range(base + 2, max(6, round(0.7 * base)) - 1, -1):
        font = ImageFont.truetype(str(FONT), size * scale)
        pad = (stroke + 2) * scale
        pieces = []
        for word in lines:
            x, y, X, Y = font.getbbox(word)
            tmp = Image.new("RGBA", (X - x + 2 * pad, Y - y + 2 * pad))
            d = ImageDraw.Draw(tmp)
            d.text(
                (pad - x, pad - y),
                word,
                font=font,
                fill=fill,
                stroke_width=stroke * scale,
                stroke_fill=rim,
            )
            require(tmp.getbbox(), "missing_glyph")
            pieces.append(tmp.crop(tmp.getbbox()))
        gap = max(1, round(0.08 * size * scale))
        tw = max(im.width for im in pieces)
        th = sum(im.height for im in pieces) + gap * (len(pieces) - 1)
        if tw > 1.16 * w * scale or th > 1.1 * h * scale:
            continue
        tile = Image.new("RGBA", (tw, th))
        y = 0
        for piece in pieces:
            tile.paste(piece, ((tw - piece.width) // 2, y))
            y += piece.height + gap
        shape = (min(w, round(tw / scale)), min(h, round(th / scale)))
        return tile.resize(shape, Image.Resampling.LANCZOS)
    raise Review("insufficient_space")


def local_render(a, box, source, target):
    x, y, X, Y = box
    h, w = a.shape[:2]
    region = np.zeros((h, w), bool)
    region[y:Y, x:X] = True
    alpha = a[:, :, 3]
    ring = ~region
    height = min(X - x, Y - y)
    require(height >= 7, "tiny_text")
    # When the box reaches the edge, the pixels beyond the canvas are unknown.
    # Only an isolated alpha layer may safely extend right to a canvas edge.
    is_layer = (alpha[region] == 0).mean() > 0.20 and (
        not ring.any() or (alpha[ring] == 0).mean() > 0.65
    )
    if is_layer:
        ink, blocked = free_components(alpha > 0, region)
        require(not np.any(blocked & region), "attached_alpha")
        core = ink & (alpha > 96)
        clean = a.copy()
        clean[ink] = 0
        contrast = alpha.astype(float)
        mode = "isolated_alpha"
    else:
        require(x > 0 and y > 0 and X < w and Y < h, "touches_edge")
        bg = plane(a, ring)
        contrast = np.max(abs(a[:, :, :3] - bg), axis=2)
        core, blocked = surface_marks(contrast, alpha, region, height)
        require(not (core & (alpha < 255)).any(), "alpha_in_text")
        ink = region & (contrast > 1.5) & ~blocked & (alpha == 255)
        ink &= cv2.dilate(core.astype("uint8"), np.ones((3, 3), np.uint8)).astype(bool)
        clean = a.copy()
        clean[ink, :3] = np.rint(bg[ink]).astype("uint8")
        mode = "surface"
    l, t, R, B = bounds(core)
    bw, bh = R - l, B - t
    require(0.02 <= core.sum() / region.sum() <= 0.86, "implausible_ink")
    require(bh >= 0.35 * (Y - y) and bw >= 0.44 * (X - x), "partial_footprint")
    require(
        abs(l + R - x - X) <= 0.40 * (X - x) and abs(t + B - y - Y) <= 0.40 * (Y - y),
        "off_center_footprint",
    )
    # A nearby line may be a frame or an icon. Never reconstruct a masked part
    # of such a line from an assumed continuation.
    require(not np.any(blocked[t:B, l:R]), "graphic_intersection")
    v = bh > 1.5 * bw and len(source) > 1
    if len(source) > 1:
        require(max(bw, bh) >= 0.4 * len(source) * min(bw, bh), "merged_rows")
    # Mark the common edge colour as a stroke only when the inner face really differs.
    fringe = core & ~cv2.erode(core.astype("uint8"), np.ones((3, 3), np.uint8)).astype(
        bool
    )
    interior = core & ~fringe
    edge = (
        np.median(a[fringe, :3], axis=0)
        if fringe.any()
        else np.median(a[core, :3], axis=0)
    )
    strong = core & (contrast >= np.percentile(contrast[core], 70))
    face = np.median(a[strong, :3], axis=0)
    stroke = 0
    if interior.any():
        deep = np.median(a[interior, :3], axis=0)
        if np.linalg.norm(deep - edge) > 145 and min(bw, bh) >= 12:
            face = deep
            stroke = max(1, round(0.085 * min(bw, bh)))
    if is_layer and stroke == 0:
        require(np.std(a[core, :3], axis=0).max() < 65, "mixed_glyph_colours")
    color = lambda rgb: tuple(np.rint(rgb).astype(int).tolist()) + (255,)
    maxw = bw
    if len(source) == 1 and len(target) == 2 and not v:
        maxw = min(round(bh * 2.1), min(l + R, 2 * w - l - R))
    tile = letter_layer(target, maxw, bh, v, color(face), color(edge), stroke)
    left, top = round((l + R - tile.width) / 2), round((t + B - tile.height) / 2)
    right, bottom = left + tile.width, top + tile.height
    require(0 <= left < right <= w and 0 <= top < bottom <= h, "bounds")
    new = np.zeros_like(ink)
    new[top:bottom, left:right] = np.array(tile.getchannel("A")) > 0
    require(not (new & blocked).any(), "graphic_collision")
    if is_layer:
        require(not (new & ~ink & (alpha > 0)).any(), "neighbour_alpha")
    else:
        require(
            not (new & ~ink & ((contrast > 7) | (alpha != 255))).any(),
            "background_collision",
        )
    im = Image.fromarray(clean)
    im.alpha_composite(tile, (left, top))
    out = np.array(im)
    changed = np.any(out != a, axis=2)
    require(not (changed & ~(new | ink)).any(), "unexpected_change")
    require(not (changed & blocked).any(), "protected_pixel")
    require(changed.any(), "empty_change")
    return (
        out,
        changed,
        {
            "mode": mode,
            "ink_box": [l, t, R, B],
            "draw_box": [left, top, right, bottom],
            "vertical": v,
            "center_delta": [(left + right - l - R) / 2, (top + bottom - t - B) / 2],
            "alpha_changes": int((out[:, :, 3] != alpha).sum()),
        },
    )


def flat_panel(a, box, source, target):
    """Validate a uniform RGBA surface by its *inner* empty border.

    The detector may reach a frame, or even the edge of the texture. Only
    allow a single colour of ink composited on a measured constant fill.
    The alpha channel can be shared with that fill or cover it like paint.
    """
    x, y, X, Y = box
    h, w = a.shape[:2]
    require(min(X - x, Y - y) >= 7 and (X - x) * (Y - y) < 2_000_000, "bad_box")
    colors, freq = np.unique(a[y:Y, x:X].reshape(-1, 4), axis=0, return_counts=True)
    bg = colors[freq.argmax()]
    require(bg[3] > 35 and freq.max() > 0.5 * (X - x) * (Y - y), "no_flat_fill")
    other = (a != bg).any(2)
    inside = np.zeros((h, w), bool)
    inside[y:Y, x:X] = True
    inside[[0, -1], :] = False
    inside[:, [0, -1]] = False
    ink, blocked = free_components(other, inside)
    l, t, R, B = bounds(ink)
    require(
        l > 0
        and t > 0
        and R < w
        and B < h
        and not blocked[t - 1 : B + 1, l - 1 : R + 1].any(),
        "graphic_intersection",
    )
    bw, bh = R - l, B - t
    require(
        min(bw, bh) >= 6 and bw > 0.42 * (X - x) and bh > 0.32 * (Y - y),
        "partial_footprint",
    )
    require(
        abs(l + R - x - X) < 0.38 * (X - x) and abs(t + B - y - Y) < 0.38 * (Y - y),
        "off_center_footprint",
    )
    vertical = bh > 1.5 * bw and len(source) > 1
    require(0.38 <= max(bw, bh) / (min(bw, bh) * len(source)) <= 1.75, "merged_rows")

    # In premultiplied RGBA, all anti-aliased pixels must lie on the
    # segment from the background to the foreground. A coloured icon, an
    # extra stroke, or another alpha distribution violates that condition.
    def premul(px):
        f = px.astype(float)
        f[..., :3] *= f[..., 3:4] / 255
        return f

    raw = a[ink]
    offsets = premul(raw) - premul(bg)
    radii = np.linalg.norm(offsets, axis=1)
    face = np.median(raw[radii >= np.percentile(radii, 95)], axis=0)
    axis = premul(face) - premul(bg)
    require(np.linalg.norm(axis) > 24 and face[3] >= bg[3], "no_ink")
    along = offsets @ axis / (axis @ axis)
    residual = offsets - np.outer(along, axis)
    require(
        abs(residual).max() < 5 and along.min() > -0.03 and along.max() < 1.1,
        "mixed_glyph_colours",
    )
    require(np.count_nonzero(along > 0.5) > 0.03 * bw * bh, "no_ink")
    fixed = bool(np.all(raw[:, 3] == bg[3]))
    require(fixed or face[3] >= 250, "mixed_opacity")
    color = tuple(np.round(face[:3]).astype(int).tolist()) + (255,)
    glyph = letter_layer(target, bw, bh, vertical, color, color, 0)
    # Resolve half pixels consistently across differently cropped button states.
    # Banker's rounding depends on whether the local crop starts on an odd pixel.
    u = (l + R - glyph.width + 1) // 2
    v = (t + B - glyph.height + 1) // 2
    U, V = u + glyph.width, v + glyph.height
    clean = a.copy()
    clean[ink] = bg
    canvas = Image.fromarray(clean)
    if fixed:
        canvas.paste(color[:3] + (int(bg[3]),), (u, v, U, V), glyph.getchannel("A"))
    else:
        canvas.alpha_composite(glyph, (u, v))
    out = np.array(canvas)
    delta = (out != a).any(2)
    require(
        delta.any() and not (delta & blocked).any() and not (delta & ~inside).any(),
        "protected_pixel",
    )
    return (
        out,
        delta,
        {
            "mode": "flat_panel",
            "ink_box": [l, t, R, B],
            "draw_box": [u, v, U, V],
            "center_delta": [(u + U - l - R) / 2, (v + V - t - B) / 2],
            "vertical": vertical,
            "alpha_changes": int((out[:, :, 3] != a[:, :, 3]).sum()),
        },
    )


def column_gradient_label(a, box, source, target):
    """Replace one neutral label over a transparent black horizontal gradient.

    This is intentionally narrower than ``local_render``.  It accepts a
    measured per-column alpha field only when the label is self-contained and
    every non-label pixel is near black.  That leaves neighbouring labels and
    decoration untouched instead of trying to infer a general image fill.
    """
    x, y, X, Y = box
    h, w = a.shape[:2]
    require(0 < x < X < w and 0 < y < Y < h, "touches_edge")
    require(min(X - x, Y - y) >= 8, "tiny_text")
    # Restrict reconstruction to the OCR row. A second line just outside this
    # band is evidence to preserve, never a background sample.
    region = np.zeros((h, w), bool)
    region[y:Y, x:X] = True
    rgb = a[:, :, :3].astype(float)
    alpha = a[:, :, 3].astype(float)
    premul = rgb * alpha[:, :, None] / 255
    # Neighbouring captions can touch the outside of a loose OCR box. Require
    # at least two measured, uninterrupted black rows above and below the ink.
    base_alpha = np.full(w, np.nan)
    sampling = []
    for window in (range(max(0, y - 3), y + 1), range(Y - 1, min(h, Y + 3))):
        valid = [i for i in window if premul[i, x:X].max() <= 1.5]
        require(len(valid) >= 2, "unsampled_background")
        sampling.extend(valid)
    samples = alpha[sampling, x:X]
    require(np.ptp(samples, axis=0).max() <= 12, "irregular_background")
    base_alpha[x:X] = np.median(samples, axis=0)
    require(25 < base_alpha[x:X].min() and base_alpha[x:X].max() < 250, "mixed_opacity")
    require(np.abs(np.diff(base_alpha[x:X])).max() <= 12, "irregular_background")
    require(np.ptp(premul[region], axis=1).max() < 42, "graphic_intersection")
    # Keep low-brightness anti-aliasing too. The threshold is on premultiplied
    # energy relative to measured black background, not a white-pixel test.
    light = region & (np.max(premul, axis=2) > 0)
    core, blocked = free_components(light, region)
    require(core.any(), "no_ink")
    l, t, R, B = bounds(core)
    bw, bh = R - l, B - t
    require(
        l > x and R < X and t > y and B < Y,
        "partial_footprint",
    )
    require(
        0.03 <= core.sum() / region.sum() <= 0.56
        and bw >= 0.35 * (X - x)
        and bh >= 0.30 * (Y - y),
        "implausible_ink",
    )
    require(
        abs(l + R - x - X) <= 0.45 * (X - x) and abs(t + B - y - Y) <= 0.42 * (Y - y),
        "off_center_footprint",
    )
    # The small band must otherwise be the measured black gradient. This
    # catches icons, vertical ornaments and coloured texture before any erase.
    background_error = (alpha[y:Y, x:X] - base_alpha[None, x:X])[~core[y:Y, x:X]]
    require(abs(background_error).max(initial=0) <= 12, "irregular_background")
    require(0.42 < bw / (max(1, len(source)) * bh) < 1.95, "merged_rows")
    strength = np.max(premul, axis=2)
    face = np.median(
        a[core & (strength >= np.percentile(strength[core], 70)), :3], axis=0
    )
    require(face.max() >= 105 and face.max() - face.min() <= 42, "mixed_glyph_colours")
    glyph = letter_layer(
        target,
        bw,
        bh,
        False,
        tuple(np.rint(face).astype(int).tolist()) + (255,),
        tuple(np.rint(face).astype(int).tolist()) + (255,),
        0,
    )
    left, top = (l + R - glyph.width + 1) // 2, (t + B - glyph.height + 1) // 2
    right, bottom = left + glyph.width, top + glyph.height
    require(l <= left < right <= R and t <= top < bottom <= B, "bounds")
    new = np.zeros((h, w), bool)
    new[top:bottom, left:right] = np.array(glyph.getchannel("A")) > 0
    require(not (new & blocked).any(), "graphic_collision")
    clean = a.copy()
    for col in range(l, R):
        clean[core[:, col], col, :3] = 0
        clean[core[:, col], col, 3] = round(base_alpha[col])
    image = Image.fromarray(clean)
    image.alpha_composite(glyph, (left, top))
    out = np.array(image)
    changed = np.any(out != a, axis=2)
    require(not (changed & ~(core | new)).any(), "unexpected_change")
    require(changed.any(), "empty_change")
    return (
        out,
        changed,
        {
            "mode": "column_gradient_alpha",
            "ink_box": [l, t, R, B],
            "draw_box": [left, top, right, bottom],
            "vertical": False,
            "center_delta": [(left + right - l - R) / 2, (top + bottom - t - B) / 2],
            "alpha_changes": int((out[:, :, 3] != a[:, :, 3]).sum()),
        },
    )


def compose(a, rows):
    out = a.copy()
    results = []
    used = np.zeros(a.shape[:2], bool)
    H, W = a.shape[:2]
    for row in rows:
        src = row["text"]
        tr = row.get("target", "")
        rec = {**row, "status": "review", "reasons": list(row.get("reasons", []))}
        results.append(rec)
        if rec["reasons"]:
            continue
        if src == tr:
            rec["status"] = "same_text"
            continue
        try:
            require(
                re.fullmatch(r"[一-鿿0-9 ·・，、！？，（）…ー\-]{1,48}", tr)
                and tr.strip(),
                "unsuitable_target",
            )
            x, y, X, Y = map(int, row["box"])
            require(0 <= x < X <= W and 0 <= y < Y <= H, "bad_box")
            pad = max(3, round(min(X - x, Y - y) * 0.4))
            u, v, U, V = (
                max(0, x - pad),
                max(0, y - pad),
                min(W, X + pad),
                min(H, Y + pad),
            )
            if row.get("method") == "alpha_band":
                from ui_sprite_line import render_sprite

                u, v, U, V = x, y, X, Y
                pixels, delta, meta = render_sprite(a[y:Y, x:X], "letter_layer", tr)
            elif row.get("method") == "row_fill" and len(rows) == 1:
                from ui_panel_line import render_panel

                u, v, U, V = row["panel"]
                pixels, delta, meta = render_panel(
                    a[v:V, u:U], [x - u, y - v, X - u, Y - v], tr
                )
            elif (
                row.get("method") in ("letter_layer", "contrast_label")
                and len(rows) == 1
            ):
                from ui_sprite_line import render_sprite

                u, v, U, V = x, y, X, Y
                try:
                    pixels, delta, meta = render_sprite(a[y:Y, x:X], row["method"], tr)
                except Review as error:
                    # A full-line reading is evidence of text, not evidence of
                    # its polarity. Dark fill can be mistaken for a dark face.
                    # Try the independently validated one-colour panel model.
                    if row["method"] != "contrast_label" or str(error) not in (
                        "touches_edge",
                        "no_ink",
                    ):
                        raise
                    pixels, delta, meta = flat_panel(
                        a[y:Y, x:X], [0, 0, X - x, Y - y], src, tr
                    )
            else:
                patch = a[v:V, u:U]
                search = [x - u, y - v, X - u, Y - v]
                try:
                    pixels, delta, meta = local_render(patch, search, src, tr)
                except Review as error:
                    try:
                        if str(error) not in (
                            "mixed_opacity",
                            "touches_edge",
                            "alpha_in_text",
                        ):
                            raise
                        pixels, delta, meta = flat_panel(patch, search, src, tr)
                    except Review as fallback:
                        if len(rows) < 2 or str(fallback) not in (
                            "mixed_opacity",
                            "alpha_in_text",
                            "no_flat_fill",
                            "mixed_glyph_colours",
                            "graphic_intersection",
                        ):
                            raise
                        pixels, delta, meta = column_gradient_label(
                            patch, search, src, tr
                        )
            if row.get("method") == "detected_label":
                # A whole-button reading must never expand an edit into
                # surrounding ornament, even if a local renderer finds ink there.
                require(
                    delta.sum() == delta[y - v : Y - v, x - u : X - u].sum(),
                    "graphic_intersection",
                )
            require(not (delta & used[v:V, u:U]).any(), "overlapping_labels")
            for other in rows:
                if other is row:
                    continue
                i, j, I, J = other["box"]
                if i < U and j < V and I > u and J > v:
                    require(
                        not delta[max(0, j - v) : J - v, max(0, i - u) : I - u].any(),
                        "neighbour_label",
                    )
            out[v:V, u:U][delta] = pixels[delta]
            used[v:V, u:U] |= delta
            for field in ("ink_box", "draw_box"):
                meta[field] = [
                    int(z + offset) for z, offset in zip(meta[field], (u, v, u, v))
                ]
            rec.update(**meta, status="draft", changed=int(delta.sum()))
        except Review as ex:
            rec["reasons"].append(str(ex))
    return out, results
