from io import BytesIO
from pathlib import Path
import unittest

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable

import unreal_font_glyphs as glyphs


def _glyph(width=500):
    pen = TTGlyphPen(None)
    pen.moveTo((30, 0)); pen.lineTo((width - 30, 0)); pen.lineTo((width - 30, 700)); pen.lineTo((30, 700)); pen.closePath()
    return pen.glyph()


def _latin_target(dsig=False) -> bytes:
    fb = FontBuilder(1000, isTTF=True)
    order = [".notdef", "A"]
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap({65: "A"})
    fb.setupGlyf({".notdef": _glyph(500), "A": _glyph(600)})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "A": (600, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Test", "styleName": "Regular"})
    fb.setupOS2(); fb.setupPost(); fb.setupMaxp(); fb.setupHead()
    if dsig:
        table = newTable("DSIG")
        table.ulVersion, table.usNumSigs, table.usFlag, table.signatureRecords = 1, 0, 0, []
        fb.font["DSIG"] = table
    stream = BytesIO(); fb.font.save(stream)
    return stream.getvalue()


class UnrealFontGlyphTests(unittest.TestCase):
    def test_adds_cjk_without_changing_existing_latin_metrics(self):
        donor = Path(__file__).parent / "vendor/noto-cjk/NotoSansCJKsc-Regular.otf"
        self.assertTrue(donor.is_file())
        result = glyphs.extend_glyphs(_latin_target(), "开始A", donor)
        font = TTFont(BytesIO(result))
        cmap = font.getBestCmap()
        self.assertEqual("A", cmap[65])
        self.assertEqual((600, 0), font["hmtx"].metrics["A"])
        self.assertIn(0x5F00, cmap)
        self.assertIn(0x59CB, cmap)
        self.assertGreater(font["hmtx"].metrics[cmap[0x5F00]][0], 0)

    def test_rejects_missing_donor_character(self):
        donor = Path(__file__).parent / "vendor/noto-cjk/NotoSansCJKsc-Regular.otf"
        with self.assertRaisesRegex(ValueError, "缺少"):
            glyphs.extend_glyphs(_latin_target(), "\u0378", donor)

    def test_rejects_non_bmp_when_target_has_no_format_12_cmap(self):
        donor = Path(__file__).parent / "vendor/noto-cjk/NotoSansCJKsc-Regular.otf"
        with self.assertRaisesRegex(ValueError, "format 12"):
            glyphs.extend_glyphs(_latin_target(), "\U00020000", donor)

    def test_dsig_uses_independent_small_noto_substitute(self):
        donor = Path(__file__).parent / "vendor/noto-cjk/NotoSansCJKsc-Regular.otf"
        source = _latin_target(dsig=True)
        self.assertEqual("substitute", glyphs.face_mode(source))
        summary = glyphs.preflight_faces(source, "开始", donor)
        self.assertTrue(summary["need_substitution"])
        result = glyphs.substitute_face(source, "开始", donor)
        self.assertEqual(source, _latin_target(dsig=True))
        cmap = TTFont(BytesIO(result)).getBestCmap()
        self.assertTrue({ord("开"), ord("始"), ord("A"), *map(ord, "0123456789")} <= cmap.keys())
