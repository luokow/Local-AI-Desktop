"""Portable layout checks. The fonts and the input pixels are generated locally."""

import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from ui_text_layout import FONT, compose, flat_panel


class PanelTest(unittest.TestCase):
    def template(self, alpha, text_alpha, edge=False, icon=False, sprite=False):
        bg = (19, 32, 33 if sprite else 93, alpha)
        panel = Image.new("RGBA", (181, 49), bg)
        d = ImageDraw.Draw(panel)
        d.rectangle((0, 0, 180, 48), outline=(233, 200, 37, 241), width=2)
        if icon:
            d.ellipse((41, 18, 52, 30), fill=(248, 71, 73, 255))
        title = Image.new("RGBA", panel.size)
        ImageDraw.Draw(title).text(
            (94, 24),
            "選択項目",
            fill=(244, 244, 244, 255),
            anchor="mm",
            font=ImageFont.truetype(str(FONT), 20),
        )
        if alpha == text_alpha:
            panel.paste((244, 244, 244, alpha), mask=title.getchannel("A"))
        else:
            panel.alpha_composite(title)
        a = np.array(panel)
        box = [36, 0 if edge else 4, 151, 49 if edge else 45]
        if sprite:
            row = {
                "text": "選択項目",
                "target": "选择",
                "method": "contrast_label",
                "box": [0, 0, 181, 49],
                "reasons": [],
            }
            out, rows = compose(a, [row])
            self.assertEqual(rows[0]["status"], "draft", rows)
            self.assertTrue(np.array_equal(out[:4], a[:4]))
            self.assertTrue(np.array_equal(out[:, :36], a[:, :36]))
            return
        out, rows = compose(
            a, [{"text": "選択項目", "target": "选择", "box": box, "reasons": []}]
        )
        self.assertTrue(np.array_equal(out[:4], a[:4]))
        self.assertTrue(np.array_equal(out[:, :36], a[:, :36]))
        if icon:
            self.assertTrue(np.array_equal(out, a))
            self.assertEqual(rows[0]["status"], "review")
            return
        self.assertEqual(rows[0]["status"], "draft", rows)
        self.assertLessEqual(max(map(abs, rows[0]["center_delta"])), 0.5)
        if alpha == text_alpha:
            self.assertTrue(np.array_equal(a[:, :, 3], out[:, :, 3]))
        self.assertTrue(np.all(out[8:40, 54:68] == bg))

    def test_half_pixel_rounding_is_independent_of_crop_origin(self):
        for width in (60, 61):
            original = np.full((40, 120, 4), (80, 53, 28, 172), dtype="uint8")
            original[10:30, 30 : 30 + width] = (255, 255, 255, 255)
            positions = []
            for offset in (0, 1):
                _, _, meta = flat_panel(
                    original[:, offset:], [15 - offset, 1, 110 - offset, 39], "選択肢", "选项"
                )
                positions.append(meta["draw_box"][0] + offset)
            self.assertEqual(positions[0], positions[1])

    def test_dark_background_cannot_be_the_ink(self):
        self.template(197, 255, edge=True, sprite=True)

    def test_constant_translucency(self):
        self.template(158, 158)

    def test_opaque_letter_on_translucent_surface(self):
        self.template(186, 255)

    def test_edge_box_is_not_edge_ink(self):
        self.template(255, 255, True)

    def test_foreign_colour_inside_ink_area(self):
        self.template(145, 255, True, True)
