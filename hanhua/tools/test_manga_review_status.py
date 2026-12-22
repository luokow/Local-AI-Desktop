"""Regression checks for manga-review terminal receipts."""
from __future__ import annotations

import contextlib
import io
import json
import unittest

import local_qwen
import typeset_ocr_local


class MangaReviewStatusTests(unittest.TestCase):
    def test_typeset_receipts_separate_completed_partial_and_old_review(self):
        self.assertEqual(
            typeset_ocr_local.review_receipt(
                "审校完成，未改动初稿", "completed", has_output=True
            ),
            "已出图，审校完成，未改动初稿",
        )
        self.assertEqual(
            typeset_ocr_local.review_receipt(
                "审校未完成，部分批次异常，16 条沿用初稿",
                "needs_attention", has_output=True,
            ),
            "已出图，部分未审，16 条沿用初稿，请核对译图",
        )
        self.assertEqual(
            typeset_ocr_local.review_receipt(
                "上次审校未完成，未自动重试，沿用现有译文",
                "not_retried", has_output=False,
            ),
            "上次审校未完成，未自动重试，沿用现有译文",
        )

    def test_progress_json_adds_only_explicit_review_state(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            local_qwen.enable_progress(True)
            local_qwen.emit("done", "typeset", outcome="completed", review_state="completed")
            local_qwen.emit("done", "game", outcome="completed")
            local_qwen.enable_progress(False)
        typeset, game = (json.loads(line) for line in stream.getvalue().splitlines())
        self.assertEqual(typeset["review_state"], "completed")
        self.assertNotIn("review_state", game)


if __name__ == "__main__":
    unittest.main(verbosity=2)
