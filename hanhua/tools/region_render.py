"""Run inside the existing manga-image-translator environment. No detector or translator."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

from PIL import Image, ImageColor

from image_regions import overlaps, style_values, valid_box


class LayoutError(ValueError):
    pass


def _font(name):
    if name == "yahei":
        path = Path.cwd() / "fonts/msyh.ttc"
    else:
        file = {"song": "simsun.ttc", "hei": "simhei.ttf", "kai": "simkai.ttf"}[name]
        path = Path(os.environ["WINDIR"]) / "Fonts" / file
    if not path.is_file():
        raise LayoutError("本机找不到所选字体，请换用微软雅黑。")
    return path


def _place(room, alignment):
    return {"left": 0, "center": room//2, "right": room}[alignment]


def _layout(tx, text, w, h, style):
    import numpy as np
    if not text.strip() or len(text) > 1000 or "\x00" in text:
        raise LayoutError("请将长段分成多个框，逐一确认译文。")
    tx.set_font(str(_font(style["font"])))
    # MIT caches by (character, size, direction). It does not include the chosen font.
    if hasattr(tx.get_char_glyph, "cache_clear"):
        tx.get_char_glyph.cache_clear()
    if any(not any(face.get_char_index(ord(ch)) for face in tx.FONT_SELECTION)
           for ch in text if not ch.isspace()):
        raise LayoutError("有字符在本机字体中找不到，请检查译文。")
    fg, bg = (ImageColor.getrgb(style[k]) for k in ("ink", "outline"))
    align = style["align"]
    vertical = style["direction"] == "vertical" or (style["direction"] == "auto" and h > w)
    lines = text.strip().splitlines()

    def glyphs(size):
        if vertical:
            return tx.put_text_vertical(size, text, h, align, fg, bg, 0)
        # Explicit user line breaks take precedence over the automatic line wrapper.
        parts = []
        for line in lines:
            if line.strip():
                part = tx.put_text_horizontal(size, line.strip(), w, max(1, h//len(lines)), align,
                                              False, fg, bg, "CHS", False, 0)
                if part is None or not part.size:
                    return None
            else:
                part = np.zeros((size, 1, 4), dtype=np.uint8)
            parts.append(part)
        if len(parts) == 1:
            return parts[0]
        gap = max(1, size//10)
        width = max(p.shape[1] for p in parts)
        height = sum(p.shape[0] for p in parts) + gap * (len(parts)-1)
        if width > w or height > h:
            return None
        block = np.zeros((height, width, 4), dtype=np.uint8)
        top = 0
        for part in parts:
            left = _place(width-part.shape[1], align)
            block[top:top+part.shape[0], left:left+part.shape[1]] = part
            top += part.shape[0]+gap
        return block

    size = style["size"]
    # Never silently shrink an explicitly requested size, stretch glyphs or clip an oversized label.
    low, high = (size, size) if size else (8, min(256, (w if vertical else h)*4//5))
    best = None
    while low <= high:
        px = (low+high)//2
        layer = glyphs(px)
        if (layer is not None and layer.size and layer.shape[0] <= h and layer.shape[1] <= w
                and layer[:, :, 3].any()):
            best = (layer, px)
            low = px+1
        else:
            high = px-1
    if not best:
        raise LayoutError("文字放不下。请减小字号、改用自动字号或扩大范围，成品已保留。")
    layer, px = best
    dx = _place(w-layer.shape[1], "center" if vertical else align)
    dy = _place(h-layer.shape[0], align if vertical else "center")
    return layer, dx, dy, px, "vertical" if vertical else "horizontal"


def _colors(rgb, style):
    import cv2
    import numpy as np
    automatic = style["mask"] == "light" or (
        style["mask"] != "dark" and np.median(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)) < 150)
    def opposite(value):
        r, g, b = ImageColor.getrgb(value)
        return "#171717" if .299*r+.587*g+.114*b > 145 else "#ffffff"
    ink, outline = style["ink"], style["outline"]
    if ink == "auto":
        ink = opposite(outline) if outline != "auto" else "#ffffff" if automatic else "#161616"
    if outline == "auto":
        outline = opposite(ink)
    return {**style, "ink": ink, "outline": outline}


def _ink_mask(rgb, method):
    """Find bright or dark strokes with a local contrast edge. Never erase the box by default."""
    import cv2
    import numpy as np
    if method == "box":
        return np.full(rgb.shape[:2], 255, dtype=np.uint8)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    radius = max(2, min(6, round(min(gray.shape)/15)))
    # Compare the stroke with its immediate neighbourhood, not a single page-wide threshold.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
    light = (gray >= 180) & (gray-cv2.erode(gray, kernel) >= 64)
    dark = (gray <= 92) & (cv2.dilate(gray, kernel)-gray >= 64)
    use_light = method == "light" or (method == "auto" and np.median(gray) < 150)
    seed = light if use_light else dark
    if method == "auto" and not seed.any():
        seed = dark if use_light else light
    if not seed.any():
        raise LayoutError("未找到清晰字迹。请核对范围、改选深浅字或明确选用整框擦除。")
    # Include anti-aliasing and the old stroke outline.
    return cv2.dilate(seed.astype(np.uint8)*255, kernel)


async def _render(data, folder):
    import numpy as np
    sys.path.insert(0, str(Path.cwd()))
    from manga_translator.config import Inpainter, InpainterConfig
    from manga_translator.inpainting import dispatch
    from manga_translator.rendering import text_render
    from manga_translator.utils.inference import ModelWrapper
    ModelWrapper._MODEL_DIR = str(Path.cwd()/"models")
    if not (Path.cwd()/"models/inpainting/lama_large_512px.ckpt").is_file():
        raise LayoutError("本机缺少 LaMa 权重。")
    with Image.open(data["base"]) as image:
        if getattr(image, "is_animated", False):
            raise LayoutError("请先选择单帧图片。")
        source = np.array(image.convert("RGBA"))
    height, width = source.shape[:2]
    output = source.copy()
    cfg = InpainterConfig(inpainter="lama_large", inpainting_size=2560, inpainting_precision="bf16")
    matches, boxes, planned = [], [], []
    for row in data["rows"]:
        box = row["box"]
        if not valid_box(box, (width, height)) or any(overlaps(box, other) for other in boxes):
            raise LayoutError("选区重叠或越界。")
        boxes.append(box)
        x, y, right, bottom = box
        w, h = right-x, bottom-y
        if w*h >= width*height:
            raise LayoutError("请缩小选区，给局部擦字留出周围背景。")
        layer = None
        if row["action"] == "translate":
            style = _colors(source[y:bottom, x:right, :3], style_values(row["style"]))
            layer = _layout(text_render, row["translation"], w, h, style)
        elif row["action"] != "clean":
            raise LayoutError("不支持此区域操作。")
        planned.append((row, layer, style if layer is not None else None))

    for row, layer, style in planned:
        x, y, right, bottom = row["box"]
        # Context is available to LaMa, but only the exact mask can leave this worker.
        margin = max(96, min(384, max(right-x, bottom-y)//3))
        l, t = max(0, x-margin), max(0, y-margin)
        area = source[t:bottom+margin, l:right+margin, :3].copy()
        mask = np.zeros(area.shape[:2], dtype=np.uint8)
        ink = _ink_mask(source[y:bottom, x:right, :3], row["style"]["mask"])
        mask[y-t:bottom-t, x-l:right-l] = ink
        clean = await dispatch(Inpainter.lama_large, area, mask, cfg, inpainting_size=2560, device="cuda")
        patch = output[y:bottom, x:right, :3]
        patch[ink != 0] = clean[y-t:bottom-t, x-l:right-l][ink != 0]
        item = {"id": row["id"], "translation": row["translation"], "box": row["box"], "request": row,
                "erased": int(np.count_nonzero(ink))}
        if layer is not None:
            glyph, dx, dy, px, direction = layer
            gh, gw = glyph.shape[:2]
            region = patch[dy:dy+gh, dx:dx+gw]
            alpha = glyph[:, :, 3:4] / 255.
            if np.any((alpha[:, :, 0] > .1) & (source[y+dy:y+dy+gh, x+dx:x+dx+gw, 3] == 0)):
                raise LayoutError("文字会被透明底裁掉，请调整范围或保留原画。")
            region[:] = np.rint(region*(1-alpha)+glyph[:, :, :3]*alpha).astype(np.uint8)
            item.update(font_px=px, direction=direction, text_box=[x+dx, y+dy, x+dx+gw, y+dy+gh],
                        ink=style["ink"], outline=style["outline"])
        if np.array_equal(patch, source[y:bottom, x:right, :3]):
            raise LayoutError("该区域未产生可见变化，请核对选区。")
        matches.append(item)
    dest = folder / "manual.png"
    Image.fromarray(output).save(dest)
    return {"matches": matches, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}


def main(path):
    request = Path(path)
    reply = request.with_name("manual.result.json")
    try:
        result = asyncio.run(_render(json.loads(request.read_text("utf8")), request.parent))
    except LayoutError as exc:
        reply.write_text(json.dumps({"error": str(exc)}), "utf8")
        return 2
    reply.write_text(json.dumps(result, ensure_ascii=False), "utf8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
