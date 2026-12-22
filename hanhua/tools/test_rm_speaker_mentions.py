"""MZ captions are independent from the visible text and from the player's choice."""
import json
import unittest
from unittest.mock import patch

import test_rm_second_pass as fixture
from test_rm_second_pass import command, message, read
import rm_text_review


def spoken(name, text, face=""):
    return [command(101, face, 0, 0, 2, name), command(401, text)]


def menu(*choices):
    return ([command(102, list(choices), -2, 0, 2, 0)] +
            [command(402, n, text) for n, text in enumerate(choices)] + [command(404)])


class CaptionMentions(unittest.TestCase):
    setUp = fixture.SecondPass.setUp
    translate = fixture.SecondPass.translate
    events = fixture.SecondPass.events

    def cast(self, *names, faces=("", "", "")):
        self.first = {}
        self.lines = []
        for number, (name, label) in enumerate(names, 1):
            self.first[name] = label
            for index, face in enumerate(faces, 1):
                phrase = f"今日は{number}時に{index}回遊んだ。"
                self.first[phrase] = f"今天{number}点玩了{index}次。"
                self.lines.extend(spoken(name, phrase, face))

    def run_scene(self, extra, first, reply=None):
        self.events(self.lines + extra)
        def unexpected(text, _):
            self.fail("unexpected second request: " + text)
        return self.translate({**self.first, **first}, reply or unexpected)[len(self.lines):]

    def test_independent_speakers_across_events_align_buttons_and_calls_without_model(self):
        self.cast(("ナギサ", "渚音"), ("セリカ", "芹香"))
        a, b = "ナギサを選ぶ", "セリカルート"
        call = "セリカちゃん、待って！"
        colour = r"\C[3]ナギサ\C[0]、おはよう！\|"
        prompts = menu(a, b) + spoken("ナギサ", call) + message(colour)
        first = {a:"选择海边", b:"白羽路线", call:"莉莉酱，等等！",
                 colour:r"\C[3]水莲\C[0]，早上好！\|"}
        self.events(self.lines)
        path = self.data/"CommonEvents.json"
        original = read(path) + [dict(id=2, list=prompts)]
        path.write_text(json.dumps(original), "utf8")
        masked = {"@@RPG0@@ナギサ@@RPG1@@、おはよう！@@RPG2@@":"@@RPG0@@水莲@@RPG1@@，早上好！@@RPG2@@"}
        self.translate({**self.first, **first, **masked}, lambda text, _: self.fail(text))
        result = read(self.dest/"data/CommonEvents.json")[2]["list"]
        self.assertEqual(["选择渚音", "芹香路线"], result[0]["parameters"][0])
        self.assertEqual(prompts[1:4], result[1:4])
        self.assertEqual("渚音", result[4]["parameters"][4])
        self.assertEqual("芹香酱，等等！", result[5]["parameters"][0])
        self.assertEqual(r"\C[3]渚音\C[0]，早上好！\|", result[-1]["parameters"][0])
        self.assertEqual(original, read(path))
        report = read(self.work/"second-pass.json")
        self.assertEqual((4, 0), (report["verified"], report["requests"]))
        for key, value in first.items():
            self.assertEqual(value, read(self.work/"ManualTransFile.json")[key])
        self.calls.clear()
        self.translate({}, None)
        self.assertEqual([], self.calls)
        self.assertEqual(result, read(self.dest/"data/CommonEvents.json")[2]["list"])

    def test_protected_retranslation_must_preserve_the_rest_of_the_sentence(self):
        self.cast(("ミレナ","米莲娜"))
        first = {"早くミレナさんに会いたい。":"想早点见到小夏小姐。",
                 "ミレナが窓を閉めた。":"花火关上了窗户。",
                 "ミレナが鍵を拾った。":"少女捡到了钥匙。",
                 "ミレナと一緒に行く":"和秋水一起去"}
        extra = [c for src in list(first)[:3] for c in message(src)] + menu("ミレナと一緒に行く","断る")
        replies = {"早くAさんに会いたい。":"想早点见到A小姐。", "Aが窓を閉めた。":"A打开了窗户。",
                   "Aが鍵を拾った。":"捡到了钥匙。", "Aと一緒に行く":"和A一起去"}
        def reply(text, prompt):
            self.assertIn("米莲娜", prompt)
            return replies[text]
        out = self.run_scene(extra, {**first,"断る":"拒绝"}, reply)
        self.assertEqual(["想早点见到米莲娜小姐。", "花火关上了窗户。", "少女捡到了钥匙。"],
                         [c["parameters"][0] for c in out if c["code"]==401])
        self.assertEqual(["和米莲娜一起去","拒绝"],out[6]["parameters"][0])
        self.assertEqual(extra[7:],out[7:])

    def test_no_guess_for_normal_names_two_people_homonyms_scripts_and_pronouns(self):
        self.cast(("ミント","明都"), ("アイリ","爱梨"))
        first = {"ミントさん、待って！":"明都小姐，等等！", "ミントを食べる。":"吃薄荷。",
                 "ミントは香りが良い。":"薄荷很香。",
                 "ミントティーが好き。":"喜欢薄荷茶。", "ミントとアイリを呼ぶ。":"叫花火和爱梨。",
                 "ミント、アイリ！":"花火，爱梨！", "森ミント、待って！":"森花火，等等！",
                 "ミントはもう帰った。":"她已经回去了。", r"\N[1]とミントが来た。":r"\N[1]和花火来了。"}
        script = command(355, 'show("ミント")')
        out = self.run_scene([c for s in first for c in message(s)]+[script],
                             {**first,"@@RPG0@@とミントが来た。":"@@RPG0@@和花火来了。"})
        self.assertEqual(list(first.values()),[c["parameters"][0] for c in out if c["code"]==401])
        self.assertEqual(script, out[-1])
        self.assertFalse(read(self.work/"second-pass.json")["changes"])

    def test_different_faces_and_insufficient_distinct_lines_block_the_name(self):
        self.cast(("ルミナ", "露米娜"), faces=("left", "left", "right"))
        src = "ルミナ、待って！"
        out = self.run_scene(message(src), {src:"星辰，等等！"})
        self.assertEqual("星辰，等等！", out[1]["parameters"][0])

    def test_duplicate_lines_do_not_create_independent_votes(self):
        self.cast(("ミサキ", "美咲"))
        self.lines = self.lines[:2] * 5
        out = self.run_scene(message("ミサキ、待って！"), {"ミサキ、待って！":"小荷，等等！"})
        self.assertEqual("小荷，等等！", out[-1]["parameters"][0])

    def test_speaker_in_a_plugin_bound_list_stays_an_exact_lookup_key(self):
        self.cast(("ミサキ", "美咲"))
        a, b = "ミサキを選ぶ", "断る"
        commands = menu(a,b)
        commands.insert(1, command(357,"PictureButtons","show","",{"buttons":{a:"yes.png"}}))
        out = self.run_scene(commands, {a:"选择小荷",b:"拒绝"})
        self.assertEqual(commands, out)

    def test_preserve_a_good_sentence_without_a_literal_vocative_or_a_reliable_alternative(self):
        self.cast(("ネリネ","莲音"))
        first = {"ネリネ、逃げて！":"快逃！", "ネリネ、帰ろう！":"我们回家吧！",
                 "ネリネちゃんが来た。":"小姑娘来了。", "ネリネさん、どうぞ。":"老师，请进。"}
        out = self.run_scene([c for s in first for c in message(s)],first,lambda *_:"A来了。")
        self.assertEqual(list(first.values()),[c["parameters"][0] for c in out if c["code"]==401])

    def test_a_short_fact_question_requires_all_anchors_and_both_questions(self):
        import rm_second_pass as second
        self.cast()
        src = "白石港？五月に？"
        row = {"kind":"message","source":src}
        self.assertTrue(second._valid(row,"白石港？五月份吗？"))
        for candidate in ("白石港？", "别处？五月份吗？", "白石港？十月份吗？", "白石港五月。"):
            self.assertFalse(second._valid(row,candidate),candidate)
        self.assertFalse(second._valid({"kind":"message","source":"二段突き"},"二段突"))
        self.assertFalse(second._valid({"kind":"message","source":"推済時、子たち"},"推济时，孩子们"))
        out = self.run_scene(message("歩こう。")+message(src),
                             {"歩こう。":"走吧。",src:"白石港？五月份吗？"},lambda *_:"白石港？五月份吗？")
        self.assertEqual("白石港？五月份吗？",out[-1]["parameters"][0])
        self.assertEqual(1,read(self.work/"second-pass.json")["verified"])

    def test_standalone_plugin_variable_must_survive_in_its_original_line_and_order(self):
        import rm_second_pass as second
        self.cast()
        src = r"あの橋で\Qを待ってね。" + "\n" + r"駅で\Rに会おう。\|"
        dst = r"在那座桥上等\Q吧。" + "\n" + r"在车站见\R吧。\|"
        row = {"kind":"message","source":src}
        self.assertFalse(second._valid(row,dst.replace(r"\Q",r"\M")))
        self.assertFalse(second._valid(row,dst.replace(r"\Q","").replace(r"\R",r"\Q\R")))
        self.assertIsNone(second._plan(r"不明\XYZのまま。"))
        self.assertIsNone(second._plan(r"文字\\Qのまま。"))
        out = self.run_scene(message("歩こう。")+message(src), {"歩こう。":"走吧。"},
                             lambda text, _: "在那座桥上等X吧。\n在车站见X吧。")
        self.assertEqual(message(dst),out[-3:])
        self.assertEqual(1, read(self.work/"second-pass.json")["verified"])

    def test_already_confirmed_and_glossary_rows_are_protected_on_replay(self):
        import rm_second_pass
        self.cast(("カナデ","奏音"))
        names = ["カナデ、おいで！","カナデ、行こう！","カナデ、待って！","カナデ、こっち！"]
        first = dict(zip(names, ["秋水，过来！", "秋水，走吧！", "秋水，等等！", "秋水，这边！"]))
        with patch.object(rm_second_pass, "run", return_value=("", set(), 0, 0)):
            self.run_scene([c for s in names for c in message(s)], first)
        rm_second_pass.run(self.src,self.dest,self.work,set(names),[{"source":"カナデ","target":"奏音"}])
        self.assertFalse(read(self.work/"second-pass.json")["changes"])
        state = rm_text_review.load(self.src,self.dest,self.work)
        state.set_translation(names[0],"姐姐，过来！",scope="location",lock=False)
        state.set_translation(names[1],"小奏，走吧！",lock=True)
        state.keep_here(names[2])
        state.apply()
        rm_second_pass.run(self.src,self.dest,self.work,set(names),[])
        result = read(self.dest/"data/CommonEvents.json")[1]["list"][len(self.lines):]
        self.assertEqual(["姐姐，过来！","小奏，走吧！", names[2],"奏音，这边！"],
                         [c["parameters"][0] for c in result if c["code"]==401])

