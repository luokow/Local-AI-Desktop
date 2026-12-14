"""Public safety contract for manual UI-text redraws."""

import io
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from rm_ui_redraw import editable, redraw
from ui_text_layout import FONT


def panel() -> tuple[bytes, list[dict], np.ndarray]:
    image = Image.new("RGBA", (180, 54), (44, 78, 74, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((1, 1, 178, 52), outline=(220, 240, 235, 255), width=1)
    draw.ellipse((14, 17, 34, 37), fill=(245, 196, 45, 255))
    draw.text(
        (103, 27), "戻る", anchor="mm", fill="white",
        font=ImageFont.truetype(str(FONT), 24),
    )
    source = np.asarray(image)
    out = io.BytesIO()
    image.save(out, format="PNG")
    rows = [
        {"text": "戻る", "target": "", "box": [71, 11, 137, 42],
         "confidence": 0.99, "reasons": ["translation_conflict"]},
        {"text": "HP 12/12", "target": "", "box": [5, 2, 66, 10],
         "confidence": 0.99, "reasons": ["keep_original_language"]},
    ]
    return out.getvalue(), rows, source


class ManualRedrawTests(unittest.TestCase):
    def test_corrected_target_redraws_from_source_and_preserves_icon_and_frame(self):
        raw, rows, before = panel()
        png, result = redraw(raw, rows, [
            {"text": "戻る", "target": "返回"},
            {"text": "HP 12/12", "target": ""},
        ])
        after = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))
        self.assertEqual(result[0]["status"], "draft")
        self.assertEqual(result[0]["target"], "返回")
        self.assertTrue(np.array_equal(before[:, :65], after[:, :65]))
        self.assertTrue(np.array_equal(before[:2], after[:2]))
        self.assertTrue(np.array_equal(before[-2:], after[-2:]))

    def test_semantic_uncertainty_can_be_corrected_but_geometry_cannot(self):
        row = {"text": "戻る", "target": "", "box": [1, 1, 10, 10],
               "confidence": 0.98, "reasons": ["translation_conflict"]}
        self.assertTrue(editable(row))
        row["reasons"].append("graphic_intersection")
        self.assertFalse(editable(row))

    def test_refuses_empty_or_malformed_edits_and_never_partially_returns(self):
        raw, rows, _ = panel()
        with self.assertRaisesRegex(ValueError, "译文"):
            redraw(raw, rows, [{"text": "戻る", "target": ""}, {"text": "HP 12/12", "target": ""}])
        with self.assertRaisesRegex(ValueError, "不可编辑"):
            redraw(raw, rows, [{"text": "戻る", "target": "返回"}, {"text": "HP", "target": "生命"}])

    def test_rejects_low_confidence_location_even_if_the_user_corrects_text(self):
        raw, rows, _ = panel()
        rows[0]["confidence"] = 0.42
        with self.assertRaisesRegex(ValueError, "位置"):
            redraw(raw, rows, [{"text": "戻る", "target": "返回"}, {"text": "HP 12/12", "target": ""}])


if __name__ == "__main__":
    unittest.main()
