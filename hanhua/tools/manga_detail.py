"""Additional local comic evidence. A position is never a transcription or an edit."""
from __future__ import annotations

from contextlib import redirect_stdout
import re
import sys
from types import SimpleNamespace

from PIL import Image, ImageStat

import texture_quality as tq
from vision_ocr import BatchReader


def visible(image):
    """Ignore hidden RGB. Show light or dark transparent lettering against a contrasting matte."""
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    if alpha.getextrema()[0] == 255:
        return rgba.convert("RGB")
    mask = alpha.point(lambda n: 255 if n >= 60 else 0)
    shade = "white"
    if mask.getbbox() and ImageStat.Stat(rgba.convert("L"), mask=mask).mean[0] > 150:
        shade = "black"
    return Image.alpha_composite(Image.new("RGBA", rgba.size, shade), rgba).convert("RGB")


def has_strokes(image):
    """Reject uniform areas and isolated lines/frames before asking a generative reader."""
    if min(image.size) < 8:
        return False
    gray = visible(image).convert("L")
    gray.thumbnail((420, 420))
    low, high = gray.getextrema()
    if high - low < 22:
        return False
    for fraction in (.5, .28, .72):
        threshold = low + (high - low) * fraction
        binary = gray.point(lambda n: 255 if n >= threshold else 0)
        for view in (binary, binary.transpose(Image.Transpose.TRANSPOSE)):
            pixels = view.tobytes()
            count = 0
            for offset in range(0, len(pixels), view.width):
                line = pixels[offset:offset + view.width]
                if line.count(b"\x00\xff") + line.count(b"\xff\x00") >= 6:
                    count += 1
                    if count >= 3:
                        return True
    return False


def reading_order(rows):
    """Only the local comparison needs right-to-left columns. Leave ambiguous layouts untouched."""
    normal = "\n".join(row["text"] for row in rows)
    if len(rows) < 2:
        return normal, False
    boxes = []
    for row in rows:
        x, y, r, b = row["box"]
        if (b-y < 1.45*(r-x) or not tq._CJK.search(row["text"]) or
                re.search(r"[A-Za-z]{2,}", row["text"])):
            return normal, False
        boxes.append((x, y, r, b))
    widths = [r-x for x,y,r,b in boxes]
    if min(widths) < max(widths)*.55:
        return normal, False
    ordered = sorted(rows,key=lambda row:row["box"][0]+row["box"][2],reverse=True)
    for right, left in zip(ordered, ordered[1:]):
        x, y, r, b = right["box"]
        l, t, u, v = left["box"]
        if (u-x > .48*min(r-x,u-l) or min(b,v)-max(y,t) < .5*min(b-y,v-t)
                or x-u > 1.4*max(r-x,u-l)):
            return normal, False
    return "\n".join(row["text"] for row in ordered), True


def _glyph(text, index, normalized):
    chars = [(i, ch) for i, ch in enumerate(text) if tq._norm(ch)]
    # Unicode normalization can combine neighbouring code points. Do not mark the wrong glyph.
    if (len(chars) == len(normalized) and all(len(tq._norm(c)) == 1 for _,c in chars)
            and "".join(tq._norm(c) for _,c in chars) == normalized):
        return list(chars[index])


def compare(standard, comic):
    """A shared character is a reason to compare, never authority to accept a reading."""
    a, b = tq._norm(standard), tq._norm(comic)
    shared = set(tq._CJK.findall(a)) & set(tq._CJK.findall(b))
    supported = (len(shared) >= (1 if len(b) <= 3 else 2)
                 and len(comic) <= 160 and not re.search(r"(.)\1{6,}", b))
    status = ("仅供辨认" if not supported else "字词相符" if a == b else "分歧待核")
    result = dict(standard=standard, comic=comic, status=status, supported=supported)
    if supported and len(a)==len(b) and a!=b:
        differences = [index for index,(x,y) in enumerate(zip(a,b)) if x!=y]
        if len(differences)==1:
            index = differences[0]
            first = _glyph(standard,index,a)
            second = _glyph(comic,index,b)
            if first and second:
                result.update(status="单字分歧",choice=dict(standard=first,comic=second))
    return result


def add_positions(image, rows, detections):
    """Add a small number of unoccupied text areas only. A bubble alone is not text."""
    def score(item):
        try:
            return float(item.get("score") or 0)
        except (TypeError, ValueError):
            return 0.
    covered = [row["box"] for row in rows if tq._box(row.get("box"), image.size)]
    extra = []
    for item in sorted(detections, key=score, reverse=True):
        if item.get("cls") not in ("text_free", "text_bubble") or not .7 <= score(item) <= 1:
            continue
        box = tq._box(item.get("xyxy"), image.size)
        if not box or any(tq.same_area(box, old) for old in covered):
            continue
        if not has_strokes(image.crop(box)):
            continue
        covered.append(box)
        extra.append(dict(box=box, text="", confidence=None, reasons=["comic_position"]))
        if len(extra) >= 12:
            break
    rows.extend(extra)


