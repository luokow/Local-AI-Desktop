from __future__ import annotations

import html
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rm_ui_report as report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_offline_report_escapes_records_and_preserves_links(self):
        source = self.root / "images" / "source.png"
        draft = self.root / "images" / "draft.png"
        source.parent.mkdir()
        source.write_bytes(b"png")
        draft.write_bytes(b"png")
        items = [
            {
                "path": "pictures/<bad>&.png",
                "original": "images/source.png",
                "draft": "images/draft.png",
                "rows": [
                    {
                        "text": "<戻る>",
                        "target": "返回&",
                        "status": "draft",
                        "reasons": ["translation_conflict"],
                        "alternate_target": "<回去>",
                    }
                ],
            },
            {"path": "broken.png", "error": "ValueError: <bad>", "rows": []},
        ]
        theme = {
            "id": "orbit",
            "canvas": "#1D2136",
            "rail": "#16192B",
            "accent": "#BDACEB",
            "ink": "#FFFFFF",
            "muted": "#CDD0D8",
            "surface": "#272C43",
            "raised": "#30364D",
            "border": "#60647A",
            "rail_text": "#FFFFFF",
            "rail_muted": "#D1D1DD",
            "rail_selected": "#333751",
            "accent_text": "#000000",
            "selection": "#564E77",
            "selection_text": "#FFFFFF",
            "icon": "",
        }
        with patch.object(report, "_theme", return_value=theme):
            index = report.render(
                self.root,
                items,
                {
                    "total": 2,
                    "with_candidates": 1,
                    "draft_images": 1,
                    "errors": 1,
                    "resolved": 1,
                },
            )
        page = index.read_text(encoding="utf8")
        self.assertIn("default-src 'none'", page)
        self.assertIn("@media(max-width:700px)", page)
        self.assertIn("#1D2136", page)
        self.assertNotIn("<bad>&.png</h2>", page)
        self.assertIn(html.escape("pictures/<bad>&.png"), page)
        self.assertIn('href="images/source.png"', page)
        self.assertIn('src="images/draft.png"', page)
        self.assertIn("</figure></div><table>", page)
        self.assertEqual(page.count("<div"), page.count("</div>"))
        self.assertIn("另一种译法为", page)
        self.assertIn("已沿用此前确认", page)
        self.assertIn('href="#preview"', page)
        self.assertIn("border-radius:14px", page)

    def test_empty_report_and_all_reason_text_are_usable(self):
        theme = {
            "id": "folio",
            "canvas": "#F6F0E4",
            "rail": "#36312E",
            "accent": "#C96B45",
            "ink": "#1C2328",
            "muted": "#746D66",
            "surface": "#FAF6EF",
            "raised": "#FFFCF7",
            "border": "#DDD4C8",
            "rail_text": "#FFFFFF",
            "rail_muted": "#E0DAD5",
            "rail_selected": "#66504A",
            "accent_text": "#FFFFFF",
            "selection": "#7B402A",
            "selection_text": "#FFFFFF",
            "icon": "",
        }
        item = {
            "path": "a.png",
            "rows": [
                {
                    "text": "a",
                    "target": "甲",
                    "status": "review",
                    "alpha_changes": 2,
                    "alternate_target": "乙",
                    "reasons": [
                        "translation_conflict",
                        "alpha_in_text",
                        "irregular_background",
                    ],
                }
            ],
        }
        with patch.object(report, "_theme", return_value=theme):
            index = report.render(
                self.root,
                [item],
                {"total": 1, "with_candidates": 1, "draft_images": 0, "errors": 0},
            )
        page = index.read_text(encoding="utf8")
        self.assertIn("#F6F0E4", page)
        self.assertIn("两次短语翻译不一致", page)
        self.assertIn("文字范围有透明边缘", page)
        self.assertIn("无法可靠恢复底图", page)
        self.assertIn("透明度变化", page)
        self.assertIn("另一种译法为", page)
        self.assertNotIn("未处理", page)
        self.assertIn("复核游戏贴图", page)

    def test_entry_is_offline_and_escaped(self):
        theme = {
            "id": "folio",
            "canvas": "#F6F0E4",
            "rail": "#36312E",
            "accent": "#C96B45",
            "ink": "#1C2328",
            "muted": "#746D66",
            "raised": "#FFFCF7",
            "border": "#DDD4C8",
            "accent_text": "#FFFFFF",
            "icon": "",
        }
        with patch.object(report, "_theme", return_value=theme):
            page = report.render_entry("file:///D:/x?a=<bad>")
        self.assertIn("default-src 'none'", page)
        self.assertIn("file:///D:/x?a=&lt;bad&gt;", page)
        self.assertIn("border-radius:16px", page)


if __name__ == "__main__":
    unittest.main()
