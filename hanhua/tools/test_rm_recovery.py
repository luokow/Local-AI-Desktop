"""Game-only repairs, with the real translation table, 401 copy and review state."""
import json
import unittest
from unittest.mock import patch

import local_qwen as q
import rm_text_review
import translate_direct as direct
import test_rm_dialogue_quality as game


class Recovery(unittest.TestCase):
    setUp = game.Dialogue.setUp
    messages = game.Dialogue.messages
    translate = game.Dialogue.translate

    def test_retry_only_bad_parts_of_an_aligned_instruction_checks_counts_and_units(self):
        src = r"\C[4]利用時間" + "\n" + r"\C[0]１回は「\C[7]２分\C[0]」で全部で「\C[8]５回\C[0]」あります。"
        prompt = "利用時間\n１回は\n「２分」\nで全部で\n「５回」\nあります。"
        answer = "使用时间\n１次为\n『两分钟』\n总共\n『五次』\n。"
        again = "「２分」\n「５回」\nあります。"
        expected = r"\C[4]使用时间" + "\n" + r"\C[0]１次为「\C[7]２分钟\C[0]」总共「\C[8]５次\C[0]」可用。"
        for retry, saved in [("「２分钟」\n「５次」\n可用。",expected),
                             ("「２次」\n「５分钟」\n可用。",""),("「５分钟」\n「２次」\n可用。",""),
                             ("「２分钟」\n「５次」\n。",""),("「２分钟」\n「５次」\n<|assistant|>可用。","")]:
            with self.subTest(retry=retry), patch.object(q,"translate_chat",side_effect=[[answer],[retry]]) as chat:
                data = {src:""}
                direct.translate_mapping(data,self.table,engine="local",contexts={src:{"location":{"kind":"message"}}},
                                         defer_control_errors=True)
                self.assertEqual([[prompt],[again]],[c.args[3] for c in chat.call_args_list])
                self.assertEqual(saved,data[src])

    def test_only_same_event_can_supply_the_missing_name(self):
        a,b,c = ("エリカ\n「" + s + "」" for s in ("明日もね！","今日も来たよ！","久しぶり！"))
        replies = {a:"エリカ\n「明天也要来啊！」",b:"绘里香\n「今天也来啦！」",c:"绘里香\n「好久不见！」"}
        for different in (False,True):
            with self.subTest(other_page=different), patch.object(q,"translate_chat",
                    side_effect=lambda *args,**kw: [replies[k] for k in args[3]]):
                data = dict.fromkeys(replies,"")
                loc = {s:[dict(kind="message",file="CommonEvents.json",
                               owner="common:5" if s==a and different else "common:3",index=i*3)]
                       for i,s in enumerate(replies)}
                waiting = {}
                direct.translate_mapping(data,self.table,engine="local",game_locations=loc,speaker_bodies=waiting,
                    defer_control_errors=True,contexts={s:{"location":p[0]} for s,p in loc.items()})
                self.assertEqual("" if different else "绘里香\n「明天也要来啊！」",data[a])
                self.assertEqual({a:replies[a]} if different else {},waiting)

    def test_pending_plate_is_a_reviewable_position_not_a_finished_name(self):
        a = "アズサ\n「手を貸して！」" + r"\|"
        b = "アズサ\n「もう帰ろう。」" + r"\|\|"
        c = "お昼です。"
        self.messages(a,b,c)
        replies = {q._protect_codes(a)[0]: "アズサ\n「帮帮我！」@@RPG0@@",
                   q._protect_codes(b)[0]: "说完了@@RPG9@@", "アズサ\nもう帰ろう。":"アズサ\n该回去了。",
                   c:"到午饭时间了。"}
        expected = ["アズサ", r"「帮帮我！」\|","アズサ",r"「该回去了。」\|\|", replies[c]]
        self.assertEqual(expected, self.translate(replies))
        self.assertIn("其中 2 条正文已译，署名待核", self.terminal)
        table = json.loads(self.table.read_text("utf8"))
        self.assertEqual(["",""],[table[a],table[b]])
        report = json.loads((self.work / "translation-quality.json").read_text("utf8"))
        self.assertEqual(2, report["summary"]["attention"])
        state = rm_text_review.load(self.source,self.dest,self.work)
        rows = state.rows(problems_only=True)
        self.assertEqual({a,b},{r["source"] for r in rows})
        self.assertTrue(all("署名待核" in " ".join(r["warnings"]) for r in rows))
        self.assertEqual(2, json.loads((self.work/"正文自动质检.json").read_text("utf8"))["kana_positions"])
        state.set_translation(a,"梓\n「来帮个忙！」" + r"\|",scope="location")
        state.apply()
        self.assertEqual(["梓",r"「来帮个忙！」\|",*expected[2:]], self.translate(replies))

    def test_same_key_two_positions_and_literal_escapes_keep_independent_decisions(self):
        src = r"\c[8]たくさんの\i[305]花を拾った！\|\|"
        raw = "@@@@RPG0@捡到了很多@@@@RPG1@花！@@@@RPG2@@@@RPG3@"
        expected = r"\c[8]捡到了很多\i[305]花！\|\|"
        self.messages(src,src)
        self.assertEqual([expected,expected],self.translate({q._protect_codes(src)[0]:raw}))
        state = rm_text_review.load(self.source,self.dest,self.work)
        manual = r"\c[8]拾得了许多\i[305]鲜花！\|\|"
        state.set_translation(src,manual,scope="location",location=1)
        state.apply()
        self.requests.clear()
        self.assertEqual([expected,manual],self.translate({}))
        self.assertEqual([],self.requests)
        literal = "\\" + src
        self.assertIsInstance(q._restore_game_line(literal,raw,q._protect_codes(literal)[1]),q.RejectedGameControls)
        self.assertFalse(q.game_icon_scope_ok(src, r"\c[8]捡到了很多\i[305]鲜\|花！\|"))

    def test_a_term_on_the_wrong_icon_cannot_pass_by_keeping_the_same_code_list(self):
        src = r"\c[4]\i[28]メダル\c[0]と\c[6]\i[17]リング\c[0]を預ける。"
        terms = "メダル->勋章\nリング->指环"
        for value, accepted in [("寄存「勋章」和「指环」。",True),("寄存「指环」和「勋章」。",False)]:
            with self.subTest(value=value),patch.object(q,"translate_chat",return_value=[value]):
                actual = direct._recover_display_text("","","sakura",src,{},terms,
                                mode="control",actor_runtime=False,contexts=None)
                self.assertEqual(accepted,bool(actual))

    def test_plain_heading_or_broken_body_cannot_be_promoted(self):
        cases = {"メニュー\n次へ進む":"メニュー\n继续前进",
                 "アズサ\n「急いで！」":"アズサ\n「快点よ！」",
                 "アズサ\n「あと２分。」":"アズサ\n「还有５分钟。」",
                 "アズサ\n「待って！」":"アズサ\n「！」",
                 "アズサ\n「逃げて！」":"トモコ\n「快逃！」",
                 "アズサ\n「入れない。」":"アズサ\n「可以进。」"}
        self.messages("先に行く。",*cases)
        self.assertEqual(["先走了。",*(s for key in cases for s in key.splitlines())],
                         self.translate({"先に行く。":"先走了。",**cases}))

    def test_pending_name_does_not_preempt_a_successful_existing_retry(self):
        src = "マコト\n「また遊ぼう！」"
        self.messages(src)
        replies = iter(["マコト\n「下次再玩吧！」","真琴\n「下次再玩吧！」"])
        class Once:
            def __getitem__(self, text):
                return next(replies)
        self.assertEqual(["真琴", "「下次再玩吧！」"], self.translate(Once()))
        self.assertEqual([src,src],self.requests)
        self.assertEqual("真琴\n「下次再玩吧！」",json.loads(self.table.read_text("utf8"))[src])

    def test_unaligned_emphasis_can_retry_but_never_shift_a_label_to_another_row(self):
        src = "旅の案内\n" + r"\c[5]温泉\c[0]はこの先です。" + "\n橋を渡ってください。"
        self.messages("山へ行く。",src)
        ordinary = q._protect_codes(src)[0]
        retry = "旅の案内\n「温泉」はこの先です。\n橋を渡ってください。"
        replies = {"山へ行く。":"去山里。",ordinary:"旅行指南\n温泉在前面。\n请过桥。",
                   ordinary.replace("\n",r" \n "): r"旅行指南 \n 再往前 \n 就到温泉了。 \n 请过桥。",
                   retry:"旅行指南\n再往前就是『温泉』。\n请过桥。"}
        self.assertEqual(["去山里。","旅行指南",r"再往前就是\c[5]温泉\c[0]。","请过桥。"],
                         self.translate(replies))
        self.assertEqual(1,self.requests.count(retry))
        with patch.object(q,"translate_chat",return_value=["旅行指南\n再往前就是。\n『温泉』请过桥。"]):
            self.assertIsNone(direct._recover_display_text("", "", "sakura",src,{}, "",
                              mode="control",actor_runtime=False,contexts=None))

    def test_icon_and_waits_mixed_delimiters_and_wrong_scope(self):
        src = r"\C[9]\i[42]星の欠片\C[0]を手に入れた！\|\|"
        held = q._protect_codes(src)[1]
        def restore(raw):
            return q._restore_game_line(src,raw,held)
        self.assertEqual(r"获得了\C[9]\i[42]星星碎片\C[0]！\|\|",
                         restore("获得了@@@@RPG0@@@@RPG1@星星碎片@@@@RPG2@！@@@@RPG3@@@@RPG4@"))
        for raw in ["@@@@RPG0@@@@RPG1@获得了！@@@@RPG2@星星碎片@@@@RPG3@@@@RPG4@",
                    "@@@@RPG0@@@@RPG1@获得了星星碎片@@@@RPG2@！@@@@RPG3@@@@RPG4@",
                    "获得了@@@@RPG0@@@@RPG1@@@@RPG2@星星碎片！@@@@RPG3@@@@RPG4@",
                    "获得了@@@@RPG0@@@@RPG1@星星碎片@@@@RPG2@！@@@@RPG3@@@@RPG3@",
                    "获得了@@@@RPG1@@@@RPG0@星星碎片@@@@RPG2@！@@@@RPG3@@@@RPG4@",
                    "获得了@@@@RPG0@@@@RPG1@星星@@@@RPG2@碎片@@@@RPG3@@@@RPG4@！",
                    "获得了@@@@RPG0@@@@RPG1@星星碎片@@@@RPG2@！@@@@RPG3@@@@RPG4@"+r"\!",
                    "获得了@@@@RPG0@@@@RPG1@星星碎片@@@@RPG2@！@@@@RPG3@@@@RPG4@x"]:
            with self.subTest(raw=raw):
                self.assertIsInstance(restore(raw), q.RejectedGameControls)

    def test_item_retranslation_keeps_icons_local_and_does_not_accept_stale_metadata(self):
        src = r"棚から\c[4]\I[78]小さな時計\c[0]を見つけた！\|\|"
        self.messages("帰る。",src)
        first = q._protect_codes(src)[0]
        retry = "棚から「小さな時計」を見つけた！"
        self.assertEqual(["回去。",r"从架子上找到了\c[4]\I[78]小钟\c[0]！\|\|"],
            self.translate({"帰る。":"回去。",first:'找到了！[{"index":1,"context":"unrelated"}]',
                            retry:"从架子上找到了「小钟」！"}))
        self.assertEqual([first,retry],self.requests[-2:])
        self.assertLess(self.limits[-1], 512)

    def test_icon_retry_binds_two_distinct_objects_and_rejects_cross_line_moves(self):
        src = r"\C[7]\i[4]水晶\C[0]を渡す。" + "\n" + r"\c[5]\I[9]金貨\c[0]を受け取る。\|"
        for answer, expected in [
            ("交出「水晶」。\n收下「金币」。",r"交出\C[7]\i[4]水晶\C[0]。"+"\n"+r"收下\c[5]\I[9]金币\c[0]。\|"),
            ("交出「水晶」和「金币」。\n收下。",None),("交出「水晶」。\n「收下」金币。",None),
            ("交出「水晶」。\n收下「」。",None),("交出「水晶」。\n收下「金币」@@RPG1@@。",None)]:
            with self.subTest(answer=answer), patch.object(q,"translate_chat",return_value=[answer]):
                self.assertEqual(expected, direct._recover_display_text("", "", "sakura",src,{}, "",
                                 mode="control",actor_runtime=False,contexts=None))
        for unsupported in [r"\\C[7]\i[4]水晶\C[0]を探す。", r"\i[4]水晶はどこ？", r"\c[2]\i[4]\i[7]物\c[0]"]:
            self.assertIsNone(direct._display_plan(unsupported, ""))
