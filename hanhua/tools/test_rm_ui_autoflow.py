import json
import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import rm_ui_autoflow as flow


class ReviewBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        (self.source / "data").mkdir(parents=True)
        (self.source / "img" / "pictures").mkdir(parents=True)
        (self.source / "data" / "System.json").write_text("{}", encoding="utf-8")
        (self.source / "img" / "pictures" / "label.png").write_bytes(b"png")
        self.destination = self.root / "copy"
        (self.destination / "data").mkdir(parents=True)
        (self.destination / "data" / "Actors.json").write_text("[]", encoding="utf-8")
        self.work = self.root / "work"
        self.runtime = self.root / "LocalAI-UIReview" / "rapidocr-3.10.1"
        (self.runtime / "rapidocr").mkdir(parents=True)
        (self.runtime / "rapidocr" / "__init__.py").write_text("", encoding="utf-8")
        self.python = self.root / "mit" / ".venv" / "Scripts" / "python.exe"
        self.python.parent.mkdir(parents=True)
        self.python.write_text("", encoding="utf-8")

    def environment(self):
        return patch.dict(
            os.environ,
            {
                "HANHUA_MIT_ROOT": str(self.python.parents[2]),
                "LOCALAPPDATA": str(self.root),
            },
            clear=False,
        )

    def test_missing_runtime_returns_skip_without_creating_work(self):
        shutil.rmtree(self.runtime)
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}, clear=False):
            result = flow.run_review(self.source, self.destination, self.work)
        self.assertEqual(result["status"], "skipped")
        self.assertIn("RapidOCR", result["message"])
        self.assertFalse(self.work.exists())

    def test_no_image_game_does_not_start_process(self):
        (self.source / "img" / "pictures" / "label.png").unlink()
        with self.environment(), patch.object(flow.subprocess, "Popen") as popen:
            result = flow.run_review(self.source, self.destination, self.work)
        self.assertEqual(result["status"], "skipped")
        popen.assert_not_called()

    def test_private_app_profile_can_relocate_ocr_with_the_tool_pack(self):
        chat = self.root / "app" / "local-chat"
        settings = chat / "data" / "settings.json"
        settings.parent.mkdir(parents=True)
        cfg = {
            "hanhua_pack_root": str(flow.TOOLS.parent),
            "hanhua_mit_root": str(self.python.parents[2]),
        }
        settings.write_text(json.dumps(cfg), encoding="utf8")
        with patch.dict(
            os.environ, {"HANHUA_MIT_ROOT": "", "QWEN_LOCAL_CHAT_ROOT": str(chat)}
        ):
            self.assertEqual(flow._mit_python(), self.python)
            cfg["hanhua_pack_root"] = str(self.source)
            settings.write_text(json.dumps(cfg), encoding="utf8")
            self.assertNotEqual(flow._mit_python(), self.python)
            with patch.dict(
                os.environ, {"HANHUA_MIT_ROOT": str(self.root / "explicit")}
            ):
                self.assertEqual(flow._mit_python().parents[2], self.root / "explicit")

    def test_task_glossary_keeps_literal_json_but_not_sakura_comments(self):
        path = self.root / "terms.txt"
        path.write_text("戦う=旧名\n戦う->战斗 # 按钮\n#戦う=不生效\n技 = C#",encoding="utf8")
        self.assertEqual(flow._glossary_mapping(path),{"戦う":"战斗","技":"C#"})
        path.write_text(json.dumps({"技":"隐匿 #1"}),encoding="utf8")
        self.assertEqual(flow._glossary_mapping(path),{"技":"隐匿 #1"})

    def test_success_reads_fresh_report_and_uses_local_only_arguments(self):
        report = {"summary": {"draft_images": 2}}

        class Process:
            stdout = iter(["1 candidate 1\n", '{"total": 1}\n'])
            returncode = 0

            def wait(self):
                report_file = (
                    Path(command[command.index(str(self_source)) + 1]) / "report.json"
                )
                report_file.parent.mkdir(parents=True, exist_ok=True)
                report_file.write_text(json.dumps(report), encoding="utf-8")
                return 0

        command = []
        self_source = self.source
        terms = self.root / "terms.txt"
        terms.write_text("戦う->战斗", encoding="utf-8")

        def make_process(args, **kwargs):
            command.extend(args)
            glossary_file = Path(command[command.index("--glossary") + 1])
            self.assertEqual(
                json.loads(glossary_file.read_text("utf-8")), {"戦う": "战斗"}
            )
            return Process()

        with (
            self.environment(),
            patch.object(flow.subprocess, "Popen", side_effect=make_process),
        ):
            result = flow.run_review(
                self.source, self.destination, self.work, glossary=terms
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["summary"], report["summary"])
        self.assertTrue(Path(result["report"]).is_file())
        self.assertIn("--scope", command)
        self.assertEqual(command[command.index("--scope") + 1], "ui")
        self.assertIn("-s", command)
        self.assertIn("--port", command)
        self.assertNotIn("--server", command)
        self.assertNotIn("--model", command)
        self.assertIn("--target-actors", command)
        self.assertIn("--target-data", command)
        self.assertIn("--glossary", command)
        glossary_file = Path(command[command.index("--glossary") + 1])
        self.assertFalse(glossary_file.exists())

    def test_report_entry_does_not_overwrite_user_files(self):
        index = self.root / "a b" / "index.html"
        index.parent.mkdir()
        index.write_text("local report")
        user = self.destination / "贴图汉化报告.html"
        user.write_text("keep")
        entry = flow.publish_link(self.destination, index)
        self.assertNotEqual(user, entry)
        self.assertEqual(user.read_text(), "keep")
        self.assertIn(index.as_uri(), entry.read_text("utf8"))
        self.assertEqual(flow.publish_link(self.destination, index), entry)

    def test_fatal_process_error_withholds_report(self):
        class Process:
            stdout = iter([])
            returncode = 3

            def wait(self):
                return 2

        with (
            self.environment(),
            patch.object(flow.subprocess, "Popen", return_value=Process()),
        ):
            result = flow.run_review(self.source, self.destination, self.work)
        self.assertEqual(result["status"], "error")
        self.assertIsNone(result["report"])

    def test_per_image_failure_preserves_usable_report_for_review(self):
        report = {"summary": {"errors": 1, "draft_images": 0}}
        command = []
        self_source = self.source

        class Process:
            stdout = iter(["one image failed\n"])
            returncode = 2

            def wait(self):
                report_file = (
                    Path(command[command.index(str(self_source)) + 1]) / "report.json"
                )
                report_file.parent.mkdir(parents=True, exist_ok=True)
                report_file.write_text(json.dumps(report), encoding="utf-8")
                return 2

        def make_process(args, **kwargs):
            command.extend(args)
            return Process()

        with (
            self.environment(),
            patch.object(flow.subprocess, "Popen", side_effect=make_process),
        ):
            result = flow.run_review(self.source, self.destination, self.work)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["summary"], report["summary"])
        self.assertTrue(Path(result["report"]).is_file())


if __name__ == "__main__":
    unittest.main()
