from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from urllib.request import urlopen

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import unity_auto_play


class _Game:
    def __init__(self, polls: int):
        self.polls = polls

    def poll(self):
        self.polls -= 1
        return None if self.polls >= 0 else 0


class UnityAutoPlayTests(unittest.TestCase):
    def test_legacy_launch_is_local_even_if_the_shell_has_an_api_engine(self):
        private = {"HANHUA_API_KEY": "fake", "OPENAI_API_KEY": "fake", "API_KEY": "fake",
                   "HANHUA_API_SCOPE": "fake", "HANHUA_CLOUD_CONFIG": "fake"}
        local = {"HANHUA_LOCAL_MODEL": "旧本地模型", "HANHUA_LOCAL_PORT": "18137", "HANHUA_MIT_ROOT": "旧路径"}
        selected = {**private, **local, "HANHUA_UNITY_ENGINE": "aliyun"}
        observed = {}
        def receive(root, exe):
            observed.update(engine=unity_auto_play.one_click_unity.selected_engine(),
                            cloud=unity_auto_play.one_click_unity.cloud_translation(),
                            leaks=private.keys() & unity_auto_play.os.environ.keys(),
                            kept={key: unity_auto_play.os.environ.get(key) for key in local},
                            game=(root, exe))
            return 0
        with (patch.dict(unity_auto_play.os.environ, selected),
              patch.object(unity_auto_play, "launch_and_watch", side_effect=receive)):
            self.assertEqual(unity_auto_play.main(["--launch", "旧 游戏", "Demo.exe"]), 0)
            self.assertEqual({key: unity_auto_play.os.environ.get(key) for key in selected}, selected)
        self.assertEqual(observed, dict(engine="local", cloud=False, leaks=set(), kept=local,
                                        game=(Path("旧 游戏"), "Demo.exe")))

    def test_app_play_uses_selected_engine_without_passing_credentials_to_either_game_path(self):
        private = {
            "HANHUA_API_KEY": "fake", "DASHSCOPE_API_KEY": "fake", "OPENAI_API_KEY": "fake",
            "HANHUA_API_BATCH": "fake", "HANHUA_API_SCOPE": "fake", "HANHUA_GLOSSARY": "fake",
            "HANHUA_CLOUD_CONFIG": "fake", "HANHUA_UNITY_ENGINE": "aliyun",
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(unity_auto_play.os.environ, private):
            root = Path(tmp) / "实际 入口"
            (root / "Demo_Data").mkdir(parents=True)
            (root / "Demo.exe").write_bytes(b"fixture")
            child = Mock(pid=42)
            child.poll.return_value = child.wait.return_value = 0
            endpoint = Mock(url="http://127.0.0.1:1/fixture")
            seen = []
            def receive(args, *, cwd, env):
                seen.append((args, cwd, env, unity_auto_play.one_click_unity.cloud_translation()))
                return child
            with (patch.object(unity_auto_play, "RuntimeEndpoint", return_value=endpoint),
                  patch.object(unity_auto_play.subprocess, "Popen", side_effect=receive)):
                rc = unity_auto_play.one_click_unity.main(["--play", str(root), "--", "-screen-width", "960"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0][0], [str(root / "Demo.exe"), "-screen-width", "960"])
            self.assertEqual(seen[0][1], root)
            self.assertTrue(seen[0][3])
            for env in (seen[0][2], unity_auto_play.community_game_env(root)):
                self.assertFalse(private.keys() & env.keys(), private.keys() & env.keys())
            self.assertEqual({k: unity_auto_play.os.environ[k] for k in private}, private)

    def test_temporary_endpoint_does_not_block_the_next_managed_upgrade(self):
        xu = unity_auto_play.unity_xuat
        for failed in (False, True):
            with self.subTest(failed=failed), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "已准备"
                (root / "Demo_Data/Managed").mkdir(parents=True)
                (root / "Demo.exe").write_bytes(b"fixture")
                child = Mock(pid=42)
                child.poll.return_value = child.wait.return_value = 0
                endpoint = Mock(url="http://127.0.0.1:1/session-token")
                with (patch.dict(unity_auto_play.os.environ, {"LOCALAI_UNITY_STATE_ROOT": str(Path(tmp) / "state")}),
                      patch.object(unity_auto_play, "RuntimeEndpoint", return_value=endpoint),
                      patch.object(unity_auto_play.subprocess, "Popen", return_value=child,
                                   side_effect=OSError("offline fixture") if failed else None)):
                    before = xu.capture_managed_snapshot(root)
                    config = xu.write_translator_config(root, "mono")
                    original = config.read_bytes()
                    xu.record_managed_install(root, before)
                    self.assertTrue(xu.installation_preflight(root)[0])
                    self.assertEqual(unity_auto_play.one_click_unity.main(["--play", str(root)]), int(failed))
                    self.assertEqual(config.read_bytes(), original)
                    self.assertTrue(xu.installation_preflight(root)[0])
                    endpoint.close.assert_called_once()

    def test_endpoint_cleanup_keeps_concurrent_user_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "BepInEx/config/AutoTranslatorConfig.ini"
            config.parent.mkdir(parents=True)
            config.write_text("[Service]\nEndpoint=Previous\n[Custom]\nUrl=original\n", encoding="utf8")
            url = "http://127.0.0.1:1/fixture"
            cfg, previous = unity_auto_play.configure_runtime_endpoint(root, url)
            unity_auto_play.unity_xuat.set_ini_key(cfg, "Behaviour", "OverrideFont", "Player choice")
            unity_auto_play.restore_runtime_endpoint(cfg, url, previous)
            self.assertEqual(unity_auto_play.ini_value(cfg, "Behaviour", "OverrideFont"), "Player choice")
            self.assertEqual(unity_auto_play.ini_value(cfg, "Service", "Endpoint"), "Previous")
            self.assertEqual(unity_auto_play.ini_value(cfg, "Custom", "Url"), "original")

    def test_legacy_launch_cleans_up_on_failure_before_game_start(self):
        xu = unity_auto_play.unity_xuat
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "旧 游戏"
            (game / "Demo_Data/Managed").mkdir(parents=True)
            (game / "Demo.exe").write_bytes(b"fixture")
            config = xu.write_translator_config(game, "mono")
            old = config.read_bytes()
            real_set = xu.set_ini_key
            def fail_on_url(path, section, key, value):
                if key == "Url":
                    raise OSError("fixture URL write denied")
                return real_set(path, section, key, value)
            endpoint = Mock(url="http://127.0.0.1:1/fixture")
            with (patch.object(unity_auto_play, "RuntimeEndpoint", return_value=endpoint),
                  patch.object(xu, "set_ini_key", side_effect=fail_on_url),
                  patch.object(unity_auto_play.subprocess, "Popen") as spawn):
                with self.assertRaisesRegex(OSError, "URL write denied"):
                    unity_auto_play.main(["--launch", str(game), "Demo.exe"])
            spawn.assert_not_called()
            with self.subTest(resource="endpoint"):
                endpoint.close.assert_called_once()
            with self.subTest(resource="config"):
                self.assertEqual(config.read_bytes(), old)
            self.assertFalse(list(config.parent.glob("*.tmp")))

    def test_native_launch_translates_pending_lines_after_spawning_game(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = Mock(pid=42)
            game.poll.return_value = None
            game.wait.return_value = 0
            community = Mock()
            community.community_pending.side_effect = [["こんにちは"], []]
            events = []
            with patch.object(unity_auto_play.subprocess, "Popen",
                              side_effect=lambda *a, **kw: events.append("launch") or game), \
                 patch.object(unity_auto_play.one_click_unity, "run_fill",
                              side_effect=lambda *a, **kw: events.append("fill") or 0):
                self.assertEqual(unity_auto_play.play_community(root, root / "VN.exe", [], community), 0)
            self.assertEqual(events, ["launch", "fill"])
            self.assertIn("游戏运行中自动补译 1", (root / "BepInEx/config" / unity_auto_play.LOG_NAME).read_text("utf-8"))

    def test_native_doorstop_override_is_child_only_and_preserves_other_mods(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(unity_auto_play.os.environ, clear=True):
            root = Path(temp)
            plugins = root / "BepInEx/plugins"
            plugins.mkdir(parents=True)
            (plugins / "AutoTranslator.IL2CPP.BruteForceFix.dll").touch()
            self.assertEqual(unity_auto_play.community_game_env(root)["DOORSTOP_DISABLE"], "TRUE")
            self.assertNotIn("DOORSTOP_DISABLE", unity_auto_play.os.environ)
            (plugins / "PlayersMod.dll").touch()
            self.assertNotIn("DOORSTOP_DISABLE", unity_auto_play.community_game_env(root))

    def test_changed_ledger_fills_once_and_stops_with_game(self):
        stamps = iter([None, (1, 10), (1, 10), (1, 10)])
        calls: list[tuple[Path, bool, bool]] = []
        with patch.object(unity_auto_play, "capture_stamp", side_effect=lambda _root: next(stamps, (1, 10))):
            unity_auto_play.auto_fill_while_playing(
                Path("game"),
                _Game(2),
                fill=lambda root, **kwargs: calls.append((root, kwargs["catch_up"], kwargs["assets_prepared"])) or 0,
                sleep=lambda _seconds: None,
                poll_seconds=0.01,
            )
        self.assertEqual(calls, [(Path("game"), True, True)])

    def test_only_model_unavailable_is_retried(self):
        stamps = iter([(1, 10)] * 20)
        times = iter([0.0, 0.0, 21.0, 22.0])
        calls: list[int] = []
        with (
            patch.object(unity_auto_play, "capture_stamp", side_effect=lambda _root: next(stamps, (1, 10))),
            patch.object(unity_auto_play.time, "monotonic", side_effect=lambda: next(times, 22.0)),
            patch.object(unity_auto_play, "session_log"),
        ):
            unity_auto_play.auto_fill_while_playing(
                Path("game"), _Game(2),
                fill=lambda _root, **_kwargs: calls.append(1) or 2,
                sleep=lambda _seconds: None, poll_seconds=0.01,
            )
        self.assertEqual(calls, [1, 1])

    def test_stable_successful_zero_progress_pauses_until_new_source(self):
        """A valid model must not keep re-filling the same unchanged misses."""
        times = iter([0.0, 0.0, 21.0, 21.0])
        calls: list[int] = []
        messages: list[str] = []
        with (
            patch.object(unity_auto_play, "capture_stamp", return_value=(("ledger", 1, 10),)),
            patch.object(unity_auto_play, "pending_source_signature", return_value=frozenset({"jp:同一条"})),
            patch.object(unity_auto_play.time, "monotonic", side_effect=lambda: next(times, 21.0)),
            patch.object(unity_auto_play, "session_log", side_effect=lambda _root, msg: messages.append(msg)),
        ):
            unity_auto_play.auto_fill_while_playing(
                Path("game"), _Game(2),
                fill=lambda _root, **_kwargs: calls.append(1) or 0,
                sleep=lambda _seconds: None, poll_seconds=0.01,
            )
        self.assertEqual(calls, [1])
        self.assertTrue(any("暂停" in message for message in messages))

    def test_new_source_resumes_immediately_after_a_stable_pause(self):
        stamps = iter([
            (("ledger", 1, 10),), (("ledger", 1, 10),), (("ledger", 1, 10),),
            (("ledger", 2, 20),), (("ledger", 2, 20),), (("ledger", 2, 20),),
        ])
        signatures = iter([
            frozenset({"jp:原文A"}), frozenset({"jp:原文A"}),
            frozenset({"jp:原文B"}), frozenset({"jp:原文B"}),
        ])
        calls: list[int] = []
        with (
            patch.object(unity_auto_play, "capture_stamp", side_effect=lambda _root: next(stamps, (("ledger", 2, 20),))),
            patch.object(unity_auto_play, "pending_source_signature", side_effect=lambda _root: next(signatures, frozenset({"jp:原文B"}))),
            patch.object(unity_auto_play, "session_log"),
        ):
            unity_auto_play.auto_fill_while_playing(
                Path("game"), _Game(3),
                fill=lambda _root, **_kwargs: calls.append(1) or 0,
                sleep=lambda _seconds: None, poll_seconds=0.01,
            )
        self.assertEqual(calls, [1, 1])

    def test_non_model_failure_does_not_loop(self):
        with patch.object(unity_auto_play, "capture_stamp", return_value=(("ledger", 1, 10),)):
            calls: list[int] = []
            unity_auto_play.auto_fill_while_playing(
                Path("game"), _Game(20),
                fill=lambda _root, **_kwargs: calls.append(1) or 1,
                sleep=lambda _seconds: None, poll_seconds=0.01,
            )
        self.assertEqual(calls, [1])

    def test_chainloader_startup_waits_instead_of_declaring_xuat_missing_permanent(self):
        stamps = iter([(1, 10)] * 20)
        messages = []
        report = type("Report", (), {"code": "xuat_missing", "exists": True})()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            log = root / "BepInEx/LogOutput.log"; log.parent.mkdir(parents=True)
            log.write_text("Chainloader initialized", encoding="utf-8")
            with (
                patch.object(unity_auto_play, "capture_stamp", side_effect=lambda _root: next(stamps, (1, 10))),
                patch.object(unity_auto_play.unity_xuat, "diagnose_hooks", return_value=report),
                patch.object(unity_auto_play, "session_log", side_effect=lambda _root, msg: messages.append(msg)),
            ):
                unity_auto_play.auto_fill_while_playing(
                    root, _Game(3), fill=lambda _root, **_kwargs: 1,
                    sleep=lambda _seconds: None, poll_seconds=0.01,
                )
        self.assertTrue(any("等待 XUnity" in message for message in messages))
        self.assertFalse(any("不可用或词库写入失败" in message for message in messages))

    def test_capture_stamp_includes_mono_auto_generated_dump(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dump = unity_auto_play.unity_xuat.dump_path(root)
            dump.parent.mkdir(parents=True)
            dump.write_text("新しい文=新しい文\n", encoding="utf-8")
            self.assertEqual(len(unity_auto_play.capture_stamp(root)), 1)

    def test_lock_is_scoped_to_one_game_root(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = unity_auto_play.acquire_lock(root)
            self.assertIsNotNone(first)
            self.assertIsNone(unity_auto_play.acquire_lock(root))
            unity_auto_play.release_lock(root, first)
            again = unity_auto_play.acquire_lock(root)
            self.assertIsNotNone(again)
            unity_auto_play.release_lock(root, again)

    def test_custom_endpoint_accepts_xunity_get_and_persists_result(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            endpoint = unity_auto_play.RuntimeEndpoint(root, lambda rows: ["新句" for _ in rows])
            endpoint.start()
            try:
                query = urlencode({"from": "ja", "to": "zh-CN", "text": "新しい文"})
                with urlopen(endpoint.url + "?" + query, timeout=3) as response:
                    self.assertEqual(response.read().decode("utf-8"), "新句")
            finally:
                endpoint.close()
            self.assertIn("新しい文", unity_auto_play.unity_xuat.read_runtime_unmatched_ledger(root))
            mapping = unity_auto_play.unity_xuat.parse_xuat(
                unity_auto_play.unity_xuat.text_dir(root) / unity_auto_play.unity_xuat.UNMATCHED_NAME
            )
            self.assertEqual(mapping["新しい文"], "新句")

    def test_custom_endpoint_reuses_contextual_dictionary_and_returns_saved_value(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = unity_auto_play.unity_xuat.text_dir(root)
            unity_auto_play.unity_xuat.write_xuat(folder / "01_filled.txt", {"装備": "已装备"})
            called: list[str] = []
            endpoint = unity_auto_play.RuntimeEndpoint(root, lambda rows: called.extend(rows) or ["装备"])
            endpoint.start()
            try:
                query = urlencode({"from": "ja", "to": "zh-CN", "text": "装備"})
                with urlopen(endpoint.url + "?" + query, timeout=3) as response:
                    self.assertEqual(response.read().decode("utf-8"), "已装备")
            finally:
                endpoint.close()
            self.assertEqual(called, [])

    def test_custom_endpoint_records_known_japanese_cjk_source(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = unity_auto_play.unity_xuat.text_dir(root) / unity_auto_play.unity_xuat.PREEXTRACT_SOURCES_NAME
            report.parent.mkdir(parents=True)
            report.write_text('{"japanese_string_table_sources":{"秒":[]}}', encoding="utf-8")
            endpoint = unity_auto_play.RuntimeEndpoint(root, lambda _rows: ["秒"])
            endpoint.start()
            try:
                query = urlencode({"from": "ja", "to": "zh-CN", "text": "秒"})
                with urlopen(endpoint.url + "?" + query, timeout=3) as response:
                    self.assertEqual(response.read().decode("utf-8"), "秒")
            finally:
                endpoint.close()
            self.assertIn("秒", unity_auto_play.unity_xuat.read_runtime_unmatched_ledger(root))


if __name__ == "__main__":
    unittest.main()
