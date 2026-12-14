"""Safely append missing CJK glyphs to a static Unreal TrueType font."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys

try:
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    from fontTools import subset
except ModuleNotFoundError:
    wheel = Path(__file__).resolve().parent / "vendor" / "fonttools" / "fonttools-4.68.0-py3-none-any.whl"
    if not wheel.is_file():
        raise RuntimeError("未找到随附的 fontTools 纯 Python wheel。")
    sys.path.insert(0, str(wheel))
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    from fontTools import subset


def _load(raw: bytes) -> TTFont:
    font = TTFont(BytesIO(raw), recalcBBoxes=False, recalcTimestamp=False)
    if "glyf" not in font or "CFF " in font or "CFF2" in font or "fvar" in font:
        raise ValueError("目标字体必须是非可变 TrueType glyf 字体。")
    if not font.getBestCmap() or "hmtx" not in font:
        raise ValueError("目标字体缺少 Unicode cmap 或水平字宽表。")
    if "DSIG" in font:
        raise ValueError("目标字体带 DSIG 签名；扩展字形会使签名失效，拒绝处理。")
    return font


def _unicode_tables(font: TTFont, codes: list[int]):
    tables = [table for table in font["cmap"].tables if table.isUnicode() and table.format in (4, 12)]
    if not tables:
        raise ValueError("目标字体没有可安全扩展的 Unicode cmap 子表。")
    if any(code > 0xFFFF for code in codes) and not any(table.format == 12 for table in tables):
        raise ValueError("目标字体缺少 format 12 Unicode cmap，拒绝添加非 BMP 字符。")
    return tables


def preflight_faces(target: bytes, text: str, donor_path: str | Path) -> dict:
    """Report whether a static signed target needs a separate Noto face."""
    font = TTFont(BytesIO(target), recalcBBoxes=False, recalcTimestamp=False)
    cmap = font.getBestCmap() or {}
    needed = sorted({ord(char) for char in text if not char.isspace() and ord(char) not in cmap})
    static_ttf = "glyf" in font and "fvar" not in font and "CFF " not in font and "CFF2" not in font
    donor = TTFont(str(donor_path), recalcBBoxes=False, recalcTimestamp=False)
    donor_cmap = donor.getBestCmap() or {}
    return {"faces": [font["name"].getDebugName(1) or "unnamed"], "has_dsig": "DSIG" in font,
            "static_truetype": static_ttf, "missing_codepoints": needed,
            "need_substitution": bool(needed and "DSIG" in font),
            "donor_covers_missing": all(code in donor_cmap for code in needed)}


def face_mode(target: bytes) -> str:
    """Return `extend` or `substitute` for a supported static TrueType face."""
    font = TTFont(BytesIO(target), recalcBBoxes=False, recalcTimestamp=False)
    if "glyf" not in font or "fvar" in font or "CFF " in font or "CFF2" in font or not font.getBestCmap():
        raise ValueError("字体不是可处理的静态 TrueType Unicode face。")
    return "substitute" if "DSIG" in font else "extend"


def substitute_face(target: bytes, text: str, donor_path: str | Path) -> bytes:
    """Create a small independent Noto face for a signed static TrueType target.

    The target contributes only its Unicode coverage decision.  No target
    glyph, table, signature, or byte is copied or modified.
    """
    target_font = TTFont(BytesIO(target), recalcBBoxes=False, recalcTimestamp=False)
    if "DSIG" not in target_font or "glyf" not in target_font or "fvar" in target_font:
        raise ValueError("替代路径仅处理带 DSIG 的合法静态 TrueType 字体。")
    target_cmap = target_font.getBestCmap() or {}
    missing = {ord(char) for char in text if not char.isspace() and ord(char) not in target_cmap}
    if not missing:
        return target
    donor = TTFont(str(donor_path), recalcBBoxes=False, recalcTimestamp=False)
    if "CFF " not in donor or "fvar" in donor:
        raise ValueError("替代 donor 必须是非可变 Noto CFF 字体。")
    donor_cmap = donor.getBestCmap() or {}
    text_codes = {ord(char) for char in text if not char.isspace()}
    if not text_codes or not text_codes <= donor_cmap.keys():
        raise ValueError("Noto donor 缺少待译文本字形。")
    codes = ({code for code in target_cmap if code in donor_cmap} | text_codes |
             {ord("A"), *(ord(str(number)) for number in range(10))})
    options = subset.Options()
    options.name_IDs = [1, 2, 3, 4, 6]
    options.name_legacy = True
    options.layout_features = ["*"]
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=sorted(codes))
    subsetter.subset(donor)
    output = BytesIO()
    donor.save(output)
    result = output.getvalue()
    check = TTFont(BytesIO(result), recalcBBoxes=False, recalcTimestamp=False)
    cmap = check.getBestCmap() or {}
    required = text_codes | {ord("A"), *(ord(str(number)) for number in range(10))}
    if not required <= cmap.keys():
        raise ValueError("独立 Noto 替代字体未保留全部待译/Latin 验证字形。")
    return result


def extend_glyphs(target: bytes, text: str, donor_path: str | Path) -> bytes:
    """Return target with only missing Unicode glyphs copied from a CFF donor.

    Existing cmap entries, glyph names, metrics and layout tables are retained.
    The donor must contain CFF outlines; this intentionally refuses variable,
    bitmap, or already-CFF target fonts.
    """
    target_font = _load(target)
    donor = TTFont(str(donor_path), recalcBBoxes=False, recalcTimestamp=False)
    if "CFF " not in donor or "fvar" in donor:
        raise ValueError("CJK donor 必须是非可变 CFF OpenType 字体。")
    target_cmap = target_font.getBestCmap()
    donor_cmap = donor.getBestCmap()
    needed = sorted({ord(char) for char in text if not char.isspace() and ord(char) not in target_cmap})
    if not needed:
        return target
    unicode_tables = _unicode_tables(target_font, needed)
    absent = [code for code in needed if code not in donor_cmap]
    if absent:
        raise ValueError("CJK donor 缺少所需 Unicode 字形。")
    target_upm = target_font["head"].unitsPerEm
    donor_upm = donor["head"].unitsPerEm
    scale = target_upm / donor_upm
    glyph_set = target_font.getGlyphSet()
    donor_set = donor.getGlyphSet()
    order = list(target_font.getGlyphOrder())
    original_cmap = dict(target_cmap)
    original_metrics = {name: target_font["hmtx"].metrics[name] for name in original_cmap.values()}
    original_subtables = {(table.platformID, table.platEncID, table.format): dict(table.cmap) for table in unicode_tables}
    additions: dict[int, str] = {}
    for code in needed:
        donor_name = donor_cmap[code]
        name = f"localai_u{code:04X}"
        number = 1
        while name in target_font["glyf"].glyphs:
            number += 1
            name = f"localai_u{code:04X}_{number}"
        pen = TTGlyphPen(glyph_set)
        out = Cu2QuPen(TransformPen(pen, (scale, 0, 0, scale, 0, 0)), max_err=1.0)
        donor_set[donor_name].draw(out)
        glyph = pen.glyph()
        glyph.recalcBounds(target_font["glyf"])
        target_font["glyf"].glyphs[name] = glyph
        width, lsb = donor["hmtx"].metrics[donor_name]
        target_font["hmtx"].metrics[name] = (round(width * scale), round(lsb * scale))
        order.append(name)
        additions[code] = name
    target_font.setGlyphOrder(order)
    target_font["maxp"].numGlyphs = len(order)
    for table in unicode_tables:
        table.cmap.update({code: name for code, name in additions.items() if code <= 0xFFFF or table.format == 12})
    output = BytesIO()
    target_font.save(output)
    result = output.getvalue()
    check = _load(result)
    cmap = check.getBestCmap()
    for code, name in additions.items():
        if cmap.get(code) != name or check["hmtx"].metrics[name][0] <= 0:
            raise ValueError("新增字形或 cmap 读回失败。")
    for code, name in original_cmap.items():
        if cmap.get(code) != name or check["hmtx"].metrics[name] != original_metrics[name]:
            raise ValueError("原有 Latin 字形或字宽被意外改变。")
    tables = {(table.platformID, table.platEncID, table.format): table for table in check["cmap"].tables}
    for identity, values in original_subtables.items():
        if any(tables[identity].cmap.get(code) != name for code, name in values.items()):
            raise ValueError("已有 Unicode cmap 子表被意外改变。")
    return result
