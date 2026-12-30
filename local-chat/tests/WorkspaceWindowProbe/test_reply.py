"""Exercise the Windows sharing mode used by the installed-window probe."""
from contextlib import contextmanager
import ctypes
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import win32con
import win32file

import run


@contextmanager
def lock_reply(path):
    handle = win32file.CreateFile(str(path), win32con.GENERIC_READ, 0, None,
                                  win32con.OPEN_EXISTING, 0, None)
    try:
        yield handle
    finally:
        if int(handle):
            handle.Close()


class FixturePortTests(unittest.TestCase):
    def test_prepare_keeps_assigned_ports_and_paths_intact(self):
        for folder, ports in (
            ("first", (58188, 50222, 50333)),
            ("second", (50111, 58188, 50333)),
            ("case-8188", (50111, 50222, 50333)),
            ("normal", (51111, 52222, 53333)),
        ):
            with self.subTest(folder=folder, ports=ports), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / folder
                client = run.Client(None, root, False, desktop=("unused", None))
                with patch.object(run.socket, "socket") as factory:
                    sock = factory.return_value.__enter__.return_value
                    sock.getsockname.side_effect = [("127.0.0.1", port) for port in ports]
                    client.prepare_fixture()
                runtime = root / "runtime"
                service = run.get(runtime / "model-service.json")
                models = run.get(runtime / "model-profiles.json")["profiles"]
                video = run.get(runtime / "video-model-profiles.json")["profiles"][0]["Service"]
                self.assertEqual(ports[0], service["port"])
                self.assertEqual(list(ports[:2]), [m["service"]["port"] for m in models])
                self.assertEqual(ports[2], video["port"])
                self.assertEqual(f"http://127.0.0.1:{ports[2]}/", video["BaseUri"])
                self.assertEqual(root / "llama-server.exe", Path(service["server_executable"]))


class DesktopLifetimeTests(unittest.TestCase):
    def test_stop_releases_only_its_own_desktop(self):
        # No application is launched. A released handle must not be closed
        # again when its wrapper is collected during the next fixture.
        with tempfile.TemporaryDirectory() as folder:
            app=run.Client(None,Path(folder),False)
            first=app.desk
            app.stop()
            self.assertEqual(0,int(first))
            other=run.Client(None,Path(folder),False)
            try:
                app.stop()
                self.assertTrue(int(other.desk))
            finally:
                other.stop()


class ReplyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.reply = Path(directory.name) / "reply.json"
        self.reply.write_text('{"value": 17}', encoding="utf-8")

    def test_reusing_output_stops_both_translation_runs_before_starting_a_client(self):
        import image_real_e2e as real
        import image_single_file_export as single

        folder = self.reply.parent
        saved = folder / "译图.png"
        saved.write_bytes(b"previous result")
        with patch.object(run, "Client", side_effect=AssertionError("started client")) as start:
            for index, main in enumerate((single.main, real.main)):
                out = folder / str(index)
                args = ((None, saved, saved, saved, saved, out) if main is single.main else
                        (None, saved, saved, out, None, None, None, None, None, 0))
                main(*args)
                receipt = run.get(out / "receipt.json")
                self.assertEqual("FAIL", receipt["status"])
                self.assertIn("FileExistsError", receipt["exception"])
                self.assertEqual(b"previous result", saved.read_bytes())
            start.assert_not_called()

    def test_markdown_save_never_submits_existing_target_as_an_open_request(self):
        target = self.reply.with_suffix(".md")
        target.write_bytes(b"previous reply")
        with patch.object(run, "gui") as gui:
            gui.GetClassName.side_effect = {9:"#32770", 1:"Edit", 3:"ComboBox"}.__getitem__
            gui.GetParent.return_value = 3
            gui.EnumChildWindows.side_effect = lambda w, fn, data: fn(1, data)
            desk = type("Desk", (), {"EnumDesktopWindows": lambda self: [9]})()
            with self.assertRaises(FileExistsError):
                run.drive_native_folder_picker(type("Client", (), {"desk": desk})(), target)
            gui.PostMessage.assert_not_called()
        self.assertEqual(b"previous reply", target.read_bytes())

    def test_missing_file_is_not_submitted_to_the_windows_open_dialog(self):
        with patch.object(run, "gui") as gui:
            gui.GetClassName.side_effect = {9:"#32770", 1:"Edit"}.__getitem__
            gui.EnumChildWindows.side_effect = lambda w, fn, data: fn(1, data)
            desk = type("Desk", (), {"EnumDesktopWindows": lambda self: [9]})()
            with self.assertRaises(FileNotFoundError):
                run.drive_native_file_picker(type("Client", (), {"desk": desk})(), self.reply.with_suffix(".png"))
            gui.PostMessage.assert_not_called()

    def test_image_save_rechecks_after_typing_and_preserves_open_and_cancel(self):
        from image_single_file_export import _dialog
        image = self.reply.with_suffix(".png")
        desk = type("Desk", (), {"EnumDesktopWindows": lambda self: [9]})()
        client = type("Client", (), {"desk": desk})()
        with patch.object(run, "gui") as gui:
            gui.GetClassName.side_effect = {9:"#32770", 1:"Edit"}.__getitem__
            gui.EnumChildWindows.side_effect = lambda w, fn, data: fn(1, data)
            gui.SendMessage.side_effect = lambda *args: image.write_bytes(b"arrived while typing")
            with self.assertRaises(FileExistsError):
                _dialog(client, image, saving=True)
            gui.PostMessage.assert_not_called()
            gui.SendMessage.side_effect = None
            self.assertEqual(_dialog(client, image), "selected")
            self.assertEqual(_dialog(client), "cancelled")
            self.assertEqual([c.args[1] for c in gui.PostMessage.call_args_list],
                             [win32con.BM_CLICK, win32con.WM_CLOSE])
            self.assertEqual(image.read_bytes(), b"arrived while typing")

    def test_review_children_fail_before_opening_windows_confirmation(self):
        import game_text_window
        import translation_memory_review
        import sys
        from contextlib import chdir
        from tkinter import messagebox
        from types import SimpleNamespace

        # Run the child bootstrap with no real desktop or application. Replace
        # the OS boundary so even a regression never displays a native dialog.
        vision = Path(__file__).with_name("vision_review_child.py").read_text(encoding="utf-8")
        for child in (game_text_window.CHILD, translation_memory_review.CHILD, vision):
            root = str(self.reply.parent)
            window = SimpleNamespace(ReviewWindow=type("Review", (), {}), messagebox=messagebox)
            viewer = SimpleNamespace(VisionWindow=type("Vision", (), {}))
            with self.subTest(child=child[:48]), chdir(root), patch.object(sys, "argv", ["child", root]), \
                    patch.object(sys, "path", list(sys.path)), \
                    patch.dict(sys.modules, rm_text_window=window, rm_ui_appearance=SimpleNamespace(), vision_window=viewer), \
                    patch("runpy.run_path"), patch.object(messagebox.Message, "show", return_value="yes") as native, \
                    patch.dict(vars(messagebox), {}):
                cfg = {"toolroot": root, "kind": "game"}
                exec(child, dict(cfg, cfg=cfg))
                for name in ("askyesno", "askokcancel", "askyesnocancel", "showwarning", "showerror", "showinfo"):
                    with self.subTest(dialog=name), self.assertRaises(AssertionError):
                        getattr(messagebox, name)("核对译文", "确认仍要保存吗？")
                native.assert_not_called()

    def test_native_picker_uses_one_spelling_for_short_and_long_roots(self):
        import win32api
        parent = self.reply.parent.resolve()
        selected = parent / "picker folder with spaces"
        selected.mkdir()
        short = win32api.GetShortPathName(str(selected))
        self.assertEqual(selected, run.picker_root(short))
        self.assertEqual(selected, run.picker_root(selected))
        self.assertNotEqual(run.picker_root(parent), run.picker_root(short))

    def test_studio_accepts_the_native_picker_path_from_a_short_temp_root(self):
        import win32api
        from footer_actions import enter_studio

        root = self.reply.parent.resolve() / "ordinary studio root"
        root.mkdir()
        alias = Path(win32api.GetShortPathName(str(root)))
        if alias == root:  # Volumes with 8.3 names disabled
            alias = root / ".." / root.name

        class Studio:
            dir = alias
            selected = ""

            def req(self, action, field=None):
                if action == "rects":
                    return {"bounds": {"BeginHanhuaStudio": {}, "HanhuaSourcePath": {}}}
                if (action, field) == ("value", "HanhuaSourcePath"):
                    return {"value": self.selected}
                raise AssertionError((action, field))

            def click(self, field):
                self.clicked = field

        def select(app, folder):
            self.assertEqual("BeginHanhuaStudio", app.clicked)
            app.selected = win32api.GetLongPathName(win32api.GetFullPathName(str(folder)))
            return "selected"

        app = Studio()
        with patch.object(run, "drive_native_folder_picker", select):
            enter_studio(run, app, "hanhua")
        self.assertEqual(str(root / "校对样例"), app.selected)

    def test_save_picker_waits_for_suggested_name_then_checks_actual_destination(self):
        # A visible address edit and a late default filename reproduced a save to Documents.
        # Only the filename box must be edited, including when the same basename occurs elsewhere.
        target = self.reply.parent / "会议安排.md"
        default = "local-ai-reply-20261216-014903.md"
        wrong = str(self.reply.parent / "other" / target.name)
        fields = {1: "search", 2: ""}
        pending = [default]
        selected = [None]
        clicks = []
        writes = []
        class Desktop:
            polls = 0
            def EnumDesktopWindows(self):
                self.polls += 1
                if self.polls == 2:
                    fields[2] = default
                if self.polls == 3 and selected[0] == 2:
                    fields[2] = wrong
                return [9]

        def send(hwnd, msg, size, data):
            if msg == win32con.WM_SETTEXT:
                # A programmatic assignment can change only the displayed value.
                fields[hwnd] = str(data)
                return 1
            if msg == win32con.WM_NEXTDLGCTL:
                self.assertEqual((9, 2, 1), (hwnd, size, data))
                selected[0] = size
                return 1
            if msg == win32con.EM_SETSEL:
                self.assertEqual((selected[0], 0, -1), (hwnd, size, data))
                writes.append(hwnd)
                fields[hwnd] = ""
                return 1
            if msg == win32con.WM_CHAR:
                self.assertEqual(selected[0], hwnd)
                fields[hwnd] += chr(size)
                pending[0] = fields[hwnd]
                return 1
            if msg == win32con.WM_GETTEXT:
                text = fields[hwnd][:size - 1]
                ctypes.memmove(data, ctypes.create_unicode_buffer(text), (len(text) + 1) * 2)
                return len(text)
            raise AssertionError(msg)

        with patch.object(run, "gui") as gui:
            gui.GetClassName.side_effect = lambda w: {9: "#32770", 1: "Edit", 2: "Edit", 3: "ComboBox"}[w]
            gui.GetParent.return_value = 3
            gui.GetDlgItem.return_value = 8
            gui.EnumChildWindows.side_effect = lambda w, fn, data: [fn(i, data) for i in (1, 2)]
            gui.PostMessage.side_effect = lambda *args: clicks.append((fields[2], pending[0]))
            gui.SendMessage.side_effect = send
            client = type("TestClient", (), {"desk": Desktop()})()
            self.assertEqual("selected", run.drive_native_folder_picker(client, target))
        self.assertEqual([(str(target), str(target))], clicks)
        self.assertEqual("search", fields[1])
        self.assertEqual([2, 2], writes)

    def test_lock_released_while_waiting(self):
        with lock_reply(self.reply) as handle:
            # The process check runs only after the first read encounters the lock.
            result = run.await_reply(self.reply, handle.Close, context="unlock")
        self.assertEqual({"value": 17}, result)
        self.assertFalse(self.reply.exists())

    def test_continued_lock_expires_and_preserves_reply(self):
        with lock_reply(self.reply), self.assertRaises(TimeoutError):
            run.await_reply(self.reply, lambda: None, context="locked",
                            timeout_seconds=.15, interval_seconds=.01)
        self.assertTrue(self.reply.exists())

    def test_invalid_reply_is_reported(self):
        self.reply.write_text("{", encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            run.await_reply(self.reply, lambda: None, context="invalid")

    def test_queue_snapshot_retries_only_read_and_preserves_file(self):
        import hanhua_queue
        from unittest.mock import patch
        with lock_reply(self.reply) as handle, patch.object(hanhua_queue.time, "sleep", lambda _: handle.Close()):
            value = hanhua_queue.read_snapshot(self.reply)
        self.assertEqual(value, {"value": 17})
        self.assertTrue(self.reply.exists())

    def test_queue_snapshot_reports_persistent_lock_or_bad_json(self):
        import hanhua_queue
        with lock_reply(self.reply), self.assertRaises(PermissionError):
            hanhua_queue.read_snapshot(self.reply, seconds=.05)
        self.reply.write_text("{", encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            hanhua_queue.read_snapshot(self.reply)

    def test_save_reply_snapshot_distinguishes_written_wrong_body(self):
        import task_recovery
        test = self

        class StatusClient:
            def req(self, action, identifier=""):
                if action == "rects":
                    return {"bounds": {"ChatWorkspaceStatus": {}}}
                test.assertEqual(("value", "ChatWorkspaceStatus"), (action, identifier))
                return {"value": "已保存：C:\\test\\会议安排.md"}

        actual = task_recovery._save_reply_snapshot(StatusClient(), self.reply, "independent expected body")
        self.assertIn("visibleDialogCount", actual)
        self.assertTrue(actual["exists"])
        self.assertFalse(actual["contentMatches"])
        self.assertEqual("已保存：C:\\test\\会议安排.md", actual["status"])


if __name__ == "__main__":
    unittest.main()
