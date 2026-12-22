import io
import json
import pathlib
import sys
import tempfile
import unittest


HOST = pathlib.Path(__file__).parents[1] / "src" / "QwenLocalChat.WinUI" / "ReviewHost" / "review_host.py"
sys.path.insert(0, str(HOST.parent))
import review_host as host
sys.path.pop(0)


class Stream:
    def __init__(self): self.out = io.BytesIO()
    def write(self, value): return self.out.write(value)
    def flush(self): pass


class ReviewHostTests(unittest.TestCase):
    def setUp(self):
        self.stream = Stream()
        from unittest.mock import patch
        with patch("builtins.open", return_value=self.stream):
            host.bridge = host.Bridge("isolated")
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)

    def state(self):
        host.bridge.publish(4)
        return json.loads(self.stream.out.getvalue().decode().splitlines()[-1])

    def test_control_tree_and_selection_are_serialized(self):
        root = host.Root(); root.title("正文复核")
        tree = host.Treeview(root, columns=("source", "translation"), selectmode="extended").pack()
        tree.heading("source", text="原文")
        tree.heading("translation", text="译文")
        tree.insert("", "end", iid="a", values=("one", "一"))
        tree.selection_set("a")
        state = self.state()
        node = state["windows"][0]["children"][0]
        self.assertEqual(node["kind"], "Treeview")
        self.assertEqual(node["headings"], ["原文", "译文"])
        self.assertEqual(node["selected"], ["a"])

    def test_click_and_set_use_original_callbacks(self):
        root = host.Root(); value = host.Var("old"); events = []
        entry = host.Entry(root, textvariable=value)
        button = host.Button(root, text="保存", command=lambda: events.append(value.get()))
        host.bridge.dispatch({"id": entry.id, "op": "set", "value": "new"})
        host.bridge.dispatch({"id": button.id, "op": "click"})
        self.assertEqual(events, ["new"])

    def test_tree_pointer_event_uses_winui_item_and_column(self):
        root = host.Root(); seen = []
        tree = host.Treeview(root, columns=("check", "text"))
        tree.insert("", "end", iid="second", values=("", "second row"))
        tree.bind("<ButtonRelease-1>", lambda event: seen.append((tree.identify_row(event.y), tree.identify_column(event.x))))
        host.bridge.dispatch({"id": tree.id, "op": "event", "event": "<ButtonRelease-1>", "item": "second", "column": 1})
        self.assertEqual(seen, [("second", "#1")])

    def test_progress_and_scroll_position_reach_the_native_controls(self):
        root = host.Root()
        progress = host.Progressbar(root, mode="determinate", maximum=4).pack()
        canvas = host.Canvas(root, width=120, height=100).pack()
        canvas.configure(scrollregion=(0, 0, 600, 400))
        self.assertEqual(progress.node()["value"], 0)
        progress.configure(value=3)
        canvas.xview_moveto(.5)
        canvas.yview_moveto(.5)
        self.assertEqual(progress.node()["value"], 75)
        self.assertEqual(canvas.node()["moveView"], [300, 200])
        self.assertNotIn("moveView", canvas.node())
        self.assertEqual((canvas.canvasx(314), canvas.canvasy(206)), (314, 206))

    def test_closed_window_is_detached_and_stale_events_do_not_reach_its_replacement(self):
        root = host.Root()
        child = host.Toplevel(root)
        old = host.Button(child, text="关闭").pack()
        child.destroy()
        new = host.Toplevel(root)
        self.assertNotIn(old.id, host.bridge.widgets)
        self.assertNotIn(child, host.bridge.windows)
        self.assertNotIn(new.id, (child.id, old.id))

    def test_timer_updates_state_without_another_user_event(self):
        root = host.Root(); label = host.Label(root, text="before").pack()
        root.after(0, lambda: label.configure(text="after"))
        host.bridge.due()
        state = self.state()
        self.assertEqual(state["windows"][0]["children"][0]["text"], "after")

    def test_real_game_review_window_constructs_without_a_tk_window(self):
        """The normal game-review window may be built through the bridge.

        This deliberately stops before any command that can alter the fixture.
        """
        tools = pathlib.Path(__file__).parents[2] / "hanhua" / "tools"
        sys.path.insert(0, str(tools))
        try:
            host.install()
            import rm_text_review
            from rm_text_window import ReviewWindow
            with tempfile.TemporaryDirectory() as name:
                root = pathlib.Path(name); source=root/"source"; copy=root/"copy"; work=root/"work"
                for game in (source, copy):
                    (game/"data").mkdir(parents=True)
                    (game/"data"/"System.json").write_text('{"gameTitle":"fixture"}', encoding="utf8")
                    (game/"data"/"Map001.json").write_text('{"events":[null]}', encoding="utf8")
                work.mkdir(); (copy/"来源.txt").write_text(str(source), encoding="utf8")
                (work/"source.txt").write_text(str(source), encoding="utf8")
                (work/"ManualTransFile.json").write_text('{}', encoding="utf8")
                (work/"locations.json").write_text('{"locations":{}}', encoding="utf8")
                state=rm_text_review.load(source, copy, work)
                window=ReviewWindow(host.Root(), state, "mt")
                self.assertEqual(window.root.title().split("  ·")[0], "正文复核")
                self.assertTrue(any(w.kind == "Treeview" for w in host.bridge.widgets.values()))
        finally:
            sys.path.remove(str(tools))

    def test_real_image_review_selects_second_row_and_persists_only_that_edit(self):
        tools = pathlib.Path(__file__).parents[2] / "hanhua" / "tools"
        sys.path.insert(0, str(tools))
        try:
            host.install()
            import test_image_text_review as fixtures
            from image_text_window import ImageWindow
            sample = fixtures.ImageMemoryTests("test_repeat_in_same_page_and_renamed_page_and_inserted_page")
            sample.setUp()
            self.addCleanup(sample.doCleanups)
            view = ImageWindow(host.Root(), sample.state)
            rows = view.tree.get_children()
            self.assertGreaterEqual(len(rows), 2)
            first, second = rows[0], rows[1]
            view.tree.selection_set(second)
            view.tree.fire("<<TreeviewSelect>>")
            self.assertEqual(view.editing["id"], second)
            view.editor.delete("1.0", "end")
            view.editor.insert("1.0", "第二项改译")
            view.change("edit")
            values = {row["id"]: row["translation"] for row in sample.state.rows()}
            self.assertEqual(values[second], "第二项改译")
            self.assertNotEqual(values[first], "第二项改译")
            view.tree.selection_set(second)
            view.tree.fire("<<TreeviewSelect>>")
            view.memory("角色记忆")
            self.assertTrue(view.memory_dialog.win.visible)
            view.memory_dialog.close()
            self.assertFalse(view.memory_dialog.win.visible)
            view.close()
            self.assertFalse(view.root.visible)
        finally:
            sys.path.remove(str(tools))


if __name__ == "__main__": unittest.main()
