"""Regression contract for narrow restoration of alternate emphasis brackets.

These tests use only the local display-plan seam and mocked replies.  They
specify that ``『』`` may stand in for *generated* ``「」`` emphasis markers,
without turning literal source quotation marks into controls.
"""
from __future__ import annotations

import unittest
from unittest.mock import patch

import local_qwen
import translate_direct as direct


class AlternateEmphasisRetryTests(unittest.TestCase):
    def _plan(self, source):
        plan = direct._display_plan(source, "")
        self.assertIsNotNone(plan)
        return plan

    def test_existing_corner_marks_restore_two_colours_and_blank_line(self):
        source = "\\C[2]進む\\C[0]。\n\n\\c[3]戻る\\c[0]。"
        plan = self._plan(source)
        self.assertEqual(["「進む」。", "「戻る」。"], [row[1] for row in plan[1]])

        with patch.object(local_qwen, "translate_chat", return_value=["「前进」。\n「返回」。"]) as chat:
            result = direct._translate_display_plan("", "", "sakura", source, {}, "", plan)

        self.assertEqual("\\C[2]前进\\C[0]。\n\n\\c[3]返回\\c[0]。", result)
        self.assertEqual(1, chat.call_count)

    def test_q7_alternate_corner_marks_restore_two_colours_and_blank_line(self):
        source = "\\C[2]進む\\C[0]。\n\n\\c[3]戻る\\c[0]。"
        plan = self._plan(source)

        with patch.object(local_qwen, "translate_chat", return_value=["『前进』。\n『返回』。"]) as chat:
            result = direct._translate_display_plan("", "", "sakura", source, {}, "", plan)

        self.assertEqual("\\C[2]前进\\C[0]。\n\n\\c[3]返回\\c[0]。", result)
        self.assertEqual(1, chat.call_count)

    def test_alternate_marks_reject_lost_action_empty_missing_crossline_nested_and_mismatch(self):
        source = r"\C[2]進む\C[0]。"
        _, rows = self._plan(source)
        masked, marks = rows[0][1:]
        for candidate in (
            "『』。",                 # empty marked action
            "『前进。",               # unmatched
            "『前\n进』。",          # marker spans rows
            "『「前进」』。",         # nested generated marker
            "『前进」。",             # mixed closing marker
            "前进。",                 # missing both marks
        ):
            with self.subTest(candidate=candidate):
                self.assertIsNone(direct._restore_display_row(masked, candidate, marks))

    def test_literal_source_quotes_do_not_authorize_alternate_marker_recovery(self):
        source = r"彼は『進む』と言った。\C[2]選ぶ\C[0]。"
        _, rows = self._plan(source)
        masked, marks = rows[0][1:]

        self.assertIsNone(direct._restore_display_row(masked, "他说『前进』，然后『选择』。", marks))

    def test_changed_engine_control_stays_rejected(self):
        source = r"\C[2]進む\C[0]。"
        _, rows = self._plan(source)
        masked, marks = rows[0][1:]

        self.assertIsNone(direct._restore_display_row(masked, r"『前进』\C[3]。", marks))

    def test_q7_recovery_makes_one_request_and_keeps_failed_variant_rejected(self):
        source = r"\C[2]進む\C[0]。"
        with patch.object(local_qwen, "translate_chat", return_value=["『前进』。"]) as chat:
            result = direct._recover_display_text(
                "", "", "sakura", source, {"location": {"kind": "message"}}, "",
                mode="control", actor_runtime=False, contexts={source: [{"kind": "message"}]},
            )

        self.assertEqual(r"\C[2]前进\C[0]。", result)
        self.assertEqual(1, chat.call_count)


if __name__ == "__main__":
    unittest.main()
