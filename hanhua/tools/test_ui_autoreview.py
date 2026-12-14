from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from game_ui_review import Reader
from test_ui_assets import write_json, write_png
from ui_assets import iter_assets
from ui_text_layout import FONT, compose


class AutoReview(TestCase):
    def test_optional_disagreement_preview_preserves_doubts_and_all_geometry_checks(self):
        from game_ui_review import disagreement_preview
        from ui_terms import Terms

        im = Image.new("RGBA",(210,66),(50,53,62,255))
        ImageDraw.Draw(im).text((105,33),"戻る",anchor="mm",font=ImageFont.truetype(str(FONT),27),fill="white")
        a = np.array(im)
        row = dict(text="戻る", box=[70,10,140,56], confidence=.99, status="review",
                   target="Return", alternate_target="返回", reasons=["translation_conflict"])
        shown, rows = disagreement_preview(a,[row],Terms())
        self.assertTrue(np.any(a != shown))
        self.assertEqual(rows[0]["target"],"返回")
        self.assertEqual(rows[0]["alternate_target"],"Return")
        self.assertEqual(rows[0]["reasons"],["translation_conflict"])
        self.assertEqual(row["target"],"Return")
        both = disagreement_preview(a,[dict(row,target="回去")],Terms())
        self.assertEqual(both[1][0]["alternatives"],["回去","返回"])
        for change in (dict(reasons=["negation_changed","translation_conflict"]),
                       dict(box=[0,0,0,0]), dict(confidence=.7), dict(alternate_target="Other")):
            self.assertIsNone(disagreement_preview(a,[dict(row,**change)],Terms()))
        self.assertIsNone(disagreement_preview(a,[row,row],Terms()))

    def test_weak_isolated_mark_needs_a_matching_local_reading(self):
        from game_ui_review import measured_label
        from unittest.mock import patch

        a = np.full((100, 320, 4), 255, np.uint8)
        hit = dict(text="装備品", box=[31, 19, 180, 78], confidence=0.99, reasons=[])
        badge = dict(
            text="図",
            box=[214, 8, 310, 93],
            confidence=0.78,
            reasons=["uncertain_read"],
        )
        full = dict(
            text="装備品ロ",
            method="contrast_label",
            box=[0, 0, 320, 100],
            reasons=[],
            line_reads=[["装備品ロ", 0.99]],
        )
        with patch("ui_panel_line.read_line", return_value=("装備品", 0.98)):
            picked = measured_label(a, [badge, hit], full, None)
            self.assertEqual(picked["box"], hit["box"])
            self.assertEqual(picked["text"], hit["text"])
            self.assertIsNone(
                measured_label(
                    a, [dict(badge, confidence=0.98, reasons=[]), hit], full, None
                )
            )
            self.assertIsNone(
                measured_label(a, [dict(badge, box=[175, 8, 235, 93]), hit], full, None)
            )
        with patch("ui_panel_line.read_line", return_value=("別物", 0.98)):
            self.assertIsNone(measured_label(a, [badge, hit], full, None))

    def test_reading_whole_control_does_not_replace_measured_text_location(self):
        from unittest.mock import patch

        im = Image.new("RGBA", (360, 102))
        draw = ImageDraw.Draw(im)
        draw.rounded_rectangle(
            (3, 3, 356, 98), 16, fill="#163248", outline="#6084a6", width=3
        )
        draw.ellipse((19, 24, 69, 74), outline="#21daad", width=5)
        draw.text(
            (216, 50),
            "アイテム",
            font=ImageFont.truetype(str(FONT), 40),
            anchor="mm",
            fill="white",
        )
        a = np.array(im)

        # Full-line recognition agrees, although it saw the entire control.
        # Only the detector has measured where this run of glyphs sits.
        def recognize(_image, **kwargs):
            return SimpleNamespace(
                boxes=[np.array([[125, 21], [306, 21], [306, 79], [125, 79]]) * 3],
                txts=["アイテム"],
                scores=[0.99],
            )

        reader = Reader.__new__(Reader)
        reader.engine = recognize
        whole = dict(
            text="アイテム",
            box=[3, 3, 357, 99],
            confidence=0.98,
            reasons=[],
            method="contrast_label",
            line_reads=[["アイテム", 0.99]],
        )
        with (
            patch("ui_sprite_line.inspect_line", return_value=whole),
            patch("ui_sprite_line.inspect_bands", return_value=None),
        ):
            (row,) = reader.read(a)
        self.assertEqual(row["box"], [125, 21, 307, 80])
        self.assertEqual(row["line_reads"], whole["line_reads"])
        result, updated = compose(a, [dict(row, target="道具")])
        self.assertEqual(updated[0]["status"], "draft")
        diff = (a != result).any(2)
        self.assertGreater(diff.sum(), 0)
        self.assertEqual(diff.sum(), diff[21:80, 125:307].sum())
        self.assertTrue(np.array_equal(a[:, :, 3], result[:, :, 3]))
        with (
            patch(
                "ui_sprite_line.inspect_line",
                return_value=dict(whole, method="letter_layer"),
            ),
            patch("ui_sprite_line.inspect_bands", return_value=None),
        ):
            self.assertEqual(reader.read(a)[0]["box"], whole["box"])

    def test_isolated_uncertain_full_panel_symbol_is_not_a_word(self):
        reader = Reader.__new__(Reader)

        def predict(data, *, use_det, **kwargs):
            h, w = data.shape[:2]
            return SimpleNamespace(
                txts=["木"],
                scores=[0.52],
                boxes=[np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])],
            )

        reader.engine = predict
        a = np.full((100, 110, 4), 255, np.uint8)
        self.assertEqual(reader.read(a), [])

    def test_bilingual_hint_requires_aligned_pair_and_exactly_two_lines(self):
        from game_ui_review import bilingual_hint

        jp = {"text": "キッチン", "box": [100, 36, 200, 59], "confidence": 0.99}
        en = {"text": "Kitchen", "box": [30, 6, 200, 31], "confidence": 0.99}
        self.assertEqual(bilingual_hint([jp, en], jp), "Kitchen")
        self.assertEqual(bilingual_hint([jp, en, dict(en)], jp), "")
        self.assertEqual(bilingual_hint([jp, dict(en, box=[0, 0, 60, 20])], jp), "")

    def test_aligned_menu_terms_respect_editor_glossary(self):
        from ui_terms import Terms

        with TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            write_json(
                a / "System.json",
                {"terms": {"commands": ["始める", "読込", "終了", None]}},
            )
            write_json(
                b / "System.json",
                {"terms": {"commands": ["开始", "读档", "结束", None]}},
            )
            write_json(a / "user.json", {"開始": "开始", "終了": "退出"})
            terms = Terms.from_files(glossary=a / "user.json")
            terms.add_game_labels(a, b)
            self.assertEqual(terms.confirmed["読込"], "读档")
            self.assertEqual(terms.confirmed["終了"], "退出")

    def test_independent_lines_on_alpha_keep_second_script(self):
        im = Image.new("RGBA", (260, 96))
        draw = ImageDraw.Draw(im)
        draw.text(
            (38, 0), "図書館", font=ImageFont.truetype(str(FONT), 33), fill="white"
        )
        draw.text(
            (38, 58), "LIBRARY", font=ImageFont.truetype(str(FONT), 19), fill="white"
        )
        a = np.array(im)
        reader = Reader.__new__(Reader)

        def predict(data, *, use_det, **kwargs):
            if use_det:
                return SimpleNamespace(boxes=None)
            value = "図書館" if data.shape[0] >= 26 else "LIBRARY"
            return SimpleNamespace(txts=[value], scores=[0.99])

        reader.engine = predict
        rows = reader.read(a)
        self.assertEqual([r["text"] for r in rows], ["図書館", "LIBRARY"])
        rows[0]["target"] = "图书馆"
        rows[1]["reasons"].append("keep_original_language")
        b, log = compose(a, rows)
        self.assertEqual(log[0]["status"], "draft", log)
        self.assertTrue(np.array_equal(a[52:], b[52:]))
        self.assertTrue((a[:52] != b[:52]).any())

    def test_ui_scope_includes_plugins_and_titles_but_skips_animation_sheets(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "data/System.json", {})
            for sub in (
                "system",
                "pictures",
                "hud/buttons",
                "titles1",
                "characters",
                "animations",
            ):
                write_png(root / "img" / sub / "a.png")
            self.assertEqual(
                [p for p, _, _ in iter_assets(root, "ui")],
                [
                    "hud/buttons/a.png",
                    "pictures/a.png",
                    "system/a.png",
                    "titles1/a.png",
                ],
            )

    def test_missed_line_on_framed_slope_preserves_icon_and_border(self):
        im = Image.new("RGBA", (202, 52))
        draw = ImageDraw.Draw(im)
        for y in range(52):
            draw.line((0, y, 201, y), fill=(56 + y, 65 + y, 83 + y, 255))
        draw.rectangle((2, 2, 199, 49), outline="black", width=2)
        draw.ellipse((11, 13, 34, 36), fill="orange")
        draw.text(
            (48, 8), "新規作成", font=ImageFont.truetype(str(FONT), 23), fill="white"
        )
        a = np.array(im)
        reader = Reader.__new__(Reader)

        def predict(data, *, use_det, **kwargs):
            if use_det:
                return SimpleNamespace(boxes=None)
            return SimpleNamespace(txts=["新規作成"], scores=[0.99])

        reader.engine = predict
        rows = reader.read(a)
        self.assertEqual([r["text"] for r in rows], ["新規作成"])
        rows[0]["target"] = "新建"
        b, log = compose(a, rows)
        self.assertEqual(log[0]["status"], "draft", log)
        self.assertTrue(np.array_equal(a[:, :45], b[:, :45]))
        self.assertTrue(np.array_equal(a[:5], b[:5]))
        self.assertTrue(np.array_equal(a[:, 150:], b[:, 150:]))
        self.assertTrue(np.array_equal(a[:, :, 3], b[:, :, 3]))
        self.assertTrue((a != b).any())

    def test_paired_map_names_use_display_text_and_consensus(self):
        from ui_terms import Terms

        with TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            for i, source, target in [
                (1, "都会", "都市"),
                (2, "宿屋", "客栈"),
                (3, "宿屋", "旅社"),
            ]:
                write_json(a / f"Map{i:03}.json", {"displayName": source})
                write_json(b / f"Map{i:03}.json", {"displayName": target})
            t = Terms()
            t.add_game_labels(a, b)
            self.assertEqual(t.confirmed, {"都会": "都市"})
            self.assertTrue(t.check("宿屋", "酒店")["reasons"])
            self.assertTrue(t.check("都会", "乡村")["reasons"])
