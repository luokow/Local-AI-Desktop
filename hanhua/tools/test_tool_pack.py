"""Use only temporary copies of the local game tool settings. No service calls."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import local_qwen
import switch_mtool_engine as engine

TOOLS = Path(local_qwen.__file__).resolve().parent


class ToolPack(unittest.TestCase):
    def test_user_launchers_are_staged(self):
        stage = (Path(__file__).resolve().parents[2] / "local-chat/tools/stage-release-content.ps1").read_text("utf-8-sig")
        for name in ("setup_lg_config", "switch_mtool_engine", "qwen_mt_proxy", "game_ui_review"):
            with self.subTest(name=name):
                self.assertTrue(any(q + name + q in stage for q in ("'", '"')), name)

    def test_all_legacy_launchers_share_the_selected_mtool_location(self):
        with tempfile.TemporaryDirectory(prefix="本机工具 ") as tmp:
            pack = Path(tmp).resolve() / "汉化"
            pack.mkdir()
            cfg = pack.parent / "MTool/Tool/plugins/deepseek_config.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps(dict(apiKey="fixture-only", baseUrl="https://example.invalid",
                                           model="qwen-mt-plus")), "utf-8")
            with patch.dict(os.environ, {"HANHUA_PACK_ROOT": str(pack), "HANHUA_CLOUD_CONFIG": ""}):
                setup = runpy.run_path(str(TOOLS / "setup_lg_config.py"))
                self.assertEqual(setup["MT"], cfg)
                self.assertEqual(setup["LG_ROOT"], pack / "LinguaGacha")
                switch = runpy.run_path(str(TOOLS / "switch_mtool_engine.py"))
                self.assertEqual(switch["CONF"], cfg)
                self.assertEqual(switch["BACKUP"], cfg.with_name("deepseek_engine_backup.json"))
                direct = runpy.run_path(str(TOOLS / "translate_direct.py"))
                self.assertEqual(direct["cloud_config_path"](), cfg)
                with patch.object(Path, "read_text", autospec=True,
                                  return_value=cfg.read_text("utf-8")) as reader:
                    proxy = runpy.run_path(str(TOOLS / "qwen_mt_proxy.py"))
                    reader.assert_called_once_with(cfg, encoding="utf-8")
                self.assertEqual(proxy["UP_MODEL"], "qwen-mt-plus")
                override = pack / "连接.json"
                with patch.dict(os.environ, {"HANHUA_CLOUD_CONFIG": str(override)}):
                    self.assertEqual(direct["cloud_config_path"](), override)
                    self.assertEqual(switch["CONF"], cfg)
            with patch.dict(os.environ, {"HANHUA_PACK_ROOT": ""}), patch.object(local_qwen, "pack_root", return_value=pack):
                self.assertEqual(local_qwen.mtool_config(), cfg)

    def test_setup_and_restore_keep_existing_choices_and_credential(self):
        with tempfile.TemporaryDirectory(prefix="旧工具 ") as tmp, redirect_stdout(io.StringIO()) as log:
            root = Path(tmp).resolve()
            source = {"apiKey": "fixture-private", "baseUrl": "https://example.invalid", "model": "qwen-mt-plus",
                      "existing": ["manual"]}
            config = root / "deepseek_config.json"
            backup = root / "deepseek_engine_backup.json"
            config.write_text(json.dumps(source), "utf-8")
            with patch.object(engine, "CONF", config), patch.object(engine, "BACKUP", backup):
                self.assertEqual(engine.main(["local"]), 0)
                local = json.loads(config.read_text("utf-8"))
                self.assertEqual(local, dict(source, model=local_qwen.LOCAL_MODEL, baseUrl=local_qwen.LOCAL_BASE))
                self.assertEqual(engine.main(["local"]), 0)
                self.assertEqual(engine.main(["cloud"]), 0)
                self.assertEqual(json.loads(config.read_text("utf-8")), source)
                self.assertNotIn("fixture-private", backup.read_text("utf-8"))
            with patch.dict(os.environ, {"HANHUA_PACK_ROOT": str(root)}):
                setup = runpy.run_path(str(TOOLS / "setup_lg_config.py"))["main"]
                folder = root / "LinguaGacha"
                self.assertEqual(setup.__globals__["LG_ROOT"], folder)
                doc = folder / "userdata/config.json"
                doc.parent.mkdir(parents=True)
                doc.write_text(json.dumps({"models": [{"id": "private"}],
                                           "model_selection": {"translation": "private"}}), "utf-8")
                with patch.dict(setup.__globals__, {"MT": config}):
                    setup()
                    setup()
                saved = json.loads(doc.read_text("utf-8"))
                self.assertEqual(saved["model_selection"], {"translation": "private"})
                self.assertEqual([m["id"] for m in saved["models"]],
                                 ["private", "custom-qwen-mt-plus", "custom-qwen-local-chat"])
                self.assertNotIn("fixture-private", doc.read_text("utf-8"))
                self.assertNotIn("fixture-private", log.getvalue())


if __name__ == "__main__":
    unittest.main()
