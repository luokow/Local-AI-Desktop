"""RPG Maker position-specific player corrections, with literal counterexamples."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rm_text_review
import rm_embed
from player_address import annotate_title_conflicts, identity
from test_character_memory import put, scene


class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, HANHUA_GLOSSARY=""))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src, self.dest, self.work = [root / n for n in ("original", "copy", "project")]
        self.events = [None]
        self.mapping = {}
        for n, (who, jp, zh) in enumerate([
            ("エリス", "ご主人様、お帰り。", "主人，您回来了。"),
            ("エリス", "ご主人様、お早う。", "主人，早上好。"),
            ("メイ", "ご主人様、お帰り。", "主人，您回来了。"),
            ("エリス", "宿の主人に聞く。", "问旅馆的主人。"),
            ("エリス", "ご主人様の手紙だ。", "这是主人的信。"),
            ("", "ご主人様、ここへ。", "主人，到这里来。"),
            ("エリス", "ご主人様、こちら。", "主人，这边。"),
        ], 1):
            self.events.append(scene(n, who, jp))
            self.mapping[jp] = zh
        for folder in (self.src, self.dest):
            put(folder / "data/System.json", {"gameTitle": "Test"})
            put(folder / "data/Actors.json", [None, {"id": 1, "name": "エリス"}])
            put(folder / "data/Map001.json", {"events": self.events})
        items, loc = rm_embed.extract_game(self.src / "data")
        put(self.work / "ManualTransFile.json", {k: self.mapping.get(k, "") for k in items})
        put(self.work / "locations.json", {"locations": loc})
        self.game = self.open()

    def open(self):
        return rm_text_review.TextReview(self.src, self.dest, self.work)

    def add_addressee_clue(self, *pairs):
        """Give selected turns an independently authored preceding speaker."""
        for index, other in pairs:
            previous = scene(index, other, "起きたか？")["pages"][0]["list"][:-1]
            self.events[index]["pages"][0]["list"][:0] = previous
        put(self.src / "data/Map001.json", {"events": self.events})
        _, loc = rm_embed.extract_game(self.src / "data")
        put(self.work / "locations.json", {"locations": loc})

    def lines(self, game):
        return {int(r["location"]["owner"].split(":")[1]): r for r in game.rows() if r["kind"]=="message" and r["source"] != "起きたか？"}

    def test_unidentified_addressee_is_an_unchecked_candidate_not_a_memory_rule(self):
        g = self.game
        rows = self.lines(g)
        g.protect_here(rows[7]["id"])
        self.assertTrue(hasattr(g, "player_preview"), "正文复核尚无按说话人和称呼预览的入口")
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        self.assertEqual(set(plan["edits"]), {rows[i]["id"] for i in (1, 2)})
        self.assertFalse(plan["can_link"])
        self.assertIn("未能从现有对白确认", plan["evidence"][rows[1]["id"]]["text"])
        self.assertEqual(plan["evidence"][rows[2]["id"]]["text"], plan["evidence"][rows[1]["id"]]["text"])
        self.assertEqual(self.lines(self.open())[1]["translation"], "主人，您回来了。")
        g.player_confirm(plan, [rows[1]["id"]])
        game = self.open()
        game.apply()
        self.assertEqual([self.lines(game)[i]["translation"] for i in range(1,8)],
            ["少爷，您回来了。","主人，早上好。","主人，您回来了。","问旅馆的主人。","这是主人的信。","主人，到这里来。","主人，这边。"])
        game.player_undo()
        self.assertEqual(self.lines(self.open())[1]["translation"], "主人，您回来了。")
        self.assertTrue(self.lines(self.open())[7]["pinned"])

    def test_dynamic_actor_name_vocative_is_a_game_scoped_addressee_clue(self):
        for index in (1, 2):
            event = self.events[index]["pages"][0]["list"]
            event[0]["parameters"][4] = "警察官"
            event[-2]["parameters"] = [r"「\N[2]さん。…」"]
        put(self.src / "data/Map001.json", {"events": self.events})
        _, loc = rm_embed.extract_game(self.src / "data")
        put(self.work / "locations.json", {"locations": loc})
        g = self.open()
        rows = self.lines(g)
        g.translations[rows[1]["source"]] = r"「\N[2]先生。…」"
        plan = g.player_preview(rows[1]["id"], "把先生改成阁下", r"\N[2]さん")
        self.assertTrue(plan["can_link"])
        self.assertEqual(set(plan["edits"]), {rows[i]["id"] for i in (1, 2)})
        self.assertIn(r"\N[2]", plan["evidence"][rows[1]["id"]]["text"])
        self.assertEqual(plan["edits"][rows[1]["id"]], r"「\N[2]阁下。…」")

    def test_placeholder_speaker_cannot_be_linked_or_remembered(self):
        for index in (1, 2):
            self.events[index]["pages"][0]["list"][0]["parameters"][4] = "？？？"
        put(self.src / "data/Map001.json", {"events": self.events})
        _, loc = rm_embed.extract_game(self.src / "data")
        put(self.work / "locations.json", {"locations": loc})
        g = self.open()
        rows = self.lines(g)
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        self.assertFalse(plan["can_link"])
        self.assertFalse(plan["manual_target"])
        self.assertNotIn(rows[2]["id"], plan["edits"])
        with self.assertRaises(ValueError):
            g.player_confirm(plan, [rows[1]["id"], rows[2]["id"]], remember=True,
                             same_target=True)

    def test_dynamic_title_conflicts_warn_only_direct_unprotected_same_actor(self):
        def row(key, source, translation, **extra):
            result = dict(id=key, kind="message", source=source, translation=translation,
                          warnings=[], status="ok", locked=False, global_locked=False,
                          pinned=False)
            result.update(extra)
            return result
        rows = [
            row("female", r"【？？？】「\N[2]さん！」", r"【？？？】「\N[2]小姐！」"),
            row("male", r"【警察官】「\N[2]さん。…」", r"【警察官】「\N[2]先生。…」"),
            row("other", r"【警察官】「\N[3]さん！」", r"【警察官】「\N[3]小姐！」"),
            row("mention", r"【警察官】\N[2]さんに聞く。", r"【警察官】问\N[2]小姐。"),
            row("kept", r"【警察官】「\N[2]さん！」", r"【警察官】「\N[2]女士！」", pinned=True),
            row("multiple", r"【警察官】\N[2]さんと\N[2]さん。", r"【警察官】\N[2]先生和\N[2]小姐。"),
        ]
        before = [(r["source"], r["translation"]) for r in rows]
        annotate_title_conflicts(rows)
        self.assertEqual(before, [(r["source"], r["translation"]) for r in rows])
        for key in ("female", "male"):
            item = next(r for r in rows if r["id"] == key)
            self.assertIn("角色称呼冲突待核", item["warnings"])
            self.assertEqual(item["status"], "needs_review")
        for key in ("other", "mention", "kept", "multiple"):
            self.assertNotIn("角色称呼冲突待核", next(r for r in rows if r["id"] == key)["warnings"])

    def test_player_confirmed_unknown_object_becomes_hint_only_memory(self):
        g = self.game
        rows = self.lines(g)
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        self.assertTrue(plan["manual_target"])
        with self.assertRaises(ValueError):
            g.player_confirm(plan, [rows[1]["id"], rows[2]["id"]], remember=True)
        g.player_confirm(plan, [rows[1]["id"], rows[2]["id"]], remember=True,
                         same_target=True)
        reopened = self.open()
        future = self.lines(reopened)[7]
        self.assertEqual(future["translation"], "主人，这边。")
        self.assertEqual(future["address_hint"]["new"], "少爷")
        self.assertEqual(future["address_hint"]["target"], "unknown")
        self.assertIn("称呼对象未知，待确认", future["warnings"])

    def test_legacy_relation_record_upgrades_to_a_safe_unknown_hint(self):
        g = self.game
        rows = self.lines(g)
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        g.player_confirm(plan, [rows[1]["id"], rows[2]["id"]], remember=True,
                         same_target=True)
        old = g.state["overrides"][rows[1]["id"]]["address"]
        old.pop("target")
        old["who"] = identity(rows[1])
        g.save()
        hint = self.lines(self.open())[7]["address_hint"]
        self.assertTrue(hint["legacy"])
        self.assertEqual(hint["target"], "unknown")

    def test_other_addressee_same_speaker_different_scene(self):
        self.add_addressee_clue((1, "カイ"), (2, "ケン"), (7, "カイ"))
        g = self.open()
        rows = self.lines(g)
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        self.assertEqual(set(plan["edits"]), {rows[i]["id"] for i in (1,7)})
        self.assertIn("前一句由 カイ 发言", plan["evidence"][rows[1]["id"]]["text"])
        self.assertIn("前一句由 ケン 发言", plan["evidence"][rows[2]["id"]]["text"])
        self.assertEqual(plan["skipped"][rows[2]["id"]], "称呼对象线索不同，需确认")
        g.player_confirm(plan, [rows[1]["id"]], remember=True)
        after = self.lines(self.open())
        self.assertNotIn("address_hint", after[2])
        self.assertEqual(after[7]["address_hint"]["new"],"少爷")

    def test_unknown_anchor_does_not_offer_a_candidate_with_a_known_other_object(self):
        self.add_addressee_clue((2, "ケン"))
        g = self.open()
        rows = self.lines(g)
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        self.assertNotIn(rows[2]["id"], plan["edits"])
        self.assertEqual(plan["skipped"][rows[2]["id"]], "称呼对象线索不同，需确认")

    def test_different_known_addressees_can_keep_different_preferences(self):
        self.add_addressee_clue((1, "カイ"), (2, "ケン"))
        g = self.open()
        rows = self.lines(g)
        first = g.player_preview(rows[1]["id"], "把主人改成少爷")
        g.player_confirm(first, [rows[1]["id"]], remember=True)
        second = g.player_preview(rows[2]["id"], "把主人改成老板")
        self.assertTrue(second["can_link"])
        g.player_confirm(second, [rows[2]["id"]], remember=True)

    def test_only_this_stale_preview_and_undo_guard(self):
        g=self.game
        rows=self.lines(g)
        plan=g.player_preview(rows[1]["id"], "只改这里，把主人改成少爷")
        self.assertFalse(plan["can_link"])
        self.assertEqual(list(plan["edits"]),[rows[1]["id"]])
        with self.assertRaises(ValueError):
            g.player_confirm(plan,[rows[1]["id"]],remember=True)
        g.player_confirm(plan,[rows[1]["id"]])
        with self.assertRaises(ValueError):
            g.player_confirm(plan,[rows[1]["id"]])
        g.set_translation(rows[1]["source"], "少主，您回来了。",scope="location")
        with self.assertRaises(ValueError):
            g.player_undo()
        self.assertEqual(self.lines(self.open())[1]["translation"],"少主，您回来了。")

    def test_mentioned_target_and_conflicting_glossary(self):
        g=self.game
        rows=self.lines(g)
        with patch.dict(os.environ,HANHUA_GLOSSARY="ご主人様->家主"):
            with self.assertRaises(ValueError):
                g.player_preview(rows[1]["id"],"把主人改成少爷")
        with self.assertRaises(ValueError):
            g.player_preview(rows[5]["id"],"把主人改成少爷")
        plan=g.player_preview(rows[5]["id"],"只改这句，把主人改成少爷")
        self.assertFalse(plan["can_link"])
        self.assertEqual(list(plan["edits"]),[rows[5]["id"]])

    def test_future_untranslated_line_is_a_hint_only(self):
        self.add_addressee_clue((1, "カイ"), (2, "カイ"))
        game = self.open()
        rows = self.lines(game)
        plan = game.player_preview(rows[1]["id"], "把主人改成少爷")
        game.player_confirm(plan, [rows[1]["id"]], remember=True)
        reopened = self.open()
        reopened.translations[rows[2]["source"]] = ""
        current = self.lines(reopened)
        self.assertEqual(current[2]["translation"], "")
        self.assertEqual(current[2]["address_hint"]["new"], "少爷")
        self.assertNotIn("address_hint", current[3])
        self.assertNotIn("address_hint", current[5])
        self.assertNotIn("address_hint", current[6])

    def test_title_must_not_change_longer_words(self):
        g = self.game
        rows = self.lines(g)
        g.translations[rows[2]["source"]] = "女主人，早上好。"
        plan = g.player_preview(rows[1]["id"], "把主人改成少爷")
        self.assertNotIn(rows[2]["id"], plan["edits"])
        with self.assertRaises(ValueError):
            g.player_preview(rows[2]["id"], "只改这句，把主人改成少爷")

    def test_dont_undo_over_a_new_global_decision(self):
        self.add_addressee_clue((1, "カイ"))
        g = self.open()
        row = self.lines(g)[1]
        plan = g.player_preview(row["id"], "把主人改成少爷")
        g.player_confirm(plan, [row["id"]], remember=True)
        g.set_translation(row["source"], "少主，您回来了。", scope="all")
        with self.assertRaises(ValueError):
            g.player_undo()
        self.assertEqual(self.lines(self.open())[1]["translation"], "少爷，您回来了。")

    def test_refining_a_sentence_keeps_the_same_title(self):
        self.add_addressee_clue((1, "カイ"), (2, "カイ"))
        g = self.open()
        row = self.lines(g)[1]
        plan = g.player_preview(row["id"], "把主人改成少爷")
        g.player_confirm(plan, [row["id"]], remember=True)
        g.set_translation(row["source"], "少爷，您回来了！", scope="location")
        self.assertEqual(self.lines(self.open())[2]["address_hint"]["new"],"少爷")
        with self.assertRaises(ValueError):
            g.player_undo()
        g.set_translation(row["source"], "少主，您回来了！", scope="location")
        self.assertNotIn("address_hint", self.lines(self.open())[2])

