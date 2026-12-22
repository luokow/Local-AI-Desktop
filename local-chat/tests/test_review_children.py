"""Isolated real-tool coverage for review dialogs hosted by the Tk bridge."""
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).parents[1]
TOOLS = ROOT.parent / "hanhua" / "tools"
HOST_PATH = ROOT / "src" / "QwenLocalChat.WinUI" / "ReviewHost" / "review_host.py"
sys.path.insert(0, str(HOST_PATH.parent))
import review_host as host
sys.path.pop(0)


class Stream:
    def __init__(self):
        self.out = io.BytesIO()
    def write(self, value):
        return self.out.write(value)
    def flush(self):
        pass


class ReviewChildTests(unittest.TestCase):
    def setUp(self):
        self.stream = Stream()
        from unittest.mock import patch
        with patch("builtins.open", return_value=self.stream):
            host.bridge = host.Bridge("isolated")
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        sys.path.insert(0, str(TOOLS))
        self.addCleanup(lambda: sys.path.remove(str(TOOLS)))
        host.install()

    def image_owner(self):
        import test_image_text_review as fixtures
        from image_text_window import ImageWindow
        sample = fixtures.ImageMemoryTests("test_repeat_in_same_page_and_renamed_page_and_inserted_page")
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        owner = ImageWindow(host.Root(), sample.state)
        return owner

    def game_owner(self):
        import rm_text_review
        from rm_text_window import ReviewWindow
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = pathlib.Path(folder.name)
        source, copy, work = base / "source", base / "copy", base / "work"
        for game in (source, copy):
            (game / "data").mkdir(parents=True)
            (game / "data" / "System.json").write_text('{"gameTitle":"fixture"}', encoding="utf8")
            (game / "data" / "Map001.json").write_text('{"events":[null]}', encoding="utf8")
        work.mkdir()
        (copy / "来源.txt").write_text(str(source), encoding="utf8")
        (work / "source.txt").write_text(str(source), encoding="utf8")
        (work / "ManualTransFile.json").write_text("{}", encoding="utf8")
        (work / "locations.json").write_text('{"locations":{}}', encoding="utf8")
        return ReviewWindow(host.Root(), rm_text_review.load(source, copy, work), "mt")

    def test_image_child_windows_construct_and_close_without_model(self):
        owner = self.image_owner()
        owner.styles()
        style = owner.style_dialog
        self.assertTrue(style.win.visible)
        style.win.destroy()

        owner.region()
        region = owner.region_dialog
        self.assertTrue(region.win.visible)
        region.close()
        self.assertFalse(region.win.visible)

        from vision_window import VisionWindow
        with patch.object(VisionWindow, "start"):
            owner.vision()
            vision = owner.vision_dialog
            self.assertTrue(vision.win.visible)
            vision.close()
            self.assertFalse(vision.win.visible)

        owner.inspect_quality()
        quality = owner.quality_dialog
        self.assertTrue(quality.win.visible)
        quality.cancel()
        quality.close()
        self.assertFalse(quality.win.visible)

    def test_character_memory_from_real_image_selection_and_escape(self):
        owner = self.image_owner()
        key = owner.tree.get_children()[1]
        owner.tree.selection_set(key)
        owner.tree.fire("<<TreeviewSelect>>")
        owner.memory("角色记忆")
        child = owner.memory_dialog
        self.assertTrue(child.win.visible)
        child.win.fire("<Escape>")
        self.assertFalse(child.win.visible)

    def test_game_catalogue_and_story_windows_construct_and_close(self):
        owner = self.game_owner()
        owner.advisor()
        catalogue = owner.advisor_dialog
        self.assertTrue(catalogue.win.visible)
        catalogue.close()
        self.assertFalse(catalogue.win.visible)

        owner.story()
        story = owner.story_dialog
        self.assertTrue(story.win.visible)
        story.close()
        self.assertTrue(story.close_after_read)
        story.running = False
        story.close()
        self.assertFalse(story.win.visible)

    def test_renpy_two_line_story_loads_selects_second_and_shows_detail(self):
        import story_external
        import story_window
        from rm_ui_appearance import read_theme
        from types import SimpleNamespace
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = pathlib.Path(folder.name)
        source, output = base / "source", base / "source-简中"
        for root, lines in ((source, ["北へ進んでください。", "ここに入ってはいけません。"]),
                            (output, ["请往南走。", "可以进入这里。"])):
            (root / "game").mkdir(parents=True)
            (root / "game" / "script.rpy").write_text(
                "label start:\n" + "".join(f'    "{line}"\n' for line in lines), encoding="utf8")
        (output / "LocalAI-翻译结果.json").write_text(json.dumps({
            "schema_version": 1,
            "items": [
                {"source": "北へ進んでください。", "translation": "请往南走。"},
                {"source": "ここに入ってはいけません。", "translation": "可以进入这里。"},
            ],
        }, ensure_ascii=False), encoding="utf8")
        state = story_external.open_state("renpy", source, output, work_root=base / "work")
        self.assertTrue(state.work.is_relative_to(base / "work"))
        report = state.story_report()
        self.assertEqual(len(report["rows"]), 2)
        owner = SimpleNamespace(root=host.Root(), theme=read_theme(),
                                state=None, engine="renpy", dest=output, load_story=lambda: state)
        with patch.object(story_window.StoryWindow, "_launch"):
            child = story_window.StoryWindow(owner, "")
        child.state, child.report = state, report
        child.data = {row["id"]: row for row in report["rows"]}
        child.allow_auto = False
        child.refresh()
        rows = child.tree.get_children()
        self.assertEqual(len(rows), 2)
        child.tree.selection_set(rows[1])
        child.tree.fire("<<TreeviewSelect>>")
        self.assertIn("可以进入这里。", child.advice.get("1.0", "end"))
        self.assertIn("第 3 行", child.position.get())
        child.close()
        self.assertFalse(child.win.visible)


if __name__ == "__main__":
    unittest.main()
