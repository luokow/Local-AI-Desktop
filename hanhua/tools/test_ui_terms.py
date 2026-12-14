import json
import tempfile
import unittest
from pathlib import Path

from ui_terms import Terms


class TermsTests(unittest.TestCase):
    def test_translation_must_not_invent_or_drop_negation(self):
        terms = Terms()
        for src, dst in [
            ("続ける", "别继续"),
            ("保存しない", "保存"),
            ("移動", "不要移动"),
        ]:
            self.assertIn("negation_changed", terms.check(src, dst)["reasons"])
        self.assertFalse(terms.check("続ける", "继续")["reasons"])
        self.assertFalse(terms.check("保存しない", "不保存")["reasons"])

    def test_independent_ui_phrasings_disagree(self):
        terms = Terms()
        self.assertIn(
            "translation_conflict",
            terms.check("始める", "开始", alternate="先手")["reasons"],
        )
        self.assertFalse(terms.check("始める", "开始", alternate="开始")["reasons"])
        self.assertIn(
            "translation_conflict",
            terms.check("始める", "开始", alternate="")["reasons"],
        )

    def test_user_confirmed_rendering_has_priority(self):
        terms = Terms(confirmed={"キャンセル": "不继续"})
        self.assertFalse(terms.check("キャンセル", "不继续")["reasons"])

    def test_unknown_possessive_prefix_requires_context_even_with_no_actors(self):
        result = Terms.from_files().check("カリナの日記", "卡莉娜的日记")
        self.assertIn("name_context_needed", result["reasons"])
        self.assertEqual("卡莉娜的日记", result["target"])

    def test_seen_ocr_result_without_evidence_is_never_silently_rewritten(self) -> None:
        sample = {"source": "みいあの部屋", "translation": "未爱的房间"}

        result = Terms.from_files().check(sample["source"], sample["translation"])

        self.assertEqual(sample["translation"], result["target"])
        self.assertEqual(["name_context_needed"], result["reasons"])
        self.assertEqual([], result["evidence"])

    def test_glossary_exact_term_replaces_conflicting_model_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            glossary = Path(temp) / "terms.json"
            glossary.write_text(
                json.dumps({"ナナ": "娜娜"}, ensure_ascii=False), encoding="utf-8"
            )

            result = Terms.from_files(glossary=glossary).check("ナナ", "错误译名")

        self.assertEqual("娜娜", result["target"])
        self.assertEqual(["protected_target_mismatch"], result["reasons"])
        self.assertEqual("glossary", result["evidence"][0]["kind"])

    def test_paired_actor_id_protects_only_the_matching_name(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            target = root / "target"
            source.mkdir()
            target.mkdir()
            (source / "Actors.json").write_text(
                json.dumps([None, {"id": 1, "name": "ミア"}], ensure_ascii=False),
                encoding="utf-8",
            )
            (target / "Actors.json").write_text(
                json.dumps([None, {"id": 1, "name": "美亚"}], ensure_ascii=False),
                encoding="utf-8",
            )

            result = Terms.from_files(source_data=source, target_data=target).check(
                "ミア", "米娅"
            )

        self.assertEqual("美亚", result["target"])
        self.assertEqual(["protected_target_mismatch"], result["reasons"])
        self.assertEqual("paired_id", result["evidence"][0]["kind"])

    def test_source_only_name_requires_review_without_rewriting_translation(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / "Actors.json"
            data.write_text(
                json.dumps([None, {"id": 2, "name": "ユウ"}], ensure_ascii=False),
                encoding="utf-8",
            )

            result = Terms.from_files(source_data=data).check("ユウ", "优")

        self.assertEqual("优", result["target"])
        self.assertEqual(["unconfirmed_proper_name"], result["reasons"])
        self.assertEqual("source_data_name", result["evidence"][0]["kind"])

    def test_possible_ocr_name_variant_is_flagged_but_not_corrected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / "Actors.json"
            data.write_text(
                json.dumps([None, {"id": 3, "name": "ユウ"}], ensure_ascii=False),
                encoding="utf-8",
            )

            result = Terms.from_files(source_data=data).check("ユー", "优")

        self.assertEqual("优", result["target"])
        self.assertEqual(["possible_ocr_name_variant"], result["reasons"])
        self.assertEqual("ユウ", result["evidence"][0]["source"])

    def test_kana_name_prefix_in_label_is_flagged_without_substitution(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / "Actors.json"
            data.write_text(
                json.dumps([None, {"id": 4, "name": "みぃあ"}], ensure_ascii=False),
                encoding="utf-8",
            )

            result = Terms.from_files(source_data=data).check(
                "みいあの部屋", "未爱的房间"
            )

        self.assertEqual("未爱的房间", result["target"])
        self.assertEqual(["possible_ocr_name_variant"], result["reasons"])
        self.assertEqual("みぃあ", result["evidence"][0]["source"])

    def test_glossary_has_priority_over_paired_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            glossary = root / "terms.json"
            source = root / "source"
            target = root / "target"
            source.mkdir()
            target.mkdir()
            glossary.write_text(
                json.dumps({"ナナ": "词表名"}, ensure_ascii=False), encoding="utf-8"
            )
            (source / "Actors.json").write_text(
                json.dumps([None, {"id": 5, "name": "ナナ"}], ensure_ascii=False),
                encoding="utf-8",
            )
            (target / "Actors.json").write_text(
                json.dumps([None, {"id": 5, "name": "数据名"}], ensure_ascii=False),
                encoding="utf-8",
            )

            result = Terms.from_files(
                glossary=glossary, source_data=source, target_data=target
            ).check("ナナ", "错误")

        self.assertEqual("词表名", result["target"])
        self.assertEqual("glossary", result["evidence"][0]["kind"])

    def test_ambiguous_same_id_field_is_not_used_as_confirmed_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            target = root / "target"
            source.mkdir()
            target.mkdir()
            (source / "Actors.json").write_text(
                json.dumps(
                    [{"id": 6, "name": "ナナ"}, {"id": 6, "name": "ナナ"}],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (target / "Actors.json").write_text(
                json.dumps(
                    [{"id": 6, "name": "甲"}, {"id": 6, "name": "甲"}],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            result = Terms.from_files(source_data=source, target_data=target).check(
                "ナナ", "模型译文"
            )

        self.assertEqual("模型译文", result["target"])
        self.assertEqual(["unconfirmed_proper_name"], result["reasons"])


if __name__ == "__main__":
    unittest.main()
