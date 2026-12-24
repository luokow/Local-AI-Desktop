import json
import hashlib
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

import one_click_rm as rm


class GameOutputTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pack = self.root / "tool-pack"
        self.pack.mkdir()
        patcher = patch.object(rm, "PACK", self.pack)
        patcher.start()
        self.addCleanup(patcher.stop)

    def game(self, owner, folder="Game"):
        root = self.root / owner / folder
        (root / "data").mkdir(parents=True)
        (root / "data/System.json").write_text(json.dumps({"gameTitle": owner}), encoding="utf-8")
        return root

    def run_task(self, source):
        self.assertEqual(rm.translate_one(source, dry_run=False, engine="local"), 0)
        return rm.dest_folder(source)

    def test_regular_local_game_reviews_unknown_ui_after_body_and_reuses_same_copy(self):
        source = self.game("Alpha")
        media = source / "img" / "pictures"
        media.mkdir(parents=True)
        (media / "menu.png").write_bytes(b"sample")
        def review(source_root, dest, work, **kwargs):
            self.assertEqual(source_root, source)
            self.assertTrue((dest / "data" / "System.json").is_file())
            folder = work / "ui-review" / "new"
            folder.mkdir(parents=True,exist_ok=True)
            (folder/"index.html").write_text("<html>Preview</html>")
            info = {"total":1,"with_candidates":1,"draft_images":1,"errors":0}
            (folder/"report.json").write_text(json.dumps({"summary":info,"items":[]}))
            kwargs["progress"]("1 scan")
            return dict(status="ok",summary=info,report=str(folder/"report.json"),message="完成")
        with patch("rm_ui_autoflow.run_review", side_effect=review) as scan, patch.object(rm.local_qwen, "emit") as emit:
            dest = self.run_task(source)
            scan.assert_called_once()
            self.assertIn("预览 1", emit.call_args.kwargs["message"])
            self.assertTrue((dest / "贴图汉化报告.html").exists())
            self.assertFalse((source / "贴图汉化报告.html").exists())
            self.assertEqual(self.run_task(source),dest)
            self.assertEqual((media/"menu.png").read_bytes(),b"sample")
            self.assertEqual((dest/"img/pictures/menu.png").read_bytes(),b"sample")

    def test_dry_cloud_and_profiles_only_do_not_call_review(self):
        source = self.game("Alpha")
        with patch("rm_ui_autoflow.run_review") as scan:
            self.assertEqual(rm.translate_one(source,dry_run=True,engine="local"),0)
            self.assertEqual(rm.translate_one(source,dry_run=False,engine="mt"),0)
            self.assertEqual(rm.translate_one(source,dry_run=False,engine="local",textures_only=True),0)
            scan.assert_not_called()

    def test_broken_optional_ocr_does_not_lose_translated_output(self):
        source = self.game("Alpha")
        with patch("rm_ui_autoflow.run_review", side_effect=OSError("preview failed")), patch.object(rm.local_qwen, "emit") as emit:
            dest = self.run_task(source)
            self.assertTrue((dest/"data/System.json").exists())
            self.assertIn("预检未完成",emit.call_args.kwargs["message"])

    def test_removed_source_does_not_give_another_game_its_copy_or_translations(self):
        original = self.game("Alpha")
        first = self.run_task(original)
        original.rename(original.with_name("Moved"))
        other = self.game("Beta")
        second = self.run_task(other)
        self.assertNotEqual(first, second)
        for directory, title in ((first, "Alpha"), (second, "Beta")):
            self.assertEqual(json.loads((directory / "data/System.json").read_text("utf-8-sig"))["gameTitle"], title)
        self.assertEqual((first / "来源.txt").read_text("utf-8"), str(original))
        self.assertEqual(self.run_task(other), second)
        self.assertEqual(rm.dest_folder(second), second)
        self.assertEqual(self.run_task(second), second)

    def test_unowned_existing_directory_is_left_alone(self):
        original = self.game("Beta")
        existing = self.pack / "Game-cn"
        existing.mkdir()
        note = existing / "untouched.txt"
        note.write_text("personal file", encoding="utf-8")
        self.assertNotEqual(self.run_task(original), existing)
        self.assertEqual(list(existing.iterdir()), [note])

    def test_missing_output_does_not_reassign_another_games_saved_work(self):
        original = self.game("Alpha")
        first = self.run_task(original)
        first.rename(first.with_name("saved-elsewhere"))
        other = self.game("Beta")
        self.assertNotEqual(self.run_task(other), first)
        self.assertEqual((self.pack / "work/Game-cn/source.txt").read_text("utf-8"), str(original))

    def test_legacy_output_state_keeps_the_same_source_on_upgrade(self):
        original = self.game("Alpha")
        legacy = self.pack / "output/Game-cn"
        legacy.mkdir(parents=True)
        (legacy / "source.txt").write_text(str(original), encoding="utf-8")
        self.assertEqual(self.run_task(original), self.pack / "Game-cn")

    def test_old_case_preserving_hash_is_reused_by_its_source_record(self):
        original = self.game("Alpha")
        old_hash = hashlib.md5(str(original.resolve()).encode("utf-8")).hexdigest()[:6]
        output = self.pack / f"Game-cn-{old_hash}"
        shutil.copytree(original, output)
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        self.assertEqual(self.run_task(original), output)

    def test_bracketed_game_name_finds_its_legacy_hashed_output(self):
        original = self.game("Alpha", "Game[one]")
        old_hash = hashlib.md5(str(original.resolve()).encode("utf-8")).hexdigest()[:6]
        output = self.pack / f"Game[one]-cn-{old_hash}"
        shutil.copytree(original, output)
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        self.assertEqual(self.run_task(original), output)

    def test_long_name_legacy_work_cannot_block_new_hash_candidates(self):
        name = "g" * 80
        alpha = self.game("Alpha", name)
        beta = self.game("Beta", name)
        legacy = self.pack / "work" / rm.win_legal_name(name + "-cn")
        legacy.mkdir(parents=True)
        (legacy / "source.txt").write_text(str(alpha), encoding="utf-8")

        beta_output = self.run_task(beta)
        self.assertEqual(beta_output, self.pack / (name + "-cn"))
        self.assertEqual(
            (self.pack / "work" / beta_output.name / "source.txt").read_text("utf-8"),
            str(beta),
        )
        alpha_output = self.run_task(alpha)
        self.assertNotEqual(alpha_output, beta_output)
        self.assertLess(len(alpha_output.name), 256)

    def test_continuing_an_offline_source_preserves_the_full_translation_table(self):
        original = self.game("Alpha")
        output = self.pack / "Game-cn-deadbe"
        shutil.copytree(original, output)
        (output / "data/System.json").write_text(json.dumps({"gameTitle": "已汉化"}), encoding="utf-8")
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        work = self.pack / "work/Game-cn-deadbe"
        work.mkdir(parents=True)
        old = {"旧日文": "旧译文"}
        (work / "ManualTransFile.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        original.rename(original.with_name("offline"))

        self.assertEqual(self.run_task(output), output)
        self.assertEqual(
            json.loads((work / "ManualTransFile.json").read_text("utf-8")), old
        )
        self.assertEqual((work / "source.txt").read_text("utf-8"), str(original))

        original.with_name("offline").rename(original)
        self.assertEqual(self.run_task(original), output)

    def test_residual_translation_only_sends_active_keys_and_keeps_archived_blanks(self):
        original = self.game("Alpha")
        output = self.pack / "Game-cn-deadbe"
        shutil.copytree(original, output)
        (output / "data/System.json").write_text(json.dumps({"gameTitle": "あ"}), encoding="utf-8")
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        work = self.pack / "work/Game-cn-deadbe"
        work.mkdir(parents=True)
        archived = {"旧日文": "旧译文", "旧空白": ""}
        (work / "ManualTransFile.json").write_text(json.dumps(archived, ensure_ascii=False), encoding="utf-8")
        original.rename(original.with_name("offline"))
        batches = []

        def fake_call(_url, _key, _model, batch, *, engine, glossary="", source_language, contexts=None):
            self.assertEqual(source_language, "Japanese")
            self.assertIsInstance(contexts, list)
            batches.append(batch)
            return ["阿"]

        with (
            patch.object(rm.translate_direct, "load_local", return_value=("http://local", "", "test")),
            patch.object(rm.local_qwen, "probe", return_value=(True, "ok")),
            patch.object(rm.translate_direct, "_call_with_retry", side_effect=fake_call),
        ):
            self.assertEqual(rm.translate_one(output, dry_run=False, engine="local"), 0)

        self.assertEqual(batches, [["あ"]])
        self.assertEqual(
            json.loads((work / "ManualTransFile.json").read_text("utf-8")),
            {**archived, "あ": "阿"},
        )
        self.assertEqual(json.loads((work / "locations.json").read_text("utf-8"))["count"], 1)

    def test_result_separates_unchanged_terms_from_missing_responses(self):
        game = self.game("Alpha")
        (game / "data/System.json").write_text(
            json.dumps({"gameTitle": "地震", "terms": {"commands": ["逃げる", "防ぐ"]}}),
            encoding="utf-8",
        )
        replies = {"地震": "地震", "逃げる": "逃跑", "防ぐ": ""}
        with (
            patch.object(rm.translate_direct, "load_local", return_value=("local", "", "model")),
            patch.object(rm.local_qwen, "probe", return_value=(True, "ok")),
            patch.object(rm.translate_direct, "_call_with_retry", side_effect=lambda *a, **kw: [replies[k] for k in a[3]]),
            patch.object(rm.local_qwen, "emit") as progress,
        ):
            self.run_task(game)
        result = next(call.kwargs for call in progress.call_args_list if call.args[0] == "done")
        self.assertEqual((result["done"], result["total"], result["empty"]), (1, 3, 1))
        self.assertIn("1 条与原文相同", result["message"])
        self.assertIn("1 条未获得译文", result["message"])

    def test_textures_only_creates_a_playable_copy_without_touching_body_text(self):
        game = self.game("Alpha")
        original_body = (game / "data/System.json").read_bytes()
        receipt = SimpleNamespace(
            eligible=2,
            updated=2,
            already_current=0,
            skipped=0,
            custom_or_unknown=1,
        )
        with (
            patch.object(rm, "apply_game_textures", return_value=receipt) as apply,
            patch.object(rm.translate_direct, "translate_mapping") as translate,
            patch.object(rm.local_qwen, "emit") as progress,
        ):
            self.assertEqual(
                rm.translate_one(game, dry_run=False, engine="local", textures_only=True),
                0,
            )

        output = rm.dest_folder(game)
        self.assertEqual((game / "data/System.json").read_bytes(), original_body)
        self.assertEqual((output / "data/System.json").read_bytes(), original_body)
        translate.assert_not_called()
        apply.assert_called_once_with(output, source_root=game)
        result = next(call.kwargs for call in progress.call_args_list if call.args[0] == "done")
        self.assertEqual((result["done"], result["total"], result["image_pages"]), (0, 0, 2))
        self.assertIn("正文未改动", result["message"])
        self.assertIn("更新 2", result["message"])

    def test_texture_failure_never_announces_a_successful_game(self):
        game = self.game("Alpha")
        with (
            patch.object(rm, "apply_game_textures", side_effect=RuntimeError("bad texture")),
            patch.object(rm.local_qwen, "emit") as progress,
        ):
            with self.assertRaisesRegex(RuntimeError, "bad texture"):
                rm.translate_one(game, dry_run=False, engine="local")
        self.assertFalse(any(call.args[0] == "done" for call in progress.call_args_list))

    def test_texture_preflight_never_creates_output_or_starts_translation(self):
        game = self.game("Alpha")
        receipt = SimpleNamespace(
            eligible=3,
            updated=0,
            already_current=0,
            skipped=0,
            custom_or_unknown=0,
        )
        with (
            patch.object(rm, "apply_game_textures", return_value=receipt) as apply,
            patch.object(rm.translate_direct, "translate_mapping") as translate,
        ):
            self.assertEqual(
                rm.translate_one(game, dry_run=True, engine="local", textures_only=True),
                0,
            )
        self.assertFalse(rm.dest_folder(game).exists())
        translate.assert_not_called()
        apply.assert_called_once_with(game, source_root=game, inspect_only=True)


if __name__ == "__main__":
    unittest.main()
