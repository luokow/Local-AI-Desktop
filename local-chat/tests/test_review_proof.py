"""Exercise the actual image editor and ReviewHost without a desktop or model."""
import csv
import os
import unittest
from unittest.mock import patch

import test_review_children as fixtures

host = fixtures.host


class ProofHostTests(unittest.TestCase):
    setUp = fixtures.ReviewChildTests.setUp
    image_owner = fixtures.ReviewChildTests.image_owner

    def click(self, label):
        buttons = [w for w in host.bridge.widgets.values()
                   if w.kind == "Button" and w.node()["text"] == label and w.visible]
        self.assertEqual(len(buttons), 1, label)
        host.bridge.dispatch({"op": "click", "id": buttons[0].id})
        host.bridge.due()

    def test_export_selection_through_review_host(self):
        owner = self.image_owner()
        before = owner.state.review_path.read_bytes()
        self.click("校对表")
        self.assertTrue(host.bridge.windows[-1].node()["modal"])
        self.click("导出本页")
        path, = (owner.state.work / "校对表").glob("*.csv")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))[1:]
        self.assertEqual([row[2] for row in rows], ["行きますか？", "いいよ", "すみません", "いいよ"])
        self.assertNotEqual(rows[1][7], rows[3][7])
        self.assertNotIn(str(owner.state.work), path.read_text(encoding="utf-8-sig"))
        self.click("返回图片复核")
        self.assertEqual(owner.state.review_path.read_bytes(), before)
        self.assertEqual(len(host.bridge.windows), 1)

    def test_compare_cancel_confirm_focus_and_continue_without_model(self):
        owner = self.image_owner()
        self.click("校对表")
        self.click("导出全作")
        path, = (owner.state.work / "校对表").glob("*.csv")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            header, *rows = csv.reader(stream)
        target = rows[5][7][1:]
        rows[5][4] = "收回的改译"
        rows[1][4] = "不采用"
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows([header, *rows[::-1]])
        before = owner.state.review_path.read_bytes()
        self.click("比较改动")
        dialog = owner.proof_dialog
        table = dialog.tree.node()
        self.assertEqual(len(table["rows"]), 2)
        self.assertIn("收回的改译", table["rows"][0]["values"])
        self.click("勾选此行")
        with patch.object(host.bridge, "dialog", return_value=False) as prompt:
            self.click("采用勾选项")
            self.assertEqual(prompt.call_args.args[0], "askyesno")
        self.assertEqual(owner.state.review_path.read_bytes(), before)
        with patch.object(host.bridge, "dialog", return_value=True):
            self.click("采用勾选项")
        self.assertEqual(owner.page.get(), "b.png")
        self.assertEqual(owner.editor.get(), "收回的改译")
        self.assertEqual(owner.editing["id"], target)
        self.assertNotIn("disabled", owner.render_button.state())
        self.assertEqual(set(owner.state.state["overrides"]), {target})
        owner.editor.delete("1.0", "end")
        owner.editor.insert("1.0", "之后的纠错")
        self.click("只改此处")
        from image_text_review import ImageReview
        fresh = ImageReview(owner.state.work)
        self.assertEqual(fresh.state["overrides"][target]["translation"], "之后的纠错")
        owner.close()

    def test_english_draft_is_preserved_and_csv_picker_cancel_is_inert(self):
        with patch.dict(os.environ, LOCALAI_REVIEW_LANGUAGE="en"):
            owner = self.image_owner()
            owner.editor.insert("end", " draft")
            self.click("Proof sheets")
            self.assertEqual(len(host.bridge.windows), 1)
            self.assertTrue(owner.editor.get().endswith(" draft"))
            self.click("只改此处")
            self.click("Proof sheets")
            self.click("Export bubble")
            path = owner.proof_dialog.path.get()
            with patch.object(host.bridge, "dialog", return_value="") as prompt:
                self.click("Choose CSV")
                self.assertEqual(prompt.call_args.args[0], "askopenfilename")
                self.assertEqual(prompt.call_args.kwargs["filetypes"][0][1], "*.csv")
            self.assertEqual(path, owner.proof_dialog.path.get())
            self.click("Back to review")
            owner.close()

    def test_reference_column_conflict_and_valid_neighbor_at_normal_entry(self):
        owner = self.image_owner()
        self.click("校对表")
        self.click("导出本页")
        path, = (owner.state.work / "校对表").glob("*.csv")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            header, *rows = csv.reader(stream)
        rows[1][3] = "填错列"
        rows[3][4] = "正确建议"
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows([header, *rows])
        self.click("比较改动")
        dialog = owner.proof_dialog
        self.click("全选可用")
        shown = dialog.tree.node()["rows"]
        self.assertIn("对照列有变", shown[0]["values"][-1])
        self.assertEqual([r["values"][0] for r in shown], ["—", "☑"])
        self.click("清空勾选")
        self.assertIn("disabled", dialog.apply.state())
        self.click("定位此框")
        self.assertEqual(owner.editing["id"], rows[1][7][1:])
        self.assertEqual(owner.editor.get(), "好")
        self.assertFalse(owner.state.state["overrides"])
        owner.close()
