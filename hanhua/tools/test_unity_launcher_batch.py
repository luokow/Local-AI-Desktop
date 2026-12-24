"""Windows-only launcher smoke test; it never opens a real game or model."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import unity_xuat


class UnityLauncherBatchTests(unittest.TestCase):
    def test_batch_preserves_special_game_path_and_local_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "中文 空格 % !"
            game = base / "游戏 空格 % !"
            game.mkdir(parents=True)
            (game / "Game.exe").write_bytes(b"fixture")
            tools = base / "fake-tools"
            tools.mkdir()
            receipt = base / "launch-receipt.json"
            (tools / "one_click_unity.py").write_text(
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "def main(args):\n"
                "  body = json.dumps({\n"
                "    'args': args, 'cwd': os.getcwd(),\n"
                "    'resolved': str(Path(args[1]).resolve()),\n"
                "    'python': sys.executable, 'engine': os.environ.get('HANHUA_UNITY_ENGINE'),\n"
                "    'model': os.environ.get('HANHUA_LOCAL_MODEL'),\n"
                "    'port': os.environ.get('HANHUA_LOCAL_PORT'),\n"
                "    'cloud': os.environ.get('HANHUA_CLOUD_CONFIG')\n"
                "  })\n"
                # The real bridge is detached. Release the game directory before
                # publishing the receipt so Windows can clean up the fixture.
                "  os.chdir(Path(sys.executable).parent)\n"
                "  receipt = Path(os.environ['HANHUA_LAUNCH_RECEIPT'])\n"
                "  pending = receipt.with_suffix('.tmp')\n"
                "  pending.write_text(body, encoding='utf-8')\n"
                "  pending.replace(receipt)\n"
                "  return 0\n",
                encoding="utf-8",
            )
            original_tools = unity_xuat.TOOLS
            unity_xuat.TOOLS = tools
            try:
                batch = unity_xuat.write_launcher(
                    game,
                    game / "Game.exe",
                    python_exe=sys.executable,
                    local_model="fixture-local",
                    local_port=18136,
                )
            finally:
                unity_xuat.TOOLS = original_tools
            raw = batch.read_bytes()
            self.assertTrue(raw.isascii())
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
            self.assertIn(str(sys.executable).encode("ascii"), raw)
            env = dict(os.environ, HANHUA_LAUNCH_RECEIPT=str(receipt), HANHUA_CLOUD_CONFIG="must-not-leak")
            subprocess.run(["cmd.exe", "/d", "/c", "call", str(batch)], check=True, cwd=game, env=env)
            for _ in range(50):
                if receipt.is_file():
                    break
                time.sleep(0.05)
            self.assertTrue(receipt.is_file(), "the configured Python did not run the bridge")
            got = json.loads(receipt.read_text(encoding="utf-8"))
            self.assertEqual(["--play", "."], got["args"])
            self.assertEqual(str(game), got["cwd"])
            self.assertEqual(str(game), got["resolved"])
            self.assertEqual(sys.executable, got["python"])
            self.assertEqual("local", got["engine"])
            self.assertEqual("fixture-local", got["model"])
            self.assertEqual("18136", got["port"])
            self.assertIsNone(got["cloud"])


if __name__ == "__main__":
    unittest.main()
