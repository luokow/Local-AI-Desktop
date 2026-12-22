"""Replay archived observations, with passing neighbors. No account, app or GPU required."""
import copy
import json
from pathlib import Path
import unittest

import delivery_evidence as evidence


FIXTURES = Path(__file__).with_name("fixtures") / "delivery"


def samples(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class Replies(unittest.TestCase):
    def setUp(self):
        self.good = samples("replies")["candidate"]

    def test_numeric_punctuation_was_accepted(self):
        # 7 per box, then 3, 5 and 6 boxes; reset to 11 for the last two boxes.
        original = samples("replies")["original"]
        self.assertEqual([original[k]["answer"] for k in ("first", "five", "six", "cancel")],
                         ["21。", "35。", "42。", "22。"])
        for row in self.good:
            key = row["key"]
            if key in original:
                row.update(original[key])  # Leave the other build's copy untouched.
        self.assertCountEqual(evidence.reply_errors(self.good), [
            f"{key}.{field}" for key in ("first", "five", "six", "cancel")
            for field in ("answer", "rendered")
        ])

    def test_valid_three_channels_including_signed_decimal_and_sentence(self):
        self.assertEqual(evidence.reply_errors(self.good), [])
        self.assertEqual([r["copyText"] for r in self.good[-3:]], ["-5", "0.50", "今天是周四。"])

    def test_same_count_duplicate_and_empty_do_not_pass(self):
        self.good[0] = self.good[1].copy()
        self.assertCountEqual(evidence.reply_errors(self.good), ["five.duplicate", "first.missing"])
        self.assertEqual(len(evidence.reply_errors([])), 10)

    def test_wrong_answer_cannot_define_its_own_truth(self):
        self.good[0].update(answer="12", rendered="12", copyText="12", expected="12", correct=True)
        self.assertCountEqual(evidence.reply_errors(self.good),
                              ["first.answer", "first.rendered", "first.copyText"])

    def test_same_number_different_question(self):
        self.good[0]["question"] = self.good[6]["question"]
        self.assertEqual(evidence.reply_errors(self.good), ["first.question"])

    def test_each_output_can_be_the_only_failure(self):
        for field in ("answer", "rendered", "copyText"):
            for wrong in ("21。", "21 ", "2 1", "**21**", 21, None):
                with self.subTest(field=field, wrong=wrong):
                    rows = copy.deepcopy(self.good)
                    rows[0][field] = wrong
                    self.assertEqual(evidence.reply_errors(rows), [f"first.{field}"])
        del self.good[0]["copyText"]
        self.assertEqual(evidence.reply_errors(self.good), ["first.copyText"])

    def test_retry_count_keeps_the_original_and_new_contracts_separate(self):
        counts = samples("generations")
        for row in self.good:
            row["completedGenerations"] = counts[row["key"]]
        self.assertEqual([counts[k] for k in ("negative", "decimal")], [2, 2])
        self.assertEqual(evidence.reply_errors(self.good), [])
        self.good[-2]["completedGenerations"] = 3
        self.assertEqual(evidence.reply_errors(self.good), ["decimal.completedGenerations"])

    def test_original_box_questions_complete_once(self):
        self.assertEqual(len(evidence.reply_errors(self.good[:6])), 4)
        for count in (0, 2, True):
            self.good[0]["completedGenerations"] = count
            self.assertEqual(evidence.reply_errors(self.good), ["first.completedGenerations"])

    def test_unordered_report_keeps_case_identity(self):
        self.assertEqual(evidence.reply_errors(self.good[::-1]), [])


class DeliveryCommand(unittest.TestCase):
    def check(self, report):
        import subprocess
        import sys
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "实答 sample.json"
            source.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8-sig")
            original = source.read_bytes()
            process = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("delivery_evidence.py")),
                 "--replies", str(source)], cwd=folder, capture_output=True, encoding="utf-8", timeout=20)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(process.stderr, "")
            return process.returncode, process.stdout

    def test_exit_code_is_about_current_input(self):
        rows = samples("replies")["candidate"]
        code, text = self.check(rows)
        self.assertEqual(code, 0)
        self.assertIn("PASS", text)
        rows[0]["copyText"] = "21。"
        code, text = self.check({"cases": {r["key"]: r for r in rows}})
        self.assertEqual(code, 1)
        self.assertIn("first.copyText", text)
        self.assertNotIn("PASS", text)

    def test_lost_or_ambiguous_records_never_go_green(self):
        for report in ([], {}, {"cases": []}, {"cases": {"unknown": {}}}):
            with self.subTest(report=report):
                self.assertNotEqual(self.check(report)[0], 0)


