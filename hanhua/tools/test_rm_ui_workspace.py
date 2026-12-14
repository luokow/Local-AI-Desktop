import unittest
from rm_ui_editor import fit_preview, clipped_name, choose_start


class LayoutTests(unittest.TestCase):
    def test_fitting_preserves_aspect_ratio_and_scales_small_controls(self):
        self.assertEqual(fit_preview((600, 300), (320, 240), None), (320, 160))
        self.assertEqual(fit_preview((120, 30), (300, 200), None), (300, 75))
        self.assertEqual(fit_preview((180, 48), (120, 90), 1.5), (270, 72))
        self.assertEqual(fit_preview((5000, 5000), (400, 300), None), (300, 300))

    def test_file_labels_preserve_extensions_and_distinguish_names(self):
        self.assertEqual(clipped_name("pictures/返回.png", 24, len), "返回.png")
        name = clipped_name("pictures/official-alternate-10.png_", 15, len)
        self.assertTrue(name.endswith("10.png_"))
        self.assertIn("…", name)
        self.assertLessEqual(len(name), 15)

    def test_start_with_work_or_history_as_appropriate(self):
        self.assertEqual(
            choose_start([{"status": "applied"}, {"status": "pending"}]), "pending"
        )
        self.assertEqual(choose_start([{"status": "kept"}]), "all")
        self.assertEqual(choose_start([]), "all")
