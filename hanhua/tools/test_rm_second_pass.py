"""Exercise automatic review on an actual local MV/MZ work directory, without a model."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_qwen
import one_click_rm as rm
import rm_text_review


def command(code, *args, indent=0):
    return dict(code=code, indent=indent, parameters=list(args))


def message(text):
    return [command(101, "", 0, 0, 2)] + [command(401, s) for s in text.split("\n")]


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


class SecondPass(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.src = root / "original"
        self.data = self.src / "data"
        self.data.mkdir(parents=True)
        (self.data / "System.json").write_text('{"gameTitle":"Sample"}', "utf8")
        for p in (patch.object(rm, "PACK", root / "pack"),
                  patch.object(rm, "review_game_ui", return_value=""),
                  patch.object(local_qwen, "probe", return_value=(True, "")),
                  patch.object(local_qwen, "fill_chunk", return_value=1),
                  patch.dict(os.environ, {"HANHUA_GLOSSARY": "", "HANHUA_LOCAL_MODEL": "sakura-galtransl",
                                          "HANHUA_RM_SNAPSHOT": "1"})):
            p.start()
            self.addCleanup(p.stop)
        self.dest = rm.dest_folder(self.src)
        self.work = rm.work_folder(self.dest, self.src)
        self.calls = []

    def events(self, commands):
        (self.data / "CommonEvents.json").write_text(json.dumps([None, dict(id=1, list=commands)]), "utf8")

    def translate(self, first, review):
        def post(url, payload, key, **kwargs):
            self.assertTrue(local_qwen.is_loopback_url(url))
            prompt = payload["messages"][-1]["content"]
            text = prompt.split("日文翻译成简体中文：\n")[-1]
            self.calls.append(prompt)
            reply = review(text, prompt) if "第二轮" in prompt else first.get(text, "原文无法还原。")
            return {"choices": [{"message": {"content": reply}}]}
        with patch.object(local_qwen, "post_chat", side_effect=post), patch.object(local_qwen, "emit") as emit:
            self.assertEqual(0, rm.translate_one(self.src, engine="local", dry_run=False))
        self.terminal = emit.call_args.kwargs["message"]
        return read(self.dest / "data/CommonEvents.json")[1]["list"]

    def test_icon_colour_and_wait_survive_second_pass_and_resume(self):
        src = r"\c[17]\i[113]ダウジングマシン\c[0]を手に入れた！\|"
        # Whole-sentence colouring would move the verb under the highlight.
        expected = r"获得了\c[17]\i[113]探测仪\c[0]！\|"
        self.events(message("箱を開けた。") + message(src))

        def reply(text, prompt):
            self.assertIn("打开了箱子", prompt)
            self.assertEqual("「ダウジングマシン」を手に入れた！", text)
            return "获得了「探测仪」！"

        commands = self.translate({"箱を開けた。": "打开了箱子。"}, reply)
        self.assertEqual(message("打开了箱子。") + message(expected), commands)
        report = read(self.work / "second-pass.json")
        baseline = self.work / report["snapshot"]
        self.assertEqual(message("打开了箱子。") + message(src), read(baseline / "data/CommonEvents.json")[1]["list"])
        self.assertEqual("", read(baseline / "ManualTransFile.json")[src])
        self.assertEqual([(src, expected)], [(r["before"], r["after"]) for r in report["changes"]])
        self.assertEqual(1, report["requests"])
        self.assertNotIn("控制符异常", self.terminal)
        self.assertIn("第二轮", self.terminal)
        self.assertEqual(0, read(self.work / "正文自动质检.json")["kana_positions"])
        state = rm_text_review.load(self.src, self.dest, self.work)
        self.assertFalse(state.state["overrides"])
        self.assertEqual(expected, next(r for r in state.rows() if r["source"] == src)["translation"])
        self.calls.clear()
        self.assertEqual(commands, self.translate({}, reply))
        self.assertEqual([], self.calls)
        self.assertEqual([], read(self.work / "second-pass.json")["changes"])

    def test_branch_action_and_name_are_positional_not_global_rewrites(self):
        turns = ["待って！", "早く！", "大丈夫？", "戻ろう！"]
        words = ["等等！", "快点！", "没事吧？", "回去吧！"]
        commands = []
        first = {}
        for n, (src, dst) in enumerate(zip(turns, words)):
            line = f"ミナ\n「{src}」"
            commands.extend(message(line) + [command(230, 10)])
            first[line] = ("米娜" if n != 2 else "美娜") + f"\n“{dst}”"
        choice = [command(102, ["はい","いいえ"], -2, 0, 2, 0), command(402, 0, "はい"),
                  command(351, indent=1), command(402, 1, "いいえ"), command(404)]
        first.update({"はい": "打开存档", "いいえ": "不了"})
        self.events(commands + choice + message("はい"))
        result = self.translate(first, lambda *_: self.fail("runtime evidence suffices"))
        self.assertEqual(["米娜"] * 4, [c["parameters"][0] for c in result[:16] if c["code"] == 401][::2])
        self.assertEqual(["打开菜单","否"], result[16]["parameters"][0])
        self.assertEqual(choice[1:], result[17:21])
        self.assertEqual("打开存档", result[-1]["parameters"][0])
        report = read(self.work / "second-pass.json")
        self.assertEqual(2, report["verified"])
        self.assertEqual(0, report["requests"])
        self.assertEqual("打开存档", read(self.work / "ManualTransFile.json")["はい"])
        state = rm_text_review.load(self.src, self.dest, self.work)
        state.set_translation("はい", "照我说的办", scope="location", location=0, lock=False)
        state.apply()
        self.assertEqual(["照我说的办", "否"], self.translate({}, None)[16]["parameters"][0])
        self.assertEqual([], read(self.work / "second-pass.json")["changes"])

    def test_wrong_action_requires_a_corroborated_correction_and_preserves_the_object(self):
        first = {"依頼を断る": "接受委托", "扉を開ける": "关闭大门", "依頼を受ける": "接受委托"}
        self.events([c for src in first for c in message(src)])
        def reply(text, prompt):
            return {"依頼を断る": "拒绝委托", "扉を開ける": "打开宝箱"}[text]
        result = self.translate(first, reply)
        self.assertEqual(["拒绝委托", "关闭大门", "接受委托"], [c["parameters"][0] for c in result[1::2]])

    def test_untranslated_choice_same_words_different_context_and_no_loss_of_aside(self):
        src = "励ます（笑）"
        first = {"無理しないで。":"别勉强自己。", src:"（笑）", "励ます":"cheer", "断る":"拒绝"}
        opts = [command(102, [src,"断る"], -2, 0, 2, 0), command(402, 0, src),
                command(402, 1, "断る"), command(404)]
        self.events(message("無理しないで。") + opts)
        def reply(text, prompt):
            self.assertIn("别勉强自己", prompt)
            self.assertIn("断る", prompt)
            return "鼓励一下（笑）"
        result = self.translate(first, reply)
        self.assertEqual(["鼓励一下（笑）","拒绝"], result[2]["parameters"][0])
        self.assertEqual(opts[1:], result[3:])
        state = rm_text_review.load(self.src, self.dest, self.work)
        state.keep_here(src)
        state.apply()
        self.assertEqual([src, "拒绝"], self.translate(first, lambda *_: self.fail("keep_here"))[2]["parameters"][0])

    def test_multiple_handles_readback_and_blank_lines(self):
        panel = "\n" + r"\c[17]ルール説明" + "\n" + r"　\c[0]授業後は\c[2]図書室\c[0]へ行こう。\|"
        expected = "\n" + r"\c[17]规则说明" + "\n" + r"　\c[0]放学后去\c[2]图书室\c[0]吧。\|"
        profile = "森の奥で生まれた。\nいつも一人で歩いている。"
        picture = r"\I[7]小さな鍵を見つけた。\!"
        self.events(message("進もう。") + message(panel) +
                    [command(357, "TextPictureEX", "set", "文字の設定", {"text": picture, "file": picture})])
        (self.data / "Actors.json").write_text(json.dumps([None, dict(id=1, profile=profile)]), "utf8")
        first = {"進もう。": "前进吧。", profile: profile, "ルール説明\n授業後は「図書室」へ行こう。": "内容不全"}
        def reply(text, prompt):
            return {profile: "出生在森林深处。\n总是独自走路。", "小さな鍵を見つけた。": "找到了小钥匙。",
                    "ルール説明\n授業後は「図書室」へ行こう。": "规则说明\n放学后去「图书室」吧。"}[text]
        result = self.translate(first, reply)
        self.assertEqual(message(expected), result[2:-1])
        self.assertEqual({"text": r"\I[7]找到了小钥匙。\!", "file":picture}, result[-1]["parameters"][3])
        self.assertEqual("出生在森林深处。\n总是独自走路。", read(self.dest/"data/Actors.json")[1]["profile"])
        self.assertEqual(profile, read(self.data/"Actors.json")[1]["profile"])
        self.assertEqual(3, read(self.work / "second-pass.json")["verified"])


    def test_service_failure_keeps_first_pass_and_stops_requests(self):
        a, b = r"\i[1]新しい手紙を受け取った。", r"\i[2]古い地図を見つけた。"
        self.events(message("今日はいい天気。") + message(a) + message(b))
        def timeout(*_):
            raise TimeoutError("offline")
        result = self.translate({"今日はいい天気。": "今天天气真好。"}, timeout)
        self.assertEqual(message("今天天气真好。") + message(a) + message(b), result)
        report = read(self.work/"second-pass.json")
        self.assertEqual(("model_error", 1, []), (report["status"], report["requests"], report["changes"]))
        self.assertIn("中断", self.terminal)

    def test_two_meanings_keep_the_successful_location_when_only_one_can_be_repaired(self):
        line = r"\i[7]かける。"
        original = message("電話です。") + message(line) + [command(230, 20)] + message("毛布です。") + message(line)
        self.events(original)
        first = {"電話です。": "是电话。", "毛布です。":"是毯子。"}
        def one(text, prompt):
            self.assertEqual("かける。", text)
            return "打电话。" if "是电话" in prompt else "？"
        result = self.translate(first, one)
        self.assertEqual([r"\i[7]打电话。", line], [result[3]["parameters"][0], result[-1]["parameters"][0]])
        self.calls.clear()
        def two(text, prompt):
            self.assertIn("是毯子", prompt)
            return "盖上。"
        result = self.translate({**first, "@@RPG0@@かける。":"@@RPG0@@打电话。"}, two)
        self.assertEqual([r"\i[7]打电话。",r"\i[7]盖上。"], [result[3]["parameters"][0], result[-1]["parameters"][0]])
        self.assertEqual(1, len(self.calls))
        self.assertEqual(1, read(self.work/"second-pass.json")["verified"])

    def test_two_numeric_highlights_remain_one_clause_and_keep_their_original_quotes(self):
        src = r"一人「\c[3]２回\c[0]」まで、全部で「\c[2]６回\c[0]」遊べます。\|"
        dst = r"每人最多玩「\c[3]２次\c[0]」，一共可以玩「\c[2]６次\c[0]」。\|"
        self.events(message("始めよう。") + message(src))
        first = {"始めよう。": "开始吧。"}
        def reply(text, prompt):
            self.assertEqual("一人「２回」まで、全部で「６回」遊べます。", text)
            return "每人最多玩「２次」，一共可以玩「６次」。"
        self.assertEqual(message("开始吧。") + message(dst), self.translate(first, reply))

    def test_model_cannot_invent_digits_drop_a_verb_or_leak_a_neighbour(self):
        originals = [r"\I[9]進もう。", r"\I[1]駅を探せ。", r"\C[3]\I[4]地図\C[0]を買おう。", r"\I[5]北に行って。"]
        self.events(message("入口だ。") + [c for s in originals for c in message(s)])
        def reply(text, prompt):
            return {"進もう。":"这是入口。", "駅を探せ。":"找到3号车站。", "「地図」を買おう。":"「地图」。", "北に行って。":"这是入口。"}[text]
        result = self.translate({"入口だ。": "这是入口。"}, reply)
        self.assertEqual(["这是入口。", *originals], [r["parameters"][0] for r in result[1::2]])

    def test_existing_manual_edits_locks_terms_and_explicit_original_win_even_on_resume(self):
        protected = [r"\I[1]買ってね。", r"\I[2]売ってね。", r"\I[3]ドアを開ける。", r"\I[4]雪を見よう。"]
        self.events(message("元気です。") + [c for s in protected for c in message(s)])
        self.translate({"元気です。":"很好。"}, lambda *_:"？")
        state = rm_text_review.load(self.src, self.dest, self.work)
        state.set_translation(protected[0], r"\I[1]买下吧。", lock=False)
        state.set_translation(protected[1], r"\I[2]出售吧。", scope="location")
        state.keep(protected[2])
        state.apply()
        with patch.dict(os.environ, HANHUA_GLOSSARY="雪->白雪"):
            result = self.translate({}, lambda *_:self.fail("manual or explicit term"))
        self.assertEqual(["很好。", r"\I[1]买下吧。", r"\I[2]出售吧。", *protected[2:]],
                         [r["parameters"][0] for r in result[1::2]])
        self.assertEqual([], read(self.work/"second-pass.json")["changes"])


    def test_interrupted_second_write_rolls_back_the_copy_and_reports_it(self):
        import story_changes
        a, b = r"\i[1]鍵を使う。", r"\i[2]窓を閉める。"
        self.events(message("準備はいい？") + message(a))
        profile = self.data/"Actors.json"
        profile.write_text(json.dumps([None, dict(id=1, profile=b)]), "utf8")
        put = story_changes._put
        failed = []
        def interrupt(path, data, expected):
            if path.name == "CommonEvents.json" and not failed:
                failed.append(path)
                raise OSError("simulated disk failure")
            put(path, data, expected)
        with patch.object(story_changes, "_put", side_effect=interrupt):
            got = self.translate({"準備はいい？":"准备好了吗？"},
                                 lambda text, _: {"鍵を使う。":"使用钥匙。", "窓を閉める。":"关上窗户。"}[text])
        self.assertTrue(failed)
        self.assertEqual(message("准备好了吗？") + message(a), got)
        self.assertEqual(read(profile), read(self.dest/"data/Actors.json"))
        self.assertFalse((self.work/story_changes.JOURNAL).exists())
        report = read(self.work/"second-pass.json")
        self.assertEqual(("write_failed", [], 0), (report["status"], report["changes"], report["verified"]))
        rm_text_review.load(self.src, self.dest, self.work).check_review_inputs()

    def test_quoted_plate_uses_correlated_name_and_does_not_send_it_as_a_line(self):
        a, b = "エリナ\n「明日ね。」", "エリナ\n「今は無理だよ。」"
        c = "エリナ\n「着いたよ！」" + r"\|"
        self.events(message(a) + message(b) + message(c))
        def reply(text, prompt):
            self.assertIn("艾琳娜", prompt)
            self.assertEqual("着いたよ！", text)
            return "到了！"
        first = {a:"艾琳娜\n“明天见。”", b:"艾琳娜\n“现在没办法。”"}
        self.assertEqual(message("艾琳娜\n「到了！」" + r"\|"), self.translate(first, reply)[-3:])

    def test_old_version_fresh_resume_only_reviews_new_positions(self):
        old = "扉を開ける"
        self.events(message(old))
        self.work.mkdir(parents=True)
        (self.work/"ManualTransFile.json").write_text(json.dumps({old: "关闭大门"}), "utf8")
        self.translate({}, None)
        new = r"\i[7]手を洗おう。"
        self.events(message(old) + message(new))
        with patch.dict(os.environ, HANHUA_RM_SNAPSHOT=""):
            result = self.translate({}, lambda text, _: {"手を洗おう。":"洗手吧。"}[text])
        self.assertEqual(message("关闭大门") + message(r"\i[7]洗手吧。"), result)
        report = read(self.work/"second-pass.json")
        self.assertEqual(("", 1, 1), (report["snapshot"], report["requests"], report["verified"]))


    def test_same_numbers_in_ascii_are_allowed_but_not_swapped_between_highlights(self):
        src = r"「\c[3]２回\c[0]」で「\c[2]６点\c[0]」です。\|"
        self.events(message("始めよう。") + message(src))
        first = {"始めよう。":"开始吧。"}
        self.assertEqual(src, self.translate(first, lambda *_:"「6次」得「2分」。")[-1]["parameters"][0])
        self.assertEqual(r"「\c[3]2次\c[0]」得「\c[2]6分\c[0]」。\|",
                         self.translate(first, lambda *_:"「2次」得「6分」。")[-1]["parameters"][0])

    def test_non_local_second_endpoint_is_never_called(self):
        import rm_second_pass
        src = r"\i[7]手を洗おう。"
        self.events(message("進もう。") + message(src))
        self.translate({"進もう。":"前进吧。"}, lambda *_:"？")
        with (patch.object(rm_second_pass.direct, "load_local", return_value=("http://localhost.example.invalid/", "", "sakura")),
              patch.object(local_qwen, "post_chat", side_effect=AssertionError("not loopback"))):
            rm_second_pass.run(self.src, self.dest, self.work, {src}, [])
        report = read(self.work/"second-pass.json")
        self.assertEqual(("local_only", 0, []), (report["status"],report["requests"],report["changes"]))

