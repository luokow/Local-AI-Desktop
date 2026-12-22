"""Visible RPG dialogue, including prior failure shapes. Never start a model."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import local_qwen
import one_click_rm as rm
import rm_text_review
import review_quality
import translate_direct as direct


class Dialogue(unittest.TestCase):
    def test_backslash_pairs_are_literal_and_cannot_turn_into_active_controls(self):
        for src, broken in [(r"負けた\N[1]だ", r"败者 \\N[1] \@来了"),
                            (r"名前は\\N[1]", r"名字是\N[1]"),
                            (r"\\V[3]と\N[4]", r"\V[3]和\\N[4]"),
                            (r"\\\I[9]を見る", r"查看\I[9]"),
                            (r"\C[2]星\C[0]", r"\\C[2]星\C[0]")]:
            with self.subTest(src=src):
                self.assertFalse(local_qwen.same_game_controls(src,broken))
                self.assertFalse(rm_text_review.writable(src,broken))
                with self.assertRaises(ValueError):
                    rm_text_review.validate_translation(src,broken)
        for slash in ("\\", "\\\\", "\\\\\\"):
            src, dst = "名前 " + slash + "N[3]です。", "姓名是 " + slash + "N[3]。"
            self.assertTrue(local_qwen.same_game_controls(src,dst))
            self.assertTrue(rm_text_review.writable(src,dst))
        src = r"負けた\N[1]にはお仕置きをしてあげる。"
        broken = r"败者 \\N[1] \@可是要接受惩罚的哦。"
        self.messages(src, "動く。")
        self.table.write_text(json.dumps({src:broken,"動く。":"动起来。"}), "utf8")
        self.assertEqual([src, "动起来。"], self.translate({}))
        state = rm_text_review.load(self.source, self.dest, self.work)
        self.assertEqual(broken,state.translations[src])
        self.assertIn("控制码变化",review_quality.inspect_game(state)["counts"])
        state.set_translation(src, r"输了的\N[1]要接受惩罚。", scope="location")
        state.apply()
        self.assertEqual([r"输了的\N[1]要接受惩罚。", "动起来。"], self.translate({}))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "original"
        self.data = self.source / "data"
        self.data.mkdir(parents=True)
        (self.data / "System.json").write_text('{"gameTitle":"Sample"}', "utf8")
        for p in (patch.object(rm, "PACK", root / "toolpack"),
                  patch.object(rm, "review_game_ui", return_value=""),
                  patch.object(local_qwen, "probe", return_value=(True, "")),
                  patch.object(local_qwen, "fill_chunk", return_value=1),
                  patch.dict(os.environ, {"HANHUA_GLOSSARY": "", "HANHUA_LOCAL_MODEL": "sakura-galtransl"})):
            p.start()
            self.addCleanup(p.stop)
        self.dest = rm.dest_folder(self.source)
        self.work = rm.work_folder(self.dest, self.source)
        self.work.mkdir(parents=True)
        self.table = self.work / "ManualTransFile.json"
        self.requests = []
        self.review_requests = []
        self.limits = []

    def messages(self, *texts):
        cmds = []
        for text in texts:
            cmds.append(dict(code=101, indent=0, parameters=["", 0, 0, 2]))
            cmds.extend(dict(code=401, indent=0, parameters=[s]) for s in text.splitlines())
        (self.data / "CommonEvents.json").write_text(json.dumps([None, dict(id=1, list=cmds)]), "utf8")

    def translate(self, replies):
        def post(url, payload, key, **kwargs):
            text = payload["messages"][-1]["content"].split("日文翻译成简体中文：\n")[-1]
            if "第二轮" in payload["messages"][-1]["content"]:
                self.review_requests.append(text)
            else:
                self.requests.append(text)
            self.limits.append(payload["max_tokens"])
            return {"choices": [{"message": {"content": replies[text]}}]}
        with patch.object(local_qwen, "post_chat", side_effect=post), patch.object(local_qwen, "emit") as emit:
            self.assertEqual(0, rm.translate_one(self.source, engine="local", dry_run=False))
        self.terminal = emit.call_args.kwargs["message"]
        events = json.loads((self.dest / "data/CommonEvents.json").read_text("utf-8-sig"))
        return [c["parameters"][0] for c in events[1]["list"] if c["code"] == 401]

    def test_identical_name_header_does_not_hide_a_real_translation_or_excuse_a_copy(self):
        names = ["森山香子", "清水理沙", "西川由美", "三浦明"]
        (self.data / "Enemies.json").write_text(json.dumps([None] + [
            dict(id=i, name=n) for i, n in enumerate(names, 1)]), "utf8")
        self.table.write_text(json.dumps({"昨日。": "昨天。"}), "utf8")
        replies = {"森山香子\n....あの。": "森山香子\n……那个。", "清水理沙\n負けた...。": "清水理沙\n输了啊……。",
                   "西川由美\nぺっ！": "西川由美\n呸！", "三浦明\n待て！": "三浦明\n等等！",
                   "三浦明\n推済時、子たち": "三浦明\n推济时，孩子们", "三浦明\nあれ？": "三浦明\n……？",
                   "本日天候\n晴れ！": "本日天候\n晴天！"}
        self.messages("昨日。", *replies)
        lines = self.translate({**replies, **{n:n for n in names}})
        self.assertEqual(["昨天。", "森山香子", "……那个。", "清水理沙", "输了啊……。", "西川由美", "呸！",
                          "三浦明", "等等！", "三浦明", "推済時、子たち", "三浦明", "あれ？", "本日天候", "晴れ！"], lines)
        self.assertFalse(local_qwen.translation_ok("森山香子\n....あの。", "森山香子\n……那个。"))

    def test_one_recovery_keeps_whole_actor_turn_and_rejects_moved_or_invented_markers(self):
        phrases = ["が来た。", "が帰った。", "は出発した。", "を待つ。"]
        originals = ["\\N[4]" + phrase + "\n門の前で。" for phrase in phrases]
        self.messages(*originals, "続ける。")
        replies = {"続ける。": "继续。"}
        for phrase, retry in zip(phrases, ("A来了。\n在门前。", "回家了。\nA在门前。",
                                           "AA出发了。\n在门前。", "A在等。\n<|assistant|>在门前。")):
            replies["@@RPG0@@" + phrase + "\n門の前で。"] = "他来了。\n在门前。"
            replies["@@RPG0@@" + phrase + r" \n 門の前で。"] = r"他来了。 \n 在门前。"
            replies["A" + phrase + "\n門の前で。"] = retry
        got = self.translate(replies)
        self.assertEqual([r"\N[4]来了。", "在门前。", *[line for s in originals[1:] for line in s.splitlines()], "继续。"], got)
        self.assertEqual(4, sum(text.startswith("A") for text in self.requests))
        self.assertEqual(3, len(self.review_requests))
        report = json.loads((self.work / "translation-quality.json").read_text("utf8"))
        self.assertEqual({"total":5, "valid":2, "attention":3}, report["summary"])
        self.assertEqual(3, sum(row["reason"] == "control" for row in report["items"]))
        self.assertIn("3 处", self.terminal)
        self.assertIn("假名", self.terminal)
        old = json.loads(self.table.read_text("utf8"))
        self.assertEqual("", old[originals[1]])
        self.requests.clear()
        self.assertEqual(got, self.translate(replies))
        self.assertFalse(any(phrases[0] in text for text in self.requests))

    def test_partial_kana_retries_just_that_entry(self):
        self.messages("森へ行こう。", "ここはホテルです。", "鍵を探して。", "またね。")
        history = {"森へ行こう。": "去森林吧。"}
        self.table.write_text(json.dumps(history), "utf8")
        answers = {"ここはホテルです。": ["这里是ﾎﾃﾙ。", "这里是旅馆。"],
                   "鍵を探して。": ["找一下鍵を。"] * 3, "またね。": ["下次见。"]}
        class Replies:
            def __getitem__(self, text):
                return answers[text].pop(0)
        got = self.translate(Replies())
        self.assertEqual(["去森林吧。", "这里是旅馆。", "鍵を探して。", "下次见。"], got)
        self.assertFalse(any(answers.values()))
        self.assertEqual(5, len(self.requests))
        self.assertEqual(["鍵を探して。"], self.review_requests)
        report = json.loads((self.work / "正文自动质检.json").read_text("utf8"))
        self.assertEqual(1, report["kana_positions"])
        self.assertEqual(1, report["counts"]["待翻译"])

    def test_retry_dense_instructions_dialogue_and_counts_preserves_copy_and_resume(self):
        intro = "　" + r"\c[4]目標\c[0]：\c[2]宝石\c[0]を集めよう。\|\|" + "\n" + r"  時間は\V[8]秒です。\!"
        chat = r"\C[5]\N[3]\C[0]、ここで待って！\.\."
        balance = r"残りは\c[3]\v[2]個\c[0]です。\|"
        old = r"次へ進む。\|"
        self.messages(intro, chat, balance, old, "帰ろう。")
        self.table.write_text(json.dumps({old:r"接着走。\|"}), "utf8")
        retry = {"「目標」：「宝石」を集めよう。\n時間はX秒です。":"「目标」：收集「宝石」。\n限时X秒。",
                 "「A」、ここで待って！":"“A”，在这儿等我！", "残りは「X個」です。":"还剩「X个」。", "帰ろう。":"回去吧。"}
        class Replies:
            def __getitem__(self, text):
                if "@@RPG" in text:
                    return "遗漏标记@@RPG99@@"
                return retry[text]
        expected = ["　" + r"\c[4]目标\c[0]：收集\c[2]宝石\c[0]。\|\|", r"  限时\V[8]秒。\!",
                    r"\C[5]\N[3]\C[0]，在这儿等我！\.\.", r"还剩\c[3]\v[2]个\c[0]。\|",
                    r"接着走。\|", "回去吧。"]
        self.assertEqual(expected, self.translate(Replies()))
        self.assertEqual(6, len(self.requests))
        self.requests.clear()
        self.assertEqual(expected, self.translate({}))
        self.assertEqual([], self.requests)

    def test_repeating_result_panel_and_long_pauses_only_request_visible_text_once(self):
        panel = "旅の記録\n" + "\n".join(label + fr"…\|\c[17]\V[{n}]分！\c[0]"
                                     for label,n in zip(("森の道","山の道","海の道"), (6,8,9)))
        pause = r"\|" * 7
        self.messages(panel, "終わりました。" + pause)
        replies = {"旅の記録\n森の道…\n山の道…\n海の道…":"旅行记录\n林间小路…\n山路…\n海边小路…",
                   "終わりました。":"结束了。"}
        expected = ["旅行记录"] + [label + fr"…\|\c[17]\V[{n}]分！\c[0]"
                                for label,n in zip(("林间小路","山路","海边小路"), (6,8,9))]
        self.assertEqual(expected + ["结束了。" + pause], self.translate(replies))
        self.assertCountEqual(list(replies), self.requests)

    def test_score_suffixes_are_kept_locally_with_reset_or_with_an_open_final_colour(self):
        panel = "\n".join(["風船の記録", r"赤い風船…\|\c[19]\V[4]点！\c[0]",
                           r"青い風船…\|\C[7]\v[22]点！\C[0]", r"獲得した合計…\c[3]\V[15]点！！！"])
        self.messages(panel)
        raw = "風船の記録\n赤い風船…\n青い風船…\n獲得した合計…"
        plan = direct._display_plan(panel,"")
        self.assertIsNotNone(plan)
        self.assertEqual(raw,"\n".join(r[1] for r in plan[1]))
        lines = self.translate({raw:"气球记录\n红气球…\n蓝气球…\n获得的总分…"})
        self.assertEqual(["气球记录", r"红气球…\|\c[19]\V[4]点！\c[0]",
                          r"蓝气球…\|\C[7]\v[22]点！\C[0]", r"获得的总分…\c[3]\V[15]点！！！"],lines)
        self.assertEqual([raw],self.requests)
        # Simulate MV's case-insensitive variable lookup with deliberately unrelated scores.
        import re
        expanded = re.sub(r"\\[Vv]\[(\d+)\]", lambda m:{"4":"37","22":"85","15":"122"}[m[1]],"\n".join(lines))
        self.assertIn(r"红气球…\|\c[19]37点！\c[0]",expanded)
        self.assertIn(r"蓝气球…\|\C[7]85点！\C[0]",expanded)
        self.assertTrue(expanded.endswith(r"获得的总分…\c[3]122点！！！"))
        for reply in ["气球记录\n红气球…\n获得的总分…","气球记录\n红气球…\n……\n获得的总分…",
                      "气球记录\n红气球99点…\n蓝气球…\n获得的总分…"]:
            with patch.object(local_qwen,"translate_chat",return_value=[reply]):
                self.assertIsNone(direct._recover_display_text("", "", "sakura",panel,{}, "",mode="control",
                                                               actor_runtime=False,contexts=None))

    def test_dense_control_first_attempt_does_not_waive_service_failures(self):
        src = "進みます。" + r"\|" * 7
        for broken in ("", "啰嗦" * 300, "<|assistant|>下一步。"):
            with self.subTest(reply=broken[:10]), patch.object(local_qwen, "post_chat", return_value={
                    "choices":[{"message":{"content":broken}}]}) as req, self.assertRaises(RuntimeError):
                direct.translate_mapping({src:""}, self.table, engine="local", defer_control_errors=True,
                                         contexts={src:{"location":{"kind":"message"}}})
            self.assertEqual(1,req.call_count)
            self.assertLess(req.call_args.args[1]["max_tokens"], 512)
            self.assertEqual("",json.loads(self.table.read_text("utf8"))[src])

    def test_leading_empty_row_and_excited_font_changes_cannot_start_a_second_request(self):
        src = "\n" + r"\{やった！！\{大成功だ！！！\}\}"
        self.messages(src)
        self.assertEqual(["", r"\{太棒了！！\{大获成功！！！\}\}"],
                         self.translate({"やった！！\n大成功だ！！！":"太棒了！！\n大获成功！！！"}))
        self.assertEqual(["やった！！\n大成功だ！！！"], self.requests)

    def test_stateful_colours_keep_line_start_resets_switches_and_all_waits_on_resume(self):
        intro = (r"\c[13]行き先\C[4]　広場に向かってください。\|" + "\n"
                 + r"\C[6]時間\c[11]残りは\V[8]秒です。\|")
        notice = r"\C[23]旅の心得" + "\n" + r"\c[0]ここで\c[9]地図\C[0]を開こう。"
        warning = r"\c[7]集合に遅れないでください。" + r"\|" * 7
        cheer = "\n" + r"\c[0]すごい！！\C[21]よく飛んだ！！！\|\|"
        old = r"\c[4]明日は休みです。\|"
        self.messages(intro,notice,warning,cheer,old)
        self.table.write_text(json.dumps({old:r"\c[4]明天休息。\|",notice:"",intro:"",warning:"",cheer:""}),"utf8")
        answers = {"行き先\n広場に向かってください。\n時間\n残りはX秒です。":"目的地\n请前往广场。\n时间\n还剩X秒。",
                   "旅の心得\nここで「地図」を開こう。":"旅行须知\n在这里打开「地图」吧。",
                   "集合に遅れないでください。":"集合时请别迟到。",
                   "すごい！！\nよく飛んだ！！！":"好厉害！！\n飞得真远！！！"}
        expected = [r"\c[13]目的地\C[4]　请前往广场。\|",r"\C[6]时间\c[11]还剩\V[8]秒。\|",
                    r"\C[23]旅行须知",r"\c[0]在这里打开\c[9]地图\C[0]吧。",
                    r"\c[7]集合时请别迟到。" + r"\|" * 7, "", r"\c[0]好厉害！！\C[21]飞得真远！！！\|\|",
                    r"\c[4]明天休息。\|"]
        self.assertEqual(expected,self.translate(answers))
        self.assertCountEqual(list(answers),self.requests)
        self.assertTrue(all(n<512 for n in self.limits))
        self.requests.clear()
        self.assertEqual(expected,self.translate({}))
        self.assertEqual([],self.requests)

    def test_colour_changes_never_supply_a_missing_instruction_or_duplicate_a_dynamic_slot(self):
        source = r"\C[18]行動\C[5]橋を渡ってください。\|\|" + "\r\n　" + r"\c[0]あと\V[9]秒です。"
        for reply in ["行动\n还剩X秒。", "行动\n。\n还剩X秒。", "行动\n行动\n还剩X秒。",
                      "行动\n请过桥。\n还剩X秒。\\C[0]", "行动\n请过桥。\n还剩XX秒。",
                      "行动\n请过桥。\n还剩X秒。", "行动\n请过桥。\n还剩" + "！" * 4093]:
            with self.subTest(reply=reply[:22]),patch.object(local_qwen,"translate_chat",return_value=[reply]) as request:
                value=direct._recover_display_text("", "", "sakura", source, {}, "", mode="control",
                                                   actor_runtime=False,contexts=None)
                self.assertEqual(1,request.call_count)
                self.assertEqual(r"\C[18]行动\C[5]请过桥。\|\|" + "\r\n　" + r"\c[0]还剩\V[9]秒。"
                                 if reply=="行动\n请过桥。\n还剩X秒。" else None,value)

    def test_standalone_colour_carries_over_empty_rows_and_control_only_rows(self):
        source = r"\C[28]森を出よう。" + "\n\n" + r"\N[1]\|" + "\n" + r"　朝まで待とう。\c[0]"
        with patch.object(local_qwen,"translate_chat",return_value=["走出森林吧。\n等到天亮吧。"]) as request:
            value=direct._recover_display_text("", "", "sakura",source,{}, "",mode="control",
                                               actor_runtime=False,contexts=None)
            self.assertEqual(r"\C[28]走出森林吧。" + "\n\n" + r"\N[1]\|" + "\n" + r"　等到天亮吧。\c[0]",value)
            self.assertEqual(["森を出よう。\n朝まで待とう。"],request.call_args.args[3])

    def test_reopen_retries_only_rejected_switch_text_after_a_single_location_edit(self):
        intro = r"\c[16]準備\c[23]道具を確認しよう。\|"
        warning = r"\C[0]危ない！\c[5]下がって！" + r"\|" * 4
        self.messages(intro,warning,"出発する。")
        first = {"準備\n道具を確認しよう。":"准备\n。", "危ない！\n下がって！":"危险！\n后退！","出発する。":"出发。"}
        rendered = r"\C[0]危险！\c[5]后退！" + r"\|" * 4
        self.assertEqual([intro,rendered,"出发。"],self.translate(first))
        self.assertEqual("",json.loads(self.table.read_text("utf8"))[intro])
        review=rm_text_review.load(self.source,self.dest,self.work)
        review.set_translation("出発する。","动身吧。",scope="location")
        review.apply()
        self.requests.clear()
        self.assertEqual([r"\c[16]准备\c[23]检查一下工具吧。\|",rendered,"动身吧。"],
                         self.translate({"準備\n道具を確認しよう。":"准备\n检查一下工具吧。"}))
        self.assertEqual(["準備\n道具を確認しよう。"],self.requests)
        self.assertEqual(rendered,json.loads(self.table.read_text("utf8"))[warning])

    def test_resume_can_reach_a_later_panel_after_labels_controls_and_one_unaligned_reply(self):
        icon,broken,panel=r"\I[7]確認する。","雨が降った。\n雲が消えた。",r"\c[5]準備\c[6]扉を開こう。\|"
        self.messages("昨日。","睡眠",icon,broken,panel)
        answers={"昨日。":"昨天。","睡眠":"睡眠","@@RPG0@@確認する。":"确认。","確認する。":"？",broken:"下雨了。",
                 r"雨が降った。 \n 雲が消えた。":"雨停了。","準備\n扉を開こう。":"准备\n。"}
        self.assertEqual(["昨天。","睡眠",icon,*broken.splitlines(),panel],self.translate(answers))
        review=rm_text_review.load(self.source,self.dest,self.work)
        review.set_translation("昨日。","昨天啊。",scope="location")
        review.apply()
        self.requests.clear()
        answers["準備\n扉を開こう。"]="准备\n打开门吧。"
        self.assertEqual(["昨天啊。","睡眠",icon,*broken.splitlines(),r"\c[5]准备\c[6]打开门吧。\|"],
                         self.translate(answers))
        self.assertNotIn("昨日。",self.requests)
        report=json.loads((self.work/"translation-quality.json").read_text("utf8"))
        self.assertEqual(["echo","control","malformed",""],[r["reason"] for r in report["items"]])
        self.assertEqual("",json.loads(self.table.read_text("utf8"))[broken])

    def test_resume_misalignment_never_waives_outage_leak_missing_or_consecutive_bad_batches(self):
        pair="木を切る。\n石を運ぶ。"
        mismatch=direct._restore_game_lines(pair,"砍树。",lambda _:"搬石头。")
        leaked=direct._restore_game_lines(pair,"砍树。",lambda _:"<|assistant|>搬石头。")
        self.assertIsInstance(mismatch,direct.UnalignedGameReply)
        for resume,errors,expected in [(False,[[mismatch]],"首批"),(True,[[leaked]],"首批"),
                (True,[[""]],"首批"),(True,[["<|assistant|>坏译"]],"首批"),
                (True,[ConnectionError(),ConnectionError()],"首批"),
                (True,[[mismatch]]*3,"连续 3 批")]:
            rows=["睡眠",pair,pair+"！",pair+"？","止まろう。"]
            table={"昨日。":"昨天。",**dict.fromkeys(rows,"")}
            with self.subTest(resume=resume, expected=expected,errors=errors),patch.object(
                    direct,"_call_with_retry",side_effect=[["睡眠"],*errors,["停下。"]]) as call:
                with self.assertRaisesRegex(RuntimeError,expected):
                    direct.translate_mapping(table,self.table,engine="local",contexts={},defer_control_errors=True,
                                             resuming_game=resume)
                self.assertEqual(len(errors)+1,call.call_count)
                self.assertEqual("昨天。",table["昨日。"])
                self.assertFalse(any(table[src] for src in rows))

    def test_ordinal_keeps_the_runtime_number_after_di_and_counts_are_independent(self):
        ordinal = r"これは\c[4]\V[12]回目の遠征\c[0]です。"
        plain = r"残りは\V[9]回です。"
        prev = r"今は\V[8]回目の調査。"
        stale = r"目前是\V[8]第回的调查。"
        self.messages(ordinal, plain, prev)
        self.table.write_text(json.dumps({prev:stale}), "utf8")
        got = self.translate({"これは@@RPG0@@@@RPG1@@回目の遠征@@RPG2@@です。":
                              "这是@@RPG0@@@@RPG1@@第回的远征@@RPG2@@。", "残りはX回です。":"还剩X次。"})
        self.assertEqual([r"这是\c[4]第\V[12]次的远征\c[0]。",r"还剩\V[9]次。",stale],got)
        self.assertIn("序数语序待核", rm_text_review.display_warnings(prev,stale))
        self.assertNotIn("序数语序待核", rm_text_review.display_warnings(ordinal,got[0]))
        for source,value in [(r"あと\V[1]回の予定",r"还剩\V[1]次的计划"),
                             (r"\V[2]回目の記録",r"第\V[2]次的记录"),
                             (r"\\V[2]回目の記録",r"\\V[2]第回的记录"),
                             (r"\V[2]回目・\V[2]回",r"\V[2]第回和\V[2]次")]:
            self.assertEqual(value, direct.runtime_ordinals(source, value))
        with patch.object(local_qwen,"translate_chat",return_value=["这是X第回的登山。"]):
            self.assertEqual(r"这是第\v[3]次的登山。\|",direct._recover_display_text(
                "", "", "sakura", r"これは\v[3]回目の登山です。\|", {}, "", mode="control",
                actor_runtime=False, contexts=None))

    def test_only_consistent_independent_katakana_headers_recover_the_untranslated_title(self):
        missing = r"\c[2]ルミナ\c[0]" + "\n" + r"明日また来るよ。\|"
        conflict = "カリン\nここで待とう。"
        single = "ミカサ\nどこへ行く？"
        later = {"ルミナ\n戻ったよ。":"露米娜\n我回来了。", "ルミナ\n大丈夫？":"露米娜\n没事吧？",
                 "カリン\nおはよう。":"卡琳\n早上好。","カリン\n待って！":"花凛\n等等！",
                 "ミカサ\n行こう。":"美笠\n走吧。"}
        self.messages(missing, conflict, single, *later)
        bad = "@@RPG0@@ルミナ@@RPG1@@\n明日また来るよ。@@RPG2@@"
        answers = {**later, bad:"@@RPG0@@ルミナ@@RPG1@@\n我明天再来。@@RPG2@@",
                   conflict:"カリン\n在这儿等吧。",single:"ミカサ\n要去哪里？"}
        got = self.translate(answers)
        self.assertEqual([r"\c[2]露米娜\c[0]",r"我明天再来。\|",*conflict.splitlines(),*single.splitlines()],got[:6])
        report = json.loads((self.work / "translation-quality.json").read_text("utf8"))
        self.assertEqual(1,sum(item.get("recovered")=="speaker" for item in report["items"]))
        self.assertEqual(2,report["summary"]["attention"])
        self.assertEqual(["卡琳","花凛"],[got[10],got[12]])

    def test_guarded_retry_preserves_physical_rows_pauses_and_fixed_only_spans(self):
        source = r"\C[2]\N[3]\C[0]" + "\r\n\r\n　" + r"鍵を探せ。\|\|急げ！\!"
        with patch.object(local_qwen, "translate_chat", return_value=["找到钥匙。\n快点！"]) as model:
            got = direct._recover_display_text("", "", "sakura", source, {}, "", mode="control",
                                               actor_runtime=False, contexts=None)
            self.assertEqual(r"\C[2]\N[3]\C[0]" + "\r\n\r\n　" + r"找到钥匙。\|\|快点！\!", got)
            self.assertEqual(["鍵を探せ。\n急げ！"], model.call_args.args[3])
        with patch.object(local_qwen, "translate_chat", return_value=["那就去市集吧！"]):
            got = direct._recover_display_text("", "", "sakura", r"「じゃあ市場に行こう！」\|\|", {}, "",
                                               mode="control", actor_runtime=False, contexts=None)
            self.assertEqual(r"「那就去市集吧！」\|\|",got)

    def test_guarded_retry_rejects_new_codes_wrong_scope_and_variable_damage(self):
        original = r"\c[3]鍵\c[0]は\V[7]個です。\|\|" + "\n" + r"あと\V[8]秒です。"
        for value in ("「钥匙」有X个。\n还剩Y秒。", "「钥匙」有X个。\n还剩Y秒。\\!",
                      "「钥匙」有X个。\n还剩Y秒。%1", "「钥匙」有X个。\n还剩Y秒。{title}",
                      "钥匙有X个。\n还剩Y秒。", "「」钥匙有X个。\n还剩Y秒。",
                      "「钥匙」有X个。还剩Y秒。", "「钥匙」有Y个。\n还剩X秒。",
                      "「钥匙」有X秒。\n还剩Y个。", "「钥匙」有XX个。\n还剩Y秒。",
                      "「钥匙」有5个。\n还剩Y秒。", "「钥匙」有X个。\n还剩Y秒。@@RPG0@@",
                      "「钥匙」有X个。\n还剩Y秒。\\q", "「钥匙」有X个。\n还剩Y秒だ。"):
            with self.subTest(value=value), patch.object(local_qwen,"translate_chat",return_value=[value]) as call:
                actual = direct._recover_display_text("", "", "sakura", original, {}, "", mode="control",
                                                       actor_runtime=False, contexts=None)
                self.assertEqual(1, call.call_count)
                self.assertEqual(r"\c[3]钥匙\c[0]有\V[7]个。\|\|" + "\n" + r"还剩\V[8]秒。"
                                 if value == "「钥匙」有X个。\n还剩Y秒。" else None, actual)
        for source in (r"\\N[2]は誰？\|", r"次へ\Foo[1]。\!", r"\C[4]声を聞いた。\C[0]{hero}"):
            with patch.object(local_qwen,"translate_chat") as call:
                self.assertIsNone(direct._recover_display_text("", "", "sakura", source, {}, "", mode="control",
                                                               actor_runtime=False, contexts=None))
                call.assert_not_called()

    def test_colour_alone_cannot_replace_the_instruction_but_its_verb_can_move(self):
        for src, answer, expected in [
            (r"\C[2]鍵\C[0]を探してください。\|\|", "「钥匙」", None),
            (r"\c[1]鍵\c[0]を拾って、\c[2]城\c[0]へ行ってください。", "「钥匙」「城」", None),
            (r"\c[2]\V[7]人\c[0]まで利用できます。", "「X人」。", None),
            (r"\C[2]鍵\C[0]を探してください。\|\|", "请找到「钥匙」。", r"请找到\C[2]钥匙\C[0]。\|\|"),
            (r"\c[1]鍵\c[0]を拾って、\c[2]城\c[0]へ行ってください。", "捡起「钥匙」，前往「城堡」。",
             r"捡起\c[1]钥匙\c[0]，前往\c[2]城堡\c[0]。"),
            (r"\c[4]移動速度\c[0]\|", "「移动速度」", r"\c[4]移动速度\c[0]\|")]:
            with self.subTest(src=src,answer=answer), patch.object(local_qwen,"translate_chat",return_value=[answer]):
                self.assertEqual(expected, direct._recover_display_text("", "", "sakura",src,{}, "",
                                 mode="control",actor_runtime=False,contexts=None))

    def test_missing_action_in_a_well_formed_first_reply_only_retries_the_new_row(self):
        src = r"\c[2]鍵\c[0]を探せ。"
        prev = r"\c[2]鍵\c[0]を売ってください。"
        old = r"\c[2]钥匙\c[0]"
        self.messages(src,prev)
        self.table.write_text(json.dumps({prev:old}),"utf8")
        answers = {"@@RPG0@@鍵@@RPG1@@を探せ。":"@@RPG0@@钥匙@@RPG1@@", "「鍵」を探せ。":"找到「钥匙」。"}
        self.assertEqual([r"找到\c[2]钥匙\c[0]。",old],self.translate(answers))
        self.assertEqual(list(answers),self.requests)
        self.assertIn("强调之外的正文待核",rm_text_review.display_warnings(prev,old))

    def test_one_retry_for_spoken_echo_or_sustained_sound_never_approves_a_runaway(self):
        repeated = "逃げろ！\n" + "あ"*11
        self.messages("こんにちは。", "止まれ！", repeated, "ﾊﾞｽに乗る。")
        answers = {"こんにちは。":["你好。"], "止まれ！":["止まれ！","停下！"],
                   repeated:["快逃！\n"+"啊"*12,"快逃！\n啊啊啊！"],
                   "ﾊﾞｽに乗る。":["坐ﾊﾞｽ。","啊"*120,"啊"*120]}
        class Replies:
            def __getitem__(self, text):
                return answers[text].pop(0)
        self.assertEqual(["你好。","停下！","快逃！","啊啊啊！","ﾊﾞｽに乗る。"], self.translate(Replies()))
        self.assertEqual(7, len(self.requests))
        self.assertEqual(["ﾊﾞｽに乗る。"], self.review_requests)

    def test_display_kana_halfwidth_plugin_and_formatting_have_distinct_review_paths(self):
        self.messages("ﾂﾂﾞｸ", "風が吹いて\n雨になった。", "沈黙。\n……")
        file = self.data / "CommonEvents.json"
        events = json.loads(file.read_text("utf8"))
        original = r"\C[5]英雄\C[0]の名前を決めよう。"
        plugin = dict(code=357, indent=0, parameters=["TextPicture", "set", "説明",
                      {"text":original, "font":"ゴシック"}])
        events[1]["list"].append(plugin)
        file.write_text(json.dumps(events), "utf8")
        before = {"風が吹いて\n雨になった。": "起风下雨了\n。", "沈黙。\n……": "沉默。\n……",
                  original: r"请给英雄\C[5]起名字。\C[0]"}
        self.table.write_text(json.dumps(before), "utf8")
        self.assertEqual(["未完待续", "起风下雨了", "。", "沉默。", "……"], self.translate({"ﾂﾂﾞｸ": "未完待续"}))
        editor = rm_text_review.load(self.source, self.dest, self.work)
        problems = {r["source"]:r["warnings"] for r in editor.rows(problems_only=True)}
        self.assertIn("断行待核", problems["風が吹いて\n雨になった。"])
        self.assertIn("强调范围待核", problems[original])
        self.assertNotIn("沈黙。\n……", problems)
        self.assertEqual({**before, "ﾂﾂﾞｸ": "未完待续"}, editor.translations)
        editor.set_translation(original, r"请给\C[5]英雄\C[0]取名。", scope="location")
        editor.apply()
        self.assertNotIn("强调范围待核", review_quality.inspect_game(editor)["counts"])
        self.assertEqual({"text": r"请给\C[5]英雄\C[0]取名。", "font":"ゴシック"},
                         json.loads((self.dest / "data/CommonEvents.json").read_text("utf-8-sig"))[1]["list"][-1]["parameters"][3])

    def test_new_position_choices_do_not_change_the_same_line_in_a_conversation_or_a_legacy_job(self):
        defer = "今は止めておく"
        self.messages(defer)
        file = self.data / "CommonEvents.json"
        events = json.loads(file.read_text("utf8"))
        def cmd(code, *args, level=0):
            return dict(code=code, indent=level, parameters=list(args))
        for action, step in (("闘いを挑む",301), ("購入する",302), ("話す",101)):
            events[1]["list"].extend([cmd(102, [action,defer], -2, 0, 2, 0), cmd(402,0,action),
                        cmd(step,0,1,False,False,level=1), cmd(0,level=1), cmd(402,1,defer),
                        cmd(0,level=1), cmd(404)])
        file.write_text(json.dumps(events), "utf8")
        replies = {defer:"现在先不说了", "闘いを挑む":"发起挑战", "購入する":"购买", "話す":"交谈"}
        self.assertEqual(["现在先不说了"], self.translate(replies))
        def choices():
            lst = json.loads((self.dest / "data/CommonEvents.json").read_text("utf-8-sig"))[1]["list"]
            self.assertEqual([c for c in events[1]["list"] if c["code"]==402], [c for c in lst if c["code"]==402])
            return [c["parameters"][0][1] for c in lst if c["code"]==102]
        expected = ["暂不挑战", "暂不购买", "现在先不说了"]
        self.assertEqual(expected, choices())
        editor = rm_text_review.load(self.source, self.dest, self.work)
        self.assertEqual(replies, editor.translations)
        editor.set_translation(defer, "稍后再战", scope="location", location=1)
        editor.keep_here(defer, location=2)
        editor.apply()
        self.translate({})
        self.assertEqual(["稍后再战",defer,"现在先不说了"], choices())
        editor = rm_text_review.load(self.source, self.dest, self.work)
        for ordinal in (1,2):
            editor.revert(defer, scope="location", location=ordinal)
        editor.apply()
        self.assertEqual(expected, choices())
        editor.state.pop("initial_context", None)
        editor.save()
        editor.apply()
        self.translate({})
        self.assertEqual(["现在先不说了"]*3, choices())
        editor = rm_text_review.load(self.source, self.dest, self.work)
        self.assertEqual([1,2], [r["ordinal"] for r in editor.rows(problems_only=True) if r["source"] == defer])

    def test_quoted_name_variants_need_contiguous_independent_support_in_one_page(self):
        turns = ["おはよう。","山に登ろう。","休みましょう。","雨が降ってきた。","帰ろう。"]
        chinese = ["早上好。","一起去爬山吧。","莉娜也要休息。","下雨了。","回去吧。"]
        sources = ["リイナ\n「"+s+"」" for s in turns]
        replies = {s:("莉娜" if i==2 else "丽娜")+"\n“"+chinese[i]+"”" for i,s in enumerate(sources)}
        self.messages(*sources)
        path=self.data/"CommonEvents.json"
        cmds=json.loads(path.read_text("utf8"))[1]["list"]
        # Same source and spelling on a different page, plus a command boundary on the last page.
        pages=[cmds,cmds[6:9],cmds[:9],cmds[:6]+[dict(code=230,indent=0,parameters=[30])]+cmds[6:]]
        entries=[dict(list=page) for page in pages]
        self.messages("出発した。")
        replies["出発した。"]="出发了。"
        file=self.data/"Map015.json"
        file.write_text(json.dumps({"events":[None,dict(id=1,name="EV001",pages=entries)]}),"utf8")
        self.translate(replies)
        def read():
            pages=json.loads((self.dest/"data/Map015.json").read_text("utf-8-sig"))["events"][1]["pages"]
            return [[c["parameters"][0] for c in page["list"] if c["code"]==401] for page in pages]
        values=read()
        self.assertEqual(["丽娜"]*5,values[0][::2])
        self.assertEqual("“莉娜也要休息。”",values[0][5])
        self.assertEqual(["莉娜"],values[1][::2])
        self.assertEqual(["丽娜","丽娜","莉娜"],values[2][::2])
        self.assertEqual("莉娜",values[3][4])
        review=rm_text_review.load(self.source,self.dest,self.work)
        self.assertEqual(replies[sources[2]],review.translations[sources[2]])
        flagged=[r for r in review.rows(problems_only=True) if "同页署名不一致" in r["warnings"]]
        self.assertEqual({"event:1:page:2","event:1:page:3"},{r["location"]["owner"] for r in flagged})
        self.assertEqual(8,len(flagged))
        review.set_translation(sources[2],"理娜\n“我累了。”",scope="location",location=0)
        review.apply()
        self.translate({})
        self.assertEqual(["理娜","“我累了。”"],read()[0][4:6])
        self.assertEqual("莉娜",read()[1][0])

    def test_ambiguous_plate_spellings_and_historical_dialogue_are_only_flagged(self):
        turns=["アリサ\n「"+s+"」" for s in ("逃げろ！","戻れ！","じっとして。","待って！","急げ！")]
        texts=["快逃！","回来！","别动。","等等！","快点！"]
        for labels in (["艾丽莎","艾莉莎","爱丽莎"],["艾丽莎","艾丽莎","艾莉莎","艾丽莎","艾丽莎"]):
            active=turns[:len(labels)]
            self.messages(*active)
            history={s:n+"\n“"+t+"”" for s,n,t in zip(active,labels,texts)}
            self.table.write_text(json.dumps(history),"utf8")
            self.assertEqual(labels,self.translate({})[::2])
            review=rm_text_review.load(self.source,self.dest,self.work)
            self.assertEqual(len(active),sum("同页署名不一致" in row["warnings"] for row in review.rows(problems_only=True)))
            self.assertEqual(history,review.translations)

    def test_missing_choice_action_retries_only_the_phrase_and_never_changes_branch_keys(self):
        src="手を振る（笑）"
        second="帰る（冗談）"
        self.messages("始めよう。")
        path=self.data/"CommonEvents.json"
        events=json.loads(path.read_text("utf8"))
        events[1]["list"].extend([dict(code=102,indent=0,parameters=[[src,second],-2,0,2,0]),
                                  dict(code=402,indent=0,parameters=[0,src]),dict(code=402,indent=0,parameters=[1,second]),
                                  dict(code=404,indent=0,parameters=[])])
        path.write_text(json.dumps(events),"utf8")
        self.translate({"始めよう。":"开始吧。",src:"(笑)",second:"（玩笑）","手を振る":"挥挥手","帰る":"（玩笑）"})
        cmds=json.loads((self.dest/"data/CommonEvents.json").read_text("utf-8-sig"))[1]["list"]
        self.assertEqual([["挥挥手（笑）",second]],[c["parameters"][0] for c in cmds if c["code"]==102])
        self.assertEqual([src,second],[c["parameters"][1] for c in cmds if c["code"]==402])
        self.assertEqual(5,len(self.requests))
        self.assertEqual([second],self.review_requests)
        self.assertEqual("",json.loads(self.table.read_text("utf8"))[second])

    def test_choice_note_controls_terms_mixed_context_and_old_decisions(self):
        for src,value in [("（笑）","(笑)"),("（手を振る）","（挥手）"),("30（コイン）","(金币)"),
                          ("MP（20）","(20)"),("食べる（10）","吃（10）"),("炎の剣（装備）","火焰剑（装备）")]:
            self.assertFalse(direct.missing_choice_action(src,value))
        self.assertFalse(direct.missing_choice_action("呼び出す（特技）","(招式)",
                         [{"source":"呼び出す（特技）","target":"(招式)"}]))
        shared="手を振る（笑）"
        old="踊る（冗談）"
        self.messages(shared,"出発する。")
        path=self.data/"CommonEvents.json"
        events=json.loads(path.read_text("utf8"))
        events[1]["list"].append(dict(code=102,indent=0,parameters=[[shared,old],-2,0,2,0]))
        path.write_text(json.dumps(events),"utf8")
        self.table.write_text(json.dumps({old:"(玩笑)"}),"utf8")
        self.assertEqual(["(笑)","出发。"],self.translate({shared:"(笑)","出発する。":"出发。"}))
        def buttons():
            items=json.loads((self.dest/"data/CommonEvents.json").read_text("utf-8-sig"))[1]["list"]
            return items[-1]["parameters"][0]
        self.assertEqual([shared,"(玩笑)"],buttons())
        state=rm_text_review.load(self.source,self.dest,self.work)
        self.assertIn("选项只剩括注",next(r["warnings"] for r in state.rows() if r["source"]==old))
        state.set_translation(old,"（起舞）",scope="location")
        state.apply()
        self.translate({})
        self.assertEqual([shared,"（起舞）"],buttons())

    def test_durable_names_and_single_corrected_location_win_on_resume(self):
        name = "風ケ谷香織"
        (self.data / "Enemies.json").write_text(json.dumps([None,dict(id=1,name=name)]),"utf8")
        header = "風ヶ谷香織\n戻ったぞ。"
        other = "風ケ谷さんを待つ。"
        old = "風ヶ谷さんに会う。"
        self.messages(header,other,old,"風谷の駅。")
        self.table.write_text(json.dumps({old:"去见风谷同学。"}), "utf8")
        replies = {name:"风之谷香织", header:"风谷香织\n我回来了。", other:"等风谷同学。",
                   "風谷の駅。":"风谷车站。"}
        lines = self.translate(replies)
        self.assertEqual(["风之谷香织","我回来了。","等风之谷同学。","去见风谷同学。","风谷车站。"], lines)
        state = rm_text_review.load(self.source,self.dest,self.work)
        self.assertEqual("去见风谷同学。", state.translations[old])
        self.assertTrue(any("姓名" in flag for r in state.rows(problems_only=True)
                            if r["source"]==old for flag in r["warnings"]))
        state.set_translation(header,"风谷小姐\n回来了。",scope="location")
        state.apply()
        self.assertEqual(["风谷小姐","回来了。",*lines[2:]],self.translate({}))
        state = rm_text_review.load(self.source,self.dest,self.work)
        state.revert(header,scope="location")
        state.apply()
        self.assertEqual(lines,self.translate({}))

    def test_neutral_fallback_and_distinct_context_translations_check_the_same_headers(self):
        short, line = "原田理沙\nぺっ！", "風ヶ谷香織\nここか。"
        (self.data / "Enemies.json").write_text(json.dumps(
            [None,dict(id=1,name="原田理沙"),dict(id=2,name="風ケ谷香織")]),"utf8")
        self.messages("昨日。",short,line,"今日。",short,line,"明日。")
        self.table.write_text(json.dumps({"昨日。":"昨天。","今日。":"今天。","明日。":"明天。",
                                          "原田理沙":"原田理纱","風ケ谷香織":"风之谷香织"}),"utf8")
        variants = iter(["风谷香织\n在这里吗？","风谷香织\n就在这儿。"])
        def reply(url,payload,key,**kwargs):
            prompt = payload["messages"][-1]["content"]
            if prompt.endswith(short):
                value = "原田理沙\n呸！"
            else:
                self.assertTrue(prompt.endswith(line))
                value = next(variants) if "翻译参考" in prompt else "风之谷香织\n这里吗？"
            return {"choices":[{"message":{"content":value}}]}
        with patch.object(local_qwen,"post_chat",side_effect=reply):
            self.assertEqual(0,rm.translate_one(self.source,dry_run=False,engine="local"))
        state = rm_text_review.load(self.source,self.dest,self.work)
        self.assertEqual("原田理沙\n呸！",state.translations[short])
        self.assertEqual(["风之谷香织\n在这里吗？","风之谷香织\n就在这儿。"],
                         [r["translation"] for r in state.rows() if r["source"]==line])
