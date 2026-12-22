"""Use the ordinary translation entry points with isolated mock model calls."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import local_qwen
import one_click_rm as rm
import rm_embed
import rm_text_review


def message(text, speaker="", indent=0):
    return [{"code": 101, "indent": indent, "parameters": ["", 0, 0, 2, speaker]},
            {"code": 401, "indent": indent, "parameters": [text]}]


def scene(before, after):
    return message(before) + message("いいよ。", "学生") + message(after) + [{"code": 0, "parameters": []}]


def event_map():
    a = scene("荷物、持とうか？", "自分で持てるから。")
    b = scene("明日、一緒に帰らない？", "じゃ、いつもの場所で！")
    c = scene("遅れてごめんね。", "私も今来たところ。")
    return {"events": [None] + [{"id": i, "pages": [{"list": lines}]} for i, lines in enumerate([a, b, c, deepcopy(a)], 1)]}


def replies(path):
    data = json.loads((path / "data/Map001.json").read_text("utf8"))
    return [e["pages"][0]["list"][3]["parameters"][0] for e in data["events"][1:]]


class GameContextTests(unittest.TestCase):
    def test_signed_question_only_guides_its_immediate_repeated_answer(self):
        answer = "あめだよ。"
        ask = ("空から降るのは何？", "この甘いお菓子は何？")
        def pair(q, name="子ども", gap=()):
            return message(q, name) + list(gap) + message(answer, "灯守")
        events = [pair(ask[0]), pair(ask[1]), pair(ask[0]), pair("関係ない。"),
                  pair("匿名？", ""), pair("別の分岐？", gap=[{"code": 402}]),
                  pair("別の場面？", gap=[{"code": 201}]), message(answer, "灯守")]
        data = {"events": [None] + [{"id": i, "pages": [{"list": lines + [{"code": 0}]}]}
                                  for i, lines in enumerate(events, 1)]}
        self.map.write_text(json.dumps(data, ensure_ascii=False), "utf8")
        self.original = self.map.read_bytes()
        seen = []
        def model(url, key, name, texts, system, **opts):
            values = []
            for source, ctx in zip(texts, opts.get("contexts") or [None]*len(texts)):
                if source != answer:
                    values.append("什么？")
                elif ctx and '对话线索' in ctx:
                    seen.append(ctx)
                    values.append("雨。" if ask[0] in ctx["对话线索"] else "糖。")
                else:
                    values.append("通用。")
            return values
        review = self.translate(model)
        self.assertEqual(len(seen), 2)
        self.assertEqual({ctx["对话线索"] for ctx in seen},
                         {f"子ども「{q}」\n灯守「{answer}」" for q in ask})
        self.assertTrue(all(ctx["speaker"]=="灯守" and not ctx["previous"] for ctx in seen))
        self.assertEqual(review.translations[answer], "通用。")
        def actual():
            return [r["translation"] for r in review.rows() if r["source"] == answer]
        self.assertEqual(actual(), ["雨。","糖。","雨。"]+["通用。"]*5)
        review.set_translation(answer,"甜的。",scope="location",location=1)
        review.keep_here(answer,location=2)
        review.apply()
        review = self.translate(lambda *a, **kw: self.fail("retranslated saved work"))
        self.assertEqual(actual(), ["雨。","甜的。",answer]+["通用。"]*5)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source"
        (self.source / "data").mkdir(parents=True)
        (self.source / "data/System.json").write_text('{"gameTitle":"Demo"}', "utf8")
        self.map = self.source / "data/Map001.json"
        self.map.write_text(json.dumps(event_map(), ensure_ascii=False), "utf8")
        self.original = self.map.read_bytes()
        self.pack = self.root / "pack"
        self.pack.mkdir()
        self.enterContext(patch.object(rm, "PACK", self.pack))
        self.enterContext(patch.object(local_qwen, "probe", return_value=(True, "ok")))
        self.enterContext(patch.dict(os.environ, HANHUA_GLOSSARY="学生 = 学生"))
        self.calls = []
        self.batches = []
        self.dest = rm.dest_folder(self.source)
        self.work = rm.work_folder(self.dest, self.source)

    def model(self, url, key, model, texts, system, **opts):
        replies = []
        if "いいよ。" in texts and not any((c or {}).get("following") for c in opts.get("contexts", [])):
            self.batches.append(texts)
        for src, ctx in zip(texts, opts.get("contexts") or [None] * len(texts)):
            if src == "いいよ。" and ctx and ctx.get("following"):
                self.calls.append((ctx, opts.get("glossary")))
                replies.append({"自分で持てるから。": "不用啦。", "じゃ、いつもの場所で！": "好啊。",
                                "私も今来たところ。": "没关系。"}[ctx["following"][0]])
            else:
                replies.append("可以。" if src == "いいよ。" else "知道了。")
        return replies

    def translate(self, fn=None):
        with patch.object(local_qwen, "translate_chat", side_effect=fn or self.model):
            self.assertEqual(rm.translate_one(self.source, dry_run=False, engine="local"), 0)
        self.assertEqual(self.original, self.map.read_bytes())
        return rm_text_review.load(self.source, self.dest, self.work)

    def test_first_pass_distinguishes_events_rerun_preserves_manual_and_revert(self):
        review = self.translate()
        expected = ["不用啦。", "好啊。", "没关系。", "不用啦。"]
        self.assertEqual(replies(self.dest), expected)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.batches, [["いいよ。"]], "a generic fallback must not inherit a neighbouring line in the same request")
        self.assertTrue(all(ctx["speaker"] == "学生" and gloss == "学生 = 学生"
                            and "location" not in ctx for ctx, gloss in self.calls))
        rows = [r for r in review.rows() if r["source"] == "いいよ。"]
        self.assertEqual([r["translation"] for r in rows], expected)
        self.assertTrue(all(r["contextual"] and not r["locked"] for r in rows))
        self.assertFalse(review.memory_records())
        self.assertFalse(review.state["overrides"])
        self.assertEqual(review.translations["いいよ。"], "可以。")
        review.set_translation("いいよ。", "算了吧。", scope="location", location=1)
        review.keep_here("いいよ。", location=2)
        review.apply()
        review = self.translate(lambda *a, **kw: self.fail("rerun called the model"))
        self.assertEqual(replies(self.dest), ["不用啦。", "算了吧。", "いいよ。", "不用啦。"])
        review.revert("いいよ。", scope="location", location=1)
        review.apply()
        self.assertEqual(replies(self.dest)[1], "好啊。")
        review.set_translation("いいよ。", "统一。")
        review.apply()
        self.assertEqual(replies(self.dest), ["统一。", "统一。", "いいよ。", "统一。"])
        review.revert("いいよ。")
        review.apply()
        self.assertEqual(replies(self.dest), expected)

    def test_invalid_reply_keeps_general_translation_and_marks_only_bad_positions(self):
        def bad(*args, **kwargs):
            values = self.model(*args, **kwargs)
            return ["不行42。" if s == "没关系。" else s for s in values]

        review = self.translate(bad)
        self.assertEqual(replies(self.dest), ["不用啦。", "好啊。", "可以。", "不用啦。"])
        warnings = [r for r in review.rows(problems_only=True) if r["source"] == "いいよ。"]
        self.assertEqual([r["ordinal"] for r in warnings], [2])

    def test_context_changes_do_not_reuse_old_decision_by_ordinal(self):
        review = self.translate()
        data = event_map()
        data["events"][1]["pages"][0]["list"][5]["parameters"][0] = "ありがとうございます。"
        self.map.write_text(json.dumps(data), "utf8")
        self.original = self.map.read_bytes()
        review = self.translate()
        self.assertEqual(data["events"][4]["pages"][0]["list"][5]["parameters"][0], "自分で持てるから。")
        self.assertEqual(replies(self.dest), ["可以。", "好啊。", "没关系。", "不用啦。"])
        self.assertEqual(len(self.calls), 3)

    def test_adjacent_messages_stop_at_branch_and_do_not_lose_choices(self):
        commands = message("行きますか？") + [
            {"code": 102, "indent": 0, "parameters": [["はい", "いいえ"]]},
            {"code": 402, "indent": 0, "parameters": [0, "はい"]},
        ] + message("よかった。", indent=1) + message("ありがとう。", indent=1) + [
            {"code": 402, "indent": 0, "parameters": [1, "いいえ"]},
        ] + message("どうして？", indent=1) + [{"code": 404}] + message("帰るよ。")
        locs = {}
        rm_embed.extract_event_list(commands, {}, locs, "Map001.json", "event:1:page:0")
        self.assertEqual(locs["行きますか？"][0]["after"], ["はい", "いいえ"])
        self.assertEqual(locs["はい"][0]["before"], ["行きますか？"])
        self.assertEqual(locs["よかった。"][0]["following"], ["ありがとう。"])
        self.assertFalse(locs["ありがとう。"][0].get("following"))
        self.assertFalse(locs["どうして？"][0]["before"])
        self.assertFalse(locs["帰るよ。"][0]["before"])

    def test_named_speaker_and_portrait_changes_cut_both_directions(self):
        def say(line, name="", face="", index=0):
            commands = message(line, name)
            commands[0]["parameters"][:2] = [face, index]
            return commands
        lines = say("電話を使ってね。", "ミキ") + say("かけて。", "エリ")
        lines += say("聞こえた？", "エリ") + say("お茶は？", "ミキ")
        lines += [{"code": 0}] + say("先に行く。", face="Faces") + say("待って。", face="Faces", index=2)
        lines += say("いっしょに。", face="Faces", index=2)
        locations = {}
        rm_embed.extract_event_list(lines, {}, locations, "Map003.json", "event:4:page:0")
        self.assertEqual(locations["電話を使ってね。"][0]["following"], [])
        self.assertEqual(locations["かけて。"][0]["before"], [])
        self.assertEqual(locations["かけて。"][0]["following"], ["聞こえた？"])
        self.assertEqual(locations["聞こえた？"][0]["before"], ["かけて。"])
        self.assertFalse(locations["聞こえた？"][0]["following"])
        self.assertFalse(locations["お茶は？"][0]["before"])
        self.assertFalse(locations["待って。"][0]["before"])
        self.assertEqual(locations["待って。"][0]["following"], ["いっしょに。"])

    def test_old_branch_history_needs_exact_evidence_for_manual_edits(self):
        entries = message("行きますか？") + [{"code": 111, "indent": 0}] + message("いいよ。", indent=1)
        entries += [{"code": 412, "indent": 0}, {"code": 0, "parameters": []}]
        game = {"events":[None, {"id":1, "pages":[{"list":entries}]}]}
        self.map.write_text(json.dumps(game), "utf8")
        self.original = self.map.read_bytes()
        review = self.translate()
        self.assertFalse(review.locations["いいよ。"][0]["before"])
        review.set_translation("いいよ。", "按之前说的办。", scope="location")
        edit = next(iter(review.state["overrides"].values()))
        edit["evidence"]["before"] = ["行きますか？"]
        edit["evidence"].pop("following", None)
        review.save()
        review = self.translate()
        row = next(r for r in review.rows() if r["source"] == "いいよ。")
        self.assertEqual(row["translation"], "按之前说的办。")
        self.assertTrue(row["locked"])
        edit = next(iter(review.state["overrides"].values()))
        edit["evidence"]["before"] = ["別の話。"]
        edit["evidence"].pop("following", None)
        review.save()
        changed = rm_text_review.load(self.source, self.dest, self.work)
        self.assertFalse(changed.state["overrides"])
        self.assertTrue(changed.state["unmatched"])


if __name__ == "__main__":
    unittest.main()
