"""Offline path regression for image jobs shared by standalone and bundled tools."""
import io
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import bubble_recall_local as bubbles
import crop_mit_local as crop
import local_qwen
import ocr_extract_local as ocr
import typeset_ocr_local as typeset


TOOLS = Path(local_qwen.__file__).resolve().parent


def option(cmd, flag):
    return Path(cmd[cmd.index(flag) + 1])


class PicturePackPaths(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(temp).resolve()
        self.pack = self.base / "旧工具 自选"
        self.work = self.base / "单独工作区" / "同一篇 01"
        self.mit = self.base / "独立 MIT"
        self.python = self.mit / ".venv/Scripts/python.exe"
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        self.pack.mkdir()
        self.work.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {
            "HANHUA_PACK_ROOT": str(self.pack),
            "LOCAL_AI_HANHUA_WORK_ROOT": str(self.work.parent),
            "HANHUA_MIT_ROOT": str(self.mit),
        }))

    def test_missing_pages_use_selected_extract_retry_and_dictionaries(self):
        for name, threshold in [("mit_ocr_extract.json", 0.44), ("mit_ocr_retry.json", 0.21)]:
            (self.pack / name).write_text(json.dumps({"detector": {"text_threshold": threshold}}), "utf8")
        (self.pack / "mit_pre_dict.txt").write_text("雨前 雨后", "utf8")
        (self.pack / "mit_post_dict.txt").write_text("早安 早上好", "utf8")
        src = self.base / "原图 文件夹"
        src.mkdir()
        (src / "01.png").write_bytes(b"saved")
        (src / "02.png").write_bytes(b"new")
        sidecars = self.work / "ocr_sidecars"
        sidecars.mkdir()
        (sidecars / "01_ocr.json").write_text('["明日は？"]', "utf8")
        table = self.work / "translations.json"
        table.write_text('{"明日は？":"手改的明天呢？"}', "utf8")
        calls = []

        def capture(cmd, *, cwd, env, **kwargs):
            self.assertEqual(Path(cwd), self.mit)
            self.assertEqual(Path(cmd[0]), self.python)
            self.assertEqual(Path(cmd[1]), (TOOLS / "mit_review_local.py").resolve())
            self.assertEqual(option(cmd, "--font-path"), self.mit / "fonts/msyh.ttc")
            self.assertEqual(env["HANHUA_PACK_ROOT"], str(self.pack))
            self.assertEqual([p.name for p in option(cmd, "-i").glob("*.png")], ["02.png"])
            calls.append(tuple(option(cmd, flag) for flag in ("--config-file", "--pre-dict", "--post-dict")))
            if len(calls) == 3:
                (option(cmd, "-o") / "02_ocr.json").write_text('["雨ですか？"]', "utf8")
            return 0

        with (patch("sys.argv", ["ocr_extract_local.py", "--missing-only", str(src), str(self.work)]),
              patch.object(local_qwen, "probe", return_value=(False, "")),
              patch.object(local_qwen, "run_mit_with_page_progress", capture),
              patch.object(bubbles, "launch_with_mit", return_value=0)):
            self.assertEqual(ocr.main(), 0)
        self.assertEqual(json.loads(table.read_text("utf8")), {"明日は？": "手改的明天呢？", "雨ですか？": ""})
        self.assertEqual(calls, [
            (self.pack / name, self.pack / "mit_pre_dict.txt", self.pack / "mit_post_dict.txt")
            for name in ("mit_ocr_extract.json", "mit_ocr_extract.json", "mit_ocr_retry.json")
        ])

    def test_automatic_layout_and_review_follow_selected_config_per_file(self):
        src = self.work / "typeset_in"
        src.mkdir()
        (src / "01.png").write_bytes(b"page")
        (self.work / "translations.json").write_text("{}", "utf8")
        cfg = self.pack / "mit_config.json"
        cfg.write_text('{"render":{"direction":"auto"}}', "utf8")
        post = self.pack / "mit_post_dict.txt"
        post.write_text("自选 词典", "utf8")
        bundled = TOOLS.parent
        request = self.work / "复核.json"
        request.write_text("{}", "utf8")
        custom = self.work / "仅本次.json"
        custom.write_text("{}", "utf8")
        calls = []

        def capture(cmd, *, cwd, env, **kwargs):
            self.assertEqual(Path(cwd), self.mit)
            self.assertEqual(Path(cmd[0]), self.python)
            self.assertEqual(option(cmd, "--pre-dict"), bundled / "mit_pre_dict.txt")
            self.assertEqual(option(cmd, "--post-dict"), post)
            calls.append((option(cmd, "--config-file"), env.get("LOCALAI_PAGE_DIALOGUE"),
                          env.get("LOCALAI_CONTEXT_REGIONS"), env.get("LOCALAI_REVIEW_REGIONS"),
                          Path(cmd[1]).name))
            return 0

        with (patch.object(local_qwen, "ports_that_block_gpu", return_value=[]),
              patch.object(local_qwen, "run_mit_with_page_progress", capture)):
            for options in ({}, {"context_regions": request}, {"review_regions": request},
                            {"config_file": custom}):
                self.assertEqual(typeset.run_mit_folder(self.work, src, self.work / "out", **options), 0)
            cfg.write_text('{"render":{"line_spacing":0.4}}', "utf8")
            self.assertEqual(typeset.run_mit_folder(self.work, src, self.work / "out"), 0)
        self.assertEqual(calls, [
            (cfg, "1", None, None, "mit_review_local.py"),
            (cfg, "1", str(request), None, "mit_review_local.py"),
            (cfg, None, None, str(request), "mit_review_local.py"),
            (custom, None, None, None, "-m"),
            (cfg, None, None, None, "-m"),
        ])
        self.assertEqual(ocr.extract_ocr_config(), bundled / "mit_ocr_extract.json")
        self.assertEqual(ocr.aggressive_ocr_config(), bundled / "mit_ocr_retry.json")

    def test_small_crop_inherits_the_same_pack_without_losing_crop_settings(self):
        cfg = self.pack / "mit_config.json"
        cfg.write_text('{"render":{"font_size":23},"detector":{"text_threshold":0.41}}', "utf-8-sig")
        result = crop.crop_mit_config()
        self.assertEqual(result["render"]["font_size"], 23)
        self.assertEqual(result["detector"], {"text_threshold": 0.41, "detection_size": 1024})
        self.assertEqual(result["ocr"]["prob"], 0.05)
        self.assertEqual(result["translator"]["translator"], "none")
        self.assertEqual(result["inpainter"]["inpainter"], "lama_large")

    def test_partial_pack_keeps_empty_dictionary_and_switches_back_without_stale_paths(self):
        bundled = TOOLS.parent
        pre = self.pack / "mit_pre_dict.txt"
        pre.touch()
        (self.pack / "mit_ocr_retry.json").write_text("{}", "utf8")
        self.assertEqual(local_qwen.mit_dict_args(), [
            "--pre-dict", str(pre), "--post-dict", str(bundled / "mit_post_dict.txt")])
        self.assertEqual(ocr.aggressive_ocr_config(), self.pack / "mit_ocr_retry.json")
        self.assertEqual(typeset.typeset_config(), bundled / "mit_config.json")
        for unused in ("   ", str(self.base / "missing")):
            with patch.dict(os.environ, {"HANHUA_PACK_ROOT": unused}):
                self.assertEqual(ocr.aggressive_ocr_config(), bundled / "mit_ocr_retry.json")
                self.assertEqual(option(local_qwen.mit_dict_args(), "--pre-dict"), bundled / pre.name)
        self.assertEqual(option(local_qwen.mit_dict_args(), "--pre-dict"), pre)
        self.assertEqual(pre.read_bytes(), b"")
        self.assertFalse((self.base / "missing").exists())

    def test_missing_files_never_look_in_an_unrelated_work(self):
        seen = []

        def absent(path):
            seen.append(path)
            return False

        with patch.object(Path, "is_file", absent):
            self.assertIsNone(ocr.extract_ocr_config())
            self.assertIsNone(ocr.aggressive_ocr_config())
            self.assertEqual(local_qwen.mit_dict_args(), [])
            crop.crop_mit_config()
        allowed = {self.pack, TOOLS.parent}
        self.assertEqual([p for p in seen if p.parent not in allowed], [])

    def test_supplement_and_its_reader_use_the_same_existing_pack(self):
        model = self.pack / "models/detection/detector-v4-s_int8.onnx"
        model.parent.mkdir(parents=True)
        model.touch()
        with patch.dict(os.environ, {"HANHUA_RTDETR_ONNX": ""}):
            self.assertEqual(bubbles.default_model_path(), model)
        alternate = self.base / "显式指定.onnx"
        with patch.dict(os.environ, {"HANHUA_RTDETR_ONNX": str(alternate)}):
            self.assertEqual(bubbles.default_model_path(), alternate)
        self.assertEqual(bubbles.pack_root(), self.pack)

    def test_legacy_screenshot_settings_follow_only_the_active_pack(self):
        import vision_ocr
        config = self.base / "data/settings.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"hanhua_pack_root": str(self.pack), "hanhua_mit_root": str(self.mit)}), "utf-8")
        with patch.dict(os.environ, {"QWEN_LOCAL_CHAT_ROOT": str(self.base), "HANHUA_MIT_ROOT": "",
                                     "LOCALAPPDATA": str(self.base)}):
            self.assertEqual(vision_ocr._paths()[0], self.python)
            os.environ["HANHUA_PACK_ROOT"] = str(self.work)
            with self.assertRaises(ValueError):
                vision_ocr._paths()
            os.environ["HANHUA_MIT_ROOT"] = str(self.base / "explicit")
            self.assertEqual(vision_ocr._paths()[0], self.base / "explicit/.venv/Scripts/python.exe")

    def test_hayai_child_resolves_the_pack_used_by_the_parent(self):
        script = (TOOLS / "vision_ocr.py")
        with (patch("sys.argv", [str(script), "--hayai"]),
              patch("sys.stdin", io.TextIOWrapper(io.BytesIO())),
              patch("manga_assist.load_hayai") as load):
            runpy.run_path(str(script), run_name="__main__")
        load.assert_called_once_with(self.pack / "models/hayai-ocr-v2.7-supernova")

    def test_missing_detector_cannot_write_to_a_bundled_install_without_pack(self):
        tools = self.base / "只读安装/Resources/hanhua/tools"
        tools.mkdir(parents=True)
        with (patch.dict(os.environ, {"HANHUA_PACK_ROOT": "", "HANHUA_RTDETR_ONNX": ""}),
              patch.object(bubbles, "__file__", str(tools / "bubble_recall_local.py")),
              patch.object(local_qwen, "__file__", str(tools / "local_qwen.py")),
              patch.object(bubbles, "MODEL_URLS", ()),
              patch.object(Path, "mkdir", side_effect=AssertionError("write attempted in installation"))):
            with self.assertRaisesRegex(RuntimeError, "detector-v4-s_int8.onnx"):
                bubbles.ensure_model()

    def test_missing_mit_font_never_uses_another_installation(self):
        with (patch("PIL.ImageFont.truetype", side_effect=OSError) as load,
              patch("PIL.ImageFont.load_default", return_value="fallback")):
            self.assertEqual(bubbles._font(18), "fallback")
        load.assert_called_once_with(str(self.mit / "fonts/msyh.ttc"), 18)
