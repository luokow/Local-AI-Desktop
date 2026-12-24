"""Replay Explorer observations without opening a desktop or playing any sound."""
import unittest
from pathlib import Path
import tempfile

import explorer_probe as probe


class Reveal(unittest.TestCase):
    def test_system_desktop_requires_explicit_disposable_workflow(self):
        from unittest.mock import patch
        import os
        env = dict(LOCAL_AI_CI_EXPORT_DESKTOP="1", GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted")
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(probe.use_runner_shell())
        with patch.dict(os.environ, env, clear=True):
            self.assertTrue(probe.use_runner_shell())
            del os.environ["LOCAL_AI_CI_EXPORT_DESKTOP"]
            self.assertFalse(probe.use_runner_shell())
        for override in (dict(GITHUB_ACTIONS="false"), dict(RUNNER_ENVIRONMENT="self-hosted")):
            with patch.dict(os.environ, env | override, clear=True), self.assertRaises(probe.ExplorerError):
                probe.use_runner_shell()

    def test_export_desktop_only_borrows_the_hosted_shell_when_requested(self):
        from unittest.mock import patch
        with patch.object(probe, "win32service") as svc, patch.object(probe, "use_runner_shell") as enabled:
            enabled.return_value = False
            self.assertEqual("LocalAIExport12345678", probe.export_desktop("LocalAIExport12345678")[0])
            svc.OpenDesktop.assert_not_called()
            enabled.return_value = True
            with patch.object(probe.ctypes.windll.user32, "GetShellWindow", return_value=0):
                with self.assertRaises(probe.ExplorerError):
                    probe.export_desktop("LocalAIExport12345678")
                svc.OpenDesktop.assert_not_called()
            with patch.object(probe.ctypes.windll.user32, "GetShellWindow", return_value=123):
                self.assertEqual("Default", probe.export_desktop("LocalAIExport12345678")[0])
                svc.OpenDesktop.assert_called_once()


    def test_hosted_picker_rejects_foreign_dialogs(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import run
        client = SimpleNamespace(dname="Default", hwnd=10)
        with patch.object(run.proc, "GetWindowThreadProcessId", side_effect=lambda h: (0, h // 10)), \
                patch.object(run.gui, "GetAncestor", return_value=10) as owner:
            self.assertTrue(run._owns_picker(client, 11))
            self.assertTrue(run._owns_picker(client, 21))
            owner.return_value = 42
            self.assertFalse(run._owns_picker(client, 21))

    def test_chat_exports_choose_the_shell_fixture_before_launch(self):
        from unittest.mock import patch
        import chat_continuity
        import chat_revision
        import export_roundtrip

        class DesktopRequested(Exception):
            pass

        # Intercept both choices before a window or application can be created.
        with patch.object(probe, "export_desktop", side_effect=DesktopRequested) as shell, \
                patch.object(probe.win32service, "CreateDesktop", side_effect=DesktopRequested) as private, \
                tempfile.TemporaryDirectory() as tmp:
            for key, check, exports in (
                ("cancel", chat_continuity.CASES["cancel"], True),
                ("different", chat_continuity.CASES["different"], True),
                ("files", chat_continuity.CASES["files"], True),
                ("revision", chat_revision.CASES["edit"], True),
                ("roundtrip", lambda exe: export_roundtrip.check(exe, Path(tmp)), True),
                ("meeting", chat_revision.CASES["meeting"], False),
            ):
                with self.subTest(key=key):
                    shell.reset_mock()
                    private.reset_mock()
                    with self.assertRaises(DesktopRequested):
                        check(None)
                    self.assertEqual(shell.called, exports)
                    self.assertEqual(private.called, not exports)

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
