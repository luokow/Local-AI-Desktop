"""Local, read-only visual checks for game textures and illustrated pages.

A box or an OCR agreement is evidence for the reviewer, never permission to
translate, erase, replace pixels or reuse a choice on another image.
"""
from __future__ import annotations

from collections import Counter
import re
import unicodedata

from PIL import Image, ImageChops

_CJK = re.compile(r"[ぁ-ゖァ-ヺ一-鿿々]")
_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
_TEXT = re.compile(r"[a-zA-Z0-9ぁ-ゖァ-ヺ一-鿿々ー]")
_TRANSPARENT = {"isolated_alpha", "letter_layer", "column_gradient_alpha"}
_WEAK = {"uncertain_read", "conflicting_reads", "partial_footprint", "angle", "numeric"}


def _norm(text):
    return "".join(_TEXT.findall(unicodedata.normalize("NFKC", str(text or ""))))


def _box(value, size):
    if not isinstance(value, (list, tuple)) or len(value) != 4 or not all(type(n) is int for n in value):
        return None
    x, y, xx, yy = value
    return list(value) if 0 <= x < xx <= size[0] and 0 <= y < yy <= size[1] else None


def _expand(box, size, pad):
    x, y, xx, yy = box
    return max(0,x-pad), max(0,y-pad), min(size[0],xx+pad), min(size[1],yy+pad)


def _sound(word):
    # Only a sorting hint. Short ordinary labels such as セーブ are common.
    if re.fullmatch(r"[a-zA-Z]([ァ-ヺ])[ァ-ヺ]\1", word):
        return True
    if not re.fullmatch("[ぁ-ゖァ-ヺー]{2,12}", word):
        return False
    return bool(re.fullmatch(r"(.{2,4})\1{1,3}", word)
                or re.fullmatch(r"[どドばバごゴぽポぴピかカきキこコぱパぼボだダがガずズ][ーっッ]?[んン]", word)
                or re.fullmatch(r"[ァ-ヺー]+[ッっ]", word)
                or re.fullmatch(r"[ァ-ヺ]+ー+[ンッ]", word)
                or re.fullmatch(r"([ァ-ヺ])\1{2,}", word))


def _matte(im, shade):
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    out = Image.new("RGB", im.size, (shade,)*3)
    out.paste(im, mask=im.getchannel("A"))
    return out


def _delta(a, b):
    """Visible channel differences on light and dark; invisible RGB is irrelevant."""
    da, db = a.getchannel("A"), b.getchannel("A")
    if da.getextrema()[0] == db.getextrema()[0] == 255:
        channels = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).split()
    else:
        channels = [ImageChops.difference(da, db)]
        for shade in (0,255):
            channels.extend(ImageChops.difference(_matte(a, shade), _matte(b, shade)).split())
    out = channels[0]
    for band in channels[1:]:
        out = ImageChops.lighter(out,band)
    return out


