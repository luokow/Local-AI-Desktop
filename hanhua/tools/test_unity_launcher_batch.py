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
from unittest.mock import patch

import unity_xuat
import one_click_unity
from test_unity_plugin_arch import pe


def cold_start(test, bridge, game):
    """Use the actual bridge, CLI and local client in a new interpreter, stopping before game startup."""
    child = """
import json, os, runpy, sys, types
def forbid(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', 'os.startfile', 'os.system'):
        raise AssertionError(event)
sys.addaudithook(forbid)
def receive(root, exe_name, *, game_args):
    import one_click_unity as cli, local_qwen, unity_xuat
    print(json.dumps(dict(script=cli.__file__, root=str(root), exe=exe_name, args=game_args,
        engine=cli.selected_engine(), cloud=cli.cloud_translation(), port=local_qwen.LOCAL_PORT,
        model=os.environ.get('HANHUA_LOCAL_MODEL'), work=os.environ.get('LOCAL_AI_HANHUA_WORK_ROOT'),
        vendor=str(unity_xuat.vendor_dirs()[0]), leaks=[k for k in os.environ
            if k.startswith('HANHUA_API_') or k.endswith('_API_KEY') or k == 'HANHUA_CLOUD_CONFIG'])))
    return 0
sys.modules['unity_auto_play'] = types.SimpleNamespace(launch_and_watch=receive)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HANHUA_", "LOCAL_AI_HANHUA_"))}
    env.update(HANHUA_UNITY_ENGINE="aliyun", HANHUA_API_BATCH="sensitive", HANHUA_API_SCOPE="sensitive",
               HANHUA_CLOUD_CONFIG="sensitive", HANHUA_API_KEY="sensitive", OPENAI_API_KEY="sensitive")
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-E", "-P", "-c", child,
                             str(bridge), "--play", ".", "--", "-window-mode", "borderless"],
                            cwd=game, capture_output=True, encoding="utf8", timeout=10, env=env)
    test.assertEqual(result.returncode, 0, result.stderr)
    return json.loads(result.stdout)


class UnityLauncherBatchTests(unittest.TestCase):
    def test_batch_preserves_special_game_path_and_local_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "中文 空格 % !"
            game = base / "游戏 空格 % !"
            game.mkdir(parents=True)
            (game / "Game.exe").write_bytes(b"fixture")
            tools = base / "fake-tools"
            tools.mkdir()
            old = base / "原 工具"
            old_tools = old / "tools"
            old_tools.mkdir(parents=True)
            (old_tools / "one_click_unity.py").write_text("raise SystemExit(99)\n", encoding="utf-8")
            selected = {
                "HANHUA_PACK_ROOT": str(old),
                "LOCAL_AI_HANHUA_WORK_ROOT": str(base / "另选 工作目录"),
                "HANHUA_UNITY_VENDOR": str(base / "插件 覆盖"),
                "HANHUA_MIT_ROOT": str(base / "独立 MIT"),
            }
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
                "    'cloud': os.environ.get('HANHUA_CLOUD_CONFIG'),\n"
                "    'roots': {k: os.environ.get(k) for k in "
                "    ('HANHUA_PACK_ROOT','LOCAL_AI_HANHUA_WORK_ROOT','HANHUA_UNITY_VENDOR','HANHUA_MIT_ROOT')},\n"
                "    'leaks': [k for k in os.environ if k.startswith('HANHUA_API_') or k.endswith('_API_KEY')],\n"
                "    'script': __file__, 'imports': sys.path,\n"
                "    'flags': [sys.flags.dont_write_bytecode, sys.flags.utf8_mode]\n"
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
            with (patch.object(unity_xuat, "TOOLS", tools),
                  patch.dict(os.environ, {**selected, "HANHUA_API_KEY": "fixture-only-sensitive",
                                          "HANHUA_CLOUD_CONFIG": "fixture-only-config"})):
                batch = unity_xuat.write_launcher(
                    game,
                    game / "Game.exe",
                    python_exe=sys.executable,
                    local_model="fixture-local",
                    local_port=18136,
                )
            raw = batch.read_bytes()
            self.assertTrue(raw.isascii())
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
            self.assertIn(str(sys.executable).encode("ascii"), raw)
            bridge = (game / "BepInEx/config/hanhua_unity_play.py").read_bytes()
            self.assertTrue(bridge.isascii())
            self.assertNotIn(b"fixture-only-", raw + bridge)
            env = dict(os.environ, HANHUA_LAUNCH_RECEIPT=str(receipt), HANHUA_CLOUD_CONFIG="must-not-leak",
                       HANHUA_API_SCOPE="test", HANHUA_API_BATCH="test", HANHUA_API_KEY="test",
                       OPENAI_API_KEY="test", DASHSCOPE_API_KEY="test", HANHUA_UNITY_ENGINE="aliyun",
                       PYTHONPATH=str(old_tools))
            for key in selected:
                env.pop(key, None)
            subprocess.run(["cmd.exe", "/d", "/c", "call", str(batch)], check=True, cwd=game, env=env,
                           creationflags=subprocess.CREATE_NO_WINDOW)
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
            self.assertEqual(selected, got["roots"])
            self.assertEqual([], got["leaks"])
            self.assertEqual(tools / "one_click_unity.py", Path(got["script"]))
            self.assertNotIn(str(old_tools), got["imports"])
            self.assertNotIn(str(game / "BepInEx/config"), got["imports"])
            self.assertEqual([1, 1], got["flags"])

    def test_stale_bridge_cannot_fall_through_to_a_game_owned_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "游戏"
            with patch.object(unity_xuat, "TOOLS", base / "已迁走的本地工具"):
                bridge = unity_xuat.write_play_bridge(root)
            shadow = bridge.with_name("one_click_unity.py")
            shadow.write_text("def main(args): return 79\n", encoding="utf8")
            p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(bridge), "--play", "."],
                               cwd=root, capture_output=True, encoding="utf8", timeout=10)
            self.assertNotEqual(p.returncode, 79)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("开始汉化", p.stderr)

    def test_trusted_old_bridge_is_rebound_without_running_it_or_losing_local_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            old = base / "原 汉化包"
            game = old / "work/旧 游戏"
            (game / "Demo_Data/Managed").mkdir(parents=True)
            (game / "Demo.exe").write_bytes(pe(0x8664))
            tools = old / "tools"
            tools.mkdir()
            (tools / "one_click_unity.py").write_text("raise SystemExit(82)", encoding="utf8")
            env = {"LOCALAI_UNITY_STATE_ROOT": str(base / "registry"), "HANHUA_PACK_ROOT": str(old),
                   "HANHUA_UNITY_ENGINE": "aliyun", "HANHUA_CLOUD_CONFIG": "cloud-sentinel"}
            with patch.dict(os.environ, env):
                for key in ("HANHUA_LOCAL_MODEL", "HANHUA_LOCAL_PORT", "HANHUA_UNITY_VENDOR", "LOCAL_AI_HANHUA_WORK_ROOT"):
                    os.environ.pop(key, None)
                before = unity_xuat.capture_managed_snapshot(game)
                (game / "winhttp.dll").write_bytes(pe(0x8664))
                (game / "BepInEx/core").mkdir(parents=True)
                (game / "BepInEx/core/BepInEx.dll").write_bytes(b"fixture")
                plugin = game / "BepInEx/plugins/XUnity.AutoTranslator/XUnity.AutoTranslator.Plugin.BepInEx.dll"
                plugin.parent.mkdir(parents=True)
                plugin.write_bytes(b"fixture")
                bridge = game / "BepInEx/config/hanhua_unity_play.py"
                bridge.parent.mkdir(parents=True)
                alias = '先前的 "本地" 模型'
                bridge.write_text(
                    "# Generated by Local AI. This file only imports the trusted tool folder.\n"
                    "import os, sys\n"
                    f"sys.path.insert(0, {json.dumps(str(tools))})\n"
                    f'os.environ["HANHUA_LOCAL_MODEL"] = {json.dumps(alias)}\n'
                    'os.environ["HANHUA_LOCAL_PORT"] = "18321"\n'
                    'os.environ["HANHUA_API_KEY"] = "legacy-sentinel"\n'
                    "raise SystemExit(81)\n", encoding="ascii")
                (game / "点我启动汉化版.bat").write_text("@echo off\n", encoding="ascii")
                config = unity_xuat.write_translator_config(game, "mono")
                saved = config.read_bytes()
                unity_xuat.record_managed_install(game, before)
                # The previous launcher added [Custom] and cleared Url on exit.
                # Only this exact delta to the bound original is recoverable.
                for section, key, value in (
                    ("Service", "Endpoint", "CustomTranslate"), ("Service", "FallbackEndpoint", ""),
                    ("Custom", "Url", "http://127.0.0.1:1/old"), ("Service", "Endpoint", ""),
                    ("Service", "FallbackEndpoint", ""), ("Custom", "Url", ""),
                ):
                    unity_xuat.set_ini_key(config, section, key, value)
                residue = config.read_bytes()
                self.assertNotEqual(residue, saved)
                for altered in (residue.replace(b"Url=", b"Url=manual"), b"# user\r\n" + residue):
                    config.write_bytes(altered)
                    self.assertFalse(unity_xuat.installation_preflight(game)[0])
                    self.assertEqual(config.read_bytes(), altered)
                config.write_bytes(residue)
                self.assertTrue(unity_xuat.installation_preflight(game)[0])
                self.assertEqual(config.read_bytes(), residue)
                for index in range(2):
                    with self.subTest(reprepare=index):
                        self.assertEqual(one_click_unity.main(["--install-only", str(game)]), 0)
                        self.assertEqual(config.read_bytes(), saved)
                        self.assertNotIn(b"sentinel", bridge.read_bytes())
                        got = cold_start(self, bridge, game)
                        self.assertEqual(Path(got["script"]), Path(one_click_unity.__file__))
                        self.assertEqual(got["root"], str(game))
                        self.assertEqual(got["exe"], "Demo.exe")
                        self.assertEqual(got["args"], ["-window-mode", "borderless"])
                        self.assertEqual(got["engine"], "local")
                        self.assertFalse(got["cloud"])
                        self.assertEqual(got["leaks"], [])
                        self.assertEqual(got["model"], alias)
                        self.assertEqual(got["port"], 18321)
                        self.assertEqual(got["work"], str(old / "work"))
                        self.assertEqual(got["vendor"], str(old / "tools/vendor/unity"))
                os.environ.update(HANHUA_LOCAL_MODEL="replacement", HANHUA_LOCAL_PORT="18432")
                self.assertEqual(one_click_unity.main(["--install-only", str(game)]), 0)
                got = cold_start(self, bridge, game)
                self.assertEqual((got["model"], got["port"]), ("replacement", 18432))
                bridge.write_text("raise SystemExit(83)\n", encoding="ascii")
                self.assertEqual(one_click_unity.main(["--install-only", str(game)]), 1)
                self.assertEqual(bridge.read_text("ascii"), "raise SystemExit(83)\n")

    def test_standalone_port_can_be_selected_without_a_model_and_bad_ports_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "独立启动"
            (root / "Demo_Data/Managed").mkdir(parents=True)
            exe = root / "Demo.exe"
            exe.write_bytes(pe(0x8664))
            for port, expected in (("18555", 18555), ("65536", 18135), ("0", 18135), ("²", 18135)):
                with self.subTest(port=port):
                    unity_xuat.write_launcher(root, exe, local_model="", local_port=port)
                    got = cold_start(self, root / "BepInEx/config/hanhua_unity_play.py", root)
                    self.assertIsNone(got["model"])
                    self.assertEqual(got["port"], expected)


if __name__ == "__main__":
    unittest.main()