class ComicPositions:
    """An optional detector shared by the original pages of one scan. Never download a model."""
    def __init__(self):
        self.session = None
        self.checked = False

    def supplement(self, image, rows):
        try:
            import bubble_recall_local as b
            if not self.checked:
                self.checked = True
                path = b.default_model_path()
                if path.is_file() and b._sha256(path) == b.MODEL_SHA256:
                    self.session = b._session(path)
            if self.session is not None:
                add_positions(image, rows, b.detect_image(self.session, visible(image)))
                return True
        except Exception:
            # Missing optional dependencies must not invalidate ordinary OCR results.
            self.checked, self.session = True, None
        return False


class PageReader(BatchReader):
    """The additional bright-stroke pass is reserved for an explicit single-page search."""
    mode = "--page"


def light_positions(image, rows, reader):
    """A thresholded highlight can recover an outline. Do not treat it as complete lettering."""
    if not 250_000 <= image.width*image.height <= 12_000_000:
        return
    import numpy as np
    gray = visible(image).convert("L")
    highlights = gray.point(lambda n: 0 if n>=238 else 255)
    if not .0007 < highlights.histogram()[0]/(image.width*image.height) < .85:
        return
    known = [r["box"] for r in rows if tq._box(r.get("box"), image.size)]
    extra = []
    try:
        results = reader.read(np.asarray(highlights.convert("RGBA")))
    except (RuntimeError, ValueError, OSError):
        return
    for hit in sorted(results, key=lambda r:-float(r.get("confidence") or 0)):
        box = tq._box(hit.get("box"), image.size)
        if not box or any(tq.same_area(box, old) for old in known):
            continue
        x,y,r,b = box
        if min(r-x, b-y)<12 or (r-x)*(b-y)>.12*image.width*image.height:
            continue
        if not has_strokes(highlights.crop(box)):
            continue
        known.append(box)
        extra.append(dict(box=box, text="", confidence=None, reasons=["light_position"]))
        if len(extra)==8:
            break
    rows.extend(extra)


def keep_candidate(hit, existing):
    """Permit tiny edge contacts for review only. Never relax save/erase overlap checks."""
    from image_regions import overlaps
    x, y, r, b = box = hit["box"]
    edges = [row for row in existing if row.get("box") and overlaps(row["box"], box)]
    if not edges:
        return True
    text = tq._norm(hit.get("source") or hit.get("text"))
    try:
        score = float(hit.get("confidence") or 0)
    except (ValueError, TypeError):
        return False
    if (not .93 <= score <= 1 or not tq._CJK.search(text) or len(text) < 2
            or (len(text) <= 3 and hit.get("recheck") != "agrees")
            or hit.get("recheck") == "conflict" or tq._WEAK.intersection(hit.get("reasons", ()))):
        return False
    for row in edges:
        old = tq._norm(row.get("source"))
        l, t, u, v = row["box"]
        area = (min(r, u) - max(x, l)) * (min(b, v) - max(y, t))
        if area >= .15 * min((r-x)*(b-y), (u-l)*(v-t)) or (old and (old in text or text in old)):
            return False
    if "edge_text" not in hit.get("reasons", ()):
        hit["reasons"] = [*hit.get("reasons", ()), "edge_text"]
    return True


class MangaReader(BatchReader):
    """Only an explicit request to reread one selection starts this worker."""
    mode = "--comic"

    def read(self, image, checkpoint):
        checkpoint()
        if image.width * image.height > 4_000_000:
            raise ValueError("请只框一处漫画文字，再复读。")
        if not has_strokes(image):
            raise ValueError("选区里可辨认的笔画太少，请调整选框或手动填写。")
        data = self(SimpleNamespace(checkpoint=checkpoint), visible(image))
        checkpoint()
        if not data or data[0].get("error"):
            self.close()
            raise ValueError("本机漫画识字模型不可用。请使用普通识字或手动填写。")
        return data[0]


class ComicWorker:
    """Runs only in the isolated, offline comic subprocess."""
    def __init__(self):
        self.model = None
        self.alternate = None

    def _second_reading(self, image, result):
        """Extra evidence only. Never upgrade the existing acceptance or character choices."""
        if self.alternate is False or tq._norm(result["standard"]) == tq._norm(result["comic"]):
            return
        try:
            if self.alternate is None:
                from bubble_recall_local import pack_root
                from manga_assist import HAYAI, load_hayai
                self.alternate = load_hayai(pack_root() / "models" / HAYAI)
            guess = self.alternate(image).strip()
            if (0 < len(guess) <= 160 and tq._norm(guess)
                    and tq._norm(guess) not in (tq._norm(result["standard"]), tq._norm(result["comic"]))):
                result["hayai_reading"] = guess
        except Exception:
            self.alternate = False

    def compare_crop(self, image, rows):
        with redirect_stdout(sys.stderr):
            try:
                if self.model is None:
                    import torch
                    from bubble_recall_local import _ocr_engine
                    torch.set_num_threads(3)
                    self.model = _ocr_engine()
                reading = self.model(image)
                text, vertical = reading_order(rows)
                result = dict(compare(text, reading), vertical=vertical)
                self._second_reading(image, result)
                return [result]
            except Exception:
                return [dict(error="unavailable")]
