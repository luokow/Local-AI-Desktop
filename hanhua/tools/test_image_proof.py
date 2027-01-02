"""Synthetic albums only. Render tests substitute the external MIT process."""
import csv
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

import image_proof as proof
import test_image_text_review as fixtures


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header, *rows = csv.reader(stream)
    return header, rows


def write(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


class ProofTests(unittest.TestCase):
    def setUp(self):
        self.sample = fixtures.ImageMemoryTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.sample.automatic_output()
        self.state = self.sample.state
        self.work = self.state.work
        self.ids = [r["id"] for r in self.state.rows()]

    def roundtrip(self, edits, **scope):
        path, _ = proof.export_sheet(self.state, **scope)
        header, rows = read(path)
        for i, text in edits.items():
            rows[i][4] = text
        write(path, header, rows[::-1])
        return path

    def test_reordered_suggestions_do_not_touch_same_text_or_write_on_preview(self):
        path = self.roundtrip({1: "可以", 3: "不是，\n“没关系”", 5: "好的"})
        before = self.state.review_path.read_bytes()
        sheet = proof.preview_sheet(self.state, path)
        self.assertEqual(sheet.unchanged, 3)
        self.assertEqual([c.proposed for c in sheet.changes], ["好的", "不是，\n“没关系”", "可以"])
        self.assertEqual(self.state.review_path.read_bytes(), before)
        proof.apply_sheet(self.state, sheet, [self.ids[3]])
        self.sample.reopen()
        self.assertEqual([r["translation"] for r in self.sample.lines], ["好", "不是，\n“没关系”", "好"])
        self.assertEqual([r["locked"] for r in self.sample.lines], [False, True, False])
        self.assertEqual([p for p in self.sample.state.pages if self.sample.state.pending(p)], ["a.png"])
        replay = proof.preview_sheet(self.sample.state, path)
        self.assertNotIn(self.ids[3], [c.key for c in replay.changes if c.ready])

    def test_explicit_suggestion_equal_to_an_unconfirmed_reference_can_be_picked_once(self):
        # Page one really has a record of its ordinary lettering.
        source = self.work / "typeset_in"
        fixtures.review.record_outputs(self.work, [source / "a.png", source / "b.png"], matches={})
        ocr = self.work / "ocr_sidecars/b_translations.txt"
        ocr.write_text(ocr.read_text("utf8").replace("20,90", "22,90").replace("20,131", "22,131"), "utf8")
        self.sample.reopen()
        self.state = self.sample.state
        key = self.state.rows()[5]["id"]
        self.assertNotEqual(key, self.ids[5])
        self.check_same_suggestion(key)
        self.assertEqual(self.sample.state.rows()[-1]["status"], "needs_review")

    def test_same_suggestion_needs_a_decision_only_where_the_old_word_is_unknown(self):
        # Leave the second page with only its old output index.
        fixtures.review.record_outputs(self.work, [self.work / "typeset_in/a.png"], matches={})
        self.sample.reopen()
        self.state = self.sample.state
        self.check_same_suggestion(self.ids[5])

    def check_same_suggestion(self, key):
        # An empty cell is no request. The same wording on page one is already known.
        blank = proof.preview_sheet(self.state, self.roundtrip({}))
        self.assertEqual((blank.changes, blank.unchanged), ((), 6))
        path = self.roundtrip({1: "好", 5: "好"})
        before = self.state.review_path.read_bytes()
        sheet = proof.preview_sheet(self.state, path)
        self.assertEqual([c.key for c in sheet.changes if c.ready], [key])
        self.assertEqual(sheet.unchanged, 5)
        self.assertEqual(self.state.review_path.read_bytes(), before)
        self.assertEqual(proof.apply_sheet(self.state, sheet, [key]), 1)
        self.sample.reopen()
        received = self.sample.state
        self.assertFalse(received.pending("a.png"))
        self.assertTrue(received.pending("b.png"))
        self.assertEqual(list(received.state["overrides"]), [key])
        self.assertFalse(proof.preview_sheet(received, path).changes)
        self.assertEqual(proof.undo_sheet(received), 1)
        self.assertFalse(received.pending("b.png"))

    def test_replaced_page_pin_style_and_other_edition_do_not_block_safe_row(self):
        path = self.roundtrip({i: f"建议{i}" for i in range(6)})
        self.state.protect_here(self.ids[1])
        self.state.apply_style([self.ids[2]], {"size": 22})
        self.state.edit(self.ids[0], "新译")
        Image.new("RGB", (360, 420), "pink").save(self.work / "typeset_in/b.png")
        self.sample.reopen()
        state = self.sample.state
        sheet = proof.preview_sheet(state, path)
        self.assertEqual([c.key for c in sheet.changes if c.ready], [self.ids[3]])
        self.assertEqual(sum(bool(c.conflict) for c in sheet.changes), 5)
        before = state.review_path.read_bytes()
        with self.assertRaises(ValueError):
            proof.apply_sheet(state, sheet, [self.ids[1], self.ids[3]])
        self.assertEqual(before, state.review_path.read_bytes())
        proof.apply_sheet(state, sheet, [self.ids[3]])
        self.sample.reopen()
        rows = self.sample.state.rows()
        self.assertEqual([r["translation"] for r in rows], ["新译", "好", "抱歉", "建议3", "去吗？", "好"])
        self.assertEqual(rows[2]["style"]["size"], 22)
        self.assertTrue(rows[1]["pinned"])

    def test_wrong_ids_edited_baseline_unknown_format_and_duplicates(self):
        path = self.roundtrip({i: f"建议{i}" for i in range(6)})
        header, rows = read(path)
        for index, column in enumerate([5, 6, 2, 9]):
            rows[index][column] = "other"
        rows.append(rows[4])
        write(path, header, rows)
        sheet = proof.preview_sheet(self.state, path)
        self.assertEqual([c.key for c in sheet.changes if c.ready], [self.ids[0]])
        self.assertEqual(sum(bool(c.conflict) for c in sheet.changes), 6)
        for bad in ([header[::-1], *rows], [header, *rows, ["truncated"]], [header]):
            write(path, bad[0], bad[1:])
            with self.assertRaises(ValueError):
                proof.preview_sheet(self.state, path)

    def test_stale_sheet_recheck_and_interrupted_save_leave_no_phantom_decisions(self):
        path = self.roundtrip({1: "好呀", 3: "没事"})
        before = self.state.review_path.read_bytes()
        sheet = proof.preview_sheet(self.state, path)
        chosen = [self.ids[1], self.ids[3]]
        with patch("image_text_review._atomic_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                proof.apply_sheet(self.state, sheet, chosen)
        self.assertEqual(self.state.review_path.read_bytes(), before)
        self.assertFalse(self.state.pending("a.png"))
        path.write_bytes(path.read_bytes().replace("好呀".encode(), "不行".encode()))
        with self.assertRaises(ValueError):
            proof.apply_sheet(self.state, sheet, chosen)
        sheet = proof.preview_sheet(self.state, path)
        changed = self.work / "ocr_sidecars/a_translations.txt"
        # Moving only the top-left vertex inward leaves the OCR bounding box unchanged.
        original = changed.read_text(encoding="utf8")
        changed.write_text(original.replace("20,10,", "21,10,"), encoding="utf8")
        self.assertTrue(all(c.ready for c in proof.preview_sheet(self.state, path).changes))
        changed.write_text(original.replace("20,10,", "19,10,"), encoding="utf8")
        with self.assertRaises(ValueError):
            proof.apply_sheet(self.state, sheet, chosen)
        self.assertEqual(self.state.review_path.read_bytes(), before)

    def test_identical_album_elsewhere_and_replaced_translation_map(self):
        path = self.roundtrip({1: "好呀", 2: "抱歉了"})
        other = fixtures.ImageMemoryTests()
        other.setUp()
        self.addCleanup(other.doCleanups)
        proof.export_sheet(other.state)
        self.assertFalse(any(c.ready for c in proof.preview_sheet(other.state, path).changes))
        (self.work / "translations.json").write_text('{"いいよ":"不错","すみません":"抱歉"}', encoding="utf8")
        self.sample.reopen()
        changes = proof.preview_sheet(self.sample.state, path).changes
        self.assertEqual([c.key for c in changes if c.ready], [self.ids[2]])

    def test_speaker_change_invalidates_only_that_bubbles_proposal(self):
        from character_memory import Book, profile

        first, second = self.ids[1], self.ids[5]
        book = Book(self.state)
        speaker = book.link(profile("ユキ", "阿雪"), second, "voice")
        book.save(speaker)
        path = self.roundtrip({1: "第一页建议", 5: "原角色建议"})
        self.assertNotIn("阿雪", path.read_text("utf-8-sig"))
        self.assertEqual(sum(c.ready for c in proof.preview_sheet(self.state, path).changes), 2)
        Book(self.state).remove(speaker["id"])
        book = Book(self.state)
        book.save(book.link(profile("アキ", "阿秋"), second, "voice"))
        self.sample.reopen()
        state = self.sample.state
        sheet = proof.preview_sheet(state, path)
        self.assertEqual([c.key for c in sheet.changes if c.ready], [first])
        self.assertEqual([c.key for c in sheet.changes if c.conflict], [second])
        with self.assertRaises(ValueError):
            proof.apply_sheet(state, sheet, [second])
        proof.apply_sheet(state, sheet, [first])
        self.assertEqual([r["translation"] for r in state.rows() if r["source"] == "いいよ"],
                         ["第一页建议", "好", "好"])
        self.assertNotIn(second, state.state["overrides"])

    def test_safe_cells_no_metadata_and_narrow_export(self):
        dangerous = ' \t＝1,"x"\n+2'
        self.state.edit(self.ids[1], dangerous, note=r"API_KEY=private D:\never\export")
        path, count = proof.export_sheet(self.state, bubble=self.ids[1])
        self.assertEqual(count, 1)
        _, rows = read(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][3], "· " + dangerous)
        self.assertEqual(rows[0][2], "いいよ")
        data = path.read_text(encoding="utf-8-sig")
        for hidden in ("never", "private", "行きますか", "a.png", str(self.work)):
            self.assertNotIn(hidden, data)
        for unsafe in (r"凭据 sk-example123456", r"D:\me\paper", "foo\nAPI_KEY=abcdef", r"\\host\folder\file"):
            self.state.edit(self.ids[3], unsafe)
            with self.assertRaises(ValueError):
                proof.export_sheet(self.state)
        self.assertEqual(list(path.parent.glob("*.csv")), [path])

    def test_undo_proof_after_reopen_preserves_later_correction_and_other_batches(self):
        path = self.roundtrip({1: "好呀", 5: "好哟"})
        sheet = proof.preview_sheet(self.state, path)
        proof.apply_sheet(self.state, sheet, [self.ids[1], self.ids[5]])
        self.sample.reopen()
        self.assertEqual(proof.undo_sheet(self.sample.state), 2)
        self.sample.reopen()
        self.assertEqual([r["translation"] for r in self.sample.lines], ["好", "好", "好"])
        proof.apply_sheet(self.sample.state, sheet, [self.ids[1], self.ids[5]])
        self.sample.state.edit(self.ids[5], "不用啦")
        with self.assertRaises(ValueError):
            proof.undo_sheet(self.sample.state)
        self.sample.reopen()
        self.assertEqual([r["translation"] for r in self.sample.lines], ["好呀", "好", "不用啦"])

    def test_failed_single_undo_cannot_erase_second_page_proof_on_next_save(self):
        first, second = self.ids[1], self.ids[5]
        path = self.roundtrip({5: "第二页校对"})
        proof.apply_sheet(self.state, proof.preview_sheet(self.state, path), [second])
        saved = self.state.review_path.read_bytes()
        with patch("image_text_review._atomic_json", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.state.revert(second)
        self.assertEqual(self.state.review_path.read_bytes(), saved)
        self.state.edit(first, "第一页手改")
        self.sample.reopen()
        self.assertEqual([r["translation"] for r in self.sample.lines], ["第一页手改", "好", "第二页校对"])
        self.assertEqual(proof.undo_sheet(self.sample.state), 1)
        self.sample.reopen()
        self.assertEqual([r["translation"] for r in self.sample.lines], ["第一页手改", "好", "好"])

    def test_unrecognized_local_review_version_and_external_change(self):
        path = self.roundtrip({1: "好呀", 5: "好哟"})
        sheet = proof.preview_sheet(self.state, path)
        dest = self.work / "out/b.png"
        Image.new("RGB", (360, 420), "green").save(dest)
        after = dest.read_bytes()
        with self.assertRaises(ValueError):
            proof.apply_sheet(self.state, sheet, [self.ids[1], self.ids[5]])
        self.assertFalse(self.state.pending("a.png"))
        self.assertEqual(after, dest.read_bytes())
        self.state.state["version"] = 2
        self.state.save()
        self.sample.reopen()
        with self.assertRaises(ValueError):
            proof.preview_sheet(self.sample.state, path)

    def test_reordered_detector_and_renamed_page_still_bind_by_identity(self):
        path = self.roundtrip({3: "没关系"})
        f = self.work / "ocr_sidecars/a_translations.txt"
        header, boxes = f.read_text("utf8").split("\n", 2)[1:]
        f.write_text(header + "\n" + "\n\n".join(reversed(boxes.strip().split("\n\n"))), "utf8")
        for folder, ext in (("typeset_in", ".png"), ("out", ".png"), ("ocr_sidecars", "_translations.txt")):
            (self.work / folder / ("a" + ext)).rename(self.work / folder / ("z" + ext))
        self.sample.reopen()
        sheet = proof.preview_sheet(self.sample.state, path)
        change, = sheet.changes
        self.assertTrue(change.ready, change)
        self.assertEqual(change.key, self.ids[3])
        self.assertIn("z.png", change.place)
        proof.apply_sheet(self.sample.state, sheet, [self.ids[3]])
        self.sample.reopen()
        self.assertEqual([r["translation"] for r in self.sample.lines], ["好", "好", "没关系"])

    def test_proof_to_local_render_request_actual_png_reopen_and_undo(self):
        import json
        from types import SimpleNamespace
        import mit_review_local
        import typeset_ocr_local

        path = self.roundtrip({3: "没关系"})
        target = self.work / "out/a.png"
        source = self.work / "typeset_in/a.png"
        neighbor = self.work / "out/b.png"
        original, old, other = source.read_bytes(), target.read_bytes(), neighbor.read_bytes()
        proof.apply_sheet(self.state, proof.preview_sheet(self.state, path), [self.ids[3]])
        self.sample.reopen()
        state = self.sample.state

        def render(tmp, src, dest, *, trans, review_regions):
            self.assertEqual((src / "a.png").read_bytes(), original)
            edits = json.loads(review_regions.read_text("utf8"))
            self.assertEqual(edits, [dict(id=self.ids[3], source="いいよ", translation="没关系", box=[20, 250, 90, 291])])
            regions = [SimpleNamespace(text="いいよ", translation="好",
                       lines=[SimpleNamespace(ravel=lambda y=y: (20, y, 90, y, 90, y+41, 20, y+41))])
                       for y in (90, 250)]
            _, matched = mit_review_local.bind(regions, edits)
            self.assertEqual([r.translation for r in regions], ["好", "没关系"])
            review_regions.with_suffix(".matched.json").write_text(json.dumps(matched), encoding="utf8")
            dest.mkdir(exist_ok=True)
            with Image.open(target) as img:
                ImageDraw.Draw(img).rectangle((24, 260, 60, 279), fill="navy")
                ImageDraw.Draw(img).rectangle((24, 100, 60, 119), fill="red")
                img.save(dest / "a.png")
            return 0

        with patch.object(typeset_ocr_local, "run_mit_folder", side_effect=render):
            preview = state.preview("a.png")
        self.assertEqual(target.read_bytes(), old)
        saved = state.commit_preview(preview)
        with Image.open(saved) as output, Image.open(source) as before:
            self.assertEqual(ImageChops.difference(output, before).getbbox(), (24, 260, 61, 280))
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(neighbor.read_bytes(), other)
        self.sample.reopen()
        self.assertFalse(self.sample.state.pending("a.png"))
        proof.undo_sheet(self.sample.state)
        self.sample.state.commit_preview(self.sample.state.preview("a.png"))
        self.assertEqual(target.read_bytes(), old)

    def test_edits_in_reference_column_and_formula_initials(self):
        path = self.roundtrip({})
        header, rows = read(path)
        rows[1][3] = "误改了现译列"
        write(path, header, rows)
        result = proof.preview_sheet(self.state, path)
        self.assertEqual(result.unchanged, 5)
        self.assertEqual(len(result.changes), 1)
        self.assertFalse(result.changes[0].ready)
        for marker in ("=", "+", "-", "@", "＝", "＋", "－", "＠", "\t", "\r", "\n", "\u200b="):
            self.state.edit(self.ids[0], marker + '1",+1')
            output, _ = proof.export_sheet(self.state, bubble=self.ids[0])
            line, = read(output)[1]
            self.assertEqual(len(line), 10)
            self.assertTrue(line[3].startswith("· "), line[3])
        self.state.edit(self.ids[0], "密钥sk-example123456")
        with self.assertRaises(ValueError):
            proof.export_sheet(self.state)

    def test_no_unrequested_rows_on_single_bubble_export_and_no_replacement_on_error(self):
        first, _ = proof.export_sheet(self.state, bubble=self.ids[3])
        before = first.read_bytes()
        second, _ = proof.export_sheet(self.state, bubble=self.ids[3])
        self.assertNotEqual(first, second)
        self.assertEqual(before, second.read_bytes())
        with self.assertRaises(ValueError):
            proof.export_sheet(self.state, page="b.png", bubble=self.ids[3])
        self.assertEqual(first.read_bytes(), before)

    def test_ten_bubbles_seventh_interrupted_and_resumed_without_resubmission(self):
        self.sample.page("d", "#caeedd", ["いいよ"] * 4)
        self.sample.automatic_output()
        state = self.sample.state
        path, count = proof.export_sheet(state)
        self.assertEqual(count, 10)
        header, rows = read(path)
        for i in range(7):
            rows[i][4] = f"收回{i+1}"
        write(path, header, rows[::-1])
        with patch("local_qwen.translate_chat", side_effect=AssertionError("no translation request")), \
             patch("typeset_ocr_local.run_mit_folder", side_effect=AssertionError("no automatic render")):
            first = proof.preview_sheet(state, path)
            self.assertEqual((len(first.changes), first.unchanged), (7, 3))
            saved = [row[7][1:] for row in rows[:6]]
            proof.apply_sheet(state, first, saved)
            before = state.review_path.read_bytes()
            with patch("image_text_review._atomic_json", side_effect=OSError("interrupted")), self.assertRaises(OSError):
                proof.apply_sheet(state, proof.preview_sheet(state, path), [rows[6][7][1:]])
            self.assertEqual(before, state.review_path.read_bytes())
            self.sample.reopen()
            state = self.sample.state
            resumed = proof.preview_sheet(state, path)
            self.assertEqual([c.proposed for c in resumed.changes], ["收回7"])
            self.assertEqual(set(state.state["overrides"]), set(saved))
            proof.apply_sheet(state, resumed, [rows[6][7][1:]])
            self.sample.reopen()
            self.assertEqual(len(self.sample.state.state["overrides"]), 7)
            self.assertFalse(proof.preview_sheet(self.sample.state, path).changes)
            self.assertEqual([r["translation"] for r in self.sample.state.rows()][7:], ["好", "好", "好"])
