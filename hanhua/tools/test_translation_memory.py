"""End-to-end tests at the same review boundary used by the desktop UI."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import context_terms
import rm_embed
import rm_text_review
from test_story_review import Fixture, cmd, speech


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), "utf8")


def command(code, *params, indent=0):
    return {"code": code, "indent": indent, "parameters": list(params)}


def conversation(name, lines, branch=None):
    result = []
    for text in lines:
        result += [command(101, "", 0, 0, 2, name), command(401, text)]
    if branch is not None:
        result += [command(102, ["はい", "いいえ"], 1, 0, 2, 0), command(402, 0, "はい"),
                   *branch, command(0, indent=1), command(402, 1, "いいえ"),
                   command(0, indent=1), command(404)]
    return result


class MemoryTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.events = [None]
        for name, text, branch in [
            ("ミナ", "お帰りなさい。", [command(352, indent=1)]),
            ("ミナ", "お帰りなさい。", [command(351, indent=1)]),
            ("アヤ", "お帰りなさい。", [command(355, "unknown();", indent=1)]),
            ("ミナ", "お帰りなさい。", [command(352, indent=1)]),
            ("ミナ", "お帰りなさい！", None),
        ]:
            self.events.append({"id": len(self.events), "pages": [{"list": conversation(name, [text], branch)}]})
        self.src = self.folder / "original"
        self.dest = self.folder / "translated"
        self.work = self.folder / "work"
        for folder in [self.src, self.dest]:
            (folder / "data").mkdir(parents=True)
            put(folder / "data/Map004.json", {"events": self.events})
            put(folder / "data/System.json", {"gameTitle": "第一部"})
        self.work.mkdir()
        items, locations = rm_embed.extract_game(self.src / "data")
        items.update({"はい": "是", "いいえ": "否", "お帰りなさい。": "欢迎回家。", "お帰りなさい！": "欢迎回来！"})
        put(self.work / "ManualTransFile.json", items)
        put(self.work / "locations.json", {"locations": locations})
        self.state = self.reopen()

    def reopen(self):
        return rm_text_review.load(self.src, self.dest, self.work)

    def rows(self, source):
        return [r for r in self.state.rows() if r["source"] == source]

    def test_reuse_is_scoped_annotated_and_reversible_even_after_reopen(self):
        text = "お帰りなさい。"
        self.state.set_translation(text, "少爷，您回来啦。", scope="location", location=0, note="女仆称呼")
        self.state.set_translation(text, "欢迎回来。", scope="location", location=3)
        first, yes, other, locked = self.rows(text)
        preview = {r["id"]: r for r in self.state.similar(first["id"])}
        self.assertTrue(preview[yes["id"]]["eligible"])
        self.assertFalse(preview[other["id"]]["eligible"])
        self.assertFalse(preview[locked["id"]]["eligible"])
        with self.assertRaises(ValueError):
            self.state.adopt_similar(first["id"], [yes["id"], other["id"]])
        self.assertEqual(self.rows(text)[1]["translation"], "欢迎回家。")
        self.state.adopt_similar(first["id"], [yes["id"]])
        self.state = self.reopen()
        self.assertEqual([r["translation"] for r in self.rows(text)], [
            "少爷，您回来啦。", "少爷，您回来啦。", "欢迎回家。", "欢迎回来。"])
        self.assertEqual(self.state.undo_batch(), 1)
        self.assertEqual(self.rows(text)[1]["translation"], "欢迎回家。")
        self.assertEqual(self.rows(text)[0]["note"], "女仆称呼")

    def test_different_choice_actions_and_unknown_actions_are_not_interchangeable(self):
        self.state.set_translation("はい", "打开存档", scope="location")
        first, other, unknown, same = self.rows("はい")
        self.assertEqual([r["action"] for r in [first, other, unknown, same]], ["打开存档", "打开菜单", "", "打开存档"])
        alternatives = {r["id"]: r for r in self.state.similar(first["id"])}
        self.assertFalse(alternatives[other["id"]]["eligible"])
        self.assertFalse(alternatives[unknown["id"]]["eligible"])
        self.assertTrue(alternatives[same["id"]]["eligible"])
        self.assertFalse(any(r["action"] for r in self.rows("いいえ")))
        self.assertIn("操作不符", self.state.checks(other, "打开存档"))
        self.assertEqual(self.state.checks(other, "是"), [])

    def test_keep_one_and_reopen_do_not_pollute_memory_or_other_positions(self):
        self.state.keep_here("はい", location=0)
        self.state = self.reopen()
        self.assertEqual([r["translation"] for r in self.rows("はい")], ["はい", "是", "是", "是"])
        self.assertFalse(self.state.memory_records())
        self.state.apply()
        events = json.loads((self.dest / "data/Map004.json").read_text("utf8"))["events"]
        self.assertEqual([e["pages"][0]["list"][2]["parameters"][0][0] for e in events[1:4]], ["はい", "是", "是"])
        self.assertEqual(json.loads((self.src / "data/Map004.json").read_text("utf8"))["events"], self.events)
        self.state.revert("はい", scope="location")
        self.assertEqual(self.rows("はい")[0]["translation"], "是")

    def test_recall_only_current_confirmations_with_safe_fallback_and_revocation(self):
        source = "お帰りなさい。"
        self.state.set_translation(source, "欢迎回家，少爷。", scope="location", note="女仆称呼")
        self.state = self.reopen()
        first, target, *_ = self.rows(source)
        with patch.dict(os.environ, {"LOCALAI_MEMOS_HOME": str(self.folder / "missing")}):
            result = self.state.recall(target["id"])
            self.assertEqual(result["engine"], "local")
            self.assertEqual([x["note"] for x in result["hits"]], ["女仆称呼"])
            self.assertEqual(self.rows(source)[1]["translation"], "欢迎回家。")
            self.state.forget_example(first["id"])
            self.assertEqual(self.rows(source)[0]["translation"], "欢迎回家，少爷。")
            self.assertFalse(self.reopen().recall(target["id"])["hits"])

    def test_no_lost_edits_between_windows_or_undo_of_newer_manual_decision(self):
        previous = self.reopen()
        self.state.set_translation("はい", "打开存档", scope="location")
        with self.assertRaises(ValueError):
            previous.set_translation("はい", "别的内容", scope="location")
        anchor, _, _, same = self.rows("はい")
        self.state.adopt_similar(anchor["id"], [same["id"]])
        self.state.set_translation("はい", "读档前先保存", scope="location", location=3)
        with self.assertRaises(ValueError):
            self.state.undo_batch()
        self.assertEqual(self.rows("はい")[3]["translation"], "读档前先保存")

    def test_suspect_facts_are_advisory(self):
        import translation_memory as tm
        self.assertIn("数字变化", tm.warnings("MPを20消費", "消耗 2 MP"))
        self.assertIn("疑似漏否定", tm.warnings("使用できません。", "可以使用。"))
        self.assertNotIn("疑似漏否定", tm.warnings("駅まで歩かなくてはならない。","必须走到车站。"))
        self.assertNotIn("疑似漏否定", tm.warnings("入口を探さないといけない。","得去找入口。"))
        self.assertIn("疑似漏否定", tm.warnings("扉を開けてはいけない。","必须打开门。"))
        self.assertIn("疑似漏否定", tm.warnings("行かなければならない。彼は来ませんでした。","必须去。他来了。"))
        self.assertFalse(tm.warnings("使用できません。", "无法使用。"))
        self.assertFalse(tm.warnings("３回", "3次"))
        self.assertIn("残留假名", tm.warnings("先に行こう", "先に走"))

    def test_equivalent_use_counts_are_not_changed_quantities(self):
        import translation_memory as tm
        for old, new in (("２回まで重ねがけできる。", "最多可以叠加两次。"), ("3回、MPを20消費", "三次，消耗20点MP"),
                         ("2回攻撃", "攻击二次"), ("２回使える","可使用 2 次"),
                         ("１ターンの間、味方を守る。","保护同伴一回合。"), ("４本の爪","四根爪子"),
                         ("２回攻撃、３ターン", "三回合，攻击两次")):
            self.assertNotIn("数字变化",tm.warnings(old,new))
        for old, new in (("3回まで", "最多两次"), ("2回", "十二次"), ("2回、MP20", "两次，MP21"),
                         ("2回", "两人"), ("2回", "攻击一次"), ("2個", "两次"), ("2回", "两次，另一次"),
                         ("1ターン", "一次"), ("4本", "五根"), ("2回攻撃、3ターン", "两回合，攻击三次")):
            self.assertIn("数字变化",tm.warnings(old,new))

    def test_level_gains_match_only_the_same_quantity_and_direction(self):
        import translation_memory as tm
        for old, new in (("「全員のレベルを1上げるよ！","「全员提升一级吧！"),
                         ("レベルを２上げる。MP20消費。","等级提高两级。消耗20点MP。"),
                         ("レベルを3上げる、2回","升三级，两次")):
            self.assertNotIn("数字变化",tm.warnings(old,new))
        old = "レベルを1上げる。MP20消費。"
        for bad in ("降低一级，消耗20点MP","提升十一级，消耗20点MP","提升一级，消耗2点MP",
                    "提升一级，另升一级，消耗20点MP","提升两级，消耗20点MP","提升一次，消耗20点MP"):
            self.assertIn("数字变化",tm.warnings(old,bad))
        for bad in ("レベルを1下げる","レベルを11上げる","レベルを1.5上げる","MPを1上げる"):
            self.assertIn("数字变化",tm.warnings(bad,"提升一级"))

    def _transfers(self):
        events = [None]
        for i, (choice, target) in enumerate([(0, 6), (1, 6), (0, 4), (0, 6)], start=1):
            options = ["戻る", "ここで待つ"][::1 if choice == 0 else -1]
            steps = conversation("駅員", ["駅に戻りますか？"])
            steps.append(command(102, options, 1, 0, 2, 0))
            for j, label in enumerate(options):
                steps.append(command(402, j, label))
                if j == choice:
                    steps.append(command(201, 0, target, 4, 9, 2, 0, indent=1))
                steps.append(command(0, indent=1))
            steps.append(command(404))
            events.append({"id": i, "pages": [{"list": steps}]})
        for folder in (self.src,self.dest):
            put(folder/"data/Map004.json",{"events":events})
        items, loc = rm_embed.extract_game(self.src/"data")
        items["戻る"] = "返回"
        put(self.work/"ManualTransFile.json",items)
        put(self.work/"locations.json",{"locations":loc})
        self.state = self.reopen()
        self.state.refresh_destination_baseline()
        self.state.set_translation("戻る","回车站",scope="location")
        return events

    def test_transfer_matches_destination_despite_reordered_choices(self):
        self._transfers()
        first, same, other, pinned = self.rows("戻る")
        self.state.protect_here(pinned["id"])
        candidates = {r["id"]:r for r in self.state.similar(first["id"])}
        self.assertTrue(candidates[same["id"]]["eligible"])
        self.assertFalse(candidates[other["id"]]["eligible"])
        self.assertFalse(candidates[pinned["id"]]["eligible"])
        self.assertEqual(self.rows("戻る")[3]["translation"], "返回")
        self.assertEqual(len(self.state.memory_records()), 1)
        self.state.adopt_similar(first["id"], [same["id"]])
        self.state.apply()
        expected = ["回车站","回车站","返回","返回"]
        self.assertEqual([r["translation"] for r in self.reopen().rows() if r["source"]=="戻る"],expected)

    def test_changed_destination_or_question_drops_old_override_even_with_cached_locations(self):
        events = self._transfers()
        commands = events[1]["pages"][0]["list"]
        for cmd, index, value in [(commands[4], 1, 12), (commands[1], 0, "バスに戻りますか？")]:
            previous = cmd["parameters"][index]
            cmd["parameters"][index] = value
            put(self.src/"data/Map004.json", {"events":events})
            with self.assertRaises(ValueError): self.state.apply()
            fresh = self.reopen()
            self.assertFalse(fresh.memory_records())
            self.assertTrue(fresh.state.get("unmatched"))
            cmd["parameters"][index] = previous


class DialogueMemoryTests(Fixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, LOCALAI_MEMOS_HOME=str(self.work / "no-retriever")))

    def check_reuse(self, different, confirmed, same, *, legacy=False):
        text, old, new = "いいです。", "行。", "不用了。"
        state = self.game([different, confirmed, same], {text: old})
        original = (state.source_data / "Map001.json").read_bytes()
        path = self.work / "locations.json"
        if legacy:
            records = json.loads(path.read_text("utf8"))
            for loc in records["locations"][text]:
                loc.pop("face", None)
            put(path, records)
            state = rm_text_review.load(self.src, self.dest, self.work)
        locations = path.read_bytes()
        state.set_translation(text, new, scope="location", location=1)
        state.apply()
        state = rm_text_review.load(self.src, self.dest, self.work)
        other, anchor, valid = [r for r in state.rows() if r["source"] == text]
        self.assertEqual([other["translation"], anchor["translation"], valid["translation"]], [old, new, old])
        before = state.review_path.read_bytes()
        hit, = state.recall(other["id"])["hits"]
        self.assertFalse(hit["eligible"], hit["reason"])
        with self.assertRaises(ValueError):
            state.check_example_fill(other, hit)
        eligible = [r["id"] for r in state.similar(anchor["id"]) if r["eligible"]]
        self.assertEqual(eligible, [valid["id"]])
        with self.assertRaises(ValueError):
            state.adopt_similar(anchor["id"], [other["id"], valid["id"]])
        self.assertEqual(state.review_path.read_bytes(), before)
        good, = state.recall(valid["id"])["hits"]
        state.check_example_fill(valid, good)
        state.adopt_similar(anchor["id"], [valid["id"]])
        state.apply()
        events = json.loads((state.dest_data / "Map001.json").read_text("utf8"))["events"]
        values = [events[i]["pages"][0]["list"][r["location"]["index"] + 1]["parameters"][0]
                  for i, r in enumerate((other, anchor, valid), 1)]
        self.assertEqual(values, [old, new, new])
        again = rm_text_review.load(self.src, self.dest, self.work)
        self.assertEqual(again.undo_batch(), 1)
        self.assertEqual([r["translation"] for r in again.rows() if r["source"] == text], [old, new, old])
        self.assertEqual((state.source_data / "Map001.json").read_bytes(), original)
        self.assertEqual(path.read_bytes(), locations)

    def test_following_dialogue_is_not_the_choices_array(self):
        line = speech("ユナ", "いいです。")
        accept = line + speech("ユナ", "これをください。")
        decline = line + speech("ユナ", "もう要りません。")
        self.check_reuse(accept, decline, decline)

    def test_unnamed_portraits_are_separate_even_with_the_same_text(self):
        guest = speech("", "いいです。", face="Guest")
        guard = speech("", "いいです。", face="Guard")
        self.check_reuse(guest, guard, guard)

    def test_legacy_missing_portraits_reuse_only_the_matching_original(self):
        child = speech("案内人", "いいです。", face="Child")
        adult = speech("案内人", "いいです。", face="Shop")
        self.check_reuse(child, adult, adult, legacy=True)

    def test_anonymous_line_without_context_remains_a_reference(self):
        text = "いいです。"
        state = self.game([speech("", text)] * 2, {text: "行。"})
        state.set_translation(text, "不用了。", scope="location", location=1)
        other, anchor = [r for r in state.rows() if r["source"] == text]
        hit, = state.recall(other["id"])["hits"]
        self.assertFalse(hit["eligible"], hit["reason"])
        self.assertFalse(state.similar(anchor["id"])[0]["eligible"])
        with self.assertRaises(ValueError):
            state.adopt_similar(anchor["id"], [other["id"]])

    def test_all_the_choices_following_a_message_are_context(self):
        def ask(alternative):
            return [*speech("ユナ", "いいです。"), cmd(102, [["そのまま", alternative], 1, 0, 2, 0]),
                    cmd(402, [0, "そのまま"]), cmd(0, [], 1), cmd(402, [1, alternative]), cmd(0, [], 1), cmd(404)]
        self.check_reuse(ask("町に戻る"), ask("購入をやめる"), ask("購入をやめる"))

    def test_different_questions_by_the_previous_speaker_are_not_the_same_context(self):
        answer = speech("ユナ", "いいです。")
        permit = speech("レン", "もう入ってもいいですか？") + answer
        refuse = speech("レン", "もう少し要りますか？") + answer
        self.check_reuse(permit, refuse, refuse)

    def test_same_answer_inside_a_choice_checks_its_destination_but_ignores_comments(self):
        def branch(destination, comment=()):
            return [cmd(102, [["先へ", "戻る"], -1, 0, 2, 0]), cmd(402, [0, "先へ"]),
                    cmd(201, [0, destination, 1, 2, 2, 0], 1), *comment, *speech("ユナ", "いいです。", 1),
                    cmd(0, [], 1), cmd(402, [1, "戻る"]), cmd(0, [], 1), cmd(404)]
        self.check_reuse(branch(8), branch(12), branch(12, [cmd(108, ["注記"], 1)]))

    def test_examples_respect_applied_terms_and_keep_but_not_plain_machine_suggestions(self):
        text = "いいです。"
        state = self.game([speech("ユナ", text)] * 4, {text: "行。"})
        rules = "\n".join("#@context " + json.dumps(dict(source=text, speaker="ユナ", scene=f"event:{i}:page:0",
                                                         keep=i == 3, target="可以呀。")) for i in (1, 3))
        applied, conflicts = context_terms.decisions(rules, state.locations, {text}, state.translations)
        self.assertEqual((len(applied), conflicts), (2, 0))
        import position_translation
        last = position_translation.game_key(text, state.locations[text][3])
        applied[last] = dict(origin="rm_second", base="行。", translation="可以呀。")
        state.state["initial_context"] = applied
        state.save()
        state.set_translation(text, "不用了。", scope="location", location=1)
        state.apply()
        state = rm_text_review.load(self.src, self.dest, self.work)
        rows = [r for r in state.rows() if r["source"] == text]
        self.assertEqual([r["translation"] for r in rows], ["可以呀。", "不用了。", text, "可以呀。"])
        self.assertEqual(len(state.memory_records()), 1)
        before = state.review_path.read_bytes()
        for row in (rows[0], rows[2]):
            hit, = state.recall(row["id"])["hits"]
            self.assertFalse(hit["eligible"], hit["reason"])
            with self.assertRaises(ValueError):
                state.check_example_fill(row, hit)
            with self.assertRaises(ValueError):
                state.adopt_similar(rows[1]["id"], [row["id"]])
        self.assertEqual(before, state.review_path.read_bytes())
        self.assertEqual([r["id"] for r in state.similar(rows[1]["id"]) if r["eligible"]], [rows[3]["id"]])
        state.adopt_similar(rows[1]["id"], [rows[3]["id"]])
        state.set_translation(text, "请进。", scope="location", location=0)
        state.apply()
        reopened = rm_text_review.load(self.src, self.dest, self.work)
        self.assertEqual([r["translation"] for r in reopened.rows() if r["source"] == text],
                         ["请进。", "不用了。", text, "不用了。"])
