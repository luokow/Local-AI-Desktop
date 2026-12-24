from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import one_click_unity


class DisplaySegmentTests(unittest.TestCase):
    def test_run_install_refuses_unknown_bepinex_tree_before_setup(self):
        """A third-party Mod tree is never handed to the installer for mixing."""
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Demo.exe").write_bytes(b"MZ")
            (root / "GameAssembly.dll").write_bytes(b"assembly")
            foreign = root / "BepInEx" / "plugins" / "foreign.dll"
            foreign.parent.mkdir(parents=True)
            foreign.write_bytes(b"foreign")
            with patch.object(one_click_unity.unity_xuat, "setup_game", side_effect=AssertionError("must not install")):
                self.assertEqual(one_click_unity.run_install(root, emit_done=False), 1)
            self.assertEqual(foreign.read_bytes(), b"foreign")

    def test_run_fill_retries_only_pending_tskt_segments_one_by_one(self):
        """A batch miss in a verified story script is recovered before play."""
        success = "最初の台詞です。"
        retry_one = "一つ目の取りこぼしです。"
        retry_two = "二つ目の取りこぼしです。"
        non_tskt = "通常抽出だけの文です。"
        user_term = "ユーザーが決めた文です。"
        translations = {
            success: "第一句台词。",
            retry_one: "第一句补译。",
            retry_two: "第二句补译。",
            non_tskt: "普通抽取句。",
            user_term: "人工词条。",
        }
        calls: list[list[str]] = []
        native = {"records": 0, "unique": 0, "staged": 0, "record_objects": [], "english_records": []}
        managed = {"records": [], "unique": 0, "staged": 0, "documents": []}

        def translate(batch: list[str]) -> list[str]:
            calls.append(list(batch))
            if len(calls) == 1:
                return [translations[source] if source == success else source for source in batch]
            self.assertEqual(len(batch), 1)
            return [translations[batch[0]]]

        with TemporaryDirectory() as temp, \
             patch.object(one_click_unity.unity_nani_community, "stage_records", return_value=native), \
             patch.object(one_click_unity.unity_nani_community, "stage_managed_records", return_value=managed), \
             patch.object(one_click_unity.unity_nani_community, "requeue_unsafe_records", return_value=0), \
             patch.object(one_click_unity.unity_nani_community, "community_pending", return_value=[]), \
             patch.object(one_click_unity.unity_nani_community, "write_community_localization", return_value={"status": "skipped"}), \
             patch.object(one_click_unity.unity_xuat, "diagnose_hooks", return_value=one_click_unity.unity_xuat.HookReport(False, False, False, 0, False, True, "", "")), \
             patch.object(one_click_unity.local_qwen, "probe", return_value=(True, "ok")), \
             patch.object(one_click_unity, "make_translate", return_value=translate), \
             patch.object(one_click_unity.unity_xuat, "build_tskt_full_frame_cache", return_value={"eligible": 0, "added": 0, "updated": 0, "removed": 0, "preserved": 0}):
            root = Path(temp)
            folder = one_click_unity.unity_xuat.text_dir(root)
            one_click_unity.unity_xuat.write_xuat(
                folder / "00_preextract.txt",
                {source: source for source in (success, retry_one, retry_two, non_tskt)},
            )
            one_click_unity.unity_xuat.write_xuat(folder / "00_terms.txt", {user_term: translations[user_term]})
            report = {
                "tskt_story_assets": [{"assets": [{"continuations": [{"segment_keys": [success, retry_one, retry_two, user_term]}]}]}]
            }
            (folder / one_click_unity.unity_xuat.PREEXTRACT_SOURCES_NAME).write_text(
                json.dumps(report), encoding="utf-8"
            )
            self.assertEqual(one_click_unity.run_fill(root, assets_prepared=True), 0)
            result = one_click_unity.unity_xuat.load_all_maps(folder)

        self.assertEqual(result[success], translations[success])
        self.assertEqual(result[retry_one], translations[retry_one])
        self.assertEqual(result[retry_two], translations[retry_two])
        # The unrelated candidate deliberately remains an identity result.  It
        # demonstrates that recovery does not silently re-submit generic text.
        self.assertEqual(result[non_tskt], non_tskt)
        self.assertEqual(result[user_term], translations[user_term])
        self.assertEqual(calls[0], [success, retry_one, retry_two, non_tskt])
        self.assertEqual(calls[1:], [[retry_one], [retry_two]])

    def test_repeat_one_click_recovers_existing_tskt_dictionary_without_runtime_mode(self):
        """A repeat installer run recovers its own old placeholders before play."""
        success = "すでに訳済みの台詞です。"
        retry = "既存詞書の取りこぼしです。"
        calls: list[list[str]] = []
        native = {"records": 0, "unique": 0, "staged": 0, "record_objects": [], "english_records": []}
        managed = {"records": [], "unique": 0, "staged": 0, "documents": []}

        def translate(batch: list[str]) -> list[str]:
            calls.append(list(batch))
            return [source if len(calls) == 1 else "既存词库补译。" for source in batch]

        with TemporaryDirectory() as temp, \
             patch.object(one_click_unity.unity_nani_community, "stage_records", return_value=native), \
             patch.object(one_click_unity.unity_nani_community, "stage_managed_records", return_value=managed), \
             patch.object(one_click_unity.unity_nani_community, "requeue_unsafe_records", return_value=0), \
             patch.object(one_click_unity.unity_nani_community, "community_pending", return_value=[]), \
             patch.object(one_click_unity.unity_nani_community, "write_community_localization", return_value={"status": "skipped"}), \
             patch.object(one_click_unity.unity_xuat, "diagnose_hooks", return_value=one_click_unity.unity_xuat.HookReport(False, False, False, 0, False, True, "", "")), \
             patch.object(one_click_unity.local_qwen, "probe", return_value=(True, "ok")), \
             patch.object(one_click_unity, "make_translate", return_value=translate), \
             patch.object(one_click_unity.unity_xuat, "build_tskt_full_frame_cache", return_value={"eligible": 0, "added": 0, "updated": 0, "removed": 0, "preserved": 0}):
            root = Path(temp)
            folder = one_click_unity.unity_xuat.text_dir(root)
            one_click_unity.unity_xuat.write_xuat(
                folder / "01_filled.txt", {success: "已有中文。", retry: retry}
            )
            (folder / one_click_unity.unity_xuat.PREEXTRACT_SOURCES_NAME).write_text(
                json.dumps({"tskt_story_assets": [{"assets": [{"continuations": [{"segment_keys": [success, retry]}]}]}]}),
                encoding="utf-8",
            )
            self.assertEqual(one_click_unity.run_fill(root, catch_up=True, assets_prepared=True, prepare_terms=True), 0)
            result = one_click_unity.unity_xuat.load_all_maps(folder)

        self.assertEqual(result[success], "已有中文。")
        self.assertEqual(result[retry], "既存词库补译。")
        self.assertEqual(calls, [[retry], [retry]])

    def test_run_install_seeds_english_native_scene_for_panel_prefill_gate(self):
        info = {
            "backend": "il2cpp",
            "exe": "Demo.exe",
            "identities_removed": "0",
            "preextracted": "0",
        }
        hooks = one_click_unity.unity_xuat.HookReport(False, False, False, 0, False, False, "", "no log")
        manifest = {"records": [{"source": "Continue the mission.", "source_language": "en"}]}
        with TemporaryDirectory() as temp, \
             patch.object(one_click_unity.unity_xuat, "setup_game", return_value=info), \
             patch.object(one_click_unity.unity_xuat, "diagnose_hooks", return_value=hooks), \
             patch.object(one_click_unity.native_assets, "stage", return_value=manifest), \
             patch.object(one_click_unity.native_assets, "english_sources", return_value=["Continue the mission."]):
            root = Path(temp)
            (root / "Demo.exe").write_bytes(b"MZ")
            (root / "GameAssembly.dll").write_bytes(b"assembly")
            self.assertEqual(one_click_unity.run_install(root, emit_done=False), 0)
            seeded = one_click_unity.unity_xuat.parse_xuat(
                one_click_unity.unity_xuat.text_dir(root) / one_click_unity.native_assets.ENGLISH_DICTIONARY
            )
        self.assertEqual(seeded, {"Continue the mission.": "Continue the mission."})

    def test_preserves_naninovel_tags_separator_and_literal_newline(self):
        source = "<i>*振り返って*</i>|\\n<rb>操縦</rb>席に戻る。"
        seen = []

        def translate(parts):
            seen.extend(parts)
            return ["*转过身*", "驾驶", "回到座位。"]

        self.assertEqual(
            one_click_unity.translate_display_segments([source], translate),
            ["<i>*转过身*</i>|\\n<rb>驾驶</rb>回到座位。"],
        )
        self.assertEqual(seen, ["*振り返って*", "操縦", "席に戻る。"])

    def test_rejects_model_output_that_introduces_display_syntax(self):
        source = "<rb>操縦</rb>席"
        self.assertEqual(
            one_click_unity.translate_display_segments([source], lambda _parts: ["<b>驾驶</b>", "座位"]),
            [""],
        )

    def test_english_naninovel_fallback_uses_structured_local_model(self):
        """English entries use the local model's strict JSON-array protocol."""
        record = one_click_unity.unity_nani_community.ScenarioRecord(
            "EP01/4_1", ("stable-id",), "Continue the mission.", "bundle", 1, True
        )
        with TemporaryDirectory() as temp, patch.object(
            one_click_unity.local_qwen, "fill_local_model", return_value="qwen-json"
        ), patch.object(
            one_click_unity.local_qwen, "translate_texts", return_value=["继续任务。"]
        ) as translate:
            self.assertEqual(one_click_unity.fill_naninovel_english(Path(temp), [record]), 1)
        self.assertEqual(translate.call_args.kwargs["model"], "qwen-json")

    def test_run_fill_does_not_skip_verified_english_when_generic_queue_is_empty(self):
        record = one_click_unity.unity_nani_community.ScenarioRecord(
            "EP01/4_1", ("stable-id",), "Continue the mission.", "bundle", 1, True
        )
        staged = {"records": 1, "unique": 1, "staged": 0, "record_objects": [record], "english_records": [record]}
        managed = {"records": [], "unique": 0, "staged": 0, "documents": []}
        hooks = one_click_unity.unity_xuat.HookReport(True, True, True, 0, False, True, "ok", "ok")
        with TemporaryDirectory() as temp, \
             patch.object(one_click_unity.unity_nani_community, "stage_records", return_value=staged), \
             patch.object(one_click_unity.unity_nani_community, "stage_managed_records", return_value=managed), \
             patch.object(one_click_unity.unity_nani_community, "requeue_unsafe_records", return_value=0), \
             patch.object(one_click_unity.unity_nani_community, "community_pending", return_value=[]), \
             patch.object(one_click_unity.unity_nani_community, "write_community_localization", return_value={"status": "written"}), \
             patch.object(one_click_unity.unity_nani_community, "prepared_community", return_value={"ready": True}), \
             patch.object(one_click_unity.unity_xuat, "diagnose_hooks", return_value=hooks), \
             patch.object(one_click_unity.unity_xuat, "ingest_unmatched_log", return_value=0), \
             patch.object(one_click_unity.unity_xuat, "pending_count", return_value=0), \
             patch.object(one_click_unity.unity_xuat, "runtime_known_translation", return_value=None), \
             patch.object(one_click_unity.local_qwen, "probe", return_value=(True, "ok")), \
             patch.object(one_click_unity, "fill_naninovel_english", return_value=1) as english, \
             patch.object(one_click_unity.unity_xuat, "fill_dump") as generic:
            self.assertEqual(one_click_unity.run_fill(Path(temp), assets_prepared=True), 0)
        english.assert_called_once_with(Path(temp), [record])
        generic.assert_not_called()

    def test_english_fallback_retries_long_narration_by_prose_segment(self):
        source = "Observe the data. Preserve the context."
        translated = {"Observe the data.": "观察数据。", "Preserve the context.": "保留上下文。"}
        self.assertEqual(
            one_click_unity.translate_english_display_segments(
                source, lambda parts: [translated[parts[0]]]
            ),
            "观察数据。保留上下文。",
        )

    def test_english_fallback_isolates_each_line_and_preserves_renderer_tokens(self):
        source = "<b>Intro.</b>\n- Only one asset\nhttps://itch.io/jam/example"
        seen = []

        def translate(parts):
            self.assertEqual(len(parts), 1)
            seen.append(parts[0])
            return [{"Intro.": "简介。", "- Only one asset": "- 每种资源仅一次"}[parts[0]]]

        self.assertEqual(
            one_click_unity.translate_english_display_segments(source, translate),
            "<b>简介。</b>\n- 每种资源仅一次\nhttps://itch.io/jam/example",
        )
        self.assertEqual(seen, ["Intro.", "- Only one asset"])


if __name__ == "__main__":
    unittest.main()
