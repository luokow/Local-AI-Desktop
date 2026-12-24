"""Replay Explorer observations without opening a desktop or playing any sound."""
import unittest
from pathlib import Path
import tempfile

import explorer_probe as probe


class Reveal(unittest.TestCase):
    def test_classic_list_needs_one_unambiguous_selected_file(self):
        folder = Path(r"C:\Users\runneradmin\AppData\Local\Temp\local-ai-chat-test")
        target = folder / "导出文件.md"
        info = dict(folder=list(folder.parts[1:]), selected=[], errors=[])
        self.assertFalse(probe.matches(info, folder, target))
        classic = dict(classic=[target.name])
        self.assertTrue(probe.matches(info | classic, folder, target))
        for changes in (
            dict(classic=[]), dict(classic=[None]), dict(classic=["其他.md"]),
            dict(classic=[target.name, "其他.md"]),
            dict(selected=["其他.md"]), dict(selected=[target.name, "其他.md"]),
            dict(errors=["位置不可用"]), dict(folder=["Temp", "另一个目录"]),
        ):
            with self.subTest(changes=changes):
                self.assertFalse(probe.matches(info | classic | changes, folder, target))

    def test_original_failure_and_wrong_selection(self):
        folder = Path(r"D:\checks\local-ai-chat-88isrxfc")
        target = folder / "导出文件.md"
        good = dict(folder=["此电脑", "本地磁盘 (D:)", "checks", folder.name],
                    selected=["导出文件.md"], errors=[])
        self.assertTrue(probe.matches(good, folder, target))
        for changes in (
            dict(errors=["位置不可用"]),
            dict(selected=[]),
            dict(selected=["别的文件.md"]),
            dict(folder=["本地磁盘 (D:)", "unrelated", folder.name]),
            dict(folder=["Disk (E:)", "checks", folder.name]),
            dict(selected=["导出文件.md", "多选.md"]),
        ):
            with self.subTest(changes=changes):
                self.assertFalse(probe.matches(good | changes, folder, target))

    def test_hidden_extensions_must_be_unambiguous(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            target = folder / "完整 对话.md"
            target.touch()
            observation = dict(folder=list(folder.parts[1:]), selected=["完整 对话"], errors=[])
            self.assertTrue(probe.matches(observation, folder, target))
            (folder / "完整 对话.txt").touch()
            self.assertFalse(probe.matches(observation, folder, target))

    def test_open_folder_has_no_file_selection_contract(self):
        folder = Path(r"D:\private\output")
        info = dict(folder=["private", "output"], selected=[], errors=[])
        self.assertTrue(probe.matches(info, folder, None))
        self.assertFalse(probe.matches(info | dict(folder=[]), folder, None))

    def test_keep_temporary_folder_on_unconfirmed_launch(self):
        with self.assertRaises(probe.ExplorerError):
            with probe.workspace("local-ai-check-") as directory:
                raise probe.ExplorerError("unconfirmed")
        retained = Path(directory)
        self.assertTrue(retained.is_dir())
        retained.rmdir()
        with probe.workspace("local-ai-check-") as completed:
            self.assertTrue(Path(completed).is_dir())
        self.assertFalse(Path(completed).exists())


if __name__ == "__main__":
    unittest.main()
