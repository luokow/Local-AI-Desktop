"""A review decision belongs to one output, one relative resource and one source."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
import game_texture_files as files
from game_texture_local import encode_image, decode_image, sha256
from ui_text_layout import FONT


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")


def picture(label):
    image = Image.new("RGBA", (180, 48), (43, 45, 59, 255))
    ImageDraw.Draw(image).text(
        (90, 24),
        label,
        anchor="mm",
        font=ImageFont.truetype(str(FONT), 22),
        fill="white",
    )
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


class Decisions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.src = root / "game"
        self.dest = root / "pack/game-cn"
        self.work = root / "pack/work/game-cn"
        self.key = bytes(range(16))
        self.rel = "pictures/multi/menu.png_"
        self.source = self.src / "img" / self.rel
        self.target = self.dest / "img" / self.rel
        self.work.mkdir(parents=True)
        for p in (self.src, self.dest):
            put(p / "data/System.json", {"encryptionKey": self.key.hex()})
        (self.dest / "来源.txt").write_text(str(self.src), encoding="utf8")
        (self.work / "source.txt").write_text(str(self.src), encoding="utf8")
        original = picture("戻る")
        draft = picture("返回")
        self.original = encode_image(original, True, self.key)
        self.draft = encode_image(draft, True, self.key)
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(self.original)
        files._link_dir(self.src / "img", self.dest / "img")
        self.folder = self.work / "ui-review" / ("c" * 32)
        (self.folder / "images").mkdir(parents=True)
        (self.folder / "images/00000-source.png").write_bytes(original)
        (self.folder / "images/00000-draft.png").write_bytes(draft)
        row = {
            "text": "戻る",
            "target": "返回",
            "status": "draft",
            "confidence": 0.99,
            "reasons": [],
            "box": [59, 9, 121, 39],
            "quad": [[59, 9], [121, 9], [121, 39], [59, 39]],
            "mode": "surface",
            "ink_box": [60, 10, 120, 38],
            "draw_box": [60, 10, 120, 38],
            "center_delta": [0, 0],
            "verified_readback": True,
            "term_evidence": [{"kind": "glossary"}],
        }
        self.item = dict(
            path=self.rel,
            sha256=sha256(original),
            draft_sha256=sha256(draft),
            size=[180, 48],
            original="images/00000-source.png",
            draft="images/00000-draft.png",
            rows=[row],
            candidate_class="surface_label",
        )
        self.report = self.folder / "report.json"

    def open(self):
        import rm_ui_session as review

        put(self.report, dict(items=[self.item]))
        review.publish(self.src, self.dest, self.work, self.report)
        return review.Session(self.work)

    def test_live_priority_excludes_corrupt_icon_from_both_adoption_paths(self):
        from rm_ui_editor import ReviewController
        path=self.folder/self.item["draft"]
        with Image.open(path) as raw:
            image=raw.convert("RGBA")
        image.putpixel((5,8),(12,24,30,255))
        image.save(path)
        self.item["draft_sha256"]=sha256(path.read_bytes())
        self.item["quality"]={"priority":False,"block":False}
        s=self.open()
        controller=ReviewController(s)
        self.assertEqual(controller.visible_items("priority"),s.items)
        self.assertFalse(controller.can_apply)
        self.assertTrue(s.items[0]["quality"]["block"])
        self.assertEqual(s.items[0]["quality"]["outside"],1)
        self.assertFalse(s.items[0]["recommended"])
        s.apply_recommended()
        with self.assertRaises(ValueError):
            s.apply(0)
        self.assertEqual(self.target.read_bytes(),self.original)
        s.keep(0)
        self.assertFalse(controller.visible_items("priority"))
        s.undo(0)
        self.assertTrue(controller.visible_items("priority"))
        s.preview(0,[dict(text="戻る",target="回去")])
        self.assertTrue(controller.can_apply)
        self.assertFalse(s.items[0]["quality"]["block"])
        self.assertFalse(s.items[0]["recommended"])
        s.apply(0)
        self.assertEqual(s.items[0]["quality"]["status"],"applied")
        s.undo(0)
        self.assertEqual(self.target.read_bytes(),self.original)

    def test_review_original_separately_when_the_translation_was_read_back(self):
        from rm_ui_editor import ReviewController
        self.item["rows"][0].update(recheck="conflict",local_reading="返")
        s=self.open()
        c=ReviewController(s)
        self.assertFalse(c.visible_items("priority"))
        self.assertEqual(c.visible_items("uncertain"),s.items)
        self.assertFalse(s.items[0]["recommended"])
        self.assertTrue(c.can_apply)
        self.assertIn("读数不一致",s.items[0]["rows"][0]["reason"])

    def test_normal_entry_includes_review_not_just_report(self):
        import one_click_rm

        put(self.report, dict(items=[self.item]))
        (self.folder / "index.html").write_text("ok")
        result = dict(
            report=str(self.report),
            summary=dict(total=1, with_candidates=1, draft_images=1),
            status="ok",
        )
        with patch("rm_ui_autoflow.run_review", return_value=result):
            msg = one_click_rm.review_game_ui(self.src, self.dest, self.work)
        self.assertIn("复核游戏贴图", msg)
        self.assertTrue((self.dest / "复核游戏贴图.lnk").is_file())

    def test_distinct_chinese_proposals_require_individual_approval(self):
        self.item["rows"][0].update(reasons=["translation_conflict"],
                                    alternatives=["返回", "回去"], alternate_target="回去")
        self.item["tentative"] = True
        s = self.open()
        self.assertFalse(s.items[0]["recommended"])
        self.assertEqual(s.items[0]["rows"][0]["alternatives"], ["返回", "回去"])
        self.assertIn("译法", s.items[0]["message"])
        s.apply_recommended()
        self.assertTrue(self.source.samefile(self.target))
        s.preview(0, [{"text": "戻る", "target": "回去"}])
        expected = s.items[0]["draft"].read_bytes()
        s.apply(0)
        self.assertEqual(decode_image(self.target, self.key)[0], expected)
        s.undo(0)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_confirm_detaches_junction_recovers_original_and_revokes_reuse(self):
        s = self.open()
        self.assertEqual(s.items[0]["status"], "pending")
        self.assertEqual(self.target.read_bytes(), self.original)
        s.apply(0)
        self.assertEqual(self.target.read_bytes(), self.draft)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertFalse(self.target.resolve().is_relative_to(self.src))
        import rm_ui_session as review

        self.target.write_bytes(self.original)
        info = review.prepare(self.src, self.dest, self.work)
        self.assertEqual(info["applied"], 1)
        self.assertEqual(self.target.read_bytes(), self.draft)
        review.Session(self.work).undo(0)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertFalse(review.prepare(self.src, self.dest, self.work)["applied"])

    def test_keep_is_persistent_without_touching_media(self):
        s = self.open()
        s.keep(0)
        import rm_ui_session as review

        self.assertEqual(review.Session(self.work).items[0]["status"], "kept")
        self.assertTrue(self.source.samefile(self.target))
        self.assertEqual(review.prepare(self.src, self.dest, self.work)["kept"], 1)
        s.undo(0)
        self.assertEqual(s.items[0]["status"], "pending")

    def test_tampered_draft_or_stale_report_cannot_write(self):
        s = self.open()
        (self.folder / self.item["draft"]).write_bytes(picture("别的"))
        with self.assertRaises(Exception):
            s.apply(0)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.report.write_text("{}")
        with self.assertRaises(Exception):
            s.keep(0)

    def test_custom_change_between_preview_and_undo_is_never_overwritten(self):
        s = self.open()
        s.apply(0)
        self.target.write_bytes(b"user")
        with self.assertRaises(Exception):
            s.undo(0)
        import rm_ui_session as review

        self.assertEqual(review.prepare(self.src, self.dest, self.work)["applied"], 0)
        self.assertEqual(self.target.read_bytes(), b"user")
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_changed_source_is_not_authorized(self):
        s = self.open()
        self.source.write_bytes(encode_image(picture("変更"), True, self.key))
        with self.assertRaises(Exception):
            s.apply(0)
        self.assertTrue(self.target.samefile(self.source))

    def test_batch_requires_evidence_and_never_uses_a_model_verifying_itself(self):
        self.item["rows"][0]["term_evidence"] = []
        s = self.open()
        self.assertFalse(s.items[0]["recommended"])
        s.apply_recommended()
        self.assertTrue(self.target.samefile(self.source))

    def test_old_window_cannot_overrule_newer_decision(self):
        s = self.open()
        import rm_ui_session as review

        other = review.Session(self.work)
        s.keep(0)
        with self.assertRaises(Exception):
            other.apply(0)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_preview_is_rebuilt_before_writing_edited_label(self):
        s = self.open()
        s.preview(0, [{"text": "戻る", "target": "回去"}])
        self.assertTrue(self.source.samefile(self.target))
        expected = s.items[0]["draft"].read_bytes()
        self.assertNotEqual(expected, (self.folder / self.item["draft"]).read_bytes())
        s.apply(0)
        self.assertEqual(decode_image(self.target, self.key)[0], expected)
        s.undo(0)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(s.items[0]["status"], "pending")
        self.assertEqual(s.items[0]["draft"].read_bytes(), expected)

    def test_undo_after_a_skipped_scan_reopens_the_review(self):
        import rm_ui_session as review

        s = self.open()
        s.apply_recommended()
        self.assertEqual(self.target.read_bytes(), self.draft)
        saved = review.prepare(self.src, self.dest, self.work)
        self.assertEqual(saved["terms"], {"戻る": "返回"})
        put(
            self.report,
            {
                "items": [
                    {
                        "path": self.rel,
                        "resolved": "applied",
                        "sha256": self.item["sha256"],
                        "rows": [],
                    }
                ]
            },
        )
        review.publish(self.src, self.dest, self.work, self.report)
        with self.assertRaises(ValueError):
            s.undo(0)
        review.Session(self.work).undo(0)
        fresh = review.Session(self.work)
        self.assertEqual(fresh.items[0]["status"], "pending")
        fresh.apply(0)
        self.assertEqual(self.target.read_bytes(), self.draft)
        self.assertEqual(len(list(self.dest.glob("*.lnk"))), 1)

    def test_reconcile_when_interrupted_after_the_file_swap(self):
        import rm_ui_session as review

        s = self.open()
        with (
            patch.object(s.store, "record", side_effect=OSError("interrupted")),
            self.assertRaises(OSError),
        ):
            s.apply(0)
        self.assertEqual(self.target.read_bytes(), self.draft)
        fresh = review.Session(self.work)
        self.assertEqual(fresh.items[0]["status"], "applied")
        fresh.undo(0)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_completed_asset_does_not_open_ocr_or_translation(self):
        import game_ui_review as scan
        from types import SimpleNamespace

        prior = self.work / "old.json"
        put(
            prior,
            dict(
                resolved={self.rel: {"sha256": self.item["sha256"], "status": "kept"}}
            ),
        )
        out = self.work / "scan"
        opts = SimpleNamespace(
            source=self.src,
            output=out,
            glossary=None,
            actors=None,
            target_actors=None,
            scope="all",
            resolved_ui=prior,
            detect_only=False,
        )
        with (
            patch.object(scan, "Reader", side_effect=AssertionError("unexpected OCR")),
            patch.object(
                scan, "endpoint", side_effect=AssertionError("unexpected translation")
            ),
        ):
            self.assertEqual(scan.execute(opts), 0)
        self.assertEqual(
            json.loads((out / "report.json").read_text("utf8"))["items"][0]["resolved"],
            "kept",
        )
