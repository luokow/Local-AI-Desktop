"""E03. Exercise the two editors through ReviewHost with synthetic work only."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import test_review_children as fixtures

host = fixtures.host


def nodes(window):
    yield window
    for child in window.get("children", []):
        yield from nodes(child)


class ExampleOriginTests(unittest.TestCase):
    def setUp(self):
        fixtures.ReviewChildTests.setUp(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, LOCALAI_MEMOS_HOME=str(pathlib.Path(folder.name) / "offline"),
                         LOCALAI_REVIEW_LANGUAGE="zh", HANHUA_GLOSSARY="")
        env.start()
        self.addCleanup(env.stop)
        dialogs = patch.object(host.bridge, "dialog", return_value=False)
        self.dialog = dialogs.start()
        self.addCleanup(dialogs.stop)

    def image(self):
        from test_image_text_review import ImageMemoryTests
        sample = ImageMemoryTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        return sample

    def game(self):
        from test_translation_memory import MemoryTests
        sample = MemoryTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        return sample

    def receive(self):
        host.bridge.due()
        host.bridge.publish(ack=7)
        result = json.loads(self.stream.out.getvalue().splitlines()[-1])
        self.assertEqual(result["ack"], 7)
        return list(nodes(result["windows"][-1]))

    def labels(self):
        return "\n".join(n["text"] for n in self.receive() if n["kind"] == "Label")

    def select(self, table, key):
        host.bridge.dispatch({"op": "select", "id": table.id, "selected": [key] if key else []})
        host.bridge.due()

    def click(self, text):
        matched = [n for n in self.receive() if n["kind"] in ("Button", "Radiobutton") and n["text"] == text]
        self.assertEqual(len(matched), 1, text)
        host.bridge.dispatch({"op": "click", "id": matched[0]["id"]})
        host.bridge.due()

    def examples(self, owner, name="本作记忆"):
        self.click(name)
        dialog = owner.memory_dialog
        if not dialog.entries:
            result = dialog.results.get(timeout=3)
            dialog.results.put(result)
            dialog.poll(dialog.refresh_id)
        host.bridge.due()
        return dialog

    def confirmed_image(self, sample):
        import character_memory as cm
        from image_text_window import ImageWindow
        a, _, b = sample.lines
        for key, jp, zh in ((a["id"], "ミナ", "米娜"), (b["id"], "アヤ", "小绫")):
            book = cm.Book(sample.state)
            book.save(book.link(cm.profile(jp, zh), key, "voice"))
        owner = ImageWindow(host.Root(), sample.state, focus_page="b.png", focus_id=b["id"])
        host.bridge.due()
        self.assertEqual(owner.editing["id"], b["id"])
        host.bridge.dispatch({"op": "set", "id": owner.editor.id, "value": "行呀。"})
        self.click("只改此处")
        self.assertEqual(sample.state.state["overrides"][b["id"]]["translation"], "行呀。")
        owner.close()
        sample.reopen()
        return a["id"], b["id"]

    def test_page_two_box_two_and_speaker_reach_native_host_after_reopen(self):
        from image_text_window import ImageWindow
        s = self.image()
        query, other = self.confirmed_image(s)
        before = s.state.review_path.read_bytes()
        owner = ImageWindow(host.Root(), s.state, focus_page="a.png", focus_id=query)
        dialog = self.examples(owner)
        self.assertEqual(dialog.tree.selection(), (other,))
        detail = self.labels()
        for expected in ("米娜", "小绫", "第 2 页", "b.png", "框 2", "20, 90, 90, 131",
                         s.state.pages["b.png"]["hash"][:12], "说话人不同", "原文相同"):
            self.assertIn(expected, detail)
        self.assertIn("disabled", dialog.confirm.state())
        self.click("填入编辑框")
        self.assertEqual(owner.editor.get(), "好")
        self.click("定位原框")
        self.assertEqual((owner.page.get(), owner.view.get(), owner.editing["id"]), ("b.png", "原图", other))
        self.assertTrue(owner.view_boxes.get())
        self.assertEqual(s.state.review_path.read_bytes(), before)
        # A missing target must never silently select the first bubble.
        with self.assertRaises(ValueError):
            owner.switch("no-longer-present", original=True)
        self.assertEqual(owner.tree.selection(), (other,))
        self.assertEqual(owner.editing["id"], other)

    def test_replaced_page_is_reference_only_even_with_same_name(self):
        from image_text_window import ImageWindow
        s = self.image()
        query, _ = self.confirmed_image(s)
        old = s.state.pages["b.png"]["hash"]
        s.page("b", "#001122", ["行きますか？", "いいよ"])
        s.reopen()
        self.assertFalse(s.state.memory_records())
        before = s.state.review_path.read_bytes()
        owner = ImageWindow(host.Root(), s.state, focus_page="a.png", focus_id=query)
        dialog = self.examples(owner)
        self.assertEqual(len(dialog.entries), 1)
        detail = self.labels()
        for expected in ("小绫", "b.png", "框 2", old[:12], "同名", "仅供参考"):
            self.assertIn(expected, detail)
        self.assertIn("disabled", dialog.confirm.state())
        self.click("定位原框")
        self.assertEqual(owner.page.get(), "a.png")
        self.click("关闭")
        self.assertEqual(s.state.review_path.read_bytes(), before)

    def test_game_version_and_deselect_then_fill_draft_only(self):
        import translation_memory as tm
        from rm_text_window import ReviewWindow
        s = self.game()
        source = "お帰りなさい。"
        s.state.set_translation(source, "少爷，您回来啦。", scope="location")
        s.state = s.reopen()
        _, target, *_ = s.rows(source)
        before = s.state.review_path.read_bytes()
        owner = ReviewWindow(host.Root(), s.state, "mt")
        self.select(owner.tree, target["id"])
        dialog = self.examples(owner)
        for expected in ("游戏数据", tm.fingerprint(s.state._source_revision)[:12], "Map004.json",
                         "event:1:page:0", "ミナ", "原文相同"):
            self.assertIn(expected, self.labels())
        key, = dialog.tree.selection()
        self.select(dialog.tree, None)
        self.assertEqual(dialog.detail.get(), "")
        self.assertIn("disabled", dialog.confirm.state())
        self.select(dialog.tree, key)
        self.click("填入编辑框")
        self.assertEqual(owner.editor.get(), "少爷，您回来啦。")
        self.assertEqual(before, s.state.review_path.read_bytes())

    def test_native_checkbox_select_and_cancel_preserves_locked_edits(self):
        from rm_text_window import ReviewWindow
        s = self.game()
        source = "お帰りなさい。"
        s.state.set_translation(source, "少爷，您回来啦。", scope="location")
        s.state.set_translation(source, "欢迎回来。", scope="location", location=3)
        first, good, other, locked = s.rows(source)
        before = s.state.review_path.read_bytes()
        owner = ReviewWindow(host.Root(), s.state, "mt")
        self.select(owner.tree, first["id"])
        self.click("建议同类")
        d = owner.memory_dialog
        for row, mark in ((other, "—"), (locked, "—"), (good, "☑"), (good, "□")):
            host.bridge.dispatch({"op": "event", "id": d.tree.id, "event": "<ButtonRelease-1>",
                                  "column": 1, "item": row["id"]})
            self.assertEqual(d.tree.item(row["id"], "values")[0], mark)
        self.assertIn("disabled", d.confirm.state())
        self.click("关闭")
        self.assertEqual(before, s.state.review_path.read_bytes())

    def test_english_near_match_has_two_sides_but_cannot_fill(self):
        import translation_memory as tm
        from rm_text_window import ReviewWindow
        s = self.game()
        s.state.set_translation("お帰りなさい！", "欢迎回来呀！", scope="location")
        example, = s.rows("お帰りなさい！")
        target = s.rows("お帰りなさい。")[0]
        before = s.state.review_path.read_bytes()
        with patch.dict(os.environ, LOCALAI_REVIEW_LANGUAGE="en"), \
                patch.object(tm, "_search", return_value=({example["id"]: .84}, {})):
            owner = ReviewWindow(host.Root(), s.state, "mt")
            self.select(owner.tree, target["id"])
            d = self.examples(owner, "Work memory")
            self.assertIn("disabled", d.confirm.state())
            for piece in ("Game data version", "Current “。”", "reference “！”", "fuzzy match",
                          "reference only", "ミナ", "Map004.json"):
                self.assertIn(piece, self.labels())
            self.click("Fill editor")
            self.assertEqual(owner.editor.get(), "欢迎回家。")
            self.click("Manage examples")
            self.assertIn("Stop suggesting", [n["text"] for n in self.receive()])
            self.click("Close")
        self.assertEqual(before, s.state.review_path.read_bytes())

    def test_english_image_jump_rechecks_file_changed_after_retrieval(self):
        from image_text_window import ImageWindow
        s = self.image()
        query, other = self.confirmed_image(s)
        before = s.state.review_path.read_bytes()
        with patch.dict(os.environ, LOCALAI_REVIEW_LANGUAGE="en"):
            owner = ImageWindow(host.Root(), s.state, focus_page="a.png", focus_id=query)
            d = self.examples(owner, "Work memory")
            self.assertEqual(d.tree.selection(), (other,))
            for piece in ("Page 2", "b.png", "Box 2", "Image version", "Different speaker", "小绫"):
                self.assertIn(piece, self.labels())
            self.assertNotIn("disabled", d.locate.state())
            s.page("b", "#010203", ["行きますか？", "いいよ"])
            changed = (s.work / "typeset_in/b.png").read_bytes()
            self.click("Show original box")
            self.assertEqual((owner.page.get(), owner.editing["id"]), ("a.png", query))
            self.assertIn("disabled", d.locate.state())
            self.assertIn("Reopen", self.labels())
            self.click("Close")
        self.assertEqual(s.state.review_path.read_bytes(), before)
        self.assertEqual((s.work / "typeset_in/b.png").read_bytes(), changed)

    def test_confirmed_batch_and_undo_reach_the_editor_without_touching_other_roles(self):
        from rm_text_window import ReviewWindow
        s = self.game()
        source = "お帰りなさい。"
        s.state.set_translation(source, "少爷，您回来啦。", scope="location")
        first, good, other, _ = s.rows(source)
        owner = ReviewWindow(host.Root(), s.state, "mt")
        self.select(owner.tree, first["id"])
        self.click("建议同类")
        d = owner.memory_dialog
        self.select(d.tree, good["id"])
        host.bridge.dispatch({"op": "event", "id": d.tree.id, "event": "<space>"})
        shown, = [n for n in self.receive() if n["kind"] == "Treeview"]
        self.assertEqual(next(r["values"][0] for r in shown["rows"] if r["id"] == good["id"]), "☑")
        self.click("应用勾选项（1）")
        after = s.reopen().state["overrides"]
        self.assertEqual(set(after), {first["id"], good["id"]})
        self.assertNotIn(other["id"], after)
        self.assertEqual(after[good["id"]]["example_origin"]["position"]["owner"], "event:2:page:0")
        self.click("建议同类")
        self.click("撤回上批")
        self.assertEqual(set(s.reopen().state["overrides"]), {first["id"]})

    def test_change_after_lookup_and_parent_draft_are_never_overwritten(self):
        from rm_text_window import ReviewWindow
        s = self.game()
        source = "お帰りなさい。"
        s.state.set_translation(source, "少爷，您回来啦。", scope="location")
        query = s.rows(source)[1]
        owner = ReviewWindow(host.Root(), s.state, "mt")
        self.select(owner.tree, query["id"])
        d = self.examples(owner)
        self.assertNotIn("disabled", d.confirm.state())
        before = s.state.review_path.read_bytes()
        path = s.src / "data/Map004.json"
        path.write_text(path.read_text("utf8").replace("ミナ", "リコ"), "utf8")
        self.click("填入编辑框")
        self.assertIn("disabled", d.confirm.state())
        self.assertEqual(owner.editor.get(), "欢迎回家。")
        self.click("关闭")
        host.bridge.dispatch({"op": "set", "id": owner.editor.id, "value": "手改未保存"})
        self.click("本作记忆")
        self.assertEqual(len(host.bridge.windows), 1)
        self.assertEqual(owner.editor.get(), "手改未保存")
        self.assertEqual(before, s.state.review_path.read_bytes())

    def test_old_image_decision_without_any_locator_remains_read_only(self):
        from image_text_window import ImageWindow
        s = self.image()
        query, _, other = s.lines
        s.state.edit(other["id"], "以前的译法")
        edit = s.state.state["overrides"][other["id"]]
        edit.pop("example_origin")
        edit.pop("evidence")
        s.state.save()
        s.reopen()
        before = s.state.review_path.read_bytes()
        owner = ImageWindow(host.Root(), s.state, focus_page="a.png", focus_id=query["id"])
        dialog = self.examples(owner)
        detail = self.labels()
        for part in ("以前的译法", "图名未记录", "框号未记录", "来源版本未记录", "仅供参考"):
            self.assertIn(part, detail)
        self.assertNotIn("b.png", detail)
        self.assertIn("disabled", dialog.locate.state())
        self.assertIn("disabled", dialog.confirm.state())
        self.click("关闭")
        self.assertEqual(before, s.state.review_path.read_bytes())

    def test_queued_parent_selection_cannot_redirect_a_fill(self):
        from rm_text_window import ReviewWindow
        s = self.game()
        source = "お帰りなさい。"
        s.state.set_translation(source, "少爷，您回来啦。", scope="location")
        _, query, other, _ = s.rows(source)
        owner = ReviewWindow(host.Root(), s.state, "mt")
        self.select(owner.tree, query["id"])
        dialog = self.examples(owner)
        self.assertNotIn("disabled", dialog.confirm.state())
        before = s.state.review_path.read_bytes()
        self.select(owner.tree, other["id"])
        host.bridge.dispatch({"op": "set", "id": owner.editor.id, "value": "另一人尚未保存的手改"})
        self.click("填入编辑框")
        self.assertEqual(owner.editor.get(), "另一人尚未保存的手改")
        self.assertEqual(before, s.state.review_path.read_bytes())

    def test_decline_shared_translation_preserves_draft_then_confirm_is_reference_only(self):
        from rm_text_window import ReviewWindow
        s = self.game()
        text = "お帰りなさい。"
        first, _, other, _ = s.rows(text)
        owner = ReviewWindow(host.Root(), s.state, "mt")
        self.select(owner.tree, first["id"])
        paths = (s.state.review_path, s.state.translation_path)
        before = [p.read_bytes() for p in paths]
        host.bridge.dispatch({"op": "set", "id": owner.editor.id, "value": "你回来了呀。"})
        self.click("改同原文")
        self.assertEqual(self.dialog.call_args.args[0], "askyesno")
        self.assertEqual([p.read_bytes() for p in paths], before)
        self.assertEqual(owner.editor.get(), "你回来了呀。")
        self.dialog.return_value = True
        self.click("改同原文")
        self.assertEqual(s.reopen().translations[text], "你回来了呀。")
        self.select(owner.tree, other["id"])
        d = self.examples(owner)
        self.assertIn("整句共用，无指定位置", d.detail.get())
        self.assertNotIn("event:", d.detail.get())
        self.assertNotIn("ミナ", d.detail.get())
        self.assertIn("disabled", d.confirm.state())
        self.click("关闭")
        self.click("撤回整句")
        current = s.reopen()
        self.assertEqual(current.translations[text], "欢迎回家。")
        self.assertNotIn(text, current.state.get("global_origins", {}))

    def test_game_record_without_a_source_does_not_claim_the_current_line(self):
        from rm_text_window import ReviewWindow
        s = self.game()
        first, second, *_ = s.rows("お帰りなさい。")
        s.state.state["overrides"][first["id"]] = {"locked": True, "translation": "旧表的改译"}
        s.state.save()
        owner = ReviewWindow(host.Root(), s.reopen(), "mt")
        self.select(owner.tree, second["id"])
        d = self.examples(owner)
        self.assertFalse(d.entries)
        self.assertIn("原文或译文无法核实", d.notice.get())
        self.assertIn("disabled", d.confirm.state())
