import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

import one_click_game_text as game_text


def make_asar(path, files, *, integrity=False):
    tree = {"files": {}}
    payload = bytearray()
    for parts, value in files.items():
        node = tree
        for part in parts[:-1]:
            node = node["files"].setdefault(part, {"files": {}})
        node["files"][parts[-1]] = {"size": len(value), "offset": str(len(payload))}
        if integrity:
            node["files"][parts[-1]]["integrity"] = {"algorithm": "SHA256"}
        payload.extend(value)
    raw = json.dumps(tree).encode()
    padded = raw + bytes(-len(raw) % 4)
    path.write_bytes(struct.pack("<4I", 4, 8 + len(padded), 4 + len(padded), len(raw)) + padded + payload)


def unpack_entry(archive, parts):
    blob = archive.read_bytes()
    _, _, _, size = struct.unpack_from("<4I", blob)
    entry = json.loads(blob[16:16 + size])
    for part in parts:
        entry = entry["files"][part]
    start = 16 + ((size + 3) // 4) * 4 + int(entry["offset"])
    return blob[start:start + entry["size"]]


class TyranoAsarTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(game_text.local_qwen.enable_progress, game_text.local_qwen.PROGRESS_JSONL)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "old-electron"
        archive = self.root / "resources" / "app.asar"
        archive.parent.mkdir(parents=True)
        self.scene = "こんにちは[r]世界[p]\n[glink text=\"はじめる\" target=start]\n[iscript]\nvar secret = '秘密';\n[endscript]\n"
        self.files = {("index.html",): b"<html/>", ("tyrano", "tyrano.js"): b"engine",
                      ("data", "scenario", "scene1.ks"): self.scene.encode(), ("data", "image.bin"): b"binary"}
        make_asar(archive, self.files)

    def inspect(self):
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            game_text.main([str(self.root), "--inspect-only", "--progress-jsonl"])
        return json.loads(captured.getvalue().splitlines()[-1])

    def test_public_entry_writes_copy_and_preserves_other_entries(self):
        archive = self.root / "resources" / "app.asar"
        before = archive.read_bytes()
        report = self.inspect()
        self.assertEqual(("ready", 2), (report["outcome"], report["total"]))
        mapping = self.root.parent / "map.json"
        mapping.write_text(json.dumps({"こんにちは": "你好", "はじめる": "开始"}, ensure_ascii=False), encoding="utf-8")
        output = self.root.with_name("translated")
        self.assertEqual(0, game_text.main([str(self.root), "--translations", str(mapping), "--output-dir", str(output)]))
        translated = output / "resources" / "app.asar"
        changed = unpack_entry(translated, ("data", "scenario", "scene1.ks")).decode()
        self.assertEqual(self.scene.replace("こんにちは", "你好").replace("はじめる", "开始"), changed)
        self.assertEqual(b"binary", unpack_entry(translated, ("data", "image.bin")))
        self.assertEqual(before, archive.read_bytes())

    def test_control_only_and_integrity_are_rejected(self):
        archive = self.root / "resources" / "app.asar"
        files = dict(self.files)
        files[("data", "scenario", "scene1.ks")] = b"[iscript]\nsecret = 'Fake title';\n[endscript]\n@jump storage=other.ks\n"
        make_asar(archive, files)
        self.assertEqual("unsupported", self.inspect()["outcome"])
        make_asar(archive, self.files, integrity=True)
        self.assertEqual("unsupported", self.inspect()["outcome"])


if __name__ == "__main__":
    unittest.main()
