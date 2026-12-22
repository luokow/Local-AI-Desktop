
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
            (game / "data" / "Actors.json").write_text('[null,{"id":1,"name":"案内人"},{"id":2,"name":"ミシェル"}]', encoding="utf8")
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

    def test_retry_keeps_original_quality_on_failure_and_success(self):
        state = review.load(self.source, self.dest, self.work)
        quality = self.work / "translation-quality.json"
        quality.write_bytes(b'{"items":[{"source":"other","reason":"control"}]}')
        original = quality.read_bytes()
        with patch("local_qwen.probe", return_value=(True, "")), patch(
                "translate_direct.call", side_effect=[[""], ["请进"]]):
            with self.assertRaisesRegex(RuntimeError, "没有有效译文"):
                state.run_retry(["いいです。"], engine="local")
            self.assertEqual(quality.read_bytes(), original)
            state.run_retry(["いいです。"], engine="local")
            self.assertEqual(quality.read_bytes(), original)

    def test_control_retry_skips_protected_and_unrelated_rows(self):
        from rm_text_window import ReviewWindow
        from types import SimpleNamespace
        rows = {k:dict(id=k, source=k, translation="", status="needs_review", locked=False,
                       global_locked=False) for k in "abcdefghijklmn"}
        rows["b"]["locked"] = rows["c"]["global_locked"] = rows["d"]["pinned"] = True
        rows["e"]["status"] = "kept"
        rows["f"]["translation"] = "手改"
        rows["g"]["translation"] = "正常译文"
        reasons = dict.fromkeys(rows, "control")
        reasons.update(h="empty", i="placeholder", j="invalid")
        w = SimpleNamespace(displayed=rows, quality=reasons, unmatched={"k": []},
                            drafts={"l": "编辑"}, note_drafts={"m": "备注"}, candidates={"n": "旧候选"})
        self.assertEqual(ReviewWindow.control_rows(w), [rows["a"]])

    def test_control_retry_positions_are_independent_and_only_stage_candidates(self):
        source = r"\N[1]の\C[3]鍵\C[0]は\V[2]個。"
        state = review.load(self.source, self.dest, self.work)
        state.translations[source] = ""
        loc = state.locations.pop("いいです。")[0]
        state.locations[source] = [dict(loc, index=i, speaker=name)
                                   for i, name in enumerate(("店員", "子供", "母親"))]
        rows = state.rows()
        requests = []
        def translate(url, key, model, texts, **opts):
            self.assertEqual(texts, ["Aの「鍵」はX個。"])
            who = opts["contexts"][0]["speaker"]
            requests.append(who)
            return [{"店員":"丢了钥匙。", "子供":"Ａ的“钥匙”有Ｘ把。", "母親":"A的「钥匙」还剩X把。"}[who]]
        with patch.dict(os.environ, {"HANHUA_REVIEW_PREPARE":"1", "HANHUA_GLOSSARY":"灯 = 灯\n村 = 村"}), \
             patch("sys.stdin", io.StringIO("ready\n")), patch("local_qwen.probe", return_value=(True, "")), \
             patch("translate_direct.call", side_effect=translate):
            values = state.run_control_retry(rows)
        self.assertEqual(requests, ["店員", "子供", "母親"])
        self.assertEqual(values, {rows[1]["id"]:r"\N[1]的\C[3]钥匙\C[0]有\V[2]把。",
                                  rows[2]["id"]:r"\N[1]的\C[3]钥匙\C[0]还剩\V[2]把。"})
        self.assertFalse(state.translations[source])
        self.assertFalse(state.state["overrides"])
        self.assertFalse((self.work / "translation-quality.json").exists())

    def test_retry_marker_conflicts_damage_and_service_errors(self):
        import translate_direct as td
        source = r"\N[1]の\C[3]鍵\C[0]は\V[2]個。"
        for bad in (source+"A", source+"「台詞」", source+"\n次", source+r"\N[1]",
                    source+r"\I[1]", source+r"\C[2]", r"\C[0]鍵", r"\C[1]未完"):
            self.assertIsNone(td._control_prompt(bad, ""))
        self.assertIsNone(td._control_prompt(source, "X = 专名"))
        masked, markers = td._control_prompt(source, "")
        for value in ("A的钥匙有X把", "X的「钥匙」有A把", "BA的「钥匙」有X把",
                      "A的「钥匙」有XX把", r"A的「钥匙」\N[1]有X把", "A的「钥匙」有X把A"):
            self.assertIsInstance(td._restore_controls(masked, value, markers), review.local_qwen.RejectedGameControls)
        for value in ("", "   ", "<|assistant|>模板错误"):
            self.assertNotIsInstance(td._restore_controls(masked, value, markers), review.local_qwen.RejectedGameControls)
        with patch("local_qwen.probe", return_value=(True, "")), patch("translate_direct.call", return_value=[""]):
            with self.assertRaisesRegex(RuntimeError, "没有有效译文"):
                td.translate_mapping({source:""}, self.work/"trial.json", engine="local",
                                     defer_control_errors=True, retry_controls=True)

    def test_control_retry_is_opt_in_and_does_not_erase_manual_candidates(self):
        import translate_direct as td
        from queue import Queue
        from types import SimpleNamespace
        from unittest.mock import Mock
        from rm_text_window import ReviewWindow
        source = r"\N[1]に渡して。"
        with patch("local_qwen.probe", return_value=(True, "")), patch(
                "translate_direct.call", return_value=[source.replace("に渡して。","收下吧。")]) as call:
            td.translate_mapping({source:""}, self.work/"out.json", engine="local")
        self.assertEqual(call.call_args.args[3], [source])
        w = SimpleNamespace(results=Queue(), status=Mock(), refresh=Mock(), retry_button=Mock(),
                            control_button=Mock(), candidates={"old":"已有候选"})
        w.results.put({})
        ReviewWindow.poll(w, 1, False)
        self.assertEqual(w.candidates, {"old":"已有候选"})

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
        (older_source / "data" / "Actors.json").write_text('[null,{"id":1,"name":"案内人"},{"id":2,"name":"ミシェル"}]', encoding="utf8")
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

    def test_version_lists_moved_manual_decision_and_can_undo_it(self):
        import shutil
        current_locations = json.loads((self.work / "locations.json").read_text("utf8"))
        current_locations["locations"]["いいです。"][0]["before"] = ["前一句"]
        (self.work / "locations.json").write_text(json.dumps(current_locations, ensure_ascii=False), encoding="utf8")
        older = self.root / "older-moved"
        shutil.copytree(self.work, older)
        old = review.load(self.source, self.dest, older)
        old.set_translation("いいです。", "旧版决定", scope="location")
        old_location = json.loads((older / "locations.json").read_text("utf8"))["locations"]["いいです。"][0]
        old_location["owner"], old_location["index"] = "event:8:page:0", 10
        (older / "locations.json").write_text(json.dumps({"locations": {"いいです。": [old_location]}}, ensure_ascii=False), encoding="utf8")
        record = json.loads((older / "正文复核.json").read_text("utf8"))
        only_edit = next(iter(record["overrides"].values()))
        only_edit["evidence"] = old._location_evidence(old_location)
        (older / "正文复核.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf8")
        state = review.load(self.source, self.dest, self.work)
        candidates = state.inheritance_candidates(older)
        self.assertEqual(candidates["safe"], [])
        self.assertEqual(candidates["moved"], ["いいです。"])
        state.accept_inheritance(older, ["いいです。"])
        self.assertEqual(state.rows()[0]["translation"], "旧版决定")
        state.undo_inheritance()
        self.assertEqual(state.rows()[0]["translation"], "可以")

    def test_version_offers_unanchored_character_card_and_can_undo_it(self):
        import shutil
        older = self.root / "older-characters"
        shutil.copytree(self.work, older)
        old = review.load(self.source, self.dest, older)
        old.state["characters"] = {"michelle": {"id": "michelle", "source": "ミシェル", "target": "米歇尔", "previous": "米榭尔", "label": "", "style": "", "forms": "", "auto": False, "voices": [], "mentions": []}}
        old.save()
        state = review.load(self.source, self.dest, self.work)
        self.assertEqual(state.inheritance_candidates(older)["characters"], ["michelle"])
        state.inherit_characters(older, ["michelle"])
        self.assertEqual(state.state["characters"]["michelle"]["target"], "米歇尔")
        state.undo_inheritance()
        self.assertNotIn("michelle", state.state.get("characters", {}))

    def test_version_undo_restores_text_and_character_when_selected_together(self):
        import shutil
        older = self.root / "older-combined"
        shutil.copytree(self.work, older)
        old = review.load(self.source, self.dest, older)
        old.set_translation("いいです。", "旧版全局", scope="all")
        old.state["characters"] = {"michelle": {"id": "michelle", "source": "ミシェル", "target": "米歇尔", "previous": "", "label": "", "style": "", "forms": "", "auto": False, "voices": [], "mentions": []}}
        old.save()
        state = review.load(self.source, self.dest, self.work)
        with self.assertRaises(ValueError):
            state.accept_inheritance(older, ["いいです。"], character_ids=["unmatched"])
        self.assertEqual(state.translations["いいです。"],"可以")
        state.accept_inheritance(older, ["いいです。"], character_ids=["michelle"])
        self.assertEqual(state.translations["いいです。"], "旧版全局")
        self.assertIn("michelle", state.state["characters"])
        state.undo_inheritance()
        self.assertEqual(state.translations["いいです。"], "可以")
        self.assertNotIn("michelle", state.state.get("characters", {}))

    def test_version_rejects_extra_current_repeat_and_current_global_previous(self):
        import shutil
        older = self.root / "older-repeat"
        shutil.copytree(self.work, older)
        locations = json.loads((self.work / "locations.json").read_text("utf8"))
        original = dict(locations["locations"]["いいです。"][0])
        duplicate = dict(original)
        duplicate["index"] = 99
        locations["locations"]["いいです。"].append(duplicate)
        (self.work / "locations.json").write_text(json.dumps(locations, ensure_ascii=False), encoding="utf8")
        state = review.load(self.source, self.dest, self.work)
        self.assertIn("いいです。", state.inheritance_candidates(older)["review"])
        (self.work / "locations.json").write_text(json.dumps({"locations": {"いいです。": [original]}}, ensure_ascii=False), encoding="utf8")
        state = review.load(self.source, self.dest, self.work)
        state.state["global_previous"]["いいです。"] = "人工旧稿"
        state.save()
        candidates = state.inheritance_candidates(older)
        self.assertEqual(candidates["protected"], ["いいです。"])

    def test_version_rejects_database_name_when_its_record_changed(self):
        current_skills = [None, {"id": 1, "name": "ファイア", "description": "新版用途"}]
        (self.source / "data" / "Skills.json").write_text(json.dumps(current_skills, ensure_ascii=False), encoding="utf8")
        translations = json.loads((self.work / "ManualTransFile.json").read_text("utf8"))
        translations["ファイア"] = "火球"
        (self.work / "ManualTransFile.json").write_text(json.dumps(translations, ensure_ascii=False), encoding="utf8")
        locations = json.loads((self.work / "locations.json").read_text("utf8"))
        locations["locations"]["ファイア"] = [{"file": "Skills.json", "kind": "db", "id": 1, "field": "name"}]
        (self.work / "locations.json").write_text(json.dumps(locations, ensure_ascii=False), encoding="utf8")
        older = self.root / "older-db"
        older.mkdir()
        old_source = self.root / "older-db-source"
        (old_source / "data").mkdir(parents=True)
        (old_source / "data" / "System.json").write_text('{"gameTitle":"复核样本"}', encoding="utf8")
        (old_source / "data" / "Actors.json").write_text('[null,{"name":"案内人"},{"name":"ミシェル"}]', encoding="utf8")
        (old_source / "data" / "Skills.json").write_text(json.dumps([None, {"id": 1, "name": "ファイア", "description": "旧版用途"}], ensure_ascii=False), encoding="utf8")
        (older / "source.txt").write_text(str(old_source), encoding="utf8")
        (older / "ManualTransFile.json").write_text(json.dumps({"ファイア": "旧火球"}, ensure_ascii=False), encoding="utf8")
        (older / "locations.json").write_text(json.dumps({"locations": {"ファイア": [{"file": "Skills.json", "kind": "db", "id": 1, "field": "name"}]}}, ensure_ascii=False), encoding="utf8")
        self.assertEqual(review.load(self.source, self.dest, self.work).inheritance_candidates(older)["review"], ["ファイア"])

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
        with self.assertRaisesRegex(ValueError, "人工保留或全局锁定"):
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
