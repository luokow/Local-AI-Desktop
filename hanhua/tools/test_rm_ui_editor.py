from __future__ import annotations

import unittest


class FakeSession:
    def __init__(self):
        self.title = "测试游戏 · 贴图复核"
        self.items = [
            {
                "path": "pictures/menu.png",
                "status": "pending",
                "message": "专名需要确认",
                "original": None,
                "draft": None,
                "recommended": False,
                "rows": [
                    {
                        "text": "ノエルベルト",
                        "target": "诺尔伯特",
                        "editable": True,
                        "reason": "与同组地名不一致",
                    },
                    {
                        "text": "NoelVelt",
                        "target": "",
                        "editable": False,
                        "reason": "英文参考，不修改",
                    },
                ],
            },
            {
                "path": "pictures/return.png",
                "status": "pending",
                "message": "已通过自动检查",
                "original": None,
                "draft": None,
                "recommended": True,
                "rows": [],
            },
        ]
        self.calls = []
        self.fail_preview = False

    def preview(self, index, edits):
        self.calls.append(("preview", index, edits))
        if self.fail_preview:
            raise RuntimeError("预览生成失败")
        self.items[index]["draft"] = "new-preview.png"
        return "已重新生成预览"

    def apply(self, index):
        self.calls.append(("apply", index))
        self.items[index]["status"] = "applied"
        return "已写入中文副本"

    def keep(self, index):
        self.calls.append(("keep", index))
        self.items[index]["status"] = "kept"
        return "保留原图"

    def undo(self, index):
        self.calls.append(("undo", index))
        self.items[index]["status"] = "pending"
        return "已撤销"

    def apply_recommended(self):
        self.calls.append(("apply_recommended",))
        self.items[1]["status"] = "applied"
        return "已采用 1 张"


class ReviewControllerTests(unittest.TestCase):
    def setUp(self):
        from rm_ui_editor import ReviewController

        self.session = FakeSession()
        self.review = ReviewController(self.session)

    def test_edit_marks_preview_stale_and_preview_sends_all_rows(self):
        self.review.select(0)
        self.assertFalse(self.review.preview_stale)
        self.review.set_text(0, "ノエル・ベルト")
        self.review.set_target(0, "诺艾尔贝尔特")
        self.assertTrue(self.review.preview_stale)
        self.assertFalse(self.review.can_apply)
        self.assertEqual(self.review.preview(), "已重新生成预览")
        self.assertEqual(
            self.session.calls[-1],
            (
                "preview",
                0,
                [
                    {"text": "ノエル・ベルト", "target": "诺艾尔贝尔特"},
                    {"text": "NoelVelt", "target": ""},
                ],
            ),
        )
        self.assertTrue(self.review.can_apply)

    def test_editing_recommended_item_excludes_its_old_preview_from_batch(self):
        # This fixture has no editable rows on item 1, so make item 0 recommended
        # to exercise the same UI-side stale-preview boundary.
        self.session.items[1]["recommended"] = False
        self.session.items[0]["recommended"] = True
        self.review.select(0)
        self.review.set_target(0, "新译文")
        self.assertFalse(self.session.items[0]["recommended"])
        self.assertEqual(self.review.recommended_count, 0)

    def test_unadopted_edits_survive_switching_and_filtering(self):
        self.review.set_text(0, "ノエル・ベルト")
        self.review.set_target(0, "诺艾尔")
        self.review.select(1)
        self.review.visible_items("all")
        self.review.select(0)
        self.assertTrue(self.review.preview_stale)
        self.assertEqual(
            self.review.edits[0], {"text": "ノエル・ベルト", "target": "诺艾尔"}
        )

    def test_apply_requires_current_preview_for_edited_pending_item(self):
        self.review.select(0)
        with self.assertRaisesRegex(ValueError, "重新生成"):
            self.review.apply()
        self.review.set_target(0, "诺艾尔贝尔特")
        with self.assertRaisesRegex(ValueError, "重新生成"):
            self.review.apply()
        self.review.preview()
        self.assertEqual(self.review.apply(), "已写入中文副本")
        self.assertEqual(self.session.items[0]["status"], "applied")
        self.assertEqual(self.review.undo(), "已撤销")

    def test_failed_regeneration_keeps_edited_preview_unadoptable(self):
        self.review.set_target(0, "新译文")
        self.session.fail_preview = True
        with self.assertRaisesRegex(RuntimeError, "失败"):
            self.review.preview()
        self.assertTrue(self.review.preview_stale)
        self.assertFalse(self.review.can_apply)

    def test_filter_and_recommended_count_are_user_visible(self):
        self.assertEqual(
            [x["path"] for x in self.review.visible_items("pending")],
            ["pictures/menu.png", "pictures/return.png"],
        )
        self.assertEqual(self.review.recommended_count, 1)
        self.assertEqual(self.review.apply_recommended(), "已采用 1 张")
        self.assertEqual(self.session.items[1]["status"], "applied")


if __name__ == "__main__":
    unittest.main()
