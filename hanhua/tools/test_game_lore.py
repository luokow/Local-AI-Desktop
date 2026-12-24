import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import game_catalog
import game_lore


class GameLoreTests(unittest.TestCase):
    def test_scene_budget_starts_at_dialogue_and_cites_repeated_organizations(self):
        points = {str(i):[dict(kind="db")] for i in range(600)}
        for index, line in enumerate(["ルナ王国の話だ。","まだルナ王国にいるの？","ここはソラ帝国だ。"]):
            points[line]=[dict(kind="message",file="Map001.json",index=index)]
        clues=game_lore.enrich({"by_name":{},"records":[]},{},points)
        self.assertEqual([("ルナ王国",2)],[(i["source"],i["count"]) for i in clues["terms"]])
        self.assertEqual(1,clues["terms"][0]["locations"][1]["index"])

    def test_learning_and_repeated_speaker_evidence_are_bounded_and_traceable(self):
        with TemporaryDirectory() as temp:
            data = Path(temp) / "data"
            data.mkdir()
            (data / "System.json").write_text('{"gameTitle":"样本"}', encoding="utf8")
            (data / "Actors.json").write_text('[null,{"id":1,"name":"アリス"}]', encoding="utf8")
            (data / "Classes.json").write_text('[null,{"id":1,"name":"魔法使い","learnings":[{"level":3,"skillId":1}]}]', encoding="utf8")
            (data / "Skills.json").write_text('[null,{"id":1,"name":"ファイア"}]', encoding="utf8")
            book = game_catalog.build_catalog(data)
            contexts = {
                "アリス、ファイアを使う": {"before": ["アリスが構える"], "following": ["炎が出た"]},
                "ファイアをもう一度": {"before": ["アリスの番"], "following": []},
            }
            locations = {
                "アリス、ファイアを使う": [{"file":"Map001.json", "kind":"message", "owner":"event:1:page:0", "index":4, "speaker":"アリス"}],
                "ファイアをもう一度": [{"file":"Map001.json", "kind":"message", "owner":"event:1:page:0", "index":8, "speaker":"アリス"}],
            }
            clues = game_lore.enrich(book, contexts, locations)
            skill = book["by_evidence"]["Skills.json:1:name"]
            self.assertEqual(skill["learning"], "职业「魔法使い」Lv 3 学会")
            self.assertEqual(clues["learning"], [{"source":"ファイア", "text":"职业「魔法使い」Lv 3 学会"}])
            self.assertEqual(clues["terms"], [{"source":"ファイア", "kind":"技能", "count":2, "examples":["アリス、ファイアを使う", "ファイアをもう一度"], "evidence":{"file":"Skills.json", "id":1, "field":"name"}}])
            self.assertEqual(clues["speakers"], [{"source":"アリス", "count":2, "examples":["アリス、ファイアを使う", "ファイアをもう一度"], "locations":[{"file":"Map001.json", "owner":"event:1:page:0", "index":4}, {"file":"Map001.json", "owner":"event:1:page:0", "index":8}]}])
            self.assertEqual(json.loads(json.dumps(clues, ensure_ascii=False)), clues)

    def test_unknown_or_singleton_material_is_not_promoted(self):
        book = {"data_dir": "missing", "records": [], "by_name": {}, "by_evidence": {}}
        clues = game_lore.enrich(book, {"未知组织": {"before": ["未知组织"]}}, {"未知组织": [{"kind":"message", "speaker":"未知人"}]})
        self.assertEqual(clues, {"version": 1, "learning": [], "terms": [], "speakers": []})


if __name__ == "__main__":
    unittest.main()
