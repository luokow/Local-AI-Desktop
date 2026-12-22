import json
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import rm_scene_choice as scene


class SecondChoiceTests(unittest.TestCase):
    def _location(self, choice=0):
        return {"file": "Map001.json", "owner": "event:1:page:0", "kind": "choice",
                "index": 0, "choice": choice}

    def _row(self, source="はい", translation="はい", **extra):
        location = self._location(extra.pop("choice", 0))
        ordinal = extra.pop("ordinal", 0)
        review_id = f"{ordinal}-{hashlib.sha256((source + chr(0) + str(ordinal)).encode('utf8')).hexdigest()[:16]}"
        return {"id": review_id, "source": source,
                "translation": translation, "kind": "choice", "location": location,
                "status": "needs_review", **extra}

    def _data(self, folder):
        commands = [
            {"code": 102, "indent": 0, "parameters": [["はい", "いいえ"], 0, 0, 2, 0]},
            {"code": 402, "indent": 0, "parameters": [0, "はい"]},
            {"code": 351, "indent": 1, "parameters": []},
            {"code": 402, "indent": 0, "parameters": [1, "いいえ"]},
            {"code": 404, "indent": 0, "parameters": []},
        ]
        Path(folder, "Map001.json").write_text(json.dumps(
            {"events": [None, {"id": 1, "pages": [{"list": commands}]}]}, ensure_ascii=False), "utf8")

    def _confirm_branch(self, folder, row, locations):
        scene.rm_choice_review.inspect_choices(Path(folder), locations)
        row["action_key"] = row["location"].get("branch")

    def test_repairs_leftover_generic_choice_only_after_branch_verification(self):
        with TemporaryDirectory() as folder:
            self._data(folder)
            row = self._row()
            locations = {"はい": [row["location"]], "いいえ": [self._location(1)]}
            self._confirm_branch(folder, row, locations)
            self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)),
                             {row["id"]: "打开菜单"})

    def test_preserves_locked_contextual_and_image_bound_choices(self):
        with TemporaryDirectory() as folder:
            self._data(folder)
            row = self._row(locked=True)
            locations = {"はい": [row["location"]], "いいえ": [self._location(1)]}
            self._confirm_branch(folder, row, locations)
            self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)), {})
            row = self._row(contextual=True)
            locations["はい"] = [row["location"]]
            self._confirm_branch(folder, row, locations)
            self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)), {})

    def test_safe_retry_rejects_lost_action_and_keeps_a_chinese_action(self):
        self.assertFalse(scene.safe_retry("挑戦する（笑）", "（笑）"))
        self.assertFalse(scene.safe_retry("挑戦する（笑）", "don't mind（笑）"))
        self.assertFalse(scene.safe_retry("挑戦する（笑）", "接受挑战"))
        self.assertFalse(scene.safe_retry("セーブする", "Save"))
        self.assertFalse(scene.safe_retry("あいさつする（笑）", "（笑）"))
        self.assertFalse(scene.safe_retry("引き返す（冗談）", "go back（玩笑）"))
        self.assertTrue(scene.safe_retry("挑戦する", "接受挑战"))

    def test_wrong_verified_action_is_repaired_but_a_neutral_answer_is_left(self):
        with TemporaryDirectory() as folder:
            self._data(folder)
            row = self._row(translation="打开存档")
            locations = {"はい": [row["location"]], "いいえ": [self._location(1)]}
            self._confirm_branch(folder, row, locations)
            self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)),
                             {row["id"]: "打开菜单"})
            for previous in ("好的", "OK", "…"):
                row = self._row(translation=previous)
                locations["はい"] = [row["location"]]
                self._confirm_branch(folder, row, locations)
                self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)), {})

    def test_image_bound_list_is_protected_using_the_runtime_game_key(self):
        with TemporaryDirectory() as folder:
            self._data(folder)
            path = Path(folder, "Map001.json")
            game = json.loads(path.read_text("utf8"))
            game["events"][1]["pages"][0]["list"].insert(1, {
                "code": 357, "indent": 0,
                "parameters": ["PictureButtons", "show", "", {"buttons": {"はい": "yes.png"}}],
            })
            path.write_text(json.dumps(game, ensure_ascii=False), "utf8")
            row = self._row()
            locations = {"はい": [row["location"]], "いいえ": [self._location(1)]}
            self._confirm_branch(folder, row, locations)
            self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)), {})

    def test_stale_branch_fingerprint_and_glossary_mismatch_are_not_accepted(self):
        with TemporaryDirectory() as folder:
            self._data(folder)
            row = self._row()
            locations = {"はい": [row["location"]], "いいえ": [self._location(1)]}
            self._confirm_branch(folder, row, locations)
            row["action_key"] = "stale"
            self.assertEqual(scene.second_choices([row], locations, {row["id"]}, data_dir=Path(folder)), {})
        self.assertFalse(scene.safe_retry("メニューを開く", "打开菜单", [{"source": "メニュー", "target": "旅人手册"}]))
        self.assertTrue(scene.safe_retry("メニューを開く", "打开旅人手册", [{"source": "メニュー", "target": "旅人手册"}]))


if __name__ == "__main__":
    unittest.main()
