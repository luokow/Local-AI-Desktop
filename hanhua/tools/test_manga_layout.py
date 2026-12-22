"""Use the actual Local AI renderer when the local manga environment is available."""
import asyncio
import os
from pathlib import Path
import sys
import unittest


class DialogueRouting(unittest.TestCase):
    def test_only_automatic_full_pages_enable_layout(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import typeset_ocr_local as ts
        seen = []

        def capture(cmd, *, env, **kw):
            seen.append((cmd[1:3], env.get("LOCALAI_PAGE_DIALOGUE")))
            return 0

        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAI_PAGE_DIALOGUE": "1"}):
            root = Path(tmp)
            (root / "translations.json").write_text("{}", "utf8")
            cfg = root / "config.json"
            cfg.write_text('{"render":{"direction":"auto"}}', "utf8")
            with (patch.object(ts, "CONFIG_CANDIDATES", [cfg]),
                  patch.object(ts, "mit_paths", return_value=(root, Path(sys.executable), cfg)),
                  patch.object(ts.local_qwen, "ports_that_block_gpu", return_value=[]),
                  patch.object(ts.local_qwen, "list_image_files", return_value=[root / "a.png"]),
                  patch.object(ts.local_qwen, "run_mit_with_page_progress", capture)):
                for opts in ({}, {"context_regions": cfg}, {"review_regions": cfg},
                             {"config_file": cfg}, {"crop_queue": [""]}, {"trans": cfg}):
                    self.assertEqual(ts.run_mit_folder(root, root, root / "out", **opts), 0)
                cfg.write_text('{"render":{"line_spacing":0.5}}', "utf8")
                self.assertEqual(ts.run_mit_folder(root, root, root / "out"), 0)
        self.assertEqual([flag for cmd, flag in seen], ["1", "1", None, None, None, None, None])
        for cmd, flag in seen[:3]:
            self.assertEqual([Path(cmd[0]).name, cmd[1]], ["mit_review_local.py", "local"])
        for cmd, flag in seen[3:]:
            self.assertEqual(cmd, ["-m", "manga_translator"])

    def test_balanced_breaks_preserve_text_and_punctuation(self):
        from manga_layout import _columns
        for text, count, limit in [("我很高兴！你呢？", 2, 5), ("话虽如此，我还是很担心啊…", 3, 5),
                                   ("大家好！请慢走。再见！", 3, 4)]:
            lines = _columns(text, count, limit).splitlines()
            self.assertEqual(len(lines), count)
            self.assertEqual("".join(lines), text)
            self.assertTrue(all(2 <= len(z) <= limit and z[0] not in "！。，？…" for z in lines))
        self.assertIsNone(_columns("喜欢！啊", 2, 2))

    def test_line_art_and_another_region_block_expansion(self):
        from manga_layout import _clear
        class White:
            shape = (90, 100, 3)
            def __getitem__(self, item):
                return self
            def min(self):
                return 255
        img = White()
        boxes = [(12, 20, 45, 66), (54, 23, 91, 65)]
        self.assertTrue(_clear(img, boxes, 0, (9, 15, 50, 63), 4))
        self.assertFalse(_clear(img, boxes, 0, (9, 15, 51, 63), 4))
        self.assertFalse(_clear(img, boxes, 0, (3, 15, 49, 63), 4))
        img.min = lambda: 0
        self.assertFalse(_clear(img, boxes, 0, (9, 15, 50, 63), 4))


class DialogueLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ.get("HANHUA_MIT_ROOT", ""))
        cls.font = root / "fonts/msyh.ttc"
        if not cls.font.is_file():
            raise unittest.SkipTest("requires HANHUA_MIT_ROOT and its Python environment")
        sys.path.insert(0, str(root))
        from manga_translator import rendering
        from manga_translator.utils import TextBlock
        import numpy
        cls.r, cls.block, cls.np = rendering, TextBlock, numpy
        cls.original = rendering.resize_regions_to_font_size, rendering.render
        import manga_layout
        manga_layout.install(rendering)

    @classmethod
    def tearDownClass(cls):
        cls.r.resize_regions_to_font_size, cls.r.render = cls.original
        sys.path.pop(0)

    def region(self, x, y, width, height, size, text, columns=3, direction="v"):
        lines = []
        for i in range(columns):
            a, b = x + i * width // columns, x + (i + 1) * width // columns
            lines.append([[a, y], [b, y], [b, y + height], [a, y + height]])
        return self.block(lines, ["普通"] * columns, font_size=size, translation=text,
                          alignment="center", direction=direction, target_lang="CHS")

    def render(self, regions, canvas=None, **kwargs):
        if canvas is None:
            canvas = self.np.full((670, 720, 3), 255, dtype=self.np.uint8)
        return asyncio.run(self.r.dispatch(canvas, regions, str(self.font), **kwargs))

    def widths(self, img):
        # A full Chinese glyph in each vertical column. Measure the printed
        # ink rather than trusting the nominal font or inferred column count.
        ink = (img.mean(axis=2) < 128).any(axis=0)
        edges = self.np.flatnonzero(self.np.diff(self.np.r_[False, ink, False].astype(int)))
        return [b - a for a, b in edges.reshape(-1, 2) if b - a > 5]

    def test_split_bubble_and_neighbour_match_on_canvas(self):
        regions = [self.region(100, 40, 144, 357, 41, "国" * 15),
                   self.region(100, 455, 147, 184, 47, "国" * 10),
                   self.region(349, 435, 143, 199, 42, "国" * 11)]
        original = [r.translation for r in regions]
        img = self.render(regions)
        widths = [self.widths(img[:420]), self.widths(img[420:, :300]), self.widths(img[420:, 300:])]
        self.assertTrue(all(widths), widths)
        ink = sum(widths, [])
        self.assertGreaterEqual(min(ink), 32, widths)
        self.assertLessEqual(max(ink) - min(ink), 2, widths)
        self.assertEqual([r.translation for r in regions], original)

    def test_short_reply_is_not_enlarged_to_fill_box(self):
        img = self.render([self.region(95, 42, 66, 168, 31, "国国", 2),
                           self.region(65, 251, 84, 169, 33, "国" * 7, 2)])
        widths = self.widths(img[:220]) + self.widths(img[220:])
        self.assertGreaterEqual(len(widths), 3)
        self.assertGreaterEqual(min(widths), 24, widths)
        self.assertLessEqual(max(widths) - min(widths), 2, widths)

    def test_short_box_near_border_can_use_space_below(self):
        a = self.region(253, 51, 33, 63, 33, "国" * 5, 1)
        b = self.region(198, 82, 31, 59, 31, "国国", 1)
        page = self.np.full((245, 430, 3), 255, dtype=self.np.uint8)
        page[:51] = page[170:] = 0
        img = self.render([a, b], page)
        self.assertTrue((img[:51] == 0).all() and (img[170:] == 0).all())
        widths = self.widths(img[51:170])
        self.assertEqual(len(widths), 3, widths)
        self.assertGreaterEqual(min(widths), 23, widths)
        self.assertLessEqual(max(widths) - min(widths), 5, widths)

    def test_ruby_is_not_the_body_size(self):
        r = self.region(240, 145, 126, 177, 21, "国" * 10, 4)
        r.lines[0, 1:3, 0] = 261
        neighbour = self.region(50, 145, 78, 163, 32, "国" * 9, 2)
        img = self.render([r, neighbour])
        widths = self.widths(img[:, 180:])
        self.assertGreaterEqual(len(widths), 2, widths)
        self.assertGreaterEqual(min(widths), 25, widths)

    def test_special_cases_unchanged(self):
        def sample():
            return [self.region(42, 50, 147, 184, 42, "一二三\n四五六"),
                    self.region(270, 40, 166, 125, 80, "哈哈！", 1, "h"),
                    self.region(539, 30, 89, 118, 19, "小声"),
                    self.region(78, 355, 143, 180, 43, "国" * 10),
                    self.region(298, 355, 143, 180, 42, "国" * 10)]
        canvas = self.np.full((670, 720, 3), 255, dtype=self.np.uint8)
        canvas[320:560, 20:490] = (136, 121, 80)
        for opts in ({}, {"font_size_fixed": 37}, {"font_size_offset": 4}, {"font_size_minimum": 40}):
            inp = canvas if not opts else self.np.full_like(canvas, 255)
            actual = self.render(sample(), inp.copy(), **opts)
            hooks = self.r.resize_regions_to_font_size, self.r.render
            try:
                self.r.resize_regions_to_font_size, self.r.render = self.original
                expected = self.render(sample(), inp.copy(), **opts)
            finally:
                self.r.resize_regions_to_font_size, self.r.render = hooks
            self.assertTrue(self.np.array_equal(actual, expected), opts)


if __name__ == "__main__":
    unittest.main()
