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
