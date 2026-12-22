"""Coordinate ordinary vertical Chinese dialogue inside one MIT rendering job."""
from __future__ import annotations

from copy import copy
from math import ceil
import re
from statistics import median

from cjk_wrap import _NO_START, _PREFERRED_AFTER


def _columns(text, count, limit):
    """Balance all columns at once. Never strand a mark at the top of a column."""
    n = len(text)
    if count == 1:
        return text
    paths = {0: (0, [])}
    for left in reversed(range(count)):
        following = {}
        for start, (cost, parts) in paths.items():
            lo = max(start + 2, n - left * limit)
            hi = min(start + limit, n - left * 2)
            for end in range(lo, hi + 1):
                if end < n and (text[end] in _NO_START or text[end - 1] in "「『（【《"):
                    continue
                penalty = (limit - (end - start)) ** 2
                if end < n:
                    if text[end - 1] in _NO_START:
                        penalty -= 5
                    elif text[end - 1] in _PREFERRED_AFTER:
                        penalty -= 2
                    if text[end - 1] in "一二三四五六七八九十" and text[end] in "个只件本天次位岁":
                        penalty += 3
                if end not in following or cost + penalty < following[end][0]:
                    following[end] = cost + penalty, parts + [text[start:end]]
        paths = following
    return "\n".join(paths[n][1]) if n in paths else None


def _body_size(region):
    # A narrow ruby column can become MIT's minimum font for a whole
    # paragraph. Require a majority of wider source columns to override it.
    size = region.font_size
    if size > 0 and not region.angle and len(region.lines) >= 3:
        typical = median(int(line[:, 0].max() - line[:, 0].min()) for line in region.lines)
        if typical > 1.3 * size:
            return round(typical)
    return size


def _body(region):
    text = region.get_translation_for_rendering()
    return (region.direction == "v" and region.target_lang == "CHS" and not region.angle
            and region.alignment == "center" and region.font_size > 0
            and "\n" not in text and "\r" not in text
            and 2 <= len(re.findall(r"[\u3400-\u9fff]", text)) and len(text) <= 100
            and not re.search(r"[a-zA-Z<>.]", text))


def _rect(points):
    pairs = points.reshape(-1, 2)
    return (*map(int, pairs.min(axis=0)), *map(int, pairs.max(axis=0)))


def _clear(img, boxes, index, rect, pad):
    x, y, r, b = rect
    x, y, r, b = x - pad, y - pad, r + pad, b + pad
    if x < 0 or y < 0 or r > img.shape[1] or b > img.shape[0]:
        return False
    for j, (x0, y0, x1, y1) in enumerate(boxes):
        if index != j and x < x1 and r > x0 and y < y1 and b > y0:
            return False
    # Check the inpainted page, including the space between columns and a
    # safety margin. Never extend across a stroke, ruby, or balloon outline.
    return img[y:b, x:r].min() >= 210


