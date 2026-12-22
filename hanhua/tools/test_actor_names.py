from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import actor_names
import local_qwen
import translate_direct


class ActorNameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        (self.data / "Actors.json").write_text(json.dumps([
            None,
            {"id": 1, "name": "ユー"},
            {"id": 2, "name": "ミナ"},
        ], ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_marks_actor_name_and_runtime_name_without_hard_coding_game_text(self) -> None:
        locations = {
            "ユー": [{"file": "Actors.json", "kind": "db", "id": 1, "field": "name"}],
            r"\N[1]君、\N[2]に伝えて": [{"file": "Map001.json", "kind": "message"}],
            "普通の文章": [{"file": "Map001.json", "kind": "message"}],
        }
        contexts = {source: {} for source in locations}

        actor_names.enrich_contexts(self.data, locations, contexts)

        self.assertTrue(contexts["ユー"]["actor_name"])
        self.assertEqual(
            contexts[r"\N[1]君、\N[2]に伝えて"]["runtime_actor_names"],
            [{"control": r"\N[1]", "source_name": "ユー"},
             {"control": r"\N[2]", "source_name": "ミナ"}],
        )
        self.assertNotIn("actor_name", contexts["普通の文章"])

    def test_reopens_unprotected_pronoun_as_actor_name_but_preserves_protected_choice(self) -> None:
        locations = {"ユー": [{"file": "Actors.json", "kind": "db", "id": 1, "field": "name"}]}
        items = {"ユー": "你"}

        self.assertEqual(actor_names.reopen_ambiguous_actor_names(items, locations), {"ユー"})
        self.assertEqual(items["ユー"], "")
        items["ユー"] = "你"
        self.assertEqual(actor_names.reopen_ambiguous_actor_names(items, locations, protected={"ユー"}), set())
        self.assertEqual(items["ユー"], "你")

    def test_does_not_reopen_regular_dialogue_or_non_pronoun_name(self) -> None:
        locations = {
            "彼": [{"file": "Map001.json", "kind": "message"}],
            "ミナ": [{"file": "Actors.json", "kind": "db", "id": 2, "field": "name"}],
        }
        items = {"彼": "他", "ミナ": "美奈"}

        self.assertEqual(actor_names.reopen_ambiguous_actor_names(items, locations), set())
        self.assertEqual(items, {"彼": "他", "ミナ": "美奈"})

    def test_model_context_explains_actor_names_and_runtime_controls(self) -> None:
        prompt = local_qwen.translation_context_text([{
            "actor_name": True,
            "runtime_actor_names": [{"control": r"\N[1]", "source_name": "ユー"}],
        }])
        self.assertIn("不可译成‘你、我、他、她’", prompt)
        self.assertIn("相邻敬称译成自然中文称呼", prompt)
        self.assertIn(r"\N[1]", prompt)

    def test_flags_ambiguous_joins_without_discarding_the_previous_translation(self) -> None:
        items = {
            r"\N[1]君だ": r"\N[1]君来了",
            r"\N[1]、あなたは": r"\N[1]你要去吗",
            r"\N[1]は彼が手伝うと言った": r"\N[1]他说愿意帮忙",
            r"\N[1]、あなたも": r"\N[1]，你也来",
            r"\N[1]は彼も": r"\N[1]他也会来",
        }
        flagged = actor_names.review_cached_actor_texts(items)
        self.assertEqual(flagged, {r"\N[1]は彼が手伝うと言った"})
        self.assertEqual(items[r"\N[1]は彼が手伝うと言った"], r"\N[1]他说愿意帮忙")
        self.assertEqual(items[r"\N[1]君だ"], r"\N[1]来了")
        self.assertEqual(items[r"\N[1]、あなたは"], r"\N[1]，你要去吗")
        self.assertEqual(items[r"\N[1]、あなたも"], r"\N[1]，你也来")
        self.assertEqual(items[r"\N[1]は彼も"], r"\N[1]他也会来")
        self.assertEqual(translate_direct._quality_reason(r"\N[1]君だ", r"\N[1]君来了", actor_runtime=True), "actor_name")
        self.assertIsNone(translate_direct._quality_reason(r"\N[1]、あなたも", r"\N[1]，你也来"))

    def test_repairs_only_source_evidenced_honorific_or_vocative(self) -> None:
        items = {
            r"\N[2]くんに協力してもらう": r"请\N[2]君帮忙",
            r"\N[1]、あなたは": r"\N[1]你要去吗",
            r"\N[1]は彼が手伝う": r"\N[1]他说愿意帮忙",
        }
        self.assertEqual(actor_names.review_cached_actor_texts(items), {r"\N[1]は彼が手伝う"})
        self.assertEqual(items[r"\N[2]くんに協力してもらう"], r"请\N[2]帮忙")
        self.assertEqual(items[r"\N[1]、あなたは"], r"\N[1]，你要去吗")

    def test_repair_does_not_apply_one_actor_evidence_to_another_actor(self) -> None:
        source = r"\N[1]くん、\N[2]は来る？"
        value = r"\N[1]君，\N[2]你会来吗？"
        self.assertEqual(actor_names.repair_runtime_actor_text(source, value), r"\N[1]，\N[2]你会来吗？")
        self.assertIsNone(actor_names.repair_runtime_actor_text(r"哥哥叫\N[2]君子", r"哥哥叫\N[2]君子"))
        self.assertIsNone(actor_names.repair_runtime_actor_text(r"\N[1]は彼も", r"\N[1]他也会来"))

    def test_only_local_actor_name_context_rejects_a_new_bare_pronoun(self) -> None:
        self.assertEqual(translate_direct._quality_reason("ユー", "你", actor_name=True), "actor_name")
        self.assertIsNone(translate_direct._quality_reason("ユー", "你"))

    def test_match_each_occurrence_and_keep_ordinary_words(self) -> None:
        repair = actor_names.repair_runtime_actor_text
        self.assertEqual(repair(r"\N[7]、今日も\N[7]を待つ", r"\N[7]你看，今天我还在等\N[7]"),
                         r"\N[7]，你看，今天我还在等\N[7]")
        self.assertIsNone(repair(r"\N[7]さんの友人", r"\N[7]君子的朋友"))
        self.assertIsNone(repair(r"\N[7]さんから\N[5]へ", r"\N[5]君交给\N[7]"))
        self.assertFalse(actor_names.runtime_actor_text_problem(r"\N[7]君子", r"\N[7]君子"))
        self.assertFalse(actor_names.runtime_actor_text_problem(r"\N[7]他の", r"\N[7]他们来了"))
        self.assertFalse(actor_names.runtime_actor_text_problem(r"\N[7]さんの物語", r"\N[7]他们的故事"))

    def test_repeated_pronoun_in_reported_speech_or_subject(self) -> None:
        repair = actor_names.repair_runtime_actor_text
        self.assertEqual(repair(r"\N[8]やめるって！", r"\N[8]她说不干了！"), r"\N[8]说不干了！")
        self.assertIsNone(repair(r"\N[8]は彼が行くって！", r"\N[8]他说有人去！"))
        self.assertEqual(repair(r"\N[3]が戻った。", r"是\N[3]你回来了。"), r"是\N[3]回来了。")
        self.assertEqual(repair(r"\N[3]、ずっと\N[3]を待った。", r"\N[3]，一直在等\N[3]你啊。"), r"\N[3]，一直在等\N[3]啊。")
        self.assertIsNone(repair(r"\N[3]があなたを待った。", r"\N[3]你等着吧。"))

    def test_honorific_requires_corresponding_evidence(self) -> None:
        self.assertIsNone(actor_names.repair_runtime_actor_text(r"\N[1]くんが来た", r"\N[1]さん到了"))
        data = {r"\N[1]くん、\N[1]は？": r"\N[1]君，\N[1]他说呢？"}
        self.assertEqual(actor_names.review_cached_actor_texts(data), set(data))


if __name__ == "__main__":
    unittest.main()
