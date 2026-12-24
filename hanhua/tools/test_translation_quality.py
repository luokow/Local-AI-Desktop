"""Focused translation quality contracts. All model transport is replaced."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_qwen
import translate_direct


class TranslationQualityTests(unittest.TestCase):
    def test_template_residue_is_not_written_as_a_translation(self) -> None:
        self.assertFalse(local_qwen.translation_ok("こんにちは", "你好<|im_end|><|im_start|>"))

    def test_local_context_is_sent_without_changing_translation_keys(self) -> None:
        """Speaker and neighbour text influence the local prompt only."""
        captured: list[dict] = []

        def post(_url, payload, _key, **_kwargs):
            captured.append(payload)
            return {"choices": [{"message": {"content": '["当然可以"]'}}]}

        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "post_chat", side_effect=post
        ):
            data = {"いいですか": ""}
            result = translate_direct.translate_mapping(
                data,
                Path(temp) / "table.json",
                engine="local",
                contexts={"いいですか": {"speaker": "美咲", "previous": "一緒に帰りましょう"}},
            )
        self.assertEqual({"いいですか": "当然可以"}, result)
        body = captured[0]["messages"][1]["content"]
        self.assertIn("美咲", body)
        self.assertIn("一緒に帰りましょう", body)
        self.assertIn("いいですか", body)
        self.assertEqual(1, captured[0]["json_schema"]["maxItems"])

    def test_sakura_translates_only_lines_after_instruction(self) -> None:
        lines = ["待ってくれ！", "今日はいい天気だね。", "もう一度見せてくれ。"]
        body = local_qwen.galtransl_user_content(lines, contexts=[
            {"speaker": "門番", "previous": ["城に入るな！"], "choices": ["戻る", "進む"]}, None, None,
        ])
        self.assertIn("門番", body)
        self.assertEqual("\n".join(lines), body.split("翻译成简体中文：\n", 1)[1])
        self.assertFalse(local_qwen.translation_ok(lines[0], """{'index': 1, 'context': '守卫'}"""))

    def test_sakura_converts_editor_format_and_rechecks_only_the_missed_name(self):
        import os
        with patch.dict(os.environ, {"HANHUA_GLOSSARY": "ミルノア = 米尔诺雅"}), patch.object(
            local_qwen, "post_chat", side_effect=[
                {"choices":[{"message":{"content":"米露诺雅去了城里。\n早上好。"}}]},
                {"choices":[{"message":{"content":"@@RPG0@@去了城里。"}}]},
            ]
        ) as post:
            result = local_qwen.translate_chat("", "", local_qwen.HANHUA_FILL_MODEL,
                ["ミルノアは街へ行った。", "おはよう。"], local_qwen.GALTRANSL_SYSTEM,
                glossary="ミルノア->米露诺娅\nミルノア = 米尔诺雅")
        self.assertEqual(result, ["米尔诺雅去了城里。", "早上好。"])
        first, second = [c.args[1]["messages"][1]["content"] for c in post.call_args_list]
        self.assertIn("ミルノア->米尔诺雅", first)
        self.assertNotIn("米露诺娅", first)
        self.assertIn("@@RPG0@@は街へ行った。", second)
        self.assertNotIn("おはよう", second)

    def test_mt_context_stays_out_of_official_translation_request(self) -> None:
        """The Qwen-MT request remains a plain source-array and term request."""
        captured: list[dict] = []

        def post(_url, payload, _key, **_kwargs):
            captured.append(payload)
            return {"choices": [{"message": {"content": '["可以"]'}}]}

        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_upstream", return_value=("http://mt", "", "qwen-mt-plus")
        ), patch.object(translate_direct.local_qwen, "post_chat", side_effect=post):
            translate_direct.translate_mapping(
                {"いいですか": ""},
                Path(temp) / "table.json",
                engine="mt",
                contexts={"いいですか": {"speaker": "美咲"}},
            )
        self.assertEqual('["いいですか"]', captured[0]["messages"][0]["content"])
        self.assertNotIn("美咲", json.dumps(captured[0], ensure_ascii=False))

    def test_first_empty_or_echo_batch_stops_and_leaves_a_reviewable_report(self) -> None:
        """A misconfigured endpoint cannot silently consume the remaining game."""
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["こんにちは", "さようなら"]
        ):
            dest = Path(temp) / "table.json"
            with self.assertRaisesRegex(RuntimeError, "首批"):
                translate_direct.translate_mapping(
                    {"こんにちは": "", "さようなら": ""}, dest, engine="local"
                )
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual(2, report["summary"]["attention"])
        self.assertEqual({"echo"}, {row["reason"] for row in report["items"]})

    def test_three_failed_batches_stop_after_a_valid_first_batch(self) -> None:
        replies = iter([["你好"], ["こんばんは"], ["またね"], ["さようなら"], ["不应请求"]])
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "fill_chunk", return_value=1
        ), patch.object(translate_direct, "_call_with_retry", side_effect=lambda *_args, **_kwargs: next(replies)) as call:
            dest = Path(temp) / "table.json"
            with self.assertRaisesRegex(RuntimeError, "连续 3 批"):
                translate_direct.translate_mapping(
                    {"こんにちは": "", "こんばんは": "", "またね": "", "さようなら": "", "後": ""}, dest, engine="local"
                )
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual(4, call.call_count)
        self.assertEqual({"valid", "attention"}, {row["state"] for row in report["items"]})

    def test_first_batch_covers_menu_dialogue_placeholders_and_newlines(self) -> None:
        """A diverse first request catches bad model setup before a long run."""
        keys = [
            "old-a", "old-b", "はい", "这是足够长的普通对白，需要保持原序。",
            "filler", r"\\V[1] を渡す", "第一行\n第二行", "tail",
        ]
        batches: list[list[str]] = []

        def translate(*args, **_kwargs):
            batch = args[3]
            batches.append(batch)
            return ["译" + str(index) + (r"\\V[1]" if r"\\V[1]" in source else "") for index, source in enumerate(batch)]

        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct.local_qwen, "fill_chunk", return_value=4
        ), patch.object(translate_direct, "_call_with_retry", side_effect=translate):
            translate_direct.translate_mapping({key: "" for key in keys}, Path(temp) / "table.json", engine="local")
        self.assertEqual(["old-a", "这是足够长的普通对白，需要保持原序。", r"\\V[1] を渡す", "第一行\n第二行"], batches[0])
        self.assertEqual(["old-b", "はい", "filler", "tail"], batches[1])

    def test_missing_engine_placeholder_stays_blank_and_is_reported(self) -> None:
        source = r"\\V[1]：{{name}} <b>こんにちは</b>"
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["你好"]
        ):
            dest = Path(temp) / "table.json"
            data = {source: ""}
            with self.assertRaisesRegex(RuntimeError, "首批"):
                translate_direct.translate_mapping(data, dest, engine="local")
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual("", data[source])
        self.assertEqual("placeholder", report["items"][0]["reason"])

    def test_progress_distinguishes_valid_from_attention_and_includes_eta(self) -> None:
        """The normal progress stream exposes useful work and remaining review."""
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["你好", "こんばんは"]
        ):
            local_qwen.enable_progress(True)
            try:
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    result = translate_direct.translate_mapping(
                        {"こんにちは": "", "こんばんは": ""}, Path(temp) / "table.json", engine="local"
                    )
            finally:
                local_qwen.enable_progress(False)
        self.assertEqual("你好", result["こんにちは"])
        self.assertEqual("", result["こんばんは"])
        progress = [json.loads(line) for line in stream.getvalue().splitlines() if line.startswith("{")]
        self.assertIn("有效 1，待复核 1", progress[-1]["message"])
        self.assertIn("预计剩余", progress[-1]["message"])
        self.assertEqual(0, progress[-1]["empty"], "回显需要复核，但不是缺失响应")

    def test_short_model_reply_marks_unreturned_item_as_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.object(
            translate_direct, "load_local", return_value=("http://local", "", "local")
        ), patch.object(translate_direct.local_qwen, "probe", return_value=(True, "test")), patch.object(
            translate_direct, "_call_with_retry", return_value=["你好"]
        ):
            dest = Path(temp) / "table.json"
            result = translate_direct.translate_mapping(
                {"こんにちは": "", "さようなら": ""}, dest, engine="local"
            )
            report = json.loads(dest.with_name("translation-quality.json").read_text(encoding="utf-8"))
        self.assertEqual("你好", result["こんにちは"])
        self.assertEqual("", result["さようなら"])
        self.assertEqual("empty", report["items"][-1]["reason"])


if __name__ == "__main__":
    unittest.main()