def complex_background(image, box):
    """Look for texture outside the letters. A bubble outline or flat gradient is not texture."""
    if image is None or not _box(box, image.size):
        return False
    import numpy as np
    x,y,xx,yy = box
    pad = min(22, max(5,min(xx-x,yy-y)//3))
    left,top,right,bottom = _expand(box,image.size,pad)
    # Only sample thin surrounding strips, never a whole poster or its text interior.
    strips = [(left,top,right,y-1), (left,yy+1,right,bottom),
              (left,y,x-1,yy), (xx+1,y,right,yy)]
    textured = samples = 0
    for a,b,c,d in strips:
        if min(c-a,d-b) < 3:
            continue
        part = image.crop((a,b,c,d)).convert("RGBA")
        part.thumbnail((480,480))
        rgb = np.asarray(_matte(part,127), dtype=np.int16)
        sharp = (np.abs(np.diff(rgb, axis=0)[:,:-1]).max(axis=2) > 20) | (
                 np.abs(np.diff(rgb, axis=1)[:-1]).max(axis=2) > 20)
        textured += int(sharp.sum())
        samples += sharp.size
    return samples >= 32 and textured / samples >= .17


def candidate(text, confidence=None, *, recheck="", complex_art=False, reasons=(), reading="", contrast=""):
    """Rank evidence without hiding uncertain single symbols or turning SFX into dialogue."""
    word = _norm(text)
    try:
        score = float(confidence or 0)
    except (ValueError, TypeError):
        score = 0
    if not _CJK.search(word):
        return dict(priority=False, reference=True, tags=["其他识字"], detail="非中日文读数，可能是标记或装饰。")
    tags = []
    short = len(word) <= 3
    if short:
        tags.append("短字")
    if _sound(word) or _sound(_norm(reading)) or _sound(_norm(contrast)):
        tags.append("疑似拟声")
    if "contrast_hint" in reasons:
        tags.append("增强候选")
    if _KANA.search(word) and re.search("[a-zA-Z]",word):
        tags.append("混合读数")
    if complex_art:
        tags.append("复杂背景")
    if recheck == "conflict" or "conflicting_reads" in reasons or contrast:
        tags.append("读数不一致")
    elif recheck == "agrees":
        tags.append("局部复读一致")
    if 0 < score < .9 or _WEAK.intersection(reasons):
        tags.append("辨认存疑")
    priority = (score >= .9 and len(word) >= 2 and
                not {"疑似拟声","复杂背景","读数不一致","辨认存疑","混合读数","增强候选"}.intersection(tags)
                and (not short or recheck == "agrees"))
    if recheck == "unknown" and short:
        tags.append("局部未读清")
    hints = "、".join(tags)
    if recheck=="conflict" and reading:
        hints += f"（局部读作「{str(reading)[:24]}」）"
    if contrast:
        hints += f"（增强后读作「{str(contrast)[:24]}」）"
    next_step = ("核对是否漏译。" if priority else "先对照原画辨认，勿直接擦字。")
    return dict(priority=priority, reference=False, tags=tags,
                detail=("可见文字。 " if not hints else hints + "。") + next_step)


def check_readings(rgba, rows, engine, *, limit=24):
    """Try one local crop on the same model. Never promote or replace its original reading."""
    if engine is None:
        return
    from ui_panel_line import read_line
    height, width = rgba.shape[:2]
    for row in rows:
        box = _box(row.get("box"), (width,height))
        word = _norm(row.get("text"))
        if not box or not _CJK.search(word) or len(word)>6 or (len(word)>3 and not (
                "uncertain_read" in row.get("reasons",[]) or re.search("[a-zA-Z]",word))):
            continue
        row["recheck"] = "unknown"
        row.pop("local_reading",None)
        x,y,xx,yy = box
        if limit <= 0 or yy-y > 2 * (xx-x) or min(xx-x,yy-y) < 5 or (xx-x)*(yy-y)>800_000:
            continue
        limit -= 1
        pad = max(2, min(8,min(xx-x,yy-y)//8))
        l,t,r,b = _expand(box, (width,height), pad)
        try:
            text, score = read_line(rgba[t:b,l:r],engine,24 if row.get("matte")==255 else 255,pad=2)
        except (TypeError, RuntimeError, ValueError, OSError, IndexError):
            continue
        second = _norm(text)
        if second and score >= .84:
            row["local_reading"] = second
            row["recheck"] = "agrees" if word == second else "conflict"


def original_remains(source, readback, confidence):
    src, actual = _norm(source), _norm(readback)
    return bool(confidence >= .9 and _KANA.search(src) and len(src) >= 2 and src in actual)


def readback_issue(source, target, text, confidence, recheck="", *, parts=1):
    """A conflicting short read warrants a look, never a replacement. Do not compare part of a multiline crop."""
    src, want, got = map(_norm,(source,target,text))
    if not want or not got or got==want or not confidence or confidence<.90 or _KANA.search(want):
        return None
    if original_remains(src,got,confidence) or (want in got and set(_KANA.findall(src)) & set(_KANA.findall(got))):
        return _issue("原文残留待核","成品同处仍读到原文或假名，请核对残字和叠字。")
    if (parts!=1 or recheck!="agrees" or confidence<.95 or "\n" in target or
            not re.fullmatch(r"[一-鿿]{2,6}",want) or not re.fullmatch(r"[一-鿿]{1,6}",got)):
        return None
    if len(got)<len(want) and got in want:
        return _issue("译字不全待核","局部复读只看到了部分译字，请检查裁切、漏字和遮挡。")
    return _issue("成品读数不同","两次局部读数与预期短译文不同，请对照字形与译文。")


def _issue(kind, detail, level="review"):
    return dict(kind=kind, detail=detail, level=level)


def region(original, result, box):
    """Compare the visible pixels at one known location. No assumption that changed means correct."""
    if original.size != result.size or not _box(box, original.size):
        return [_issue("文字位置越界","请核对图片和文字坐标。", "error")]
    a,b = (im.crop(box).convert("RGBA") for im in (original,result))
    diff = _delta(a,b)
    if not diff.getbbox():
        return [_issue("译区与原图相同","已有译文，但此处可见像素没变。请核对是否漏嵌。")]
    def span(im):
        return max(max(hi-lo for lo,hi in _matte(im,v).getextrema()) for v in (0,255))
    contrast = span(b)
    if contrast == 0:
        return [_issue("疑似空白","原字区域已经改变，但成品中看不到字形。")]
    total = a.width*a.height
    strong = sum(diff.histogram()[24:])
    if strong <= max(2, int(total*.0007)):
        return [_issue("疑似漏嵌","局部变化极少，可能只是压缩噪点，请对照原字。")]
    if contrast < 35 and span(a) >= 90:
        return [_issue("字迹过淡或缺失","原字清晰，成品字区对比度很低。请检查字色和底图。")]
    return []


def inspect_texture(original, result, rows, *, status="pending"):
    """Check the exact preview or adopted PNG. Do not score an intentional keep or a missing draft."""
    q = dict(issues=[], priority=False, block=False, verified=0, outside=0, status=status)
    if status == "kept":
        return q
    src = original.convert("RGBA")
    dst = result.convert("RGBA") if result is not None else None

    def add(kind, detail, row=None, *, priority=True, block=False, tags=()):
        q["priority"] |= priority
        q["block"] |= block
        q["issues"].append(dict(kind=kind,detail=detail,row=row,priority=priority,block=block,tags=list(tags)))

    if dst is not None and dst.size != src.size:
        add("成品尺寸不符","请恢复原始宽高后重新预览。",block=True)
        return q
    outside = _delta(src,dst) if dst is not None else None
    for n,r in enumerate(rows):
        box = _box(r.get("box"),src.size)
        text, target = r.get("text",""), r.get("target","")
        rendered = r.get("status") == "draft" and dst is not None
        why = r.get("reasons",[])
        if not _CJK.search(_norm(text)) and not rendered:
            continue
        clue = candidate(text, r.get("confidence"), reasons=why,
                         complex_art=complex_background(src,box), recheck=r.get("recheck"),
                         reading=r.get("local_reading"), contrast=r.get("contrast_reading"))
        if _KANA.search(target):
            add("译文仍有假名","核对保留的专名、读音或缺失的中文。",n)
        if not rendered:
            if r.get("status") == "same_text" and not _KANA.search(target):
                add("原文未变","可能是中日同形词，核对界面含义。",n,priority=False)
            elif not _KANA.search(target):
                add("尚无译图" if clue["priority"] else "原字待辨认",clue["detail"],n,
                    priority=clue["priority"],tags=clue["tags"])
            continue
        if not box:
            add("文字位置越界","重新定位文字后再采用。",n,block=True)
            continue
        ink = _box(r.get("ink_box"),src.size)
        draw = _box(r.get("draw_box"),src.size)
        if not ink or not draw:
            add("字迹范围待核","缺少可靠的原字或排版范围，请核对图案和字迹。",n)
        if (r.get("draw_box") and not draw) or (r.get("ink_box") and not ink):
            add("字形越界","原字或输出字形超出图片边界。",n,block=True)
        if draw:
            l,t,u,v = _expand(box,src.size,2)
            if draw[0]<l or draw[1]<t or draw[2]>u or draw[3]>v:
                add("字形越界","新字超出识别范围，请核对相邻标签。",n)
            if min(draw[2]-draw[0], draw[3]-draw[1]) < 9:
                add("字号偏小","实际字形小于 9 像素。请在游戏中确认可读性。",n)
        delta = r.get("center_delta")
        if delta and max(map(abs, delta)) > 2:
            add("文字偏移","新旧文字中心偏离超过 2 像素，核对选中和禁用状态。",n)
        if "repeated_state_mismatch" in why:
            add("按钮状态不一致","同一位置的相同标签在不同状态下有差异。",n)
        if "translation_conflict" in why:
            add("译法不一致","请结合界面逐张核对备选译法。",n)
        seen = [(v,score) for v,score in r.get("readback",[]) if v and score>=.9]
        agrees = len(seen)>1 and len({_norm(v) for v,_ in seen})==1
        flags = [readback_issue(text,target,v,score,"agrees" if agrees else "") for v,score in seen]
        if note := next((f for f in flags if f),None):
            add(note["kind"],note["detail"],n)
        elif r.get("verified_readback") is False:
            add("回读待核","识别结果与预期译文没有吻合，需确认字形。",n)
        if {"疑似拟声","复杂背景","读数不一致","辨认存疑"}.intersection(clue["tags"]):
            add("原画待核",clue["detail"],n,priority="读数不一致" in clue["tags"] and
                not r.get("verified_readback"),tags=clue["tags"])
        elif r.get("recheck") == "unknown" and not r.get("verified_readback"):
            add("短字待核","局部未读清，核对文字和图标。",n,priority=False,tags=["短字"])
        # A detection rectangle can enclose a button or icon. Only measured ink
        # and new glyphs, with a small antialias fringe, are writable.
        for area in [ink or box,draw or box]:
            outside.paste(0,_expand(area,src.size,2))
        crop = draw or box
        detected = region(src,dst,crop)
        for issue in detected:
            add(issue["kind"],issue["detail"],n,block=issue["kind"] in ("疑似空白","译区与原图相同"))
        if not detected:
            q["verified"] += 1
        if r.get("mode") not in _TRANSPARENT:
            before, after = src.crop(box).getchannel("A"), dst.crop(box).getchannel("A")
            if ImageChops.difference(before,after).getbbox():
                add("底图透明度变化","非独立字层的透明度发生变化，先检查遮罩。",n,
                    block=before.getextrema()[0]==255 and after.getextrema()[0]<255)
    if outside is not None and outside.getbbox():
        q["outside"] = sum(outside.histogram()[1:])
        x,y,xx,yy = outside.getbbox()
        # A result without recorded drawing boxes is not proof of safe placement.
        add("字区外改动",f"字迹外有 {q['outside']} 个可见像素变化，范围 ({x}, {y}) 至 ({xx}, {yy})。请检查图标和边框。",
            block=True)
    return q


def scan_summary(out, items):
    """Only generated scan paths are used here. The live editor validates its own paths and hashes."""
    result = Counter()
    for item in items:
        if item.get("resolved") or not item.get("original") or item.get("error") or not item.get("rows"):
            continue
        with Image.open(out/item["original"]) as im:
            original = im.convert("RGBA")
        draft = None
        if item.get("draft"):
            with Image.open(out/item["draft"]) as im:
                draft = im.convert("RGBA")
        q = inspect_texture(original,draft,item["rows"])
        item["quality"] = q
        result["inspected"] += 1
        result["priority"] += int(q["priority"])
        result["blocked"] += int(q["block"])
        result["changed_regions"] += q["verified"]
    return dict(result)


def same_area(first, second):
    x,y,r,b = first
    a,c,u,v = second
    overlap = max(0,min(r,u)-max(x,a))*max(0,min(b,v)-max(y,c))
    return overlap >= .65*min((r-x)*(b-y),(u-a)*(v-c))


def outside_art(original, result, boxes):
    """Flag sizable unexpected edits on aligned lossless pages, never JPEG noise or allowed padding."""
    if (not boxes or original.size != result.size or not all(_box(b,original.size) for b in boxes)):
        return None
    diff = _delta(original,result)
    for b in boxes:
        pad = min(70,max(14,round(min(b[2]-b[0],b[3]-b[1])*.6)))
        diff.paste(0,_expand(b,original.size,pad))
    diff = diff.point([255 if v>=48 else 0 for v in range(256)])
    return list(diff.getbbox()) if diff.histogram()[255]>=32 else None


def contrast_hints(rgba, rows, engine, *, limit=8):
    """Find isolated high-contrast labels in patterned backgrounds, for review only.

    The extra passes change only temporary OCR input. They never supply masks
    or translations to the renderer, or overwrite the initial characters.
    """
    if engine is None or not callable(engine):
        return
    import cv2
    import numpy as np
    from ui_panel_line import read_line

    h,w = rgba.shape[:2]
    if w*h > 4_000_000 or min(w,h)<20:
        return
    gray = cv2.cvtColor(rgba,cv2.COLOR_RGBA2GRAY)
    alpha = rgba[:,:,3]
    visible = alpha>=160
    frame = Image.fromarray(rgba)
    for layer in (gray,255-gray):
        mask = ((layer<82) & visible).astype("uint8")
        if not .001 <= mask.mean() <= .24:
            continue
        n,labels,stats,_ = cv2.connectedComponentsWithStats(mask)
        if n>2400:
            continue
        x,y,width,height,area = stats.T
        choose = ((x>=2)&(y>=2)&(x+width<=w-2)&(y+height<=h-2)
                  &(width>=2)&(height>=2)&(area>=3)
                  &(height<=min(h*.85,120))&(width<=min(w*.65,125)))
        if not choose.any():
            continue
        ink = choose[labels].astype("uint8")
        dilation = cv2.dilate(ink,cv2.getStructuringElement(cv2.MORPH_RECT,(23,11)))
        _,_,groups,_ = cv2.connectedComponentsWithStats(dilation)
        if len(groups)>100:
            continue
        for stats_row in groups[1:]:
            x,y,width,height,_ = map(int,stats_row)
            if not (18<=height<=142 and 25<=width<=570 and .64<=width/height<=7):
                continue
            box = [x,y,x+width,y+height]
            matches = [r for r in rows if _box(r.get("box"),(w,h)) and same_area(r["box"],box)]
            if len(matches)>1:
                continue
            hit = matches[0] if matches else None
            if hit and (hit.get("recheck")=="agrees" or hit.get("contrast_reading")
                        or hit.get("confidence",0)>=.95 and hit.get("recheck")!="conflict"):
                continue
            if not hit and not complex_background(frame,box):
                continue
            tile = layer[y:y+height,x:x+width]
            solid = visible[y:y+height,x:x+width]
            if (not .02<=ink[y:y+height,x:x+width].mean()<=.48
                    or (solid & (tile>=135)).mean()<.32):
                continue
            if limit<=0:
                return
            limit -= 1
            reads = []
            # For an existing uncertain box, retain a stronger alternative as a
            # disagreement only. New boxes still require two high scores.
            floor = max(.84, float(hit.get("confidence") or 0)) if hit else .94
            for cutoff,pad in ((82,0),(114,3)):
                pixels = np.where((tile<cutoff)&solid,tile,255).astype("uint8")
                try:
                    word,score = read_line(cv2.cvtColor(pixels,cv2.COLOR_GRAY2RGBA),engine,255,pad=pad)
                except (ValueError,OSError,RuntimeError,IndexError,TypeError,cv2.error):
                    break
                if score<floor or not re.fullmatch(r"[ぁ-ゖァ-ヺ一-鿿ー]{2,7}",word) or not _KANA.search(word):
                    break
                reads.append((word,score))
            if len(reads)!=2 or reads[0][0]!=reads[1][0]:
                continue
            word = reads[0][0]
            if hit:
                if word!=_norm(hit["text"]):
                    hit["contrast_reading"]=word
                continue
            rows.append(dict(text=word, raw_text=word, box=box,
                    quad=[[x,y],[x+width,y],[x+width,y+height],[x,y+height]],
                    confidence=round(min(score for _,score in reads),5),
                    method="contrast_hint", reasons=["contrast_hint"],alternates=[]))
