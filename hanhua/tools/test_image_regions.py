"""Work-local, reversible page repairs. Never load a model in unit tests."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

import image_text_review as im


def content(path):
    return path.read_bytes() if path.exists() else None


def fake_regions(tmp, base, rows):
    with Image.open(base) as img:
        result = img.convert("RGB")
    for row in rows:
        # Deliberate spill. The compositor must use only the requested region.
        x, y, r, b = row["box"]
        ImageDraw.Draw(result).rectangle((x-5, y-5, r+5, b+5), fill="#234abc")
    out = tmp / "marked.png"
    result.save(out)
    return out, [{"id": row["id"], "translation": row["translation"], "box": row["box"]} for row in rows]


class Regions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        for name in ("typeset_in", "ocr_sidecars", "out"):
            (self.work / name).mkdir()
        self.data = self.work / "ocr_sidecars"
        self.a, self.b = "a.png", "b.png"
        self.dest = self.work / "out" / self.a
        for i, name in enumerate([self.a, self.b]):
            for k, directory in enumerate(("typeset_in", "out")):
                img = Image.new("RGB", (300, 240), (245-i, 246-k, 250))
                ImageDraw.Draw(img).text((5, 5), "original", fill="black")
                img.save(self.work / directory / name)
        self.original = self.dest.read_bytes()
        # A successful undo returns to an eligible automatic render.
        im.record_outputs(self.work, list((self.work/"typeset_in").glob("*.png")))
        (self.work / "translations.json").write_text(json.dumps({"はい": "是", "いいえ": "否"}))
        self.ocr = self.data / "a_ocr.json"
        self.ocr.write_text(json.dumps([{"id": 4, "text": "行こう"}, {"id": 5, "text": "行こう"}]))
        self.side = self.data / "b_translations.txt"
        self.side.write_text("[b.png]\n-- 1 --\ntext: はい\ntrans: \ncoords: [3,6,83,6,83,36,3,36]\n"
                             "-- 2 --\ntext: いいえ\ntrans: \ncoords: [3,60,83,60,83,90,3,90]\n", "utf8")
        self.box = [45, 36, 155, 97]
        self.style = {"font": "yahei", "size": 18, "direction": "horizontal",
                      "align": "left", "ink": "#ffffff", "outline": "#000000"}
        self.open()

    def open(self):
        self.s = im.ImageReview(self.work)
        self.ids = [r["id"] for r in self.s.rows() if r["file"] == self.b and not r.get("manual")]

    def test_manual_location_keeps_old_identity_and_resolves_only_one_hint(self):
        import vision_review as vr
        prior = self.ids[:]
        opts = self.s.region_options(self.a)
        self.assertEqual(len(opts), 2)
        self.assertNotEqual(opts[0]["ref"], opts[1]["ref"])
        key = self.s.add_region(self.a, self.box, "行こう", reference=opts[1]["ref"])
        self.assertFalse(self.s._current_rows()[key]["locked"])
        self.assertTrue(self.s._current_rows()[key]["warnings"])
        self.assertIn(self.a, im.protected_pages(self.work))
        self.s.edit(key, "出发吧")
        self.s.add_region(self.b, [100, 20, 192, 54], "隣の声", "旁白")
        self.open()
        self.assertEqual(self.ids, prior)
        self.assertEqual(self.s._current_rows()[key]["translation"], "出发吧")
        self.assertEqual([r["ref"] for r in self.s.region_options(self.a)], [opts[0]["ref"]])
        self.assertFalse(self.s.pages[self.a]["empty"])
        self.assertEqual(len(vr.comic_targets(self.s, self.a)), 2)
        self.assertTrue(self.s.pending(self.a))
        self.assertEqual(self.dest.read_bytes(), self.original)
        self.s.revert(key)
        self.open()
        self.assertEqual(len(self.s.region_options(self.a)), 2)
        self.assertNotIn(key, self.s.locations)
        self.assertFalse(self.s.pending(self.a))

    def test_adding_an_adjacent_manual_box_never_trims_an_approved_mit_crop(self):
        # The approved bubble's ink extends beyond its detected rectangle (like an MIT outline).
        def paint(tmp,page,edits):
            result=tmp/"auto.png"
            with Image.open(page["dest"]) as img:
                draw=ImageDraw.Draw(img)
                draw.rectangle((6,7,101,31),fill="black")
                img.save(result)
            return result,[]
        original_key=self.ids[0]
        self.s.edit(original_key,"好的")
        with patch.object(self.s,"_render",side_effect=paint):
            self.s.commit_preview(self.s.preview(self.b))
        target=self.work/"out"/self.b
        approved=target.read_bytes()
        self.open()
        foreign=self.s.add_region(self.b,[101,46,182,87],"走る","跑")
        with patch.object(self.s,"_render_regions",side_effect=fake_regions):
            self.s.commit_preview(self.s.preview(self.b))
        with Image.open(io.BytesIO(approved)) as prior,Image.open(target) as out:
            delta=ImageChops.difference(prior,out)
            self.assertEqual(delta.getbbox(),(101,46,182,87))
        self.s.revert(foreign)
        self.s.commit_preview(self.s.preview(self.b))
        self.assertEqual(target.read_bytes(),approved)
        self.s.add_region(self.b,[94,8,152,28],"影","影子")
        with patch.object(self.s,"_render_regions",side_effect=fake_regions),self.assertRaises(ValueError):
            self.s.preview(self.b)
        self.assertEqual(target.read_bytes(),approved)

    def test_only_crop_undo_and_multiple_edits(self):
        key = self.s.add_region(self.a, self.box, "行こう", "走吧")
        with patch.object(self.s, "_render_regions", side_effect=fake_regions):
            preview = self.s.preview(self.a)
        self.assertEqual(self.dest.read_bytes(), self.original)
        with Image.open(io.BytesIO(preview.data)) as new, Image.open(self.dest) as old:
            self.assertEqual(list(ImageChops.difference(old, new).getbbox()), self.box)
        self.s.commit_preview(preview)
        self.open()
        self.assertFalse(self.s.pending(self.a))
        other = self.s.add_region(self.a, [161, 90, 277, 140], "また", "回头见")
        with patch.object(self.s, "_render_regions", side_effect=fake_regions) as call:
            self.s.commit_preview(self.s.preview(self.a))
            self.assertEqual([r["id"] for r in call.call_args.args[2]], [other])
        self.s.revert(other)
        with patch.object(self.s, "_render_regions", side_effect=AssertionError("unchanged crop")):
            self.s.commit_preview(self.s.preview(self.a))
        self.assertEqual(self.dest.read_bytes(), preview.data)
        self.s.revert(key)
        self.s.commit_preview(self.s.preview(self.a))
        self.assertEqual(self.dest.read_bytes(), self.original)
        self.assertFalse(self.s.pending(self.a))
        self.assertNotIn(self.a, im.protected_pages(self.work))

    def test_selected_style_is_reversible_and_not_a_new_translation(self):
        a, b = self.ids
        self.s.save_style("选项", self.style)
        self.s.apply_style([a], self.style)
        self.open()
        rows = self.s._current_rows()
        self.assertEqual(rows[a]["translation"], "是")
        self.assertEqual(rows[a]["style"]["align"], "left")
        self.assertFalse(rows[b].get("style"))
        self.assertEqual(self.s.state["style_presets"]["选项"]["size"], 18)
        self.assertFalse(self.s.memory_records())
        self.assertTrue(self.s.pending(self.b))
        with patch.object(self.s, "_render_regions", side_effect=fake_regions):
            self.s.commit_preview(self.s.preview(self.b))
        self.s.undo_style()
        self.assertFalse(self.s._current_rows()[a].get("style"))
        self.assertTrue(self.s.pending(self.b))
        self.s.commit_preview(self.s.preview(self.b))
        self.assertFalse(self.s.pending(self.b))
        self.s.apply_style([a, b], self.style)
        self.s.edit(a, "确定")
        self.assertEqual(self.s._current_rows()[a]["style"]["size"], 18)
        with self.assertRaises(ValueError):
            self.s.undo_style()
        self.assertEqual(self.s._current_rows()[a]["translation"], "确定")

    def test_no_partial_update_for_locked_pinned_or_kept(self):
        a, b = self.ids
        for action in (self.s.protect_here, self.s.keep_here, lambda k: self.s.edit(k, "不行")):
            action(b)
            old = copy.deepcopy(self.s.state)
            with self.assertRaises(ValueError):
                self.s.apply_style([a, b], self.style)
            self.assertEqual(self.s.state, old)
            self.s.revert(b)
        with self.assertRaises(ValueError):
            self.s.apply_style([], self.style)

    def test_guard_stale_inputs_duplicates_malformed_styles_and_coordinates(self):
        original = content(self.s.review_path)
        for box in ([0, 0, 301, 99], [4, 40, 4, 42], [True, 0, 5, 23], [3.5, 1, 45, 36], [-1, 4, 65, 9]):
            with self.assertRaises(ValueError):
                self.s.add_region(self.a, box, "字")
        with self.assertRaises(ValueError):
            self.s.add_region(self.b, [4, 4, 60, 24], "重叠")
        for invalid in ({"font": "../evil.ttf"}, {"size": -8}, {"size": True},
                        {"ink": "red"}, {"direction": "mirror"}, {"align": "far"}, {"typo": 7}):
            with self.assertRaises(ValueError):
                self.s.save_style("bad", invalid)
        self.assertEqual(content(self.s.review_path), original)
        self.ocr.write_text("[]")
        with self.assertRaises(ValueError):
            self.s.add_region(self.a, self.box, "違う")
        self.open()
        self.dest.write_bytes(b"external")
        with self.assertRaises(ValueError):
            self.s.add_region(self.a, self.box, "字")
        self.assertEqual(content(self.s.review_path), original)

    def test_crop_restore_no_model_and_stale_preview(self):
        k = self.s.add_region(self.a, [0, 0, 80, 44], "", action="restore")
        with patch.object(self.s, "_render_regions", side_effect=AssertionError("no GPU")):
            p = self.s.preview(self.a)
        self.assertNotEqual(p.data, self.original)
        self.assertFalse(self.s.memory_records())
        self.s.revert(k)
        with self.assertRaises(ValueError):
            self.s.commit_preview(p)
        self.assertEqual(self.dest.read_bytes(), self.original)

    def test_manual_edit_preserves_notes_and_does_not_relearn_forgotten_examples(self):
        key = self.s.add_region(self.a, self.box,"行こう","出发")
        self.s.edit(key,"出发",note="主动提议")
        self.s.forget_example(key)
        other = self.s.add_region(self.a,[45,36,163,97],"行こう","出发",replacing=key)
        self.assertEqual(self.s._current_rows()[other]["note"],"主动提议")
        self.assertFalse(self.s.memory_records())
        self.s.protect_here(other)
        with self.assertRaises(ValueError):
            self.s.add_region(self.a,self.box,"行こう","走吧",replacing=other)

    def test_cached_preview_checks_baseline_and_new_edits(self):
        key = self.s.add_region(self.a,self.box,"行こう","一起走")
        with patch.object(self.s,"_render_regions",side_effect=fake_regions) as render:
            initial = self.s.preview(self.a)
            self.assertEqual(self.s.preview(self.a).data,initial.data)
            self.assertEqual(render.call_count,1)
            self.s.edit(key,"走吧")
            self.s.preview(self.a)
            self.assertEqual(render.call_count,2)
            self.dest.write_bytes(b"foreign")
            with self.assertRaises(ValueError):
                self.s.preview(self.a)
            self.assertEqual(render.call_count,2)

    def test_no_second_output_with_same_stem_may_be_overwritten(self):
        image=self.work/"out/a.bmp"
        Image.new("RGB",(300,240),"green").save(image)
        self.open()
        with self.assertRaises(ValueError):
            self.s.add_region(self.a,self.box,"行こう","一起走")
        self.assertEqual(self.dest.read_bytes(),self.original)

    def test_unavailable_and_remote_model_leave_draft(self):
        k = self.s.add_region(self.a, self.box, "行こう")
        with patch("translate_direct.load_local", return_value=("https://example.invalid", "", "unused")), \
             patch("local_qwen.translate_chat", side_effect=AssertionError("no HTTP")):
            with self.assertRaises(ValueError):
                self.s.retry(k)
        self.assertFalse(self.s._current_rows()[k]["translation"])
        self.assertFalse(self.s.memory_records())
        with patch("translate_direct.load_local", return_value=("http://127.0.0.1:9100/v1", "", "sakura")), \
             patch("local_qwen.translate_chat", return_value=["出发吧"]), \
             patch.dict("os.environ", {"HANHUA_REVIEW_PREPARE": "0"}):
            self.assertEqual(self.s.retry(k), "出发吧")
        self.assertFalse(self.s._current_rows()[k]["translation"])
        self.assertEqual(self.dest.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
