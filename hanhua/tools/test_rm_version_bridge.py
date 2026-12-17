import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import rm_version_bridge as bridge
import rm_version_textures as textures


def dialogue(*, owner, index, speaker="案内人", before="前一句", following="下一句", branch="branch-a"):
    return {
        "file": "Map001.json", "kind": "message", "owner": owner, "index": index,
        "count": 1, "speaker": speaker, "before": [before], "following": [following],
        "after": ["はい", "いいえ"], "branch": branch,
    }


class VersionBridgeTests(unittest.TestCase):
    def test_unique_dialogue_anchor_survives_event_renumbering(self):
        old = dialogue(owner="event:2:page:0", index=4)
        moved = dialogue(owner="event:8:page:0", index=11)
        result = bridge.match_locations("待って", [old], [moved], old_actions={id(old): ("选择角色", "")}, current_actions={id(moved): ("选择角色", "")})
        self.assertEqual(result["safe"], [(0, 0, "moved")])
        self.assertEqual(result["review"], [])

    def test_same_text_without_unique_context_is_review_only(self):
        old = dialogue(owner="event:2:page:0", index=4)
        first = dialogue(owner="event:8:page:0", index=11)
        second = dialogue(owner="event:9:page:0", index=11)
        result = bridge.match_locations("待って", [old], [first, second], old_actions={}, current_actions={})
        self.assertEqual(result["safe"], [])
        self.assertEqual(result["review"], [0])

    def test_choice_requires_same_real_action_and_branch(self):
        old = dict(dialogue(owner="event:2:page:0", index=4), kind="choice", choice=0)
        changed = dict(dialogue(owner="event:8:page:0", index=11), kind="choice", choice=0, branch="changed")
        result = bridge.match_locations("はい", [old], [changed], old_actions={id(old): ("打开技能树", "")}, current_actions={id(changed): ("选择角色", "")})
        self.assertEqual(result["safe"], [])
        self.assertEqual(result["review"], [0])

    def test_exact_choice_still_needs_equal_inspected_action(self):
        old = dict(dialogue(owner="event:2:page:0", index=4), kind="choice", choice=0)
        same_place = dict(old)
        result = bridge.match_locations("はい", [old], [same_place], old_actions={id(old): ("打开技能树", "")}, current_actions={id(same_place): ("选择角色", "")})
        self.assertEqual(result["safe"], [])
        self.assertEqual(result["review"], [0])
        result = bridge.match_locations("はい", [old], [same_place], old_actions={}, current_actions={id(same_place): ("打开技能树", "")})
        self.assertEqual(result["safe"], [])
        self.assertEqual(result["review"], [0])

    def test_catalogue_identity_rejects_same_title_different_work(self):
        old = {"title": "同名游戏", "anchors": ["アリス", "ボブ"]}
        other = {"title": "同名游戏", "anchors": ["カレン", "デイブ"]}
        self.assertFalse(bridge.same_project(old, other))

    def test_same_project_accepts_stable_catalogue_when_events_change(self):
        old = {"title": "同一游戏", "anchors": ["アリス", "ボブ"]}
        newer = {"title": "同一游戏", "anchors": ["アリス", "ボブ", "新角色"]}
        self.assertTrue(bridge.same_project(old, newer))

    def test_character_profile_needs_unique_mapped_anchor(self):
        profile = {"id": "p1", "source": "ミシェル", "target": "米歇尔", "voices": ["old-stamp"], "mentions": []}
        migrated, review = bridge.migrate_character_profiles({"p1": profile}, {"old-stamp": "new-stamp"})
        self.assertEqual(migrated["p1"]["voices"], ["new-stamp"])
        self.assertEqual(review, [])
        migrated, review = bridge.migrate_character_profiles({"p1": profile}, {})
        self.assertEqual(migrated, {})
        self.assertEqual(review, ["p1"])

    def test_texture_decision_requires_same_project_path_hash_and_pristine_copy(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            old_source, current_source, current_copy = root / "old", root / "current", root / "copy"
            for game in (old_source, current_source, current_copy):
                (game / "data").mkdir(parents=True)
                (game / "img").mkdir()
                (game / "data" / "System.json").write_text('{"gameTitle":"同作"}', encoding="utf8")
                (game / "data" / "Actors.json").write_text('[null,{"name":"アリス"},{"name":"ボブ"}]', encoding="utf8")
            old_work, current_work = root / "old-work", root / "current-work"
            old_work.mkdir(); current_work.mkdir()
            for work, source in ((old_work, old_source), (current_work, current_source)):
                (work / "source.txt").write_text(str(source), encoding="utf8")
                (work / "ui-decisions").mkdir()
            raw = b"same-original-png-bytes"
            for game in (old_source, current_source, current_copy):
                (game / "img" / "menu.png").write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            old_book = {"source": str(old_source.resolve()), "dest": str((root / "old-copy").resolve()), "choices": {
                "img/menu.png": {"sha256": digest, "source_raw": digest, "status": "applied", "approved": "0" * 64, "written": "1" * 64, "rows": []}
            }}
            (old_work / "ui-decisions" / "decisions.json").write_text(json.dumps(old_book), encoding="utf8")
            current_book = {"source": str(current_source.resolve()), "dest": str(current_copy.resolve()), "choices": {}}
            (current_work / "ui-decisions" / "decisions.json").write_text(json.dumps(current_book), encoding="utf8")
            result = textures.compare(old_work, current_work, current_copy)
            self.assertEqual(result["reuse"], ["img/menu.png"])
            # A new, never-reviewed image must not manufacture an inherited choice.
            (current_source / "img" / "new.png").write_bytes(b"new game asset")
            self.assertEqual(textures.compare(old_work, current_work, current_copy)["reuse"], ["img/menu.png"])
            (current_copy / "img" / "menu.png").write_bytes(b"user change")
            result = textures.compare(old_work, current_work, current_copy)
            self.assertEqual(result["copy_changed"], ["img/menu.png"])
            (current_copy / "img" / "menu.png").write_bytes(raw)
            current_book["choices"]["img/menu.png"] = {"status": "kept"}
            (current_work / "ui-decisions" / "decisions.json").write_text(json.dumps(current_book), encoding="utf8")
            self.assertEqual(textures.compare(old_work, current_work, current_copy)["existing"], ["img/menu.png"])
            current_book["choices"] = {}
            (current_work / "ui-decisions" / "decisions.json").write_text(json.dumps(current_book), encoding="utf8")
            (current_source / "img" / "menu.png").write_bytes(b"game update")
            result = textures.compare(old_work, current_work, current_copy)
            self.assertEqual(result["changed"], ["img/menu.png"])
            (current_source / "img" / "menu.png").write_bytes(raw)
            (current_source / "data" / "Actors.json").write_text('[null,{"name":"カレン"},{"name":"デイブ"}]', encoding="utf8")
            result = textures.compare(old_work, current_work, current_copy)
            self.assertEqual(result["different_project"], ["全部旧贴图决定"])


if __name__ == "__main__":
    unittest.main()
