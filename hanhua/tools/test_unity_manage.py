"""Public CLI checks for Unity installation inspection and narrow restoration."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


# Test sources can be separate from the selected release or original launcher.
sys.path.append(str(Path(__file__).resolve().parent))
import local_qwen  # noqa: E402
import unity_xuat  # noqa: E402
import one_click_unity  # noqa: E402


TOOLS = Path(unity_xuat.__file__).resolve().parent
MANAGE = local_qwen.launcher_path(TOOLS / "unity_manage.py")


def command(*args: str, glossary: str | None = None) -> tuple[int, dict]:
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    # Keep test-only ownership records out of the real Local AI state.
    game = Path(args[1])
    environment["LOCALAI_UNITY_STATE_ROOT"] = str(game.parent / ".registry")
    if glossary is None:
        environment.pop("HANHUA_GLOSSARY", None)
    else:
        environment["HANHUA_GLOSSARY"] = glossary
    result = subprocess.run(
        [sys.executable, "-B", str(MANAGE), *args],
        cwd=TOOLS,
        text=True,
        encoding="utf-8",
        capture_output=True,
        env=environment,
        check=False,
    )
    return result.returncode, json.loads(result.stdout)


class UnityManageCliTests(unittest.TestCase):
    def make_game(self, temp: str) -> Path:
        root = Path(temp) / "Demo"
        root.mkdir()
        (root / "Demo.exe").write_bytes(b"MZ")
        (root / "GameAssembly.dll").write_bytes(b"assembly")
        return root

    def record_state(self, root: Path, before: dict) -> dict:
        with patch.dict(os.environ, {"LOCALAI_UNITY_STATE_ROOT": str(root.parent / ".registry")}):
            return unity_xuat.record_managed_install(root, before)

    def test_inspect_blocks_unknown_bepinex_install(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            plugin = root / "BepInEx" / "plugins" / "other.dll"
            plugin.parent.mkdir(parents=True)
            plugin.write_bytes(b"unrelated mod")

            code, report = command("--inspect", str(root))

        self.assertEqual(code, 2)
        self.assertTrue(report["blocked"])
        self.assertTrue(report["conflict"])
        self.assertEqual(report["backend"], "il2cpp")
        self.assertIn("未验证", report["message"])

    def test_restore_reverts_only_unchanged_managed_files(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            changed = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
            changed.parent.mkdir(parents=True)
            changed.write_text("old", encoding="utf-8")
            unrelated = root / "BepInEx" / "plugins" / "keep.dll"
            unrelated.parent.mkdir(parents=True)
            unrelated.write_bytes(b"keep")
            before = changed.read_bytes()
            snapshot = unity_xuat.capture_managed_snapshot(root)
            changed.write_text("new", encoding="utf-8")
            created = root / "点我启动汉化版.bat"
            created.write_text("launcher", encoding="utf-8")
            self.record_state(root, snapshot)

            code, report = command("--restore", str(root))

            self.assertEqual(code, 0)
            self.assertEqual(changed.read_bytes(), before)
            self.assertFalse(created.exists())
            self.assertEqual(unrelated.read_bytes(), b"keep")
            self.assertEqual(report["restored"], 2)

    def test_install_snapshot_tracks_only_changed_paths_and_keeps_original_bytes(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            config = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
            config.parent.mkdir(parents=True)
            config.write_bytes(b"before")
            unrelated = root / "BepInEx" / "plugins" / "unrelated.dll"
            unrelated.parent.mkdir(parents=True)
            unrelated.write_bytes(b"leave alone")
            before = unity_xuat.capture_managed_snapshot(root)
            config.write_bytes(b"after")
            created = root / "点我启动汉化版.bat"
            created.write_bytes(b"launcher")
            state = self.record_state(root, before)

            entries = {entry["path"]: entry for entry in state["entries"]}

            self.assertEqual(set(entries), {
                "BepInEx/config/AutoTranslatorConfig.ini", "点我启动汉化版.bat"
            })
            self.assertEqual(bytes.fromhex(entries["BepInEx/config/AutoTranslatorConfig.ini"]["before"]), b"before")
            self.assertEqual(entries["点我启动汉化版.bat"]["kind"], "created")
            self.assertTrue(unrelated.exists())

    def test_repeated_prepare_retains_first_install_restore_ownership(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            config = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
            config.parent.mkdir(parents=True)
            config.write_bytes(b"original")
            first_before = unity_xuat.capture_managed_snapshot(root)
            config.write_bytes(b"first install")
            first_created = root / "点我启动汉化版.bat"
            first_created.write_bytes(b"first")
            self.record_state(root, first_before)
            second_before = unity_xuat.capture_managed_snapshot(root)
            config.write_bytes(b"second install")
            second_created = root / "BepInEx" / "config" / "second.ini"
            second_created.write_bytes(b"second")
            state = self.record_state(root, second_before)
            entries = {entry["path"]: entry for entry in state["entries"]}
            self.assertEqual(entries["BepInEx/config/AutoTranslatorConfig.ini"]["before"], b"original".hex())
            self.assertIn("点我启动汉化版.bat", entries)
            self.assertIn("BepInEx/config/second.ini", entries)

    def test_full_restore_of_first_install_removes_only_empty_owned_tree_and_allows_reinstall(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            snapshot = unity_xuat.capture_managed_snapshot(root)
            config = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
            config.parent.mkdir(parents=True)
            config.write_bytes(b"installed")
            self.record_state(root, snapshot)
            code, report = command("--restore", str(root))
            self.assertEqual(code, 0)
            self.assertEqual(report["restored"], 1)
            self.assertFalse((root / "BepInEx").exists())
            self.assertTrue(unity_xuat.installation_preflight(root)[0])

    def test_partial_restore_removes_completed_entry_but_keeps_user_edited_one(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            snapshot = unity_xuat.capture_managed_snapshot(root)
            created = root / "BepInEx" / "config" / "created.ini"
            created.parent.mkdir(parents=True)
            created.write_bytes(b"created")
            changed = root / "BepInEx" / "config" / "changed.ini"
            changed.write_bytes(b"installed")
            self.record_state(root, snapshot)
            changed.write_bytes(b"user edit")
            code, report = command("--restore", str(root))
            self.assertEqual(code, 2)
            self.assertEqual(report["restored"], 1)
            self.assertEqual(report["preserved"], 1)
            self.assertFalse(created.exists())
            with patch.dict(os.environ, {"LOCALAI_UNITY_STATE_ROOT": str(root.parent / ".registry")}):
                state = unity_xuat.trusted_managed_state(root)
            self.assertEqual([entry["path"] for entry in state["entries"]], ["BepInEx/config/changed.ini"])

    def test_reinstall_refuses_user_edited_managed_config(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            snapshot = unity_xuat.capture_managed_snapshot(root)
            config = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
            config.parent.mkdir(parents=True)
            config.write_bytes(b"installed")
            self.record_state(root, snapshot)
            config.write_bytes(b"user preference")
            with patch.dict(os.environ, {"LOCALAI_UNITY_STATE_ROOT": str(root.parent / ".registry")}):
                allowed, message = unity_xuat.installation_preflight(root)
            self.assertFalse(allowed)
            self.assertIn("人工修改", message)

    def test_reinstall_refuses_user_edited_launcher(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            snapshot = unity_xuat.capture_managed_snapshot(root)
            launcher = root / "点我启动汉化版.bat"
            launcher.write_bytes(b"installed")
            self.record_state(root, snapshot)
            launcher.write_bytes(b"user launcher")
            with patch.dict(os.environ, {"LOCALAI_UNITY_STATE_ROOT": str(root.parent / ".registry")}):
                allowed, message = unity_xuat.installation_preflight(root)
            self.assertFalse(allowed)
            self.assertIn("启动文件", message)

    def test_inspect_blocks_unowned_proxy_files_and_copy_rejects_installed_game(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            (root / "winhttp.dll").write_bytes(b"foreign")
            (root / "doorstop_config.ini").write_bytes(b"foreign")
            code, report = command("--inspect", str(root))
            self.assertEqual(code, 2)
            self.assertTrue(report["conflict"])
            self.assertFalse(report["can_copy"])

    def test_permission_error_after_first_write_records_partial_install_for_restore(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)

            def partial(_root: Path, *, created_runtime):
                self.assertEqual(created_runtime, set())
                (_root / "winhttp.dll").write_bytes(b"partial")
                raise PermissionError("locked config")

            with patch.dict(os.environ, {"LOCALAI_UNITY_STATE_ROOT": str(root.parent / ".registry")}), patch.object(
                one_click_unity.unity_xuat, "setup_game", side_effect=partial
            ):
                self.assertEqual(one_click_unity.run_install(root), 1)
                self.assertIsNotNone(unity_xuat.trusted_managed_state(root))
            code, report = command("--restore", str(root))
            self.assertEqual(code, 0)
            self.assertEqual(report["restored"], 1)
            self.assertFalse((root / "winhttp.dll").exists())

    def test_restore_preserves_file_changed_after_install(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            path = root / "BepInEx" / "config" / "AutoTranslatorConfig.ini"
            path.parent.mkdir(parents=True)
            path.write_text("old", encoding="utf-8")
            snapshot = unity_xuat.capture_managed_snapshot(root)
            path.write_text("installed", encoding="utf-8")
            self.record_state(root, snapshot)
            path.write_text("user edit", encoding="utf-8")

            code, report = command("--restore", str(root))

            self.assertEqual(code, 2)
            self.assertEqual(path.read_text(encoding="utf-8"), "user edit")
            self.assertEqual(report["preserved"], 1)

    def test_forged_game_manifest_does_not_authorize_restore_or_install(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            plugin = root / "BepInEx" / "plugins" / "foreign.dll"
            plugin.parent.mkdir(parents=True)
            plugin.write_bytes(b"foreign")
            (root / ".localai-unity-managed.json").write_text(
                json.dumps({"schema": 2, "root": str(root), "install_id": "forged", "entries": []}),
                encoding="utf-8",
            )
            code, report = command("--inspect", str(root))
            self.assertEqual(code, 2)
            self.assertTrue(report["blocked"])
            self.assertIn("未验证", report["message"])

    def test_trace_explains_dictionary_runtime_and_hook_state(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            text = root / "BepInEx" / "Translation" / "zh-CN" / "Text"
            text.mkdir(parents=True)
            (text / "01_filled.txt").write_text("こんにちは=你好\n", encoding="utf-8")
            ledger = root / "BepInEx" / "config" / "AutoTranslator.BruteForceFix.unmatched-v1.tsv"
            ledger.parent.mkdir(parents=True)
            import base64
            ledger.write_text("u2\t" + base64.b64encode("こんにちは".encode()).decode() + "\t\n", encoding="utf-8")

            code, report = command("--trace", str(root), "こんにちは")

            self.assertEqual(code, 0)
            self.assertEqual(report["translation"], "你好")
            self.assertTrue(report["runtime_observed"])
            self.assertIn("词库", report["message"])

    def test_terms_impact_lists_existing_sentence_that_needs_review(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            text = root / "BepInEx" / "Translation" / "zh-CN" / "Text"
            text.mkdir(parents=True)
            (text / "01_filled.txt").write_text("ミルノアさん、行こう=米尔诺雅，我们走吧。\n", encoding="utf-8")
            code, report = command("--terms-impact", str(root), glossary="ミルノア = 米露诺娅")

            self.assertEqual(code, 0)
            self.assertEqual(report["count"], 1)
            self.assertEqual(report["items"][0]["status"], "review_or_retranslate")
            self.assertEqual(report["items"][0]["wanted"], "米露诺娅")

    def test_local_sakura_notes_longest_name_and_legacy_csv_share_review_meaning(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            text = root / "BepInEx" / "Translation" / "zh-CN" / "Text"
            text.mkdir(parents=True)
            path = text / "01_filled.txt"
            path.write_text("ミルノアの青い石=米尔诺雅的蓝石\n", encoding="utf-8")
            old = path.read_bytes()
            code, report = command("--terms-impact", str(root), glossary=(
                "ミルノア = 旧名\nミルノア -> 米尔诺雅 # 人名\n石,石头\n青い石，蓝石 # 技能名\n#青い石 = 已作废"))
            self.assertEqual(code, 0)
            self.assertEqual(report["count"],2)
            self.assertEqual({r["wanted"] for r in report["items"]},{"米尔诺雅","蓝石"})
            self.assertTrue(all(r["status"] == "already_matches" for r in report["items"]))
            self.assertEqual(path.read_bytes(),old)

    def test_copy_uses_new_sibling_and_keeps_source_unchanged(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            (root / "Data.txt").write_text("original", encoding="utf-8")

            code, report = command("--copy", str(root))

            copied = Path(report["root"])
            self.assertEqual(code, 0)
            self.assertNotEqual(copied, root)
            self.assertEqual((copied / "Data.txt").read_text(encoding="utf-8"), "original")
            (copied / "Data.txt").write_text("copy", encoding="utf-8")
            self.assertEqual((root / "Data.txt").read_text(encoding="utf-8"), "original")

    def test_inspect_disables_copy_for_platform_bound_game(self) -> None:
        with TemporaryDirectory() as temp:
            root = self.make_game(temp)
            (root / "steam_appid.txt").write_text("123", encoding="utf-8")

            code, report = command("--inspect", str(root))

            self.assertEqual(code, 0)
            self.assertFalse(report["can_copy"])


if __name__ == "__main__":
    unittest.main()
