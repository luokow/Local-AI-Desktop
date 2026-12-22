import json
import os
import hashlib
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

import one_click_rm as rm


class GameOutputTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pack = self.root / "tool-pack"
        self.pack.mkdir()
        patcher = patch.object(rm, "PACK", self.pack)
        patcher.start()
        self.addCleanup(patcher.stop)

    def game(self, owner, folder="Game"):
        root = self.root / owner / folder
        (root / "data").mkdir(parents=True)
        (root / "data/System.json").write_text(json.dumps({"gameTitle": owner}), encoding="utf-8")
        return root

    def run_task(self, source):
        self.assertEqual(rm.translate_one(source, dry_run=False, engine="local"), 0)
        return rm.dest_folder(source)

    def test_picture_choices_stay_bound_after_writing_and_reopening(self):
        import rm_text_review
        game = self.game("旅の朝")
        labels = ["続ける", "終わる"]
        entries = [json.dumps({"選択肢名": s, "画像": str(i)}) for i, s in enumerate(labels)]
        def cmd(code, *args, level=0):
            return dict(code=code, indent=level, parameters=list(args))
        menu = [cmd(102, labels, -2, 0, 2, 0), cmd(402, 0, labels[0]), cmd(351, level=1),
                cmd(402, 1, labels[1]), cmd(354, level=1), cmd(404), cmd(0)]
        plugin = cmd(357, "Button", "set", "表示", {"choices":json.dumps(entries)})
        events = [None, dict(id=1, list=[plugin, *menu]), dict(id=2, list=menu)]
        (game/"data/CommonEvents.json").write_text(json.dumps(events), "utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"旅の朝":"旅途的早晨", "続ける":"继续", "終わる":"结束"}),"utf8")
        self.run_task(game)
        for step in range(2):
            saved = json.loads((dest/"data/CommonEvents.json").read_text("utf-8-sig"))
            self.assertEqual(saved[1], events[1])
            self.assertEqual(saved[2]["list"][0]["parameters"][0], ["继续", "结束"])
            if not step:
                receipt = rm_text_review.load(game, dest, work).apply()
                self.assertEqual(receipt["changed_locations"], 3)

    def test_resume_keeps_saved_actor_dialogue_and_locked_location_even_after_failure(self):
        import rm_text_review
        game = self.game("Alpha")
        actor, opening, pending = r"\N[3]くんも来た。", "おはよう。", "待って。"
        messages = []
        for text in (actor, opening, pending):
            messages.extend([dict(code=101, parameters=["", 0, 0, 2]), dict(code=401, parameters=[text])])
        (game/"data/CommonEvents.json").write_text(json.dumps([None, dict(id=1, list=messages)]), "utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        rm.copy_game(game, dest)
        (work/"source.txt").write_text(str(game), "utf8")
        old = {actor: r"\N[3]君也来了。", opening: "早。", pending: ""}
        _, locations = rm.rm_embed.extract_game(game/"data")
        (work/"locations.json").write_text(json.dumps({"locations": locations}), "utf8")
        table = work/"ManualTransFile.json"
        table.write_text(json.dumps(old), "utf8")
        editor = rm_text_review.load(game, dest, work)
        editor.set_translation(opening, "早上好。", scope="location")
        editor.apply()
        with (patch.object(rm.local_qwen, "probe", return_value=(True, "")),
              patch.object(rm.translate_direct, "_call_with_retry", side_effect=[[""], ["等等。"]]) as request):
            for code, value in ((1, ""), (0, "等等。")):
                self.assertEqual(code, rm.translate_one(game, dry_run=False, engine="local"))
                self.assertEqual([pending], request.call_args.args[3])
                self.assertEqual({**old, pending: value}, json.loads(table.read_text("utf8")))
                current = rm_text_review.load(game, dest, work)
                self.assertTrue(next(iter(current.state["overrides"].values()))["locked"])
                written = json.loads((dest/"data/CommonEvents.json").read_text("utf8"))[1]["list"]
                self.assertEqual([old[actor], "早上好。"], [written[i]["parameters"][0] for i in (1, 3)])
                row = next(r for r in current.rows() if r["source"] == actor)
                self.assertIn("角色名与相邻称呼待核", row["warnings"])

    def test_resuming_old_index_counts_new_picture_rejections_separately_from_saved_work(self):
        import rm_text_review
        from memory_window import place
        game = self.game("旧画面")
        data = game / "data/CommonEvents.json"
        source = "続けよう。"
        old = [{"code": 101, "parameters": ["", 0, 0, 2, ""]}, {"code": 401, "parameters": [source]}]
        pictures = [{"code": 357, "parameters": ["TextPicture", "set", "表示", {"text": text}]}
                    for text in ("春を待つ。", "風の音。", "星の声。", "次の町へ。")]
        data.write_text(json.dumps([None, {"id": 1, "list": old + pictures}]), "utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        table = work / "ManualTransFile.json"
        table.write_text(json.dumps({"旧画面": "老画面", source: "继续。"}), "utf8")
        loc = {"file": "CommonEvents.json", "kind": "message", "owner": "common:1", "index": 0,
               "count": 1, "speaker": "", "before": [], "after": [], "following": []}
        (work/"locations.json").write_text(json.dumps({"locations": {source: [loc]}}), "utf8")
        rm.copy_game(game, dest)
        (work/"source.txt").write_text(str(game), "utf8")
        rm_text_review.load(game, dest, work).set_translation(source, "继续走吧。", scope="location")
        with (patch.object(rm.local_qwen, "probe", return_value=(True, "")),
              patch.object(rm.local_qwen, "fill_chunk", return_value=1),
              patch.object(rm.local_qwen, "PROGRESS_JSONL", True),
              patch.object(rm.local_qwen, "emit") as emit,
              patch.object(rm.local_qwen, "post_chat", side_effect=TimeoutError("offline")) as second,
              patch.object(rm.translate_direct, "_call_with_retry",
                           side_effect=[["在等は春天"], ["风の声音"], ["星の声音"], ["去下一座城镇。"]]) as calls):
            self.run_task(game)
        self.assertEqual(4, calls.call_count)
        self.assertEqual(1, second.call_count)
        review = rm_text_review.load(game, dest, work)
        self.assertEqual("继续。", review.translations[source])
        written = json.loads((dest/"data/CommonEvents.json").read_text("utf8"))[1]["list"]
        self.assertEqual("继续走吧。", written[1]["parameters"][0])
        self.assertEqual(written[2:5], pictures[:3])
        self.assertEqual("去下一座城镇。", written[-1]["parameters"][3]["text"])
        receipt = emit.call_args.kwargs
        self.assertEqual((3, 6, 0), (receipt["done"], receipt["total"], receipt["empty"]))
        self.assertIn("本轮续译处理 4 条，新增 1 条，未采用 3 条", receipt["message"])
        row = next(row for row in review.rows() if row["source"] == "星の声。")
        self.assertIn("TextPicture.set.text", place(row))

    def test_window_titles_follow_only_the_written_game_title_and_can_be_undone(self):
        import rm_text_review
        game = self.game("物語")
        package = '{"name":"save-id","window":{"width":816, "title":"物語"},"note":"物語"}\r\n'
        index = '<html><head><title>物語</title></head>\r\n<body>物語</body></html>'
        (game/"package.json").write_bytes(package.encode("utf-8-sig"))
        (game/"index.html").write_bytes(index.encode("utf8"))
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"物語":"故事 & 传说"}),"utf8")
        self.run_task(game)
        self.assertEqual(package.replace('"title":"物語"', '"title":"故事 & 传说"').encode("utf-8-sig"),
                         (dest/"package.json").read_bytes())
        self.assertEqual(index.replace(">物語</title>",">故事 &amp; 传说</title>").encode("utf8"),
                         (dest/"index.html").read_bytes())
        editor = rm_text_review.load(game,dest,work)
        editor.set_translation("物語","新传说")
        editor.apply()
        self.assertEqual("新传说",json.loads((dest/"package.json").read_text("utf-8-sig"))["window"]["title"])
        (dest/"index.html").write_text("<title>自己改的窗口</title>","utf8")
        editor.keep("物語")
        editor.apply()
        self.assertEqual((game/"package.json").read_bytes(), (dest/"package.json").read_bytes())
        self.assertEqual("<title>自己改的窗口</title>",(dest/"index.html").read_text("utf8"))
        self.assertEqual(index.encode("utf8"),(game/"index.html").read_bytes())
        self.assertEqual(package.encode("utf-8-sig"),(game/"package.json").read_bytes())

    def test_mv_window_keeps_a_different_title_or_custom_launch_settings(self):
        game = self.game("星の物語")
        (game/"www").mkdir()
        (game/"data").rename(game/"www/data")
        (game/"package.json").write_text('{"window":{"title":"Launcher v1"},"name":"key"}', "utf8")
        (game/"www/index.html").write_text("<head><title>星の物語</title></head>","utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"星の物語":"星之传说"}),"utf8")
        self.run_task(game)
        self.assertEqual("<head><title>星之传说</title></head>",(dest/"www/index.html").read_text("utf8"))
        self.assertEqual((game/"package.json").read_bytes(),(dest/"package.json").read_bytes())
        (dest/"www/index.html").write_text("<head><title>星の物語</title></head><!-- custom -->","utf8")
        self.run_task(game)
        self.assertTrue((dest/"www/index.html").read_text("utf8").endswith("星の物語</title></head><!-- custom -->"))

    def test_ready_means_the_checked_copy_and_saved_art_are_complete_before_discovery(self):
        import rm_ui_session
        game = self.game("Alpha")
        (game/"Game.exe").write_bytes(b"demo")
        (game/"data/System.json").write_text(json.dumps({"terms":{"commands":["戻る","次へ"]}}), "utf8")
        (game/"save").mkdir()
        (game/"save/file1.rmmzsave").write_bytes(b"chapter2")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"戻る":"返回","次へ":"下一步"}), "utf8")
        steps = []
        def prepare(*_):
            (dest/"confirmed.dat").write_bytes(b"confirmed")
            steps.append("restored")
            return dict(applied=1, kept=0, skipped=0, resolved={"confirmed":"ok"}, terms={})
        def event(kind, phase, **payload):
            if payload.get("outcome")=="game_ready":
                steps.append(("ready", kind, phase, payload["output"], (dest/"confirmed.dat").read_bytes(),
                              (dest/"点我打开中文版.bat").exists(), (dest/"复核游戏正文.bat").exists(),
                              json.loads((dest/"data/System.json").read_text("utf-8-sig"))["terms"]["commands"]))
            if kind=="done":
                steps.append("done")
        def inspect(*args, **kwargs):
            steps.append("scan")
            return dict(status="skipped", message="测试")
        with patch.object(rm_ui_session, "prepare", side_effect=prepare), \
                patch("rm_ui_autoflow.run_review", side_effect=inspect), patch.object(rm.local_qwen,"emit",side_effect=event):
            self.run_task(game)
        self.assertEqual(["restored", ("ready","phase","inject",str(dest),b"confirmed",True,True,["返回","下一步"]),
                          "scan","done"],steps)
        self.assertEqual(b"chapter2",(game/"save/file1.rmmzsave").read_bytes())
        self.assertEqual(b"chapter2",(dest/"save/file1.rmmzsave").read_bytes())

    def test_stock_prompts_are_location_specific_and_preserve_existing_decisions(self):
        import rm_stock_text
        import translation_memory
        yes = {"kind":"choice","after":["はい","いいえ"],"choice":0}
        no = {**yes,"choice":1}
        message = {"kind":"message","before":[]}
        pair = {"はい":[yes], "いいえ":[no]}
        self.assertEqual({"はい":"是","いいえ":"否"},rm_stock_text.suggestions(pair,[]))
        self.assertEqual({},rm_stock_text.suggestions({"はい":[yes,message],"いいえ":[message]},[]))
        self.assertEqual({},rm_stock_text.suggestions({"はい":[{**yes,"after":["はい","逃げる"]}]},[]))
        self.assertNotIn("いいえ",rm_stock_text.suggestions(pair,[dict(source="いいえ",target="不要")]))
        key = "%1の%2が %3 増えた！"
        loc = {"kind":"termMessage","key":"actorGain","file":"System.json"}
        for other in (message, {**loc,"file":"Custom.json"}, {**loc,"key":"actorLoss"}):
            self.assertEqual({},rm_stock_text.suggestions({key:[loc,other]},[]))
        self.assertEqual({},rm_stock_text.suggestions({key:[loc]},[dict(source="増えた",target="上升")]))
        for src, value in rm_stock_text.all_pairs():
            with self.subTest(src=src):
                self.assertIsNone(rm.translate_direct._quality_reason(src, value, structured_game_text=True))
                self.assertTrue(rm.local_qwen.same_game_controls(src,value))
                self.assertEqual([],translation_memory.warnings(src,value))

    def test_native_menu_skills_and_states_need_no_model_or_manual_cleanup(self):
        game = self.game("Menu")
        commands = [""] * 26
        commands[11] = "オプション"
        commands[18:20] = ["ニューゲーム", "コンティニュー"]
        system = {"terms": {"commands": commands, "messages": {
            "saveMessage": "どのファイルにセーブしますか？", "loadMessage": "どのファイルをロードしますか？"}}}
        files = {"System": system, "Skills": [None, {"id":1, "message1":"%1は%2を行った！"},
                                              {"id":2, "message1":"%1は応援した！"}],
                 "States": [None, {"id":1, "message1":"%1は毒にかかった！", "message4":"%1の毒が消えた！"}]}
        for name, data in files.items():
            (game/f"data/{name}.json").write_text(json.dumps(data),"utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest,game)
        work.mkdir(parents=True)
        cache = work/"ManualTransFile.json"
        cache.write_text(json.dumps({"オプション":"个人选项"}),"utf8")
        with patch.object(rm.translate_direct,"translate_mapping",side_effect=AssertionError("no model needed")):
            self.run_task(game)
        def result(name):
            return json.loads((dest/f"data/{name}.json").read_text("utf-8-sig"))
        terms = result("System")["terms"]
        self.assertEqual(["新游戏","继续游戏"],terms["commands"][18:20])
        self.assertEqual("个人选项",terms["commands"][11])
        self.assertEqual({"saveMessage":"要保存到哪个存档位？","loadMessage":"要读取哪个存档？"},terms["messages"])
        self.assertEqual("%1使出了%2！",result("Skills")[1]["message1"])
        self.assertEqual("%1为同伴加油！",result("Skills")[2]["message1"])
        self.assertEqual("%1中毒了！",result("States")[1]["message1"])
        self.assertEqual("%1解毒了！",result("States")[1]["message4"])
        self.assertEqual(system,json.loads((game/"data/System.json").read_text("utf8")))
        self.assertEqual({},json.loads((work/"正文自动质检.json").read_text("utf8"))["counts"])

    def test_stock_fields_do_not_translate_game_specific_words_in_other_locations(self):
        import rm_stock_text
        row = dict(file="System.json",kind="terms",group="commands",index=18)
        battle = dict(file="Skills.json",kind="db",field="message1",id=4)
        poison = dict(file="States.json",kind="db",field="message4",id=4)
        for text, right, translated, wrong in (
            ("ニューゲーム",row,"新游戏",[dict(index=19),dict(group="params"),dict(file="Map001.json"),dict(kind="message")]),
            ("%1は%2を行った！",battle,"%1使出了%2！",[dict(field="message2"),dict(file="States.json")]),
            ("%1の毒が消えた！",poison,"%1解毒了！",[dict(field="message1"),dict(file="Skills.json")])):
            with self.subTest(text=text):
                self.assertEqual({text:translated},rm_stock_text.suggestions({text:[right]},[]))
                self.assertEqual({},rm_stock_text.suggestions({text:[right]},[dict(source=text,target="自定")]))
                self.assertEqual({},rm_stock_text.suggestions({text+"？":[right]},[]))
                for change in wrong:
                    self.assertEqual({},rm_stock_text.suggestions({text:[right,{**right,**change}]},[]))

    def test_resistance_and_immunity_descriptions_remain_distinct_and_field_scoped(self):
        import rm_stock_text
        where=dict(kind="db",file="Armors.json",field="description",id=500)
        partial="【装飾品】睡眠・沈黙・混乱・魅了・激昂に\nかかりにくくなる指輪。"
        complete="【装飾品】睡眠・沈黙・混乱・魅了・激昂を\n完全に防ぐ指輪。"
        short="【装飾品】毒・麻痺に、かかりにくくなる指輪。"
        entries={s:[where] for s in (partial,complete,short)}
        result=rm_stock_text.suggestions(entries,[])
        self.assertEqual(set(entries),set(result))
        for s in partial,short:
            self.assertIn("降低",result[s])
            self.assertIn("概率",result[s])
            self.assertNotIn("免疫",result[s])
        self.assertIn("免疫",result[complete])
        for s in partial,complete:
            for term in ["睡眠","沉默","混乱","魅惑","激昂","戒指"]:
                self.assertIn(term,result[s])
            self.assertEqual(1,result[s].count("\n"))
        for changed in (dict(field="name"),dict(file="Items.json"),dict(kind="message")):
            self.assertFalse(rm_stock_text.suggestions({partial:[where,{**where,**changed}]},[]))
        self.assertNotIn(partial,rm_stock_text.suggestions(entries,[dict(source="魅了",target="迷魂")]))
        self.assertFalse(rm_stock_text.suggestions({partial.replace("激昂","石化"):[where]},[]))

    def test_stock_names_require_the_matching_effect_on_every_record(self):
        import rm_stock_text
        poison = "敵全体を毒状態にする。"
        row = dict(kind="db", file="Skills.json", id=804, field="name")
        desc = {**row, "field":"description"}
        data = {"ポイズン":[row], poison:[desc]}
        self.assertEqual({"ポイズン":"施毒",poison:"使全体敌人中毒。"},rm_stock_text.suggestions(data,[]))
        for other in (dict(id=71),dict(file="Items.json"),dict(kind="message"),dict(field="note"),dict(id=None)):
            with self.subTest(other=other):
                self.assertNotIn("ポイズン",rm_stock_text.suggestions({"ポイズン":[row],poison:[{**desc,**other}]},[]))
        for bad in ({"ポイズン":[row]}, {"ポイズン":[row],"敵単体を回復する。":[desc]},
                    {**data,"別の効果":[desc]}, {**data,"ポイズン":[row,dict(kind="message")]},
                    {**data,"ポイズン":[row,{**row,"id":805}]},
                    {**data,"ポイズン":[{**row,"file":"Actors.json"}]}):
            self.assertNotIn("ポイズン",rm_stock_text.suggestions(bad,[]))
        self.assertNotIn("ポイズン",rm_stock_text.suggestions(data,[dict(source="ポイズン",target="VENOM")]))

    def test_equipment_and_spells_keep_their_rank_target_and_stat(self):
        import rm_stock_text
        for f,name,explanation,expected,meaning in (
            ("Skills","バーストⅡ","敵単体に防御無視のダメージを与える。","爆裂Ⅱ","无视防御，对单个敌人造成伤害。"),
            ("Skills","ニュークリアⅠ","敵全体に防御無視のダメージを与える。","核击Ⅰ","无视防御，对全体敌人造成伤害。"),
            ("Skills","スピンクラッシュ","敵全体に対して強攻撃を行う。","旋风重击","对全体敌人发动强力攻击。"),
            ("Skills","キュアーⅢ","味方全体の戦闘不能以外の状態異常を治療する。","净化Ⅲ","解除全体队友除无法战斗外的异常状态。"),
            ("Skills","レイズⅠ","味方単体を戦闘不能から復活させる。","复活Ⅰ","使一名无法战斗的队友复活。"),
            ("Items","マナアップ","最大ＭＰを１０ポイント上げる。","MP上限提升","提高10点MP上限。"),
            ("Items","ミラクルドロップ","ＨＰとＭＰを半分回復する。","奇迹之滴","恢复一半HP和MP。"),
            ("Skills","アイスⅡ","敵単体に氷属性のダメージを与える。","冰锥Ⅱ","对单个敌人造成冰属性伤害。"),
            ("Skills","ブリザードⅢ","敵全体に氷属性のダメージを与える。","暴风雪Ⅲ","对全体敌人造成冰属性伤害。"),
            ("Skills","アーマーカース","敵全体の防御力を下げる。\n２回まで重ねがけできる。","护甲诅咒","降低全体敌人的防御力。\n最多可叠加2次。"),
            ("Skills","ウェポンブレス","味方単体の攻撃力を上げる。\n２回まで重ねがけできる。","武器祝福","提高一名队友的攻击力。\n最多可叠加2次。"),
            ("Items","ラックアップ","運を３ポイント上げる。","幸运提升","提高3点幸运。"),
            ("Weapons","ロングソード","【剣】鋭い切れ味を誇る戦闘用の長剣。","长剑","【剑】剑刃锋利的战斗长剑。"),
            ("Armors","ポイズンガードＳ","【装飾品】毒・麻痺を完全に防ぐ指輪。","抗毒戒指S","【饰品】可免疫中毒和麻痹的戒指。")):
            with self.subTest(name=name):
                row = dict(kind="db",file=f+".json",id=29,field="name")
                locations = {name:[row],explanation:[{**row,"field":"description"}]}
                self.assertEqual({name:expected,explanation:meaning},rm_stock_text.suggestions(locations,[]))
                self.assertNotIn(name,rm_stock_text.suggestions(locations,[dict(source=name,target="自选")]))
                self.assertNotIn(name,rm_stock_text.suggestions({**locations,name:[{**row,"file":"Map001.json"}]},[]))

    def test_english_in_an_unconfirmed_item_name_is_reviewable_but_never_overwrites_the_cache(self):
        import rm_text_review
        game = self.game("Names")
        files = {
            "Skills": [None,{"id":1,"name":"ポイズン","description":"敵全体を毒状態にする。"},
                       {"id":2,"name":"シャドウダンス"},{"id":3,"name":"アイスブレス"},{"id":4,"name":"テスト"}],
            "Actors": [None,{"id":1,"name":"エリオット"}],
        }
        for file,rows in files.items():
            (game/f"data/{file}.json").write_text(json.dumps(rows),"utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest,game)
        work.mkdir(parents=True)
        cache = work/"ManualTransFile.json"
        custom = {"ポイズン":"POISON","シャドウダンス":"Shadow Dance","アイスブレス":"冰霜吐息","テスト":"HP","エリオット":"Elliot"}
        cache.write_text(json.dumps(custom),"utf8")
        with patch.object(rm.translate_direct,"translate_mapping",side_effect=AssertionError("no model needed")):
            self.run_task(game)
        self.assertEqual("POISON",json.loads((dest/"data/Skills.json").read_text("utf-8-sig"))[1]["name"])
        self.assertEqual("POISON",json.loads(cache.read_text("utf8"))["ポイズン"])
        q=json.loads((work/"正文自动质检.json").read_text("utf8"))
        self.assertEqual({"ポイズン","シャドウダンス"},{x["source"] for x in q["issues"] if x["kind"]=="名称疑为英文"})
        state=rm_text_review.load(game,dest,work)
        def flagged(terms=()):
            return {r["source"] for r in state.rows(problems_only=True,terms=terms) if "名称疑为英文" in r["warnings"]}
        self.assertEqual({"ポイズン"},flagged([dict(source="シャドウダンス",target="Shadow Dance")]))
        state.set_translation("ポイズン","POISON",lock=False)
        state.set_translation("シャドウダンス","DANCE",scope="location")
        self.assertEqual(set(),flagged())
        state.revert("シャドウダンス",scope="location")
        self.assertEqual({"シャドウダンス"},flagged())
        state.keep("シャドウダンス")
        self.assertEqual(set(),flagged())

    def test_unknown_ranked_names_are_checked_together_without_changing_manual_choices(self):
        import rm_text_review
        game = self.game("Series")
        names = {"ドラゴンブレスⅠ":"龙息Ⅰ", "ドラゴンブレスⅡ":"龙吼II",
                 "マナボルト１":"法力箭I", "マナボルト２":"法力箭2",
                 "スノーパウダーⅢ":"冰粉Ⅱ", "ブリザードⅡ":"暴风雪Ⅱ",
                 "サンダーⅠ":"落雷Ⅰ", "サンダーⅡ":"自定Ⅱ"}
        for file,keys in (("Skills",list(names)[:-1]),("Items",["サンダーⅡ"]),("Actors",["ドラゴンブレスⅠ"])):
            data=[None]+[dict(id=i,name=n) for i,n in enumerate(keys,1)]
            (game/f"data/{file}.json").write_text(json.dumps(data),"utf8")
        dest=rm.dest_folder(game)
        work=rm.work_folder(dest,game)
        work.mkdir(parents=True)
        cache=work/"ManualTransFile.json"
        cache.write_text(json.dumps(names),"utf8")
        with patch.object(rm.translate_direct,"translate_mapping",side_effect=AssertionError("no model needed")):
            self.run_task(game)
        review=rm_text_review.load(game,dest,work)
        def series(terms=()):
            return [(r["source"],r["file"],w) for r in review.rows(problems_only=True,terms=terms)
                    for w in r["warnings"] if w in {"同系列译名不一致","名称等级不符"}]
        different=[(s,"Skills.json","同系列译名不一致") for s in ("ドラゴンブレスⅠ","ドラゴンブレスⅡ")]
        rank=[("スノーパウダーⅢ","Skills.json","名称等级不符")]
        self.assertCountEqual(different+rank,series())
        self.assertCountEqual(rank,series([dict(source="ドラゴンブレスⅠ",target="龙息Ⅰ")]))
        self.assertEqual(names,json.loads(cache.read_text("utf8")))
        review.set_translation("ドラゴンブレスⅡ","龙吼II",scope="location")
        review.set_translation("スノーパウダーⅢ","冰粉Ⅱ",lock=False)
        self.assertEqual([],series())
        review.revert("ドラゴンブレスⅡ",scope="location")
        self.assertCountEqual(different,series())
        review.keep("ドラゴンブレスⅡ")
        self.assertEqual([],series())

    def test_stock_battle_template_precedes_model_and_rescues_invalid_cache_only_in_copy(self):
        import rm_text_review
        game = self.game("Stock")
        gain="%1の%2が %3 増えた！"
        loss="%1の%2が %3 減った！"
        other="%1は%2を使った！"
        messages={"actorGain":gain,"enemyGain":gain,"actorLoss":loss,"useItem":other}
        (game/"data/System.json").write_text(json.dumps({"terms":{"messages":messages}}),"utf8")
        data=[None,dict(id=1,message2="%1を眠らせた！")]
        (game/"data/States.json").write_text(json.dumps(data),"utf8")
        dest=rm.dest_folder(game)
        work=rm.work_folder(dest,game)
        work.mkdir(parents=True)
        table=work/"ManualTransFile.json"
        prior={gain:"%1的%2增加了！",other:"%1用上了%2。","%1を眠らせた！":"%1让%1睡着了！"}
        table.write_text(json.dumps(prior),"utf8")
        def copied():
            return json.loads((dest/"data/System.json").read_text("utf-8-sig"))["terms"]["messages"]
        with patch.object(rm.translate_direct,"translate_mapping",side_effect=AssertionError("no model needed")):
            for _ in range(2):
                self.run_task(game)
                self.assertEqual({"actorGain":"%1的%2增加了%3！","enemyGain":"%1的%2增加了%3！",
                                  "actorLoss":"%1的%2减少了%3！","useItem":prior[other]},copied())
                self.assertEqual("%1睡着了！",json.loads((dest/"data/States.json").read_text("utf-8-sig"))[1]["message2"])
                self.assertEqual({**prior,loss:"%1的%2减少了%3！"},json.loads(table.read_text("utf8")))
            editor=rm_text_review.load(game,dest,work)
            row=next(r for r in editor.rows() if r["source"]==gain)
            self.assertEqual("%1的%2增加了%3！",row["translation"])
            self.assertEqual(prior[gain],row["global_translation"])
            self.assertFalse(row["locked"] or row["global_locked"])
            editor.set_translation(gain,"%1的%2提升了%3！",scope="location",location=0)
            editor.keep(loss)
            editor.apply()
            self.run_task(game)
            self.assertEqual("%1的%2提升了%3！",copied()["actorGain"])
            self.assertEqual("%1的%2增加了%3！",copied()["enemyGain"])
            self.assertEqual(loss,copied()["actorLoss"])
        self.assertEqual(messages,json.loads((game/"data/System.json").read_text("utf8"))["terms"]["messages"])

    def test_body_check_reads_real_copy_and_keeps_uncertain_translations_for_review(self):
        game = self.game("Alpha")
        (game/"data/System.json").write_text(json.dumps({"terms":{"commands":["逃げる","防御","残り3個"]}}), "utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"逃げる":"逃跑","防御":"格挡","残り3個":"剩余两个"}),"utf8")
        with patch.dict(os.environ, HANHUA_GLOSSARY="防御=防卫"), patch.object(rm.local_qwen,"emit") as events:
            self.run_task(game)
        message = events.call_args.kwargs["message"]
        self.assertIn("正文核对 3/3 处",message)
        self.assertIn("术语待核",message)
        self.assertIn("数字变化",message)
        self.assertFalse(any(evt.kwargs.get("outcome")=="game_ready" for evt in events.call_args_list))
        self.assertEqual(["逃跑","格挡","剩余两个"],json.loads((dest/"data/System.json").read_text("utf-8-sig"))["terms"]["commands"])
        report = json.loads((work/"正文自动质检.json").read_text("utf8"))
        self.assertEqual({"数字变化":1,"术语待核":1},report["counts"])
        self.assertEqual(3,report["verified"])

    def test_exact_project_names_fill_missing_labels_without_changing_local_corrections(self):
        import rm_text_review
        game = self.game("Alpha")
        original = {"terms":{"commands":["スキルツリー","スキル","魔法"]}}
        (game/"data/System.json").write_text(json.dumps(original), "utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"魔法":"法术"}),"utf8")
        with patch.dict(os.environ,HANHUA_GLOSSARY="スキル=技能\nスキルツリー=旧名\nスキルツリー -> 星纹盘 #菜单\n魔法=魔术"), \
                patch.object(rm.translate_direct,"translate_mapping",side_effect=AssertionError("unneeded model request")):
            self.run_task(game)
            def copied():
                return json.loads((dest/"data/System.json").read_text("utf-8-sig"))["terms"]["commands"]
            self.assertEqual(["星纹盘","技能","法术"],copied())
            editor=rm_text_review.load(game,dest,work)
            editor.set_translation("スキルツリー","天赋盘",scope="location")
            editor.keep("スキル")
            editor.apply()
            self.run_task(game)
            self.assertEqual(["天赋盘","スキル","法术"],copied())
        self.assertEqual(original,json.loads((game/"data/System.json").read_text("utf8")))

    def test_missing_report_does_not_throw_away_the_game_or_claim_inspection(self):
        game = self.game("Alpha")
        with patch("review_quality.inspect_game",side_effect=ValueError("no report")), \
                patch.object(rm.local_qwen,"emit") as events:
            dest=self.run_task(game)
        self.assertIn("正文核对未完成",events.call_args.kwargs["message"])
        self.assertEqual("writeback_review",events.call_args.kwargs["outcome"])
        self.assertTrue((dest/"data/System.json").is_file())
        self.assertFalse(any(evt.kwargs.get("outcome")=="game_ready" for evt in events.call_args_list))

    def test_unreadable_copy_is_not_announced_as_playable(self):
        game=self.game("入口")
        (game/"Game.exe").write_bytes(b"demo")
        work=rm.work_folder(rm.dest_folder(game),game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"入口":"村口"}),"utf8")
        def corrupt(_source,dest,*args,**kwargs):
            (dest/"data/System.json").write_bytes(b"{")
            return ""
        with patch.object(rm,"publish_text_review",side_effect=corrupt), patch.object(rm.local_qwen,"emit") as events, \
                patch.object(rm,"log") as log:
            self.run_task(game)
        self.assertFalse(any(e.kwargs.get("outcome")=="game_ready" for e in events.call_args_list))
        self.assertEqual("writeback_review",events.call_args.kwargs["outcome"])
        self.assertNotIn("可以玩了",str(log.call_args_list))

    def test_replaying_the_same_already_written_copy_does_not_lose_ready_button(self):
        game=self.game("物語")
        (game/"Game.exe").write_bytes(b"demo")
        work=rm.work_folder(rm.dest_folder(game),game)
        work.mkdir(parents=True)
        (work/"ManualTransFile.json").write_text(json.dumps({"物語":"故事"}),"utf8")
        for _ in range(2):
            with patch.object(rm.local_qwen,"emit") as events:
                self.run_task(game)
            self.assertTrue(any(e.kwargs.get("outcome")=="game_ready" for e in events.call_args_list))
            self.assertEqual("writeback_complete",events.call_args.kwargs["outcome"])

    def test_regular_local_game_reviews_unknown_ui_after_body_and_reuses_same_copy(self):
        source = self.game("Alpha")
        media = source / "img" / "pictures"
        media.mkdir(parents=True)
        (media / "menu.png").write_bytes(b"sample")
        def review(source_root, dest, work, **kwargs):
            self.assertEqual(source_root, source)
            self.assertTrue((dest / "data" / "System.json").is_file())
            folder = work / "ui-review" / "new"
            folder.mkdir(parents=True,exist_ok=True)
            (folder/"index.html").write_text("<html>Preview</html>")
            info = {"total":1,"with_candidates":1,"draft_images":1,"errors":0}
            (folder/"report.json").write_text(json.dumps({"summary":info,"items":[]}))
            kwargs["progress"]("1 scan")
            return dict(status="ok",summary=info,report=str(folder/"report.json"),message="完成")
        with patch("rm_ui_autoflow.run_review", side_effect=review) as scan, patch.object(rm.local_qwen, "emit") as emit:
            dest = self.run_task(source)
            scan.assert_called_once()
            self.assertIn("预览 1", emit.call_args.kwargs["message"])
            self.assertTrue((dest / "贴图汉化报告.html").exists())
            self.assertFalse((source / "贴图汉化报告.html").exists())
            self.assertEqual(self.run_task(source),dest)
            self.assertEqual((media/"menu.png").read_bytes(),b"sample")
            self.assertEqual((dest/"img/pictures/menu.png").read_bytes(),b"sample")

    def test_dry_cloud_and_profiles_only_do_not_call_review(self):
        source = self.game("Alpha")
        with patch("rm_ui_autoflow.run_review") as scan:
            self.assertEqual(rm.translate_one(source,dry_run=True,engine="local"),0)
            self.assertEqual(rm.translate_one(source,dry_run=False,engine="mt"),0)
            self.assertEqual(rm.translate_one(source,dry_run=False,engine="local",textures_only=True),0)
            scan.assert_not_called()

    def test_broken_optional_ocr_does_not_lose_translated_output(self):
        source = self.game("Alpha")
        with patch("rm_ui_autoflow.run_review", side_effect=OSError("preview failed")), patch.object(rm.local_qwen, "emit") as emit:
            dest = self.run_task(source)
            self.assertTrue((dest/"data/System.json").exists())
            self.assertIn("预检未完成",emit.call_args.kwargs["message"])

    def test_removed_source_does_not_give_another_game_its_copy_or_translations(self):
        original = self.game("Alpha")
        first = self.run_task(original)
        original.rename(original.with_name("Moved"))
        other = self.game("Beta")
        second = self.run_task(other)
        self.assertNotEqual(first, second)
        for directory, title in ((first, "Alpha"), (second, "Beta")):
            self.assertEqual(json.loads((directory / "data/System.json").read_text("utf-8-sig"))["gameTitle"], title)
        self.assertEqual((first / "来源.txt").read_text("utf-8"), str(original))
        self.assertEqual(self.run_task(other), second)
        self.assertEqual(rm.dest_folder(second), second)
        self.assertEqual(self.run_task(second), second)

    def test_unowned_existing_directory_is_left_alone(self):
        original = self.game("Beta")
        existing = self.pack / "Game-cn"
        existing.mkdir()
        note = existing / "untouched.txt"
        note.write_text("personal file", encoding="utf-8")
        self.assertNotEqual(self.run_task(original), existing)
        self.assertEqual(list(existing.iterdir()), [note])

    def test_missing_output_does_not_reassign_another_games_saved_work(self):
        original = self.game("Alpha")
        first = self.run_task(original)
        first.rename(first.with_name("saved-elsewhere"))
        other = self.game("Beta")
        self.assertNotEqual(self.run_task(other), first)
        self.assertEqual((self.pack / "work/Game-cn/source.txt").read_text("utf-8"), str(original))

    def test_legacy_output_state_keeps_the_same_source_on_upgrade(self):
        original = self.game("Alpha")
        legacy = self.pack / "output/Game-cn"
        legacy.mkdir(parents=True)
        (legacy / "source.txt").write_text(str(original), encoding="utf-8")
        self.assertEqual(self.run_task(original), self.pack / "Game-cn")

    def test_old_case_preserving_hash_is_reused_by_its_source_record(self):
        original = self.game("Alpha")
        old_hash = hashlib.md5(str(original.resolve()).encode("utf-8")).hexdigest()[:6]
        output = self.pack / f"Game-cn-{old_hash}"
        shutil.copytree(original, output)
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        self.assertEqual(self.run_task(original), output)

    def test_bracketed_game_name_finds_its_legacy_hashed_output(self):
        original = self.game("Alpha", "Game[one]")
        old_hash = hashlib.md5(str(original.resolve()).encode("utf-8")).hexdigest()[:6]
        output = self.pack / f"Game[one]-cn-{old_hash}"
        shutil.copytree(original, output)
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        self.assertEqual(self.run_task(original), output)

    def test_long_name_legacy_work_cannot_block_new_hash_candidates(self):
        name = "g" * 80
        alpha = self.game("Alpha", name)
        beta = self.game("Beta", name)
        legacy = self.pack / "work" / rm.win_legal_name(name + "-cn")
        legacy.mkdir(parents=True)
        (legacy / "source.txt").write_text(str(alpha), encoding="utf-8")

        beta_output = self.run_task(beta)
        self.assertEqual(beta_output, self.pack / (name + "-cn"))
        self.assertEqual(
            (self.pack / "work" / beta_output.name / "source.txt").read_text("utf-8"),
            str(beta),
        )
        alpha_output = self.run_task(alpha)
        self.assertNotEqual(alpha_output, beta_output)
        self.assertLess(len(alpha_output.name), 256)

    def test_continuing_an_offline_source_preserves_the_full_translation_table(self):
        original = self.game("Alpha")
        output = self.pack / "Game-cn-deadbe"
        shutil.copytree(original, output)
        (output / "data/System.json").write_text(json.dumps({"gameTitle": "已汉化"}), encoding="utf-8")
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        work = self.pack / "work/Game-cn-deadbe"
        work.mkdir(parents=True)
        old = {"旧日文": "旧译文"}
        (work / "ManualTransFile.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        original.rename(original.with_name("offline"))

        self.assertEqual(self.run_task(output), output)
        self.assertEqual(
            json.loads((work / "ManualTransFile.json").read_text("utf-8")), old
        )
        self.assertEqual((work / "source.txt").read_text("utf-8"), str(original))

        original.with_name("offline").rename(original)
        self.assertEqual(self.run_task(original), output)

    def test_residual_translation_only_sends_active_keys_and_keeps_archived_blanks(self):
        original = self.game("Alpha")
        output = self.pack / "Game-cn-deadbe"
        shutil.copytree(original, output)
        (output / "data/System.json").write_text(json.dumps({"gameTitle": "あ"}), encoding="utf-8")
        (output / "来源.txt").write_text(str(original), encoding="utf-8")
        work = self.pack / "work/Game-cn-deadbe"
        work.mkdir(parents=True)
        archived = {"旧日文": "旧译文", "旧空白": ""}
        (work / "ManualTransFile.json").write_text(json.dumps(archived, ensure_ascii=False), encoding="utf-8")
        original.rename(original.with_name("offline"))
        batches = []

        def fake_call(_url, _key, _model, batch, *, engine, glossary="", source_language, contexts=None):
            self.assertEqual(source_language, "Japanese")
            self.assertIsInstance(contexts, list)
            batches.append(batch)
            return ["阿"]

        with (
            patch.object(rm.translate_direct, "load_local", return_value=("http://local", "", "test")),
            patch.object(rm.local_qwen, "probe", return_value=(True, "ok")),
            patch.object(rm.translate_direct, "_call_with_retry", side_effect=fake_call),
        ):
            self.assertEqual(rm.translate_one(output, dry_run=False, engine="local"), 0)

        self.assertEqual(batches, [["あ"]])
        self.assertEqual(
            json.loads((work / "ManualTransFile.json").read_text("utf-8")),
            {**archived, "あ": "阿"},
        )
        self.assertEqual(json.loads((work / "locations.json").read_text("utf-8"))["count"], 1)

    def test_old_unsafe_control_order_stays_reviewable_on_first_run_and_resume(self):
        import rm_text_review
        game = self.game("ControlOrder")
        source = r"\C[6]門\C[0]"
        broken = r"\C[0]门\C[6]"
        fixed = r"\C[6]门\C[0]"
        write_data = {"gameTitle": source, "terms": {"commands": ["進む"]}}
        (game/"data/System.json").write_text(json.dumps(write_data), "utf8")
        dest = rm.dest_folder(game)
        work = rm.work_folder(dest, game)
        work.mkdir(parents=True, exist_ok=True)
        mapping = {source: broken, "進む": "前进"}
        table = work/"ManualTransFile.json"
        table.write_text(json.dumps(mapping), "utf8")
        with patch.object(rm.local_qwen,"emit") as emit, patch.object(rm.translate_direct,"translate_mapping",
                                                                    side_effect=AssertionError("no new work")):
            for _ in range(2):
                self.run_task(game)
                data = json.loads((dest/"data/System.json").read_text("utf-8-sig"))
                self.assertEqual(data["gameTitle"], source)
                self.assertEqual(data["terms"]["commands"], ["前进"])
                self.assertEqual(json.loads(table.read_text("utf8")), mapping)
                self.assertIn("控制码",emit.call_args.kwargs["message"])
        review = rm_text_review.TextReview(game,dest,work)
        review.set_translation(source,fixed,scope="location")
        self.run_task(game)
        self.assertEqual(json.loads((dest/"data/System.json").read_text("utf-8-sig"))["gameTitle"],fixed)
        self.assertEqual(json.loads(table.read_text("utf8")),mapping)

    def test_all_damaged_controls_finish_in_review(self):
        import rm_text_review
        game = self.game("Protected")
        source = r"\N[1]、駅に着いたら、\C[4]古い切符\C[0]を\V[2]枚渡してくれ。"
        system = game / "data/System.json"
        system.write_text(json.dumps({"gameTitle": source}), "utf8")
        with (
            patch.object(rm.translate_direct, "load_local", return_value=("http://127.0.0.1", "", "Sakura-GalTransl")),
            patch.object(rm.local_qwen, "probe", return_value=(True, "")),
            patch.object(rm.local_qwen, "post_chat", return_value={"choices": [
                {"message": {"content": "RPG0、等到了车站，RPG1把RPG2RPG3张RPG4旧车票给我。"}}
            ]}),
            patch.object(rm.local_qwen, "PROGRESS_JSONL", True),
            patch.object(rm.local_qwen, "emit") as emit,
        ):
            dest = self.run_task(game)
        self.assertEqual(0, emit.call_args.kwargs["done"])
        self.assertIn("1 条控制符异常，已保留原文", emit.call_args.kwargs["message"])
        self.assertIn("复核正文 → 待复核", emit.call_args.kwargs["message"])
        self.assertEqual(source, json.loads((dest / "data/System.json").read_text("utf-8-sig"))["gameTitle"])
        review = rm_text_review.load(game, dest, rm.work_folder(dest, game))
        self.assertEqual([source], [row["source"] for row in review.rows(problems_only=True)])
        self.assertEqual("", review.translations[source])

    def test_damaged_controls_keep_original_and_allow_following_text(self):
        import rm_text_review
        source = r"\N[1]、灰の庭に着いたら、\C[3]灯の種\C[0]を\V[2]個届けてくれ。"
        game = self.game("Protected")
        system = game / "data/System.json"
        system.write_text(json.dumps({"gameTitle": source, "terms": {"commands": ["地下室へ進む"]}}), "utf8")
        original = system.read_bytes()
        replies = ["RPG0、到了烬园之后，RPG1把RPG2灯籽RPG3个RPG4送过来。", "前往地下室"]
        with (
            patch.object(rm.translate_direct, "load_local", return_value=("http://127.0.0.1", "", "Sakura-GalTransl")),
            patch.object(rm.local_qwen, "probe", return_value=(True, "")),
            patch.object(rm.local_qwen, "fill_chunk", return_value=1),
            patch.object(rm.local_qwen, "post_chat", side_effect=[
                {"choices": [{"message": {"content": text}}]} for text in replies
            ]) as call,
            patch.object(rm.local_qwen, "PROGRESS_JSONL", True),
            patch.object(rm.local_qwen, "emit") as emit,
        ):
            dest = self.run_task(game)
        self.assertEqual(2, call.call_count)
        self.assertIn("@@RPG3@@", call.call_args_list[0].args[1]["messages"][-1]["content"])
        self.assertIn("1 条控制符异常", emit.call_args.kwargs["message"])
        self.assertIn("复核正文 → 待复核", emit.call_args.kwargs["message"])
        review = rm_text_review.load(game, dest, rm.work_folder(dest, game))
        self.assertEqual("", review.translations[source])
        self.assertEqual([source], [r["source"] for r in review.rows(problems_only=True)])
        self.assertFalse(review.state["kept"] or review.state["global_locks"])
        read_copy = lambda: json.loads((dest / "data/System.json").read_text("utf-8-sig"))
        self.assertEqual(source, read_copy()["gameTitle"])
        self.assertEqual(["前往地下室"], read_copy()["terms"]["commands"])
        fixed = r"\N[1]，到了烬园，把\C[3]灯籽\C[0]送来\V[2]个。"
        review.set_translation(source, fixed, scope="location")
        self.assertEqual(source, read_copy()["gameTitle"])
        review.apply()
        self.assertEqual(fixed, read_copy()["gameTitle"])
        self.assertEqual(original, system.read_bytes())

    def test_result_separates_unchanged_terms_from_missing_responses(self):
        game = self.game("Alpha")
        (game / "data/System.json").write_text(
            json.dumps({"gameTitle": "地震", "terms": {"commands": ["逃げる", "防ぐ"]}}),
            encoding="utf-8",
        )
        replies = {"地震": "地震", "逃げる": "逃跑", "防ぐ": ""}
        with (
            patch.object(rm.translate_direct, "load_local", return_value=("local", "", "model")),
            patch.object(rm.local_qwen, "probe", return_value=(True, "ok")),
            patch.object(rm.translate_direct, "_call_with_retry", side_effect=lambda *a, **kw: [replies[k] for k in a[3]]),
            patch.object(rm.local_qwen, "emit") as progress,
        ):
            self.run_task(game)
        result = next(call.kwargs for call in progress.call_args_list if call.args[0] == "done")
        self.assertEqual((result["done"], result["total"], result["empty"]), (1, 3, 1))
        self.assertIn("1 条与原文相同", result["message"])
        self.assertIn("1 条未获得译文", result["message"])

    def test_automatic_check_separates_echoed_stats_from_pending_text_and_never_accepts_them(self):
        game=self.game("Stats")
        body={"terms":{"params":["命中率","回避率"],"commands":["戻る","逃げる","逃げ出す"],
                       "messages":{"bgmVolume":"BGM 音量","custom":"混乱"}}}
        (game/"data/System.json").write_text(json.dumps(body),"utf8")
        answers={"命中率":"命中率","回避率":"","戻る":"返回","逃げ出す":"逃げ出す","BGM 音量":"BGM 音量","混乱":"混乱"}
        with patch.object(rm.local_qwen,"probe",return_value=(True,"ok")), \
                patch.object(rm.translate_direct,"_call_with_retry",side_effect=lambda *a, **kw:[answers[k] for k in a[3]]):
            dest=self.run_task(game)
        work=rm.work_folder(dest,game)
        data=json.loads((work/"正文自动质检.json").read_text("utf8"))
        self.assertEqual({"同形短词":2,"待翻译":3},data["counts"])
        self.assertEqual(2,data["translated_positions"])
        self.assertEqual(7,data["verified"])
        commands=json.loads((dest/"data/System.json").read_text("utf-8-sig"))["terms"]["commands"]
        self.assertEqual(["返回","逃跑","逃げ出す"],commands)
        self.assertEqual({"命中率","BGM 音量"},{x["source"] for x in data["issues"] if x["level"]=="info"})
        self.assertEqual("",json.loads((work/"ManualTransFile.json").read_text("utf8"))["命中率"])

    def test_textures_only_creates_a_playable_copy_without_touching_body_text(self):
        game = self.game("Alpha")
        original_body = (game / "data/System.json").read_bytes()
        receipt = SimpleNamespace(
            eligible=2,
            updated=2,
            already_current=0,
            skipped=0,
            custom_or_unknown=1,
        )
        with (
            patch.object(rm, "apply_game_textures", return_value=receipt) as apply,
            patch.object(rm.translate_direct, "translate_mapping") as translate,
            patch.object(rm.local_qwen, "emit") as progress,
        ):
            self.assertEqual(
                rm.translate_one(game, dry_run=False, engine="local", textures_only=True),
                0,
            )

        output = rm.dest_folder(game)
        self.assertEqual((game / "data/System.json").read_bytes(), original_body)
        self.assertEqual((output / "data/System.json").read_bytes(), original_body)
        translate.assert_not_called()
        apply.assert_called_once_with(output, source_root=game)
        result = next(call.kwargs for call in progress.call_args_list if call.args[0] == "done")
        self.assertEqual((result["done"], result["total"], result["image_pages"]), (0, 0, 2))
        self.assertIn("正文未改动", result["message"])
        self.assertIn("更新 2", result["message"])

    def test_texture_failure_never_announces_a_successful_game(self):
        game = self.game("Alpha")
        with (
            patch.object(rm, "apply_game_textures", side_effect=RuntimeError("bad texture")),
            patch.object(rm.local_qwen, "emit") as progress,
        ):
            with self.assertRaisesRegex(RuntimeError, "bad texture"):
                rm.translate_one(game, dry_run=False, engine="local")
        self.assertFalse(any(call.args[0] == "done" for call in progress.call_args_list))

    def test_texture_preflight_never_creates_output_or_starts_translation(self):
        game = self.game("Alpha")
        receipt = SimpleNamespace(
            eligible=3,
            updated=0,
            already_current=0,
            skipped=0,
            custom_or_unknown=0,
        )
        with (
            patch.object(rm, "apply_game_textures", return_value=receipt) as apply,
            patch.object(rm.translate_direct, "translate_mapping") as translate,
        ):
            self.assertEqual(
                rm.translate_one(game, dry_run=True, engine="local", textures_only=True),
                0,
            )
        self.assertFalse(rm.dest_folder(game).exists())
        translate.assert_not_called()
        apply.assert_called_once_with(game, source_root=game, inspect_only=True)


if __name__ == "__main__":
    unittest.main()