def _place(img, boxes, index, rect, pad, shift):
    if _clear(img, boxes, index, rect, pad):
        return rect
    if not shift:
        return
    # A two-glyph source box may touch the top of a much taller bubble.
    # Try small offsets only for severely compressed text. Keep the centre
    # inside the original frame or within one character of its centre.
    x, y, r, b = rect
    step = max(1, shift // 4)
    offsets = range(-4 * step, 4 * step + 1, step)
    moves = sorted((dx*dx + dy*dy, dx, dy) for dx in offsets for dy in offsets
                   if 0 < dx*dx + dy*dy <= shift*shift)
    for _, dx, dy in moves:
        trial = x + dx, y + dy, r + dx, b + dy
        if _clear(img, boxes, index, trial, pad):
            return trial


def _scales(width, height, w, h, margin, cramped):
    inside = min(1., width / w, height / h)
    expanded = min(1., (width + margin) / w, (height + margin) / h)
    yield inside, 0
    if expanded > inside:
        yield expanded, margin
    # Rounded corners can rule out a full-size rectangle even when the
    # centre of the balloon has room for a much more legible setting.
    if cramped:
        for scale in (.9, .8):
            if scale < expanded:
                yield scale, margin


def _fit(renderer, img, boxes, index, region, target):
    x, y, r, b = boxes[index]
    width, height = r - x, b - y
    fg, bg = renderer.fg_bg_compare(*region.get_font_colors())
    draw = renderer.text_render.put_text_vertical
    original = region.get_translation_for_rendering()
    old = draw(region.font_size, original, height, region.alignment, fg, bg, None)
    if old is None or not old.size:
        return
    # MIT stretches the *cropped* ink block to fit the destination. The font
    # size sent to FreeType alone says little about what the reader sees.
    visible = region.font_size * min(width / old.shape[1], height / old.shape[0])
    # Keep modestly larger lettering when the original was larger too,
    # but never allow over-enlargement just because the reply is short.
    ceiling = min(1.12 * target, 1.05 * max(target, region.font_size))
    if .95 * target <= visible <= ceiling:
        return
    words = original.split()
    text = "".join(words)
    # Search only a narrow margin past the original box. Prefer the normal
    # gap, then a tighter gap, before choosing a smaller print size.
    pad = max(2, round(target * .12))
    cramped = visible < .75 * target
    margin = round(target * 1.5) if cramped else target
    best = None
    limit = min(max(1, len(text) // 2), width // target + 2)
    for count in range(1, limit + 1):
        rows = ceil(len(text) / count)
        if rows * target > (height + margin) * 1.3:
            continue
        # An extra slot can preserve a phrase or put punctuation at the
        # end of a column. Only keep a longer variant if it improves a break.
        choices = [_columns(text, count, rows)]
        if (len(words) == count and all(2 <= len(word) <= rows + 1
                                       and word[0] not in _NO_START for word in words)):
            choices.insert(0, "\n".join(words))
        if count > 1 and rows * target <= height + target:
            choices.append(_columns(text, count, rows + 1))
        for lines in dict.fromkeys(choices):
            if not lines:
                continue
            longest = max(map(len, lines.splitlines()))
            breaks = sum(part[-1] not in _NO_START for part in lines.splitlines()[:-1])
            if lines.splitlines() == words:
                breaks = 0
            for gap in ([None, .12] if count > 1 else [None]):
                block = draw(target, lines, longest * target, region.alignment, fg, bg, gap)
                if block is None or not block.size:
                    continue
                h, w = block.shape[:2]
                for scale, extra in _scales(width, height, w, h, margin, cramped):
                    if scale < .8 or scale * target <= min(visible, target - 1):
                        continue
                    sw, sh = round(w * scale), round(h * scale)
                    # At the final height MIT must honour the same column breaks.
                    if sh < target * (longest - 1):
                        continue
                    a, c = (x + r - sw) // 2, (y + b - sh) // 2
                    rect = a, c, a + sw, c + sh
                    score = (round(scale, 2), -breaks, -extra, gap is None, -count)
                    if best is None or score > best[0]:
                        placed = _place(img, boxes, index, rect, pad, target if cramped else 0)
                        if placed:
                            best = score, lines, gap, placed
    if best:
        return best[1:]


def install(renderer):
    """Install in the isolated MIT child only. MIT dispatch owns the render list."""
    resize, paint = renderer.resize_regions_to_font_size, renderer.render

    def coordinate(img, regions, fixed, offset, minimum):
        sizes = [_body_size(reg) for reg in regions]
        points = resize(img, regions, fixed, offset, minimum)
        if fixed is not None or offset or (minimum or 0) > 0 or len(regions) < 2:
            return points
        boxes = [_rect(p) for p in points]
        ordinary = [i for i, reg in enumerate(regions) if sizes[i] > 0 and _body(reg)]
        for i in ordinary:
            # Use the original type size, not the translation length. Avoid
            # mixing large emphasis and small asides into the dialogue median.
            peers = [sizes[j] for j in ordinary
                     if max(sizes[j], sizes[i]) <= 1.16 * min(sizes[j], sizes[i])]
            if len(peers) < 2:
                continue
            target = round(median(peers))
            if minimum == -1 and target < round((img.shape[0] + img.shape[1]) / 200):
                continue
            plan = _fit(renderer, img, boxes, i, regions[i], target)
            if not plan:
                continue
            lines, gap, boxes[i] = plan
            x, y, r, b = boxes[i]
            points[i] = points[i].copy()
            points[i][0] = [(x, y), (r, y), (r, b), (x, b)]
            # Render hints live on a private copy, never in the translation,
            # review receipt, sidecar, or the caller's original TextBlocks.
            reg = regions[i] = copy(regions[i])
            reg.translation = lines
            reg.font_size = target
            reg._dialogue_spacing = gap
        return points

    def render(img, region, dst_points, hyphenate, line_spacing, disable_font_border):
        gap = line_spacing or getattr(region, "_dialogue_spacing", None)
        return paint(img, region, dst_points, hyphenate, gap, disable_font_border)

    renderer.resize_regions_to_font_size = coordinate
    renderer.render = render
