import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from unittest.mock import patch

import game_texture_files as files


class MediaCopyTests(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        base = Path(space.name)
        self.root = base / "copy"
        self.root.mkdir()
        self.original = base / "media"
        (self.original / "system").mkdir(parents=True)
        (self.original / "untouched").mkdir()
        (self.original / "system/title").write_bytes(b"old")
        (self.original / "system/neighbour").write_bytes(b"same")
        (self.original / "untouched/bgm").write_bytes(b"song")
        self.link = self.root / "img"
        files._link_dir(self.original, self.link)
        self.target = self.link / "system/title"

    def change(self):
        with files.texture_access(self.root):
            files.replace_texture_bytes(self.root, self.target, b"old", b"new")

    def test_detaches_ancestor_and_preserves_siblings(self):
        self.change()
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertEqual((self.original / "system/title").read_bytes(), b"old")
        self.assertEqual((self.link / "system/neighbour").read_bytes(), b"same")
        self.assertEqual((self.link / "untouched/bgm").read_bytes(), b"song")
        self.assertTrue(files.linked(self.link / "untouched"))
        self.assertFalse(files.linked(self.link))

    def test_prepare_failed_preserves_shared_tree(self):
        with patch.object(files.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.change()
        self.assertTrue(files.linked(self.link))
        self.assertEqual(self.target.read_bytes(), b"old")
        self.assertEqual(list(self.root.iterdir()), [self.link])
        self.change()

    def test_recovers_interruption_between_directory_renames(self):
        swap = self.root / files.SWAP
        swap.mkdir()
        (swap / "target.json").write_text(json.dumps("img"), encoding="utf-8")
        (swap / "branch").mkdir()
        self.link.rename(swap / "original-link")
        with self.assertRaises(RuntimeError), files.texture_access(self.root, inspect_only=True):
            pass
        self.change()
        self.assertEqual((self.original / "system/title").read_bytes(), b"old")
        self.assertFalse(swap.exists())

    def test_changed_file_and_hardlinks(self):
        self.change()
        self.target.unlink()
        os.link(self.original / "system/title", self.target)
        with self.assertRaises(RuntimeError), files.texture_access(self.root):
            files.replace_texture_bytes(self.root, self.target, b"unexpected", b"other")
        self.assertEqual(self.target.read_bytes(), b"old")
        self.change()
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertEqual((self.original / "system/title").read_bytes(), b"old")

    @unittest.skipUnless(os.name == "nt", "Windows byte-range locking")
    def test_new_empty_lock_waits_before_first_texture_write(self):
        import msvcrt

        # Discover the actual per-copy filename using a private lock directory.
        with patch.object(files.tempfile, "gettempdir", return_value=str(self.root.parent)):
            with files.texture_access(self.root, inspect_only=True):
                pass
            marker, = (self.root.parent / "localai-texture-locks").iterdir()
            with marker.open("w+b") as owner:
                msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)

                def release_first_writer(_):
                    self.assertFalse(owner.closed, "second writer did not acquire the released range")
                    self.assertEqual(self.target.read_bytes(), b"old")
                    owner.close()

                # Another writer owns byte zero of the still empty marker. Waiting
                # is required before the second job can touch the texture.
                with patch.object(files.time, "sleep", side_effect=release_first_writer) as wait:
                    self.change()
                wait.assert_called_once()
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertEqual((self.original / "system/title").read_bytes(), b"old")

    def test_concurrent_jobs_serialize_and_notice_stale_input(self):
        def update():
            try:
                self.change()
            except RuntimeError as exc:
                return "stale" if "识别后" in str(exc) else str(exc)
            return "updated"
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(update) for _ in range(2)]
            self.assertCountEqual([j.result() for j in jobs], ["updated","stale"])
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertEqual((self.original / "system/title").read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