class Interaction(unittest.TestCase):
    def test_release_checks_body_immediately_and_later(self):
        import interaction_checks as ui

        samples_by_version = samples("release")
        for version, failed in (("original", 9), ("candidate", 0)):
            rows = samples_by_version[version]
            expected = {f"{n}/up{delay}": want for n, want in enumerate((4, 3, 5), 1)
                        for delay in ("", "-0.25", "-0.9")}
            if version == "candidate":
                expected["ordinary-click-after-sweep"] = 2
            self.assertCountEqual([r["stage"] for r in rows], expected)
            bad = []
            for r in rows:
                stage = r["stage"]
                self.assertEqual(r["target"], expected[stage])
                try:
                    ui.require_prompt(stage, r["target"], r["visiblePrompt"])
                except AssertionError as e:
                    self.assertIn("visible prompt", str(e))
                    bad.append(stage)
            self.assertEqual(len(bad), failed)
        with self.assertRaisesRegex(AssertionError, "visible prompt"):
            ui.require_prompt("delayed", 3, 4)

    def test_gutter_on_the_way_to_copy(self):
        import interaction_checks as ui

        data = samples("copy")
        self.assertEqual(data["original"]["lane"], data["candidate"]["lane"])
        with self.assertRaisesRegex(AssertionError, "action missing"):
            ui.require_action(data["original"]["control"], "mid-route")
        ui.require_action(data["candidate"]["control"], "mid-route")
        self.assertEqual(data["candidate"]["copied"], 1676)
        points = data["twoLegs"]
        self.assertEqual([(v["leg"], v["fraction"]) for v in points],
                         [(leg, x) for leg in ("right", "down") for x in (.2, .45, .7, 1)])
        for v in points:
            ui.require_action(v["action"], v["leg"])

    def test_inactive_window_with_and_without_exit_prompt(self):
        import interaction_checks as ui

        for version, samples_by_state in samples("caption").items():
            for state in ("active", "inactive", "reactivated", "modal", "modal-inactive", "after-cancel"):
                rec = samples_by_state[state]
                self.assertEqual(rec["foreground"] == rec["app"], state not in ("inactive", "modal-inactive"))
                self.assertEqual(len(rec["buttons"]), 3)
                for button in rec["buttons"]:
                    if version == "original" and state == "inactive":
                        with self.assertRaisesRegex(AssertionError, "inactive caption"):
                            ui.require_caption(state, button, rec["neighbor"])
                    else:
                        ui.require_caption(state, button, rec["neighbor"])

    def test_layout_allows_task_columns_but_rejects_footer_and_title_overlap(self):
        import geometry

        data = samples("layout")
        labels = ["ordinary", "narrow", "dense-ordinary", "dense-narrow"]
        for states in data.values():
            self.assertEqual([s["label"] for s in states], labels)
            for state in states:
                self.assertEqual(set(state["pages"]), {"chat", "video", "hanhua"})
                settings = state["settings"]
                self.assertAlmostEqual(settings["close"]["y"] - settings["titleBar"]["safe"],
                                       settings["clearanceDip"], places=2)
        for state, spread in zip(data["original"], (96, 58.667, 102, 64.667)):
            tops = [v["composer"]["y"] for v in state["pages"].values()]
            self.assertAlmostEqual(max(tops) - min(tops), spread, places=2)
            errors = geometry.state_errors(state)
            # The old captures were rejected because their shared workspace
            # chrome and interactive footer disagreed.  A chat reading column
            # and the two workbench panels are allowed to have different card
            # geometry, so a composer-top comparison would reject the intended
            # layout as well.
            self.assertTrue(any(e.startswith("footer.y inconsistent") for e in errors), errors)
            self.assertTrue(any(e.startswith("action.h inconsistent") for e in errors), errors)
            self.assertIn("settings close intersects native non-client area", errors)
            self.assertIn("settings close overlaps title bar or lacks clearance", errors)
            self.assertFalse(any(e.startswith("composer.") for e in errors), errors)
        for state in data["candidate"]:
            self.assertEqual(geometry.state_errors(state), [])
        shifted = data["candidate"][0]
        shifted["pages"]["chat"]["footer"]["y"] -= 170
        self.assertIn("chat composer overlaps footer", geometry.state_errors(shifted))


class OtherEvidence(unittest.TestCase):
    def test_latest_corrections_and_independent_topic(self):
        data = samples("continuation")
        self.assertEqual({k: v["question"] for k, v in data["original"].items()},
                         {k: v["question"] for k, v in data["candidate"].items()})
        self.assertCountEqual(evidence.continuation_errors(data["original"]),
                              ["apply", "twice", "album", "more", "return"])
        self.assertEqual(evidence.continuation_errors(data["candidate"]), [])
        data["candidate"]["return"]["answer"] = "96"
        self.assertEqual(evidence.continuation_errors(data["candidate"]), ["return"])
        del data["candidate"]["more"]
        self.assertCountEqual(evidence.continuation_errors(data["candidate"]), ["return", "more"])

    def test_picker_selection_is_not_written_content(self):
        reports = samples("save")
        self.assertEqual([r["picker"] for r in reports], ["selected"] * 3)
        self.assertEqual([evidence.save_matches(r) for r in reports], [False, True, False])
        for key, replacement in (("status", "已保存：另一个文件"), ("visibleDialogCount", 1),
                                 ("exists", False), ("contentMatches", False), ("bytes", 0)):
            with self.subTest(field=key):
                changed = copy.deepcopy(reports[1])
                changed["record"][key] = replacement
                self.assertFalse(evidence.save_matches(changed))


if __name__ == "__main__":
    unittest.main(verbosity=2)
