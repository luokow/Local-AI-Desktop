"""Exercise the Windows sharing mode used by the installed-window probe."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest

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


class ReplyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.reply = Path(directory.name) / "reply.json"
        self.reply.write_text('{"value": 17}', encoding="utf-8")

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


if __name__ == "__main__":
    unittest.main()
