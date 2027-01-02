import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_qwen
import one_click_game_text as runner
import one_click_rm


class TextEntryTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(local_qwen.enable_progress, local_qwen.PROGRESS_JSONL)
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.game = self.root / "game-source"
        self.scene = self.game / "data/scenario/start.ks"
        self.scene.parent.mkdir(parents=True)
        self.scene.write_bytes(b'\xef\xbb\xbfStart now[p]\r\n@jump storage=next.ks\r\n')

    def run_entry(self, *options):
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            code = runner.main([str(self.game), "--progress-jsonl", *map(str, options)])
        events = [json.loads(line) for line in stream.getvalue().splitlines() if line.startswith("{")]
        return code, events[-1]

    def test_real_inspect_and_translated_copy(self):
        original = self.scene.read_bytes()
        with patch.object(runner.translate_direct, "translate_mapping", side_effect=AssertionError("unexpected translation")):
            code, event = self.run_entry("--inspect-only")
            self.assertEqual((0, "ready", 1), (code, event["outcome"], event["total"]))
            table = self.root / "checked.json"
            table.write_text(json.dumps({"Start now": "开始"}), encoding="utf-8")
            out = self.root / "Chinese copy"
            code, event = self.run_entry("--translations", table, "--output-dir", out)
        self.assertEqual((0, "translated", 1), (code, event["outcome"], event["done"]))
        self.assertEqual(original.replace(b"Start now", "开始".encode()), (out / self.scene.relative_to(self.game)).read_bytes())
        self.assertEqual(original, self.scene.read_bytes())
        coverage = json.loads((out / "LocalAI-翻译结果.json").read_text(encoding="utf-8"))["coverage"]
        self.assertEqual((1, 1, 1), (coverage["extracted"], coverage["translated"], coverage["written_keys"]))
        self.assertIsNone(coverage["display_checked"])
        self.assertIn("未走过的分支", coverage["unknown"])

    def test_auto_translation_keeps_a_user_readable_quality_list_in_copy(self):
        self.scene.write_bytes(
            b'\xef\xbb\xbfStart now[p]\r\nSecond line[p]\r\n@jump storage=next.ks\r\n'
        )

        def fill(batch, destination, *, engine, source_language, **_kwargs):
            self.assertEqual(("local", "English"), (engine, source_language))
            batch["Start now"] = "开始"
            batch["Second line"] = ""
            destination.with_name("translation-quality.json").write_text(
                json.dumps({
                    "summary": {"total": 2, "valid": 1, "attention": 1},
                    "items": [
                        {"source": "Start now", "translation": "开始", "state": "valid", "reason": ""},
                        {"source": "Second line", "translation": "", "state": "attention", "reason": "empty"},
                    ],
                }, ensure_ascii=False), encoding="utf-8"
            )

        out = self.root / "quality-copy"
        with patch.object(runner.translate_direct, "translate_mapping", side_effect=fill), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, runner.main([str(self.game), "--local", "--output-dir", str(out)]))
        receipt = json.loads((out / "LocalAI-翻译结果.json").read_text(encoding="utf-8"))
        self.assertEqual(2, receipt["summary"]["source_count"])
        self.assertEqual(1, receipt["summary"]["written_count"])
        self.assertEqual(1, receipt["summary"]["attention_count"])
        self.assertEqual("empty", receipt["items"][1]["reason"])
        self.assertFalse((self.game / "LocalAI-翻译结果.json").exists())

    def test_all_failed_keeps_report_and_count_outside_cleaned_work(self):
        out = self.root / "failed"
        with patch.object(runner.translate_direct.local_qwen, "probe", return_value=(True, "")), \
             patch.object(runner.translate_direct, "call", side_effect=lambda u,k,m,b,**kw: b):
            code, event = self.run_entry("--local", "--output-dir", out)
        self.assertNotEqual(0, code)
        self.assertEqual((0, 1), (event["done"], event["total"]))
        folder = Path(event["output"])
        self.assertEqual(folder.parent, self.root)
        self.assertFalse(out.exists())
        report = folder / "translation-quality.json"
        self.assertIn(str(report), event["message"])
        self.assertEqual("echo", json.loads(report.read_text(encoding="utf-8"))["items"][0]["reason"])

    def test_no_content_no_output_no_model(self):
        self.scene.write_text("[iscript]\nStart now\n[endscript]\n@jump storage=x.ks\n", encoding="utf-8")
        with patch.object(runner.translate_direct, "translate_mapping", side_effect=AssertionError("unexpected translation")):
            code, event = self.run_entry()
        self.assertNotEqual(0, code)
        self.assertEqual("unsupported", event["outcome"])
        self.assertEqual([self.game], list(self.root.iterdir()))

    def test_compiled_native_game_without_locale_calls_selected_translator(self):
        import renpy_compiled
        from test_renpy_compiled import CompiledRenpyTests

        fixtures = CompiledRenpyTests()
        self.addCleanup(fixtures.doCleanups)
        game = fixtures.game()
        story = game / "tl/english/script.rpyc"
        (game / "script.rpyc").write_bytes(story.read_bytes())
        story.unlink()
        self.assertIsNone(renpy_compiled.inspect(game)["locale"])
        def fill(batch, _dest, *, engine, source_language):
            self.assertEqual(("local", "English"), (engine, source_language))
            batch.update({src: "已翻译 " + src for src in batch})
        with patch.object(runner.translate_direct, "translate_mapping", side_effect=fill), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, runner.main([str(game.parent), "--local", "--output-dir", str(self.root / "compiled-copy")]))

    def test_legacy_desktop_runner_and_selected_engine(self):
        def fill(items, _dest, *, engine, source_language):
            self.assertEqual(("local", "English"), (engine, source_language))
            items["Start now"] = "开始"
        with patch.object(runner.translate_direct, "translate_mapping", side_effect=fill), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, one_click_rm.main(["--local", "--progress-jsonl", str(self.game)]))
        self.assertIn("开始", (self.root / "game-source-简中/data/scenario/start.ks").read_text(encoding="utf-8-sig"))

    def test_english_prompt_preserves_glossary_and_source(self):
        p = local_qwen.chat_payload("sakura", ["Go"], "", glossary="日文=Japanese", source_language="English")
        self.assertIn("英文", p["messages"][0]["content"])
        # Sakura receives its own src->dst format. Changing the source language
        # must only change the instruction, never the key or the translation.
        prompt = p["messages"][1]["content"]
        self.assertEqual("日文->Japanese", prompt.splitlines()[1])
        self.assertNotIn("英文->Japanese", prompt)
        self.assertEqual("Go", prompt.splitlines()[-1])
        self.assertEqual([{"source": "日文", "target": "Japanese"}], local_qwen.glossary_terms("日文=Japanese"))
        p = local_qwen.chat_payload("sakura", ["안녕하세요."], "", source_language="Korean")
        self.assertIn("韩文", p["messages"][0]["content"])
        self.assertIn("韩文", p["messages"][1]["content"])

    def test_wolf_already_chinese_reports_to_the_desktop_without_translating(self):
        self.game = self.root / "wolf"
        self.game.mkdir()
        (self.game / "Data.wolf").touch()
        (self.game / "lastLoadedTrsFile").write_text("translation.json", encoding="utf-8")
        (self.game / "translation.json").write_text(json.dumps({"はじめる": "开始"}), encoding="utf-8")
        with patch.object(runner.translate_direct, "translate_mapping", side_effect=AssertionError("unexpected translation")):
            code, done = self.run_entry()
            self.assertEqual((0, "already_zh", "inject"), (code, done["outcome"], done["phase"]))
            _, preflight = self.run_entry("--inspect-only")
            self.assertEqual(("already_zh", "extract"), (preflight["outcome"], preflight["phase"]))

    def test_failed_write_and_ambiguous_folder(self):
        table = self.root / "checked.json"
        table.write_text(json.dumps({"Start now": "[jump target=x]"}), encoding="utf-8")
        code, event = self.run_entry("--translations", table)
        self.assertNotEqual(0, code)
        self.assertFalse((self.root / "game-source-简中").exists())
        (self.root / "second/game").mkdir(parents=True)
        (self.root / "second/game/script.rpy").touch()
        with self.assertRaisesRegex(ValueError, "多个游戏"):
            runner.resolve(self.root)
