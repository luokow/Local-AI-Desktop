"""Synthetic transparent-gradient labels, separate from game samples."""

import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ui_text_layout import FONT, compose


class ColumnFillTests(unittest.TestCase):
    def test_coloured_symbol_in_label_blocks_reconstruction(self):
        a = self.image()
        a[39:46, 105:111] = (250, 40, 10, 255)
        out, rows = compose(
            a,
            [
                {
                    "text": "Northern Gate",
                    "box": [70, 4, 210, 27],
                    "reasons": ["keep_original_language"],
                },
                {
                    "text": "北の門",
                    "target": "北门",
                    "box": [101, 31, 179, 55],
                    "reasons": [],
                },
            ],
        )
        self.assertEqual(rows[1]["status"], "review")
        self.assertTrue(np.array_equal(a, out))

    def image(self, *, reverse=False, colour=(238, 246, 255)):
        width, height = 280, 64
        alpha = np.linspace(45, 210, width, dtype=np.uint8)
        if reverse:
            alpha = alpha[::-1]
        pixels = np.zeros((height, width, 4), dtype=np.uint8)
        pixels[:, :, 3] = alpha
        image = Image.fromarray(pixels)
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(FONT), 18)
        draw.text(
            (140, 16), "Northern Gate", anchor="mm", font=font, fill=colour + (255,)
        )
        draw.text((140, 43), "北の門", anchor="mm", font=font, fill=colour + (255,))
        return np.array(image)

    def test_replaces_only_lower_label_on_horizontal_transparent_gradient(self):
        for reverse, colour in ((False, (238, 246, 255)), (True, (226, 238, 250))):
            original = self.image(reverse=reverse, colour=colour)
            out, rows = compose(
                original,
                [
                    {
                        "text": "Northern Gate",
                        "target": "",
                        "box": [70, 4, 210, 27],
                        "reasons": ["keep_original_language"],
                    },
                    {
                        "text": "北の門",
                        "target": "北门",
                        "box": [101, 31, 179, 55],
                        "reasons": [],
                    },
                ],
            )
            self.assertEqual(rows[1]["status"], "draft", rows)
            self.assertTrue(np.array_equal(out[:28], original[:28]))
            self.assertTrue(np.array_equal(out[:, :75], original[:, :75]))
            self.assertTrue(np.array_equal(out[:, 205:], original[:, 205:]))
            self.assertTrue(np.any(out != original))


if __name__ == "__main__":
    unittest.main()
