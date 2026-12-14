
import json
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import rm_text_review as review


class TextReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.dest = self.root / "copy"
        self.work = self.root / "work"
        for game in (self.source, self.dest):
            (game / "data").mkdir(parents=True)
        original = {
            "events": [None, {"id": 1, "name": "案内人", "pages": [{"list": [
                {"code": 101, "indent": 0, "parameters": ["", 0, 0, 2, "案内人"]},
                {"code": 401, "indent": 0, "parameters": ["いいです。"]},
                {"code": 102, "indent": 0, "parameters": [["はい", "いいえ"], 0, 0, 2, 0]},
            ]}]}],
        }
        for game in (self.source, self.dest):
            (game / "data" / "Map001.json").write_text(json.dumps(original, ensure_ascii=False), encoding="utf8")
            (game / "data" / "System.json").write_text('{"gameTitle":"复核样本"}', encoding="utf8")
        self.work.mkdir()
        (self.dest / "来源.txt").write_text(str(self.source), encoding="utf8")
        (self.work / "source.txt").write_text(str(self.source), encoding="utf8")
        (self.work / "ManualTransFile.json").write_text(json.dumps({"いいです。": "可以", "はい": "是", "いいえ": "否"}, ensure_ascii=False), encoding="utf8")
        (self.work / "locations.json").write_text(json.dumps({"locations": {"いいです。": [{"file": "Map001.json", "kind": "message", "owner": "event:1:page:0", "index": 0, "count": 1, "speaker": "案内人", "before": [], "after": ["はい", "いいえ"]}]}}, ensure_ascii=False), encoding="utf8")

    def test_status_lists_identity_translation_and_context(self):
        state = review.load(self.source, self.dest, self.work)
        row = state.rows()[0]
        self.assertEqual(row["source"], "いいです。")
        self.assertEqual(row["translation"], "可以")
        self.assertEqual(row["speaker"], "案内人")
        self.assertEqual(row["after"], ["はい", "いいえ"])

    def test_local_override_changes_one_location_without_mutating_original(self):
        state = review.load(self.source, self.dest, self.work)
        state.set_translation("いいです。", "不用了", scope="location", location=0, lock=True)
        result = state.apply()
        self.assertEqual(result["changed_locations"], 3)
        self.assertEqual(json.loads((self.source / "data/Map001.json").read_text("utf8"))["events"][1]["pages"][0]["list"][1]["parameters"][0], "いいです。")
        changed = json.loads((self.dest / "data/Map001.json").read_text("utf8"))
        self.assertEqual(changed["events"][1]["pages"][0]["list"][1]["parameters"][0], "不用了")
        self.assertTrue(state.rows()[0]["locked"])
        self.assertTrue(any((self.work / "正文复核备份").iterdir()))

    def test_external_copy_edit_refuses_rebuild_and_preserves_edit(self):
        state = review.load(self.source, self.dest, self.work)
        state.set_translation("いいです。", "不用了", scope="location", location=0)
        target = self.dest / "data" / "Map001.json"
        changed = json.loads(target.read_text("utf8"))
        changed["externalNote"] = "user edit"
        target.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "工具外修改"):
            state.apply()
        self.assertEqual(json.loads(target.read_text("utf8"))["externalNote"], "user edit")

    def test_repeated_global_edit_persists_then_reset_restores_initial_value(self):
        state = review.load(self.source, self.dest, self.work)
        for value in ["第一稿", "第二稿"]:
            state.set_translation("いいです。", value)
            state = review.load(self.source, self.dest, self.work)
            self.assertEqual(state.rows()[0]["translation"], value)
        state.revert("いいです。", scope="all")
        state = review.load(self.source, self.dest, self.work)
        self.assertEqual(state.rows()[0]["translation"], "可以")
        self.assertNotIn("いいです。", state.state["global_locks"])

    def test_keep_beats_override_in_preview_and_in_copy(self):
        state = review.load(self.source, self.dest, self.work)
        state.set_translation("いいです。", "不用了", scope="location")
        state.keep("いいです。")
        state.apply()
        self.assertEqual(state.rows()[0]["translation"], "いいです。")
        changed = json.loads((self.dest / "data/Map001.json").read_text("utf8"))
        self.assertEqual(changed["events"][1]["pages"][0]["list"][1]["parameters"][0], "いいです。")

    def test_revert_restores_global_translation_and_removes_lock(self):
        state = review.load(self.source, self.dest, self.work)
        state.set_translation("いいです。", "不用了", scope="location", location=0, lock=True)
        state.revert("いいです。", scope="location", location=0)
        state.apply()
        changed = json.loads((self.dest / "data/Map001.json").read_text("utf8"))
        self.assertEqual(changed["events"][1]["pages"][0]["list"][1]["parameters"][0], "可以")
        self.assertFalse(state.rows()[0]["locked"])

    def test_keep_preserves_original_at_rebuild_until_user_changes_it(self):
        state = review.load(self.source, self.dest, self.work)
        state.keep("いいです。")
        state.apply()
        changed = json.loads((self.dest / "data/Map001.json").read_text("utf8"))
        self.assertEqual(changed["events"][1]["pages"][0]["list"][1]["parameters"][0], "いいです。")
        state.set_translation("いいです。", "好的", scope="all")
        state.apply()
        changed = json.loads((self.dest / "data/Map001.json").read_text("utf8"))
        self.assertEqual(changed["events"][1]["pages"][0]["list"][1]["parameters"][0], "好的")

    def test_context_export_only_contains_selected_sources(self):
        state = review.load(self.source, self.dest, self.work)
        path = state.export_retry(["いいです。"])
        exported = json.loads(path.read_text("utf8"))
        self.assertEqual(exported["eligible_keys"], ["いいです。"])
        self.assertEqual(exported["contexts"]["いいです。"]["speaker"], "案内人")
        self.assertNotIn("はい", exported["contexts"])

    def test_retry_stages_result_until_user_explicitly_accepts_it(self):
        state = review.load(self.source, self.dest, self.work)

        def fake_translate(data, destination, **options):
            self.assertEqual(options["engine"], "local")
            self.assertEqual(options["contexts"]["いいです。"]["speaker"], "案内人")
            data["いいです。"] = "请吧"
            destination.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
            return data

        with patch("translate_direct.translate_mapping", side_effect=fake_translate):
            result = state.run_retry(["いいです。"], engine="local")
        self.assertEqual(json.loads(result.read_text("utf8"))["いいです。"], "请吧")
        self.assertEqual(state.translations["いいです。"], "可以")
        state.accept_retry(["いいです。"])
        self.assertEqual(state.translations["いいです。"], "请吧")

    def test_busy_model_handshake_does_not_start_retry(self):
        state = review.load(self.source, self.dest, self.work)
        with patch.dict(os.environ, {"HANHUA_REVIEW_PREPARE": "1"}), patch("sys.stdin", io.StringIO("busy\n")), patch("translate_direct.translate_mapping") as translate:
            with self.assertRaisesRegex(RuntimeError, "尚未就绪"):
                state.run_retry(["いいです。"], engine="local")
        translate.assert_not_called()

    def test_rejects_control_code_damage(self):
        with self.assertRaisesRegex(ValueError, "控制码"):
            review.validate_translation("\\V[1]いいです。", "不用了")

    def test_explicit_inheritance_only_lists_exact_source_and_location_matches(self):
        older = self.root / "older-work"
        older.mkdir()
        older_source = self.root / "older-source"
        (older_source / "data").mkdir(parents=True)
        (older_source / "data" / "System.json").write_text('{"gameTitle":"复核样本"}', encoding="utf8")
        (older / "source.txt").write_text(str(older_source), encoding="utf8")
        (older / "ManualTransFile.json").write_text(json.dumps({"いいです。": "没问题", "新句": "旧译"}, ensure_ascii=False), encoding="utf8")
        old_location = {"file": "Map001.json", "kind": "message", "owner": "event:1:page:0", "index": 0, "count": 1, "speaker": "案内人", "before": [], "after": ["はい", "いいえ"]}
        (older / "locations.json").write_text(json.dumps({"locations": {"いいです。": [old_location], "新句": [{"file": "Map002.json", "kind": "message", "owner": "event:9:page:0", "index": 0}]}}, ensure_ascii=False), encoding="utf8")
        state = review.load(self.source, self.dest, self.work)
        candidates = state.inheritance_candidates(older)
        self.assertEqual(candidates["safe"], ["いいです。"])
        self.assertEqual(candidates["review"], ["新句"])
        self.assertEqual(state.translations["いいです。"], "可以")
        state.set_translation("いいです。", "此处手改", scope="location", location=0, lock=True)
        state.accept_inheritance(older, ["いいです。"])
        self.assertEqual(state.translations["いいです。"], "没问题")
        self.assertTrue(state.rows()[0]["locked"])

    def test_global_lock_and_keep_block_inheritance(self):
        older = self.root / "older-work"
        older.mkdir()
        older_source = self.root / "older-source"
        (older_source / "data").mkdir(parents=True)
        (older_source / "data" / "System.json").write_text('{"gameTitle":"复核样本"}', encoding="utf8")
        (older / "source.txt").write_text(str(older_source), encoding="utf8")
        loc = {"file": "Map001.json", "kind": "message", "owner": "event:1:page:0", "index": 0, "count": 1, "speaker": "案内人", "before": [], "after": ["はい", "いいえ"]}
        (older / "ManualTransFile.json").write_text(json.dumps({"いいです。": "旧译"}, ensure_ascii=False), encoding="utf8")
        (older / "locations.json").write_text(json.dumps({"locations": {"いいです。": [loc]}}, ensure_ascii=False), encoding="utf8")
        state = review.load(self.source, self.dest, self.work)
        state.set_translation("いいです。", "人工定稿", scope="all", lock=True)
        with self.assertRaisesRegex(ValueError, "全局锁定"):
            state.accept_inheritance(older, ["いいです。"])
        state.unlock_global("いいです。")
        state.keep("いいです。")
        with self.assertRaisesRegex(ValueError, "人工保留"):
            state.accept_inheritance(older, ["いいです。"])

    def test_version_inherits_location_decision_and_preserves_newer_local_edit(self):
        import shutil
        state = review.load(self.source, self.dest, self.work)
        older = self.root / "older"
        shutil.copytree(self.work, older)
        old = review.load(self.source, self.dest, older)
        old.set_translation("いいです。", "旧版单处", scope="location")
        state.accept_inheritance(older, ["いいです。"])
        self.assertEqual(state.rows()[0]["translation"], "旧版单处")
        state.set_translation("いいです。", "新版手改", scope="location")
        state.accept_inheritance(older, ["いいです。"])
        self.assertEqual(state.rows()[0]["translation"], "新版手改")

    def test_inheritance_from_unidentified_project_is_review_only(self):
        older = self.root / "unidentified-work"
        older.mkdir()
        (older / "ManualTransFile.json").write_text(json.dumps({"いいです。": "旧译"}, ensure_ascii=False), encoding="utf8")
        (older / "locations.json").write_text(json.dumps({"locations": {"いいです。": [{"file": "Map001.json", "kind": "message", "owner": "event:1:page:0", "index": 0}]}}, ensure_ascii=False), encoding="utf8")
        candidates = review.load(self.source, self.dest, self.work).inheritance_candidates(older)
        self.assertEqual(candidates["safe"], [])
        self.assertEqual(candidates["review"], ["いいです。"])

    def test_legacy_location_lock_without_evidence_never_moves_by_ordinal(self):
        state = review.load(self.source, self.dest, self.work)
        state.state["overrides"][state.rows()[0]["id"]] = {"translation": "错误角色", "locked": True}
        state.save()
        with self.assertRaisesRegex(ValueError, "位置证据"):
            state.apply()
