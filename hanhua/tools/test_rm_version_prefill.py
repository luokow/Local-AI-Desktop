import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

import rm_text_review
import rm_version_prefill as prefill


class VersionPrefillTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.current_source = self.root / "current-source"
        self.current_copy = self.root / "current-copy"
        self.current_work = self.root / "current-work"
        self.old_source = self.root / "old-source"
        self.work_root = self.root / "known-work"
        self._game(self.current_source, description="【装飾品】魅了を防ぐお守り。")
        self._game(self.old_source, description="【装飾品】魅了を防ぐお守り。")
        shutil.copytree(self.current_source, self.current_copy)
        (self.current_copy / "来源.txt").write_text(str(self.current_source), encoding="utf8")
        self.current_work.mkdir()
        (self.current_work / "source.txt").write_text(str(self.current_source), encoding="utf8")
        self._table(self.current_work, {"チャーム": "", "【装飾品】魅了を防ぐお守り。": ""})
        self.old_work = self.work_root / "old-release"
        self.old_work.mkdir(parents=True)
        (self.old_work / "source.txt").write_text(str(self.old_source), encoding="utf8")
        self._table(self.old_work, {"チャーム": "护符", "【装飾品】魅了を防ぐお守り。": "【饰品】防止魅惑的护身符。"})

    @staticmethod
    def _game(root, *, description):
        data = root / "data"
        data.mkdir(parents=True)
        (data / "System.json").write_text(json.dumps({"gameTitle": "升级样本"}, ensure_ascii=False), encoding="utf8")
        (data / "Actors.json").write_text(json.dumps([None, {"id": 1, "name": "アリス"}, {"id": 2, "name": "ボブ"}], ensure_ascii=False), encoding="utf8")
        (data / "Items.json").write_text(json.dumps([None, {"id": 1, "name": "チャーム", "description": description, "iconIndex": 1}], ensure_ascii=False), encoding="utf8")

    @staticmethod
    def _locations(description):
        return {
            "チャーム": [{"file": "Items.json", "kind": "db", "id": 1, "field": "name"}],
            description: [{"file": "Items.json", "kind": "db", "id": 1, "field": "description"}],
        }

    def _table(self, work, translations):
        description = next(key for key in translations if key.startswith("【"))
        (work / "ManualTransFile.json").write_text(json.dumps(translations, ensure_ascii=False), encoding="utf8")
        (work / "locations.json").write_text(json.dumps({"locations": self._locations(description)}, ensure_ascii=False), encoding="utf8")

    def test_discover_returns_only_direct_readable_same_project_task(self):
        unrelated = self.work_root / "other"
        unrelated.mkdir()
        foreign = self.root / "foreign"
        self._game(foreign, description="【装飾品】別物。")
        (foreign / "data" / "System.json").write_text('{"gameTitle":"别作"}', encoding="utf8")
        (unrelated / "source.txt").write_text(str(foreign), encoding="utf8")
        self._table(unrelated, {"チャーム": "别译", "【装飾品】別物。": "别译"})
        missing = self.work_root / "missing-data"
        missing.mkdir()
        (missing / "source.txt").write_text(str(self.old_source), encoding="utf8")
        (missing / "ManualTransFile.json").write_text("{}", encoding="utf8")
        current_task = self.work_root / "current-task"
        current_task.mkdir()
        (current_task / "source.txt").write_text(str(self.current_source), encoding="utf8")
        self._table(current_task, {"チャーム": "现译", "【装飾品】魅了を防ぐお守り。": "现译"})
        self.assertEqual(prefill.discover(self.current_source, self.work_root), [self.old_work.resolve()])

    def test_prefill_copies_only_exact_machine_translation_in_memory(self):
        state = rm_text_review.load(self.current_source, self.current_copy, self.current_work)
        table_before = (self.current_work / "ManualTransFile.json").read_bytes()
        self.assertEqual(prefill.prefill(state, self.old_work, terms=[]), 2)
        self.assertEqual(state.translations["チャーム"], "护符")
        self.assertEqual(state.translations["【装飾品】魅了を防ぐお守り。"], "【饰品】防止魅惑的护身符。")
        self.assertEqual((self.current_work / "ManualTransFile.json").read_bytes(), table_before)

    def test_prefill_rejects_changed_database_description_and_duplicate_name_context(self):
        changed = "【装飾品】沈黙を防ぐお守り。"
        data = self.current_source / "data" / "Items.json"
        rows = json.loads(data.read_text("utf8")); rows[1]["description"] = changed
        data.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
        self._table(self.current_work, {"チャーム": "", changed: ""})
        state = rm_text_review.load(self.current_source, self.current_copy, self.current_work)
        self.assertEqual(prefill.prefill(state, self.old_work, terms=[]), 0)
        self.assertEqual(state.translations["チャーム"], "")

    def test_prefill_skips_old_manual_record_and_explicit_term(self):
        (self.old_work / "正文复核.json").write_text(json.dumps({"overrides": {"x": {"source": "チャーム", "translation": "手改"}}, "kept": [], "global_locks": [], "global_previous": {}, "characters": {}}, ensure_ascii=False), encoding="utf8")
        state = rm_text_review.load(self.current_source, self.current_copy, self.current_work)
        self.assertEqual(prefill.prefill(state, self.old_work, terms=[]), 1)
        self.assertEqual(state.translations["チャーム"], "")
        self.assertEqual(state.translations["【装飾品】魅了を防ぐお守り。"], "【饰品】防止魅惑的护身符。")
        fresh = rm_text_review.load(self.current_source, self.current_copy, self.current_work)
        self.assertEqual(prefill.prefill(fresh, self.old_work, terms="チャーム -> 护符"), 1)
        self.assertEqual(fresh.translations["チャーム"], "")

    def test_prefill_skips_old_name_marked_for_purpose_review(self):
        self._table(self.old_work, {"チャーム": "美丽", "【装飾品】魅了を防ぐお守り。": "【饰品】防止魅惑的护身符。"})
        state = rm_text_review.load(self.current_source, self.current_copy, self.current_work)
        self.assertEqual(prefill.prefill(state, self.old_work, terms=[]), 1)
        self.assertEqual(state.translations["チャーム"], "")
        self.assertEqual(state.translations["【装飾品】魅了を防ぐお守り。"], "【饰品】防止魅惑的护身符。")

    def test_prefill_allows_uniquely_matched_special_event_after_map_move(self):
        old_source, new_source, copy = self.root / "old-special", self.root / "new-special", self.root / "new-special-copy"
        self._game(old_source, description="【装飾品】魅了を防ぐお守り。")
        self._game(new_source, description="【装飾品】魅了を防ぐお守り。")
        commands = [{"code": 101, "indent": 0, "parameters": ["", "", "", 2, "案内人"]}, {"code": 401, "indent": 0, "parameters": ["待って"]}]
        for game, filename in ((old_source, "Map001.json"), (new_source, "Map002.json")):
            (game / "data" / filename).write_text(json.dumps({"events": [None, {"id": 1, "pages": [{"list": commands}]}]}, ensure_ascii=False), encoding="utf8")
        shutil.copytree(new_source, copy); (copy / "来源.txt").write_text(str(new_source), encoding="utf8")
        old_work, new_work = self.root / "old-special-work", self.root / "new-special-work"
        old_work.mkdir(); new_work.mkdir()
        old_location = {"file": "Map001.json", "kind": "message", "owner": "event:1:page:0", "index": 0, "count": 1, "speaker": "案内人", "before": ["前一句"], "after": [], "following": ["下一句"], "branch": "special-a"}
        new_location = dict(old_location, file="Map002.json", owner="event:8:page:0", index=7)
        for work, source, text, location in ((old_work, old_source, "旧版事件译", old_location), (new_work, new_source, "", new_location)):
            (work / "source.txt").write_text(str(source), encoding="utf8")
            (work / "ManualTransFile.json").write_text(json.dumps({"待って": text}, ensure_ascii=False), encoding="utf8")
            (work / "locations.json").write_text(json.dumps({"locations": {"待って": [location]}}, ensure_ascii=False), encoding="utf8")
        state = rm_text_review.load(new_source, copy, new_work)
        self.assertEqual(prefill.prefill(state, old_work, terms=[]), 1)
        self.assertEqual(state.translations["待って"], "旧版事件译")


if __name__ == "__main__":
    unittest.main()
