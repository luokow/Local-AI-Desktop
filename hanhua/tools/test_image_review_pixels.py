"""The translation shown in review and the pixels in the saved page must agree."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

import image_text_review as review
import mit_review_local
import typeset_ocr_local


PAGE = "02.png"
NEIGHBOUR = (36, 22, 160, 66)
TARGET = (36, 96, 160, 140)
SOURCE = "いいよ"
COMMON, CONTEXT, OTHER = "可以", "没事", "好啊"


def lettering(image, box, text):
    # Distinct, readable ink even on a test machine without CJK fonts.
    label = {SOURCE: "SOURCE", COMMON: "OK", CONTEXT: "NEVER MIND", OTHER: "SURE"}[text]
    image.paste("white", box)
    ImageDraw.Draw(image).text((box[0] + 8, box[1] + 12), label, fill="black")


class ReviewPixels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "album"
        for sub in ("typeset_in", "ocr_sidecars", "out"):
            (self.work / sub).mkdir(parents=True)
        self.table = self.work / "translations.json"
        self.table.write_text(json.dumps({SOURCE: COMMON}), "utf8")
        self.dest = self.work / "out" / PAGE
        self.source = self.work / "typeset_in" / PAGE
        self.other = self.dest.with_name("01.png")
        for sub in ("typeset_in", "out"):
            Image.new("RGB", (200, 170), "wheat").save(self.work / sub / "01.png")
        image = Image.new("RGB", (200, 170), "ivory")
        for box in (NEIGHBOUR, TARGET):
            lettering(image, box, SOURCE)
        image.save(self.source)
        lettering(image, NEIGHBOUR, COMMON)
        lettering(image, TARGET, CONTEXT)
        image.save(self.dest)
        self.base = image
        (self.work / "ocr_sidecars/02_translations.txt").write_text(
            "[02.png]\n-- 6 --\ntext: いいよ\ntrans:\ncoords: [36,22,160,22,160,66,36,66]\n"
            "-- 7 --\ntext: いいよ\ntrans:\ncoords: [36,96,160,96,160,140,36,140]\n", "utf8")
        state = review.ImageReview(self.work)
        self.neighbour, self.key = [r["id"] for r in state.rows()]
        state.state["initial_context"] = {self.key: {"base": COMMON, "translation": CONTEXT}}
        state.save()
        review.record_outputs(self.work, [self.source], matches={self.key: CONTEXT})
        self.state = review.ImageReview(self.work)
        self.requests = []
        self.stale_ink = None
        render = patch.object(typeset_ocr_local, "run_mit_folder", side_effect=self.render)
        render.start()
        self.addCleanup(render.stop)

    def render(self, tmp, src, dest, *, trans, review_regions):
        self.assertEqual((src / PAGE).read_bytes(), self.source.read_bytes())
        self.assertEqual(trans, self.table)
        edits = json.loads(review_regions.read_text("utf8"))
        self.requests.append(edits)
        regions = [SimpleNamespace(text=SOURCE, translation=COMMON,
                   lines=[SimpleNamespace(ravel=lambda y=y: (36, y, 160, y, 160, y+44, 36, y+44))])
                   for y in (96, 22)]  # Re-detected in reverse order.
        selected, matches = mit_review_local.bind(regions, edits)
        review_regions.with_suffix(".matched.json").write_text(json.dumps(matches), "utf8")
        dest.mkdir()
        with Image.open(self.dest) as img:
            for region in selected:
                lettering(img, TARGET if region is regions[0] else NEIGHBOUR, self.stale_ink or region.translation)
            img.putpixel((5, 160), (220, 10, 5))  # Outside the region, never to be copied.
            img.save(dest / PAGE)
        return 0

    def check_write(self, text):
        s = self.state
        original, prior, other = (p.read_bytes() for p in (self.source, self.dest, self.other))
        s.protect_here(self.neighbour)
        row = s.rows()[1]
        self.assertEqual((row["box_number"], row["translation"], row["global_translation"]), (7, CONTEXT, COMMON))
        s.edit(self.key, text, note="只改第七框")
        before = s.review_path.read_bytes()
        preview = s.preview(PAGE)
        self.assertEqual(s.review_path.read_bytes(), before)
        self.assertEqual(self.dest.read_bytes(), prior)
        self.assertTrue(review.ImageReview(self.work).pending(PAGE))
        path = s.commit_preview(preview)
        reopened = review.ImageReview(self.work)
        self.assertEqual(path, self.dest)
        self.assertFalse(reopened.pending(PAGE))
        self.assertEqual(reopened.rows()[1]["translation"], text)
        expected = self.base.copy()
        lettering(expected, TARGET, text)
        with Image.open(path) as saved, Image.open(io.BytesIO(preview.data)) as shown:
            self.assertIsNone(ImageChops.difference(saved, expected).getbbox(), "saved page still has old ink")
            self.assertEqual(shown.tobytes(), saved.tobytes())
        self.assertEqual(self.requests, [[dict(id=self.key, source=SOURCE, translation=text, box=list(TARGET))]])
        self.assertEqual(reopened.state["overrides"], json.loads(before)["overrides"])
        self.assertTrue(reopened.rows()[0]["pinned"])
        reopened.revert(self.key)
        reopened.commit_preview(reopened.preview(PAGE))
        self.assertEqual(self.dest.read_bytes(), prior)
        self.assertEqual(review.ImageReview(self.work).rows()[1]["translation"], CONTEXT)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.other.read_bytes(), other)
        self.assertEqual(json.loads(self.table.read_bytes()), {SOURCE: COMMON})

    def test_change_contextual_ink_to_common_translation(self):
        self.check_write(COMMON)

    def old_plain_page(self):
        # A render made before the first review has just a page hash, no saved words.
        lettering(self.base, TARGET, COMMON)
        self.base.save(self.dest)
        self.state.review_path.unlink()
        review.record_outputs(self.work, [self.source])

    def test_old_plain_bubble_needs_ink_even_when_the_edit_matches_todays_dictionary(self):
        self.old_plain_page()
        original, prior, other = (p.read_bytes() for p in (self.source, self.dest, self.other))
        self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
        s = review.ImageReview(self.work)
        self.assertFalse(s.pending(PAGE))
        self.assertEqual(s.rows()[1]["translation"], OTHER)
        s.edit(self.key, OTHER)
        s = review.ImageReview(self.work)
        draft = self.location()
        preview = s.preview(PAGE)
        self.assertEqual(self.dest.read_bytes(), prior)
        saved = s.commit_preview(preview)
        expected = self.base.copy()
        lettering(expected, TARGET, OTHER)
        with Image.open(saved) as image:
            self.assertIsNone(ImageChops.difference(image, expected).getbbox(),
                              "the edited box must say SURE, leaving its neighbour alone")
        self.assertEqual([[r["id"] for r in req] for req in self.requests], [[self.key]])
        self.assertTrue(draft["unpublished_edit"])
        s = review.ImageReview(self.work)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(s.rows()[0]["locked"])
        self.assertEqual(self.location()["review_state"], "reviewable")
        s.revert(self.key)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual(self.dest.read_bytes(), prior)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.other.read_bytes(), other)
        self.assertIn("自动底稿用字未确认，译文待核", review.ImageReview(self.work).pages[PAGE]["problems"])
        self.assertFalse(self.location()["unpublished_edit"])
        self.assertEqual(len(self.requests), 1)

    def test_old_pin_without_lettering_is_reviewable_at_the_bubble_until_reconfirmed(self):
        self.old_plain_page()
        s = review.ImageReview(self.work)
        s.protect_here(self.key)
        # These old fields also describe an unrendered edit followed by a pin.
        # A later dictionary is no evidence for either history.
        self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
        s = review.ImageReview(self.work)
        row, = s.rows(problems_only=True)
        self.assertEqual((self.key, COMMON, True, "needs_review"),
                         (row["id"], row["translation"], row["pinned"], row["status"]))
        self.assertIn("自动底稿用字未确认，译文待核", row["warnings"])
        self.assertTrue(self.location()["needs_review"])
        self.assertFalse(s.pending(PAGE))
        before = self.dest.read_bytes()
        s.edit(self.key, COMMON)
        s = review.ImageReview(self.work)
        self.assertTrue(s.pending(PAGE))
        self.assertFalse(s.rows()[1]["warnings"])
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertEqual(before, self.dest.read_bytes())

    def test_old_plain_lock_alone_keeps_pixels_but_locking_an_edit_keeps_it_pending(self):
        self.old_plain_page()
        s = review.ImageReview(self.work)
        s.protect_here(self.neighbour)
        self.assertFalse(s.pending(PAGE))
        self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
        s = review.ImageReview(self.work)
        self.assertFalse(s.pending(PAGE))
        self.assertEqual([r["translation"] for r in s.rows()], [COMMON, OTHER])
        s.edit(self.key, OTHER)
        s = review.ImageReview(self.work)
        s.protect_here(self.key)
        s = review.ImageReview(self.work)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([[r["id"] for r in req] for req in self.requests], [[self.key]])
        self.assertTrue(all(r["pinned"] for r in review.ImageReview(self.work).rows()))
        self.assertFalse(self.location()["unpublished_edit"])
        expected = self.base.copy()
        lettering(expected, TARGET, OTHER)
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.tobytes(), expected.tobytes())

    def test_legacy_receipt_needs_its_original_dictionary_when_no_snapshot_exists(self):
        # An older typesetter updates the output index but leaves previous matches intact.
        self.state.state.pop("automatic_text")
        self.state.save()
        old = review.ImageReview(self.work)
        self.assertEqual(old.rows()[1]["translation"], CONTEXT)
        self.assertTrue(old.rows()[1]["contextual"])
        old.protect_here(self.key)
        self.assertFalse(old.pending(PAGE))
        old.revert(self.key)

        self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
        self.assertEqual(review.initial_plan(self.work, [self.source]), {})
        relettered = self.base.copy()
        for box in (NEIGHBOUR, TARGET):
            lettering(relettered, box, OTHER)
        relettered.save(self.dest)
        review.record_outputs(self.work, [self.source])
        s = review.ImageReview(self.work)
        row = s.rows()[1]
        self.assertEqual((row["translation"], row["contextual"], row["status"]),
                         (OTHER, False, "needs_review"))
        self.assertFalse(self.location()["unpublished_edit"])
        s.protect_here(self.key)
        self.assertTrue(s.pending(PAGE))
        self.assertEqual(s.rows()[1]["translation"], OTHER)
        s.edit(self.key, CONTEXT)
        s = review.ImageReview(self.work)
        self.assertTrue(self.location()["unpublished_edit"])
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([e["translation"] for e in self.requests[0]], [CONTEXT])
        lettering(relettered, TARGET, CONTEXT)
        with Image.open(self.dest) as actual:
            self.assertEqual(actual.tobytes(), relettered.tobytes())
        self.assertFalse(review.ImageReview(self.work).pending(PAGE))

    def test_legacy_fallback_warning_is_not_a_record_of_the_printed_word(self):
        state = self.state.state
        state.pop("automatic_text")
        warning = "多种语境，沿用通用译文待核"
        state["initial_context"][self.neighbour] = {"base": COMMON, "warning": warning}
        self.state.save()
        s = review.ImageReview(self.work)
        self.assertIn(warning, s.rows()[0]["warnings"])
        self.assertTrue(s.rows()[1]["contextual"])
        s.protect_here(self.neighbour)
        self.assertFalse(s.pending(PAGE))
        s.revert(self.neighbour)
        self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
        s = review.ImageReview(self.work)
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        expected = self.base.copy()
        lettering(expected, NEIGHBOUR, OTHER)
        with Image.open(self.dest) as image:
            self.assertEqual(image.tobytes(), expected.tobytes())
        self.assertFalse(review.ImageReview(self.work).pending(PAGE))

    def test_snapshot_of_a_different_output_cannot_confirm_an_old_context_match(self):
        updated = self.base.copy()
        lettering(updated, TARGET, OTHER)
        updated.save(self.dest)
        # Simulate a render that only refreshed the baseline, leaving older review data.
        review.record_outputs(self.work, [self.source])
        s = review.ImageReview(self.work)
        self.assertEqual((s.rows()[1]["translation"], s.rows()[1]["contextual"]), (COMMON, False))
        self.assertTrue(self.location()["needs_review"])
        s.edit(self.key, CONTEXT)
        s.commit_preview(s.preview(PAGE))
        with Image.open(self.dest) as actual:
            self.assertEqual(actual.tobytes(), self.base.tobytes())

    def test_unconfirmed_context_retains_the_available_reference_but_cannot_approve_ink(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                s = review.ImageReview(self.work)
                if legacy:
                    s.state.pop("automatic_text")
                    s.state.pop("initial_matches")
                else:
                    s.state["initial_matches"][self.key] = None
                s.save()
                self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
                s = review.ImageReview(self.work)
                row = s.rows()[1]
                self.assertEqual((row["translation"], row["global_translation"], row["contextual"]),
                                 (OTHER if legacy else COMMON, OTHER, False))
                self.assertTrue(self.location()["needs_review"])
                s.protect_here(self.key)
                self.assertTrue(self.location()["unpublished_edit"])
                self.assertTrue(self.location()["needs_review"])
                s.revert(self.key)

    def test_common_rewrite_does_not_relabel_restored_context_or_skip_new_lettering(self):
        import fill_ocr_local

        s = self.state
        automatic = self.dest.read_bytes()
        s.edit(self.key, COMMON)
        s.commit_preview(s.preview(PAGE))
        fill_ocr_local.translate_mapping({SOURCE: COMMON}, self.table, rewrite=True,
                                         translate_fn=lambda lines: [OTHER] * len(lines))
        s = review.ImageReview(self.work)
        self.assertEqual(s.rows()[1]["translation"], COMMON)
        s.revert(self.key)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual(self.dest.read_bytes(), automatic)
        s = review.ImageReview(self.work)
        row = s.rows()[1]
        self.assertEqual((row["translation"], row["global_translation"]), (CONTEXT, OTHER))
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([batch[0]["translation"] for batch in self.requests], [COMMON, OTHER])
        expected = self.base.copy()
        lettering(expected, TARGET, OTHER)
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.tobytes(), expected.tobytes())
        self.assertFalse(self.location()["unpublished_edit"])

    def test_third_translation_with_same_source_locked_next_door(self):
        self.check_write(OTHER)

    def shift_target(self):
        ocr = self.work / "ocr_sidecars/02_translations.txt"
        ocr.write_bytes(ocr.read_bytes().replace(b"36,96,160,96,160,140,36,140", b"38,96,162,96,162,140,38,140"))
        s = review.ImageReview(self.work)
        self.key = s.rows()[1]["id"]
        return s

    def test_shifted_bubble_confirming_the_common_word_must_repaint_before_publication(self):
        prior, other = self.dest.read_bytes(), self.other.read_bytes()
        s = self.shift_target()
        self.assertTrue(self.location()["needs_review"])
        self.assertFalse(self.location()["unpublished_edit"])
        s.edit(self.key, COMMON)
        s = review.ImageReview(self.work)
        draft = self.location()
        self.assertTrue(s.pending(PAGE))
        preview = s.preview(PAGE)
        self.assertEqual(self.dest.read_bytes(), prior)
        s.commit_preview(preview)
        s = review.ImageReview(self.work)
        expected = self.base.copy()
        lettering(expected, TARGET, COMMON)
        with Image.open(self.dest) as actual:
            self.assertEqual(ImageChops.difference(actual, expected).getbbox(), None,
                             "the saved bubble still says NEVER MIND instead of OK")
        self.assertTrue(draft["needs_review"] and draft["unpublished_edit"])
        self.assertEqual(self.requests, [[dict(id=self.key, source=SOURCE, translation=COMMON,
                                              box=[38, 96, 162, 140])]])
        self.assertFalse(s.pending(PAGE))
        self.assertEqual(self.location()["review_state"], "reviewable")
        s.revert(self.key)
        self.assertTrue(s.pending(PAGE))
        s.commit_preview(s.preview(PAGE))
        self.assertEqual(self.dest.read_bytes(), prior)
        self.assertTrue(self.location()["needs_review"])
        self.assertFalse(self.location()["unpublished_edit"])
        self.assertEqual(self.other.read_bytes(), other)

    def test_pinning_a_shifted_reference_keeps_the_draft_if_render_returns_old_pixels(self):
        s = self.shift_target()
        s.protect_here(self.key)
        before = self.dest.read_bytes(), s.review_path.read_bytes()
        self.stale_ink = CONTEXT
        with self.assertRaisesRegex(ValueError, "没有写入目标框"):
            s.preview(PAGE)
        self.assertEqual((self.dest.read_bytes(), s.review_path.read_bytes()), before)
        s = review.ImageReview(self.work)
        self.assertTrue(s.rows()[1]["pinned"])
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["needs_review"])
        self.assertTrue(self.location()["unpublished_edit"])

    def test_older_page_with_saved_positions_distinguishes_reordering_from_movement(self):
        self.state.state.pop("automatic_text")
        self.state.save()
        ocr = self.work / "ocr_sidecars/02_translations.txt"
        header, blocks = ocr.read_text("utf8").split("\n", 1)
        top, bottom = blocks.split("-- 7 --")
        ocr.write_text(header + "\n-- 7 --" + bottom + top, "utf8")
        self.assertEqual(self.location()["translation"], CONTEXT)
        self.assertFalse(self.location()["needs_review"])
        ocr.write_text(header + "\n" + blocks, "utf8")
        s = self.shift_target()
        self.assertTrue(self.location()["needs_review"])
        s.protect_here(self.key)
        self.assertTrue(s.pending(PAGE))
        s.commit_preview(s.preview(PAGE))
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())
        self.assertFalse(self.location()["unpublished_edit"])

    def test_replaced_source_cannot_confirm_a_lock_or_absorb_the_previous_edit(self):
        old = self.key
        self.state.edit(old, OTHER)
        Image.new("RGB", self.base.size, "lavender").save(self.source)
        s = review.ImageReview(self.work)
        self.key = s.rows()[1]["id"]
        self.assertNotEqual(self.key, old)
        self.assertTrue(self.location()["needs_review"])
        s.protect_here(self.key)
        s = review.ImageReview(self.work)
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertEqual(s.unmatched[old]["translation"], OTHER)
        self.assertEqual(s.rows()[1]["translation"], COMMON)
        before = self.dest.read_bytes()
        with self.assertRaisesRegex(ValueError, "原图已改变"):
            s.preview(PAGE)
        self.assertEqual(self.dest.read_bytes(), before)

    def test_external_replacement_cannot_confirm_the_previously_published_decision(self):
        s = self.state
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        published = self.dest.read_bytes()
        self.base.save(self.dest)
        replaced = self.dest.read_bytes()
        s = review.ImageReview(self.work)
        self.assertEqual(s.rows()[1]["translation"], OTHER)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["needs_review"])
        self.assertTrue(self.location()["unpublished_edit"])
        with self.assertRaisesRegex(ValueError, "外部修改"):
            s.preview(PAGE)
        self.assertEqual(self.dest.read_bytes(), replaced)
        self.dest.write_bytes(published)
        self.assertFalse(review.ImageReview(self.work).pending(PAGE))
        self.assertEqual(self.location()["review_state"], "reviewable")

    def test_returning_to_old_box_after_retypeset_cannot_revive_the_old_match(self):
        ocr = self.work / "ocr_sidecars/02_translations.txt"
        original = ocr.read_bytes()
        ocr.write_bytes(original.replace(b"36,96,160,96,160,140,36,140", b"38,96,162,96,162,140,38,140"))
        self.table.write_text(json.dumps({SOURCE: OTHER}), "utf8")
        updated = self.base.copy()
        lettering(updated, TARGET, OTHER)
        updated.save(self.dest)
        review.record_outputs(self.work, [self.source], matches={})
        ocr.write_bytes(original)
        s = review.ImageReview(self.work)
        self.assertEqual(s.rows()[1]["translation"], OTHER)
        self.assertFalse(s.rows()[1]["contextual"])
        self.assertTrue(self.location()["needs_review"])

    def test_plain_common_really_is_the_automatic_ink_in_the_other_box(self):
        s = self.state
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        s.edit(self.neighbour, COMMON)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(s.pending(PAGE))
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.tobytes(), self.base.tobytes())

    def test_plain_backup_keeps_its_original_word_after_the_table_is_rewritten(self):
        import fill_ocr_local

        s = self.state
        base = self.dest.read_bytes()
        s.edit(self.neighbour, CONTEXT)
        s.commit_preview(s.preview(PAGE))
        fill_ocr_local.translate_mapping({SOURCE: COMMON}, self.table, rewrite=True,
                                         translate_fn=lambda lines: [OTHER] * len(lines))
        s = review.ImageReview(self.work)
        s.revert(self.neighbour)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual(self.dest.read_bytes(), base)
        s = review.ImageReview(self.work)
        first, second = s.rows()
        self.assertEqual((first["translation"], first["global_translation"]), (COMMON, OTHER))
        self.assertFalse(first["contextual"])
        self.assertEqual(second["translation"], CONTEXT)
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        expected = self.base.copy()
        lettering(expected, NEIGHBOUR, OTHER)
        with Image.open(self.dest) as actual:
            self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual([batch[0]["translation"] for batch in self.requests], [CONTEXT, OTHER])
        self.assertFalse(review.ImageReview(self.work).pending(PAGE))

    def test_lock_or_note_on_published_ink_does_not_repaint_it_while_editing_next_door(self):
        s = self.state
        s.edit(self.key, COMMON)
        s.commit_preview(s.preview(PAGE))
        s.edit(self.key, COMMON, note="只改备注")
        s.protect_here(self.key)
        s = review.ImageReview(self.work)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        self.assertTrue(s.rows()[1]["pinned"])
        self.assertEqual(s.rows()[1]["note"], "只改备注")
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([[r["id"] for r in batch] for batch in self.requests], [[self.key], [self.neighbour]])
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())

    def test_locking_a_draft_does_not_approve_the_old_pixels(self):
        s = self.state
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        s.edit(self.key, COMMON)
        s.protect_here(self.key)
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertTrue(s.pending(PAGE))
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([batch[0]["translation"] for batch in self.requests], [OTHER, COMMON])
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())

    def test_back_to_published_text_after_drafts_reuses_only_that_bubbles_ink(self):
        s = self.state
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        approved = self.dest.read_bytes()
        s.edit(self.key, COMMON)
        s.edit(self.key, CONTEXT)
        s = review.ImageReview(self.work)
        s.edit(self.key, COMMON)
        self.assertTrue(self.location()["unpublished_edit"], "a previous draft is not published")
        s.edit(self.key, OTHER, note="沿用刚才写入的字")
        s = review.ImageReview(self.work)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        self.assertEqual(self.dest.read_bytes(), approved)
        s.edit(self.neighbour, OTHER)
        self.assertTrue(s.pending(PAGE))
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([[r["id"] for r in batch] for batch in self.requests], [[self.key], [self.neighbour]])
        with Image.open(self.dest) as actual, Image.open(io.BytesIO(approved)) as old:
            self.assertEqual(actual.crop(TARGET).tobytes(), old.crop(TARGET).tobytes())
        s.revert(self.key)
        s.commit_preview(s.preview(PAGE))
        s.edit(self.key, OTHER)
        self.assertTrue(self.location()["unpublished_edit"], "restored ink supersedes the old publication")

    def test_back_to_published_text_checks_the_current_output(self):
        s = self.state
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        s.edit(self.key, COMMON)
        self.base.save(self.dest)
        changed = self.dest.read_bytes()
        with self.assertRaisesRegex(ValueError, "外部修改"):
            s.edit(self.key, OTHER)
        self.assertEqual(review.ImageReview(self.work).rows()[1]["translation"], COMMON)
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertEqual(self.dest.read_bytes(), changed)

    def test_return_to_published_proof_does_not_make_a_later_edit_undoable_as_proof(self):
        from datetime import datetime
        import image_proof
        from test_image_proof import read, write

        s = self.state
        path, _ = image_proof.export_sheet(s, bubble=self.key)
        header, rows = read(path)
        rows[0][4] = OTHER
        write(path, header, rows)
        with patch("translation_memory.datetime") as clock:
            clock.now.return_value = datetime(2027, 1, 1, 11, 0, 0)
            image_proof.apply_sheet(s, image_proof.preview_sheet(s, path), [self.key])
            s.commit_preview(s.preview(PAGE))
            s.edit(self.key, CONTEXT)
            s.edit(self.key, OTHER)
        s = review.ImageReview(self.work)
        with self.assertRaises(ValueError):
            image_proof.undo_sheet(s)
        self.assertEqual(s.rows()[1]["translation"], OTHER)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])

    def test_received_published_page_can_try_a_draft_then_return_to_accepted_text(self):
        s = self.state
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        approved = self.dest.read_bytes()
        s.state.pop("published_ink", None)  # Transfer includes published IDs and areas, not local drafts.
        s.state["portable"] = True
        s.save()
        s = review.ImageReview(self.work)
        s.edit(self.key, COMMON)
        s = review.ImageReview(self.work)
        s.edit(self.key, OTHER)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        self.assertEqual(self.dest.read_bytes(), approved)
        s.revert(self.key)
        self.assertEqual(s.rows()[1]["translation"], COMMON)
        self.assertTrue(s.pending(PAGE))
        self.assertEqual(len(self.requests), 1)

    def test_undo_does_not_report_as_written_until_the_backup_is_restored(self):
        s = self.state
        s.edit(self.key, COMMON)
        s.commit_preview(s.preview(PAGE))
        published = self.dest.read_bytes()
        s.revert(self.key)
        s = review.ImageReview(self.work)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertEqual(self.dest.read_bytes(), published)
        s.commit_preview(s.preview(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        self.assertFalse(s.pending(PAGE))
        self.assertEqual(len(self.requests), 1)

    def test_new_ink_must_differ_from_both_the_published_edit_and_the_automatic_page(self):
        s = self.state
        s.edit(self.key, OTHER)
        s.commit_preview(s.preview(PAGE))
        published = self.dest.read_bytes()
        s.edit(self.key, COMMON)
        draft = s.review_path.read_bytes()
        for wrong in (OTHER, CONTEXT):
            with self.subTest(wrong=wrong):
                # The renderer acknowledges COMMON, but returns a different version's pixels.
                self.stale_ink = wrong
                with self.assertRaisesRegex(ValueError, "没有写入目标框"):
                    s.preview(PAGE)
                self.assertEqual(self.dest.read_bytes(), published)
                self.assertEqual(s.review_path.read_bytes(), draft)
                self.assertTrue(s.pending(PAGE))

    def test_a_changed_neighbour_cannot_cover_for_a_stale_box_in_the_same_render(self):
        s = self.state
        s.edit(self.neighbour, CONTEXT)
        s.edit(self.key, COMMON)
        self.stale_ink = CONTEXT  # Correct in the first box only.
        before, draft = self.dest.read_bytes(), s.review_path.read_bytes()
        with self.assertRaisesRegex(ValueError, "没有写入目标框"):
            s.preview(PAGE)
        self.assertEqual([e["id"] for e in self.requests[0]], [self.neighbour, self.key])
        self.assertEqual(s.review_path.read_bytes(), draft)
        self.assertEqual(self.dest.read_bytes(), before)
        self.assertTrue(review.ImageReview(self.work).pending(PAGE))
        self.stale_ink = None
        s.commit_preview(s.preview(PAGE))
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(NEIGHBOUR).tobytes(), self.base.crop(TARGET).tobytes())
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())

    def test_reopen_preserves_published_ink_and_restores_the_context_without_a_render(self):
        s = self.state
        s.edit(self.key, COMMON)
        s.commit_preview(s.preview(PAGE))
        s = review.ImageReview(self.work)
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        expected = self.base.copy()
        lettering(expected, TARGET, COMMON)
        lettering(expected, NEIGHBOUR, OTHER)
        with Image.open(self.dest) as actual:
            self.assertEqual(actual.tobytes(), expected.tobytes())
        s.edit(self.key, CONTEXT)
        s.commit_preview(s.preview(PAGE))
        lettering(expected, TARGET, CONTEXT)
        with Image.open(self.dest) as actual:
            self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual([[r["id"] for r in batch] for batch in self.requests], [[self.key], [self.neighbour]])

    def location(self):
        with patch.object(sys, "argv", ["image_text_review.py", "--work", str(self.work), "--locations-json"]), \
                patch("sys.stdout", new_callable=io.StringIO) as stream:
            review.main()
        return next(r for r in json.loads(stream.getvalue()) if r["id"] == self.key)

    def test_locking_context_alone_is_not_an_unpublished_edit(self):
        s = self.state
        s.protect_here(self.key)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([e["id"] for e in self.requests[0]], [self.neighbour])
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(TARGET).tobytes())

    def load_old_receipt(self, *, shifted=False, empty_area=False, text=COMMON):
        s = self.state
        if shifted:
            s.protect_here(self.key)
        else:
            s.edit(self.key, OTHER if empty_area else text)
        page = s.pages[PAGE]
        digest = page["hash"]
        original = self.dest.read_bytes()
        output = s.state["baseline"][PAGE]["output"]
        backup = s._backup(page, output)
        backup.parent.mkdir()
        backup.write_bytes(original)
        s.state["backup_hashes"] = {digest: output}
        s.state["published"][digest] = {self.key: s.state["overrides"][self.key]["decision"]}
        areas = {self.key: None} if empty_area else {}
        if shifted:
            # A previous render of the same words changed their placement.
            image = self.base.copy()
            image.paste(ImageChops.offset(image.crop(TARGET), 5, 0), TARGET)
            image.save(self.dest)
            s.state["baseline"][PAGE]["output"] = review.tm.file_revision(self.dest)
            areas[self.key] = list(TARGET)
        s.state["published_areas"] = {digest: areas}
        s.save()
        return review.ImageReview(self.work)

    def test_old_render_that_fell_back_to_the_automatic_page_has_no_approved_ink(self):
        s = self.load_old_receipt(empty_area=True)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([e["translation"] for e in self.requests[0]], [OTHER])
        self.assertFalse(self.location()["unpublished_edit"])
        expected = self.base.copy()
        lettering(expected, TARGET, OTHER)
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.tobytes(), expected.tobytes())

    def test_same_words_with_approved_placement_still_come_from_the_published_image(self):
        s = self.load_old_receipt(shifted=True)
        self.assertFalse(s.pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        with Image.open(self.dest) as saved:
            approved = saved.crop(TARGET).tobytes()
        self.assertNotEqual(approved, self.base.crop(TARGET).tobytes())
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), approved)
        self.assertEqual([r["id"] for r in self.requests[0]], [self.neighbour])

    def test_older_page_with_no_area_tracking_uses_the_approved_crop(self):
        s = self.state
        s.edit(self.key, COMMON)
        s.commit_preview(s.preview(PAGE))
        s.state.pop("published_areas")
        s.save()
        s = review.ImageReview(self.work)
        self.assertFalse(s.pending(PAGE))
        s.edit(self.neighbour, OTHER)
        s.commit_preview(s.preview(PAGE))
        self.assertEqual([[e["id"] for e in batch] for batch in self.requests], [[self.key], [self.neighbour]])
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())

    def test_old_receipt_that_skipped_the_contextual_box_is_pending_again(self):
        # The old compositor recorded the decision but omitted the area entirely.
        original = self.dest.read_bytes()
        s = self.load_old_receipt()
        prior = s.review_path.read_bytes()
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertEqual(s.review_path.read_bytes(), prior)
        self.assertEqual(self.dest.read_bytes(), original)
        s.commit_preview(s.preview(PAGE))
        self.assertFalse(review.ImageReview(self.work).pending(PAGE))
        self.assertFalse(self.location()["unpublished_edit"])
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())

    def test_skipped_plain_legacy_edit_is_not_published_by_an_empty_receipt(self):
        self.old_plain_page()
        self.table.write_text(json.dumps({SOURCE: CONTEXT}), "utf8")
        self.state = review.ImageReview(self.work)
        # The old compositor saved the decision but no ink for it.
        s = self.load_old_receipt(text=CONTEXT)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])
        before = self.dest.read_bytes(), s.review_path.read_bytes()
        self.stale_ink = COMMON
        with self.assertRaisesRegex(ValueError, "没有写入目标框"):
            s.preview(PAGE)
        self.assertEqual((self.dest.read_bytes(), s.review_path.read_bytes()), before)
        self.assertTrue(review.ImageReview(self.work).pending(PAGE))

    def test_previously_skipped_shifted_bubble_needs_pixels_even_with_a_saved_decision(self):
        self.state = self.shift_target()
        s = self.load_old_receipt()
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["needs_review"])
        self.assertTrue(self.location()["unpublished_edit"])
        old = s.state["overrides"][self.key]
        s.commit_preview(s.preview(PAGE))
        s = review.ImageReview(self.work)
        self.assertEqual(s.state["overrides"][self.key], old)
        self.assertEqual(self.location()["review_state"], "reviewable")
        self.assertFalse(s.pending(PAGE))
        with Image.open(self.dest) as saved:
            self.assertEqual(saved.crop(TARGET).tobytes(), self.base.crop(NEIGHBOUR).tobytes())

    def test_interrupted_publication_keeps_the_draft_and_can_retry_without_rendering(self):
        s = self.state
        s.edit(self.key, COMMON)
        preview = s.preview(PAGE)
        original, draft = self.dest.read_bytes(), s.review_path.read_bytes()
        with patch.object(review, "_atomic_json", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                s.commit_preview(preview)
        self.assertEqual(self.dest.read_bytes(), original)
        self.assertEqual(s.review_path.read_bytes(), draft)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])
        self.assertEqual(s.state, json.loads(draft))
        s.commit_preview(s.preview(PAGE))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.dest.read_bytes(), preview.data)
        self.assertFalse(review.ImageReview(self.work).pending(PAGE))

    def test_only_the_actual_destination_can_confirm_publication(self):
        s = self.state
        s.edit(self.key, COMMON)
        preview = s.preview(PAGE)
        original, draft = self.dest.read_bytes(), s.review_path.read_bytes()
        replace = review.os.replace

        def miss_target(src, dst):
            if dst != self.dest:
                replace(src, dst)

        for language, message in (("zh", "写入结果"), ("en", "saved image")):
            with patch.object(review.os, "replace", side_effect=miss_target), \
                    patch.dict(os.environ, HANHUA_REVIEW_PREPARE="1", LOCALAI_REVIEW_LANGUAGE=language), \
                    patch("sys.stdout", new_callable=io.StringIO) as events:
                with self.assertRaisesRegex(ValueError, message):
                    s.commit_preview(preview)
                self.assertNotIn("image_saved", events.getvalue())
        self.assertEqual(self.dest.read_bytes(), original)
        self.assertEqual(s.review_path.read_bytes(), draft)
        self.assertTrue(s.pending(PAGE))
        self.assertTrue(self.location()["unpublished_edit"])

    def test_failed_metadata_save_does_not_roll_back_someone_elses_new_bitmap(self):
        s = self.state
        s.edit(self.key, COMMON)
        preview = s.preview(PAGE)
        draft = s.review_path.read_bytes()
        hand = self.base.copy()
        hand.putpixel((4, 4), (45, 67, 89))

        def concurrent_save(*args):
            hand.save(self.dest)
            raise OSError("interrupted")

        with patch.object(review, "_atomic_json", side_effect=concurrent_save), \
                self.assertRaisesRegex(OSError, "interrupted"):
            s.commit_preview(preview)
        self.assertEqual(s.review_path.read_bytes(), draft)
        self.assertTrue(s.pending(PAGE))
        with self.assertRaisesRegex(ValueError, "外部修改"):
            s.commit_preview(preview)
        with Image.open(self.dest) as actual:
            self.assertEqual(actual.tobytes(), hand.tobytes())
