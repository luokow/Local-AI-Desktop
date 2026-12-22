import unittest

import position_translation
import rm_scene_choice as scene


def choice(source, *, after, index=9, translation=None, **state):
    location = {
        "file": "Map003.json", "kind": "choice", "owner": "event:7:page:1",
        "index": index, "choice": after.index(source), "after": after,
    }
    return {"source": source, "translation": translation, "kind": "choice",
            "location": location, **state}


class DeferredChoiceTests(unittest.TestCase):
    def test_single_unambiguous_positive_action_and_valid_base_required(self):
        defer = "今回はやめておきます"
        for source, target, base in [("薬を買う", "不购买", "先不聊了"), ("戦って休む", "战斗并休息", "再说"),
                                     ("休む", "休息", ""), ("戦う", "战斗", r"\V[1]再说")]:
            labels=[source,defer]
            updates,_=scene.review({source:target,defer:base}, {defer:[choice(defer,after=labels)]}, {defer})
            self.assertFalse(updates)
        labels=["休む",defer]
        updates,_=scene.review({"休む":"休息",defer:"先不买了"}, {defer:[choice(defer,after=labels)]}, {defer})
        self.assertEqual(["暂不休息"], [v["translation"] for v in updates.values()])

    def test_deferred_action_uses_only_its_same_choice_list(self):
        labels = ["闘いを挑む", "今は止めておく"]
        deferred = choice(labels[1], after=labels)
        items = {labels[0]: "挑战战斗", labels[1]: "现在先不说了"}

        decisions, warnings = scene.review(items, {labels[1]: [deferred]}, set(items))

        key = position_translation.game_key(labels[1], deferred["location"])
        self.assertEqual(decisions[key], {
            "origin": "rm_scene_deferred_action", "base": "现在先不说了", "translation": "暂不挑战",
        })
        self.assertFalse(warnings)
        changes, warnings = scene.review(items, {labels[1]: [deferred]}, set())
        self.assertFalse(changes)
        self.assertIn(key, warnings)

    def test_different_action_at_another_location_gets_its_own_contextual_value(self):
        first = ["闘いを挑む", "今はやめておく"]
        second = ["勝負を挑む", "今はやめておく"]
        a = choice(first[1], after=first, index=9)
        b = choice(second[1], after=second, index=42)
        items = {first[0]: "挑战战斗", second[0]: "发起挑战", first[1]: "现在先不说了"}

        decisions, _ = scene.review(items, {first[1]: [a, b]}, set(items))

        self.assertEqual({v["translation"] for v in decisions.values()}, {"暂不挑战"})
        self.assertEqual(items[first[1]], "现在先不说了")

    def test_existing_deferment_that_names_the_same_action_is_preserved(self):
        labels = ["闘いを挑む", "今はやめておく"]
        row = choice(labels[1], after=labels)
        items = {labels[0]: "挑战战斗", labels[1]: "现在先不打"}

        decisions, warnings = scene.review(items, {labels[1]: [row]}, set(items))

        self.assertFalse(decisions)
        self.assertFalse(warnings)

    def test_ordinary_and_ambiguous_or_protected_choices_are_not_changed(self):
        labels = ["話す", "今は止めておく", "帰る"]
        ambiguous = choice(labels[1], after=labels)
        ordinary = choice("いいえ", after=["はい", "いいえ"], index=20)
        protected = choice("今はやめておく", after=["買う", "今はやめておく"], index=30, locked=True)
        items = {"話す": "交谈", labels[1]: "现在先不说了", "帰る": "回去", "はい": "是", "いいえ": "否", "買う": "购买", "今はやめておく": "现在先不买"}

        decisions, warnings = scene.review(items, {labels[1]: [ambiguous], "いいえ": [ordinary], "今はやめておく": [protected]}, set(items))

        self.assertFalse(decisions)
        key = position_translation.game_key(labels[1], ambiguous["location"])
        self.assertIn(key, warnings)
        self.assertNotIn(position_translation.game_key("今はやめておく", protected["location"]), warnings)

    def test_missing_or_long_action_is_warned_and_not_written(self):
        labels = ["戦う", "今は止めておく"]
        row = choice(labels[1], after=labels)
        items = {labels[0]: "我觉得现在最好先去找村长商量一下再决定。", labels[1]: "现在先不说了"}

        decisions, warnings = scene.review(items, {labels[1]: [row]}, set(items))

        self.assertFalse(decisions)
        self.assertIn(position_translation.game_key(labels[1], row["location"]), warnings)

    def test_negated_sibling_action_is_never_reused(self):
        labels = ["戦わない", "今は止めておく"]
        row = choice(labels[1], after=labels)
        items = {labels[0]: "不战斗", labels[1]: "现在先不说了"}

        decisions, warnings = scene.review(items, {labels[1]: [row]}, set(items))

        self.assertFalse(decisions)
        self.assertIn(position_translation.game_key(labels[1], row["location"]), warnings)


if __name__ == "__main__":
    unittest.main()
