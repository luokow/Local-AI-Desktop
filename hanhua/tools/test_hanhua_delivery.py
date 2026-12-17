"""Acceptance regressions through the real extract/write/review entry points."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import local_qwen as lq
import one_click_rm as rm
import review_quality as qa
import rm_embed
import rm_text_review as rt
import translate_direct as direct


class GameDelivery(unittest.TestCase):
    src = "\\C[2]\\N[1]\\C[0]\n明日も図書館へ行くつもりなの？"
    good = "\\C[2]\\N[1]\\C[0]\n明天还打算去图书馆吗？"
    story = ("风停了，大家来到车站才发现列车已经开走。"
             "街对面的花店挂着一排风铃，店长给我们看了昨天刚进的花。"
             "后来又在公园的长椅上捡到手套，寻了好几条街才找到失主。"
             "少年穿过小巷回到教室，把借来的书放进第二个抽屉里，顺手擦干了黑板。"
             "明亮的月光照在窗台，我起身关掉电灯，整理好书包才出门。")
    bad = "\\C[2]\\N[1]\\C[0]\n" + story

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root/"original"/"Game"
        self.data = self.game/"data"
        self.data.mkdir(parents=True)
        pack = self.root/"pack"
        pack.mkdir()
        p = patch.object(rm, "PACK", pack)
        p.start()
        self.addCleanup(p.stop)
        self.dest = rm.dest_folder(self.game)
        self.work = rm.work_folder(self.dest, self.game)
        self.work.mkdir(parents=True, exist_ok=True)
        self.table = self.work/"ManualTransFile.json"
        self.data.joinpath("System.json").write_text(json.dumps({"gameTitle": "青い風"}),"utf8")
        self.commands = [{"code":101,"indent":0,"parameters":["",0,0,2]}] + [
            {"code":401,"indent":0,"parameters":[line]} for line in self.src.splitlines()
        ] + [{"code":0,"indent":0,"parameters":[]}]
        self.data.joinpath("CommonEvents.json").write_text(json.dumps(
            [None, {"id":1,"name":"EV001","list":self.commands}]),"utf8")

    def run_copy(self, bad):
        self.table.write_text(json.dumps({self.src:bad,"青い風":"蓝色的风"}),"utf8")
        with patch.object(rm.local_qwen,"emit") as emit, patch.object(
                rm.translate_direct,"translate_mapping",side_effect=AssertionError("No fresh keys")):
            self.assertEqual(rm.translate_one(self.game, dry_run=False, engine="local"),0)
            return emit.call_args.kwargs

    def read_copy(self):
        events = json.loads((self.dest/"data/CommonEvents.json").read_text("utf-8-sig"))
        return "\n".join(cmd["parameters"][0] for cmd in events[1]["list"] if cmd["code"]==401)

    def test_new_response_rejects_fluent_runaway_even_with_identical_controls(self):
        self.assertTrue(rt.preserves_controls(self.src, self.bad))
        self.assertFalse(lq.is_repetition_hallucination(self.bad, self.src))
        self.assertIsNotNone(direct._quality_reason(self.src, self.bad))
        self.assertFalse(lq.translation_ok(self.src,self.bad))
        for src, good in ((self.src,self.good), ("雑誌を読みながら、明日の予定を考えていた。"*7, self.story)):
            self.assertIsNone(direct._quality_reason(src, good))

    def test_literal_reply_wrappers_and_runaways_but_not_source_emphasis(self):
        for bad in (json.dumps([self.good],ensure_ascii=False),
                    '["'+self.good.replace("\n",r"\n")+'"]'):
            with self.assertRaisesRegex(ValueError,"异常"):
                rt.validate_translation(self.src,bad)
        emphasis = "やった～～～～～～！"
        normal = "太棒了，终于成功了～～～～～～！"
        self.assertTrue(lq.translation_ok(emphasis,normal))
        rt.validate_translation(emphasis,normal)
        self.assertFalse(lq.translation_ok("まったく違う文章ですよ。"*5,"真的♥♥♥♥♥♥♥♥♥♥♥♥♥♥♥♥♥♥"))

    def test_one_long_visible_line_is_a_hint_not_a_block(self):
        text = "风停了，校门口排队等车的同学听到铃声，赶紧跑回教室收书包。她还在那里等我一起去食堂。"
        src = "風が止んで、校門前で並んでいた学生が教室に戻った。\n彼女が食堂へ行くのを待っていた。"
        for body, flagged in [(text,True),(text[:22]+"\n"+text[22:],False)]:
            rt.validate_translation(src,body)
            row = dict(id="1",file="Map001.json",status="translated",kind="message",
                       source=src,translation=body,warnings=[])
            report = qa.Report(1,[row])
            qa._check_text(report,row,body,{})
            self.assertEqual(any("行宽" in i["kind"] for i in report.issues),flagged)

    def test_old_table_first_write_resume_and_per_location_fix(self):
        for value in [self.bad,self.bad]:
            result = self.run_copy(value)
            self.assertEqual(self.read_copy(), self.src)
            self.assertIn("异常",result["message"])
            self.assertEqual(json.loads(self.table.read_text("utf8"))[self.src], self.bad)
        state = rt.load(self.game,self.dest,self.work)
        with self.assertRaisesRegex(ValueError,"异常"):
            state.apply()
        state.set_translation(self.src,self.good,scope="location")
        self.run_copy(self.bad)
        self.assertEqual(self.read_copy(), self.good)
        self.assertEqual(json.loads(self.table.read_text("utf8"))[self.src], self.bad)

    def test_desktop_receipt_keeps_skipped_old_entries_and_separate_texture_warning(self):
        with patch.object(lq,"PROGRESS_JSONL",True), \
             patch.object(rm,"review_game_ui",return_value="贴图检查未完成"):
            for checked in (True,False):
                with patch.object(rm,"check_game_copy",return_value=("已查",checked)):
                    result=self.run_copy(self.bad)
                self.assertEqual(self.read_copy(),self.src)
                self.assertIn("1 条旧译",result["message"])
                self.assertIn("异常",result["message"])
                self.assertIn("贴图检查未完成",result["message"])
                self.assertEqual(result["outcome"],"writeback_complete" if checked else "writeback_review")
            result=self.run_copy(self.good)
            self.assertNotIn("旧译",result["message"])

    def test_direct_event_and_legacy_inject_refuse_bad_payload(self):
        for bad in (self.bad,self.good+"♥"*20, self.good+'{"index":0,"context":"unexpected"}'):
            with self.subTest(bad=bad[-12:]):
                self.assertEqual(rm_embed.inject_event_list(self.commands,{self.src:bad}), self.commands)
                self.assertEqual(rm_embed.inject_game(self.data,{self.src:bad}),0)

    def test_completed_copy_with_same_corrupt_table_is_not_approved(self):
        self.run_copy(self.good)
        table = json.loads(self.table.read_text("utf8"))
        table[self.src] = self.bad
        self.table.write_text(json.dumps(table),"utf8")
        path = self.dest/"data/CommonEvents.json"
        events = json.loads(path.read_text("utf-8-sig"))
        events[1]["list"][2]["parameters"][0] = self.story
        path.write_text(json.dumps(events),"utf8")
        st = rt.load(self.game,self.dest,self.work)
        st.refresh_destination_baseline()
        result = qa.inspect_game(st,terms={})
        self.assertLess(result["verified"],result["positions"])
        self.assertEqual(result["translated_positions"],1)
        self.assertTrue(any(i["priority"] and "异常" in i["kind"] and i["file"]==path.name
                            for i in result["issues"]))
        self.assertFalse(rm.check_game_copy(self.game,self.dest,self.work)[1])


class NarrativeDelivery(unittest.TestCase):
    def test_subject_of_a_middle_sentence_has_its_own_direction(self):
        import story_context as sc
        for src,bad,good in [
            ("あの鐘が聞こえるか。俺が橋の向こうを調べてくる。門はまだ開いている。",
             "听见那口钟了吗？你去桥对面察看一下。门还开着。","听见钟声了吗？我去桥对面查看。门还开着。"),
            ("君は先に戻って。僕はここで船を待つ。日が暮れる前に出るよ。",
             "你先回去。你在这里等船。天黑前就出发。","你先回去。我在这里等船。天黑前就出发。"),
            ("ここまでだ！あなたが荷物を運ぶ。","就到这里！我来搬行李。","就到这里！你搬行李。"),
            ("風が強い。私は残る。","风真大。你留下。","风真大。留下来吧。")]:
            self.assertIn(sc.PERSON,sc.flags(src,bad))
            self.assertNotIn(sc.PERSON,sc.flags(src,good))
        for src,dst in [
            ("『僕はここに残る』と君は言った。","你说过‘我留在这里’。"),
            ("君と\nここまで来た。","一路走到这里，有你陪着。"),
            ("僕は鍵を探す。君は先に行って。","你先走吧，我找一下钥匙。"),
            ("橋まで走った。君が追いかけた。","我跑到桥边，你追了过来。")]:
            self.assertNotIn(sc.PERSON,sc.flags(src,dst),dst)

    def test_added_participants_in_unaddressed_narration_only_raise_a_review(self):
        import story_context as sc
        for src,bad in [
            ("いつも出かける前に鍵を二度確かめる癖がある。","你每次出门前都习惯让我把门锁检查两遍。"),
            ("毎晩、手帳を開くのが習慣だった。","你每晚都让我把记事本打开。"),
            ("窓をそっと開けた。","你叫我悄悄把窗户打开。")]:
            self.assertIn(sc.PERSON,sc.flags(src,bad))
        for src,good in [
            ("部屋を掃除させられた。","你让我打扫房间。"),
            ("君は毎朝、私に声をかける。","你每天早上都叫我。"),
            ("いつも出かける前に鍵を二度確かめる癖がある。","每次出门前总习惯再检查两遍门锁。"),
            ("鍵を忘れないようにしてください。","请你别忘了带钥匙。")]:
            self.assertNotIn(sc.PERSON,sc.flags(src,good))

    def test_unspoken_viewpoint_needs_evidence_even_without_a_named_speaker(self):
        import story_context as sc
        for src,dst in [
            ("部室にいるときはいつも赤い眼鏡をかけている","在活动室的时候你总是戴着红色的眼镜"),
            ("とてもじゃないが話しかけられない","但你根本不敢跟我说话啊"),
            ("毎朝駅前で新聞を読んでいる。","你每天早上都在车站前读报。"),
            ("どうしても本当のことが言えない。","你怎么都不肯告诉我实情。")]:
            with self.subTest(src=src):
                self.assertIn(sc.PERSON,sc.flags(src,dst))
        for src,dst in [
            ("君はいつも赤い眼鏡をかけている","你总戴着红框眼镜"),
            ("とてもじゃないが話しかけられない","实在没法跟她搭话"),
            ("毎朝新聞を読んでいるの？","你每天早上都读报吗？"),
            ("先生、毎朝ここで待っているのですか？","老师，您每天早上都在这里等吗？"),
            ("「いつも何を食べている」","“你平时吃什么”"),
            ("いつも通り家に帰った。","照常回家了。")]:
            self.assertNotIn(sc.PERSON,sc.flags(src,dst))

    def test_multiple_unanchored_concrete_details_raise_a_hint_only(self):
        import story_context as sc
        for src,dst in [
            ("そこまで言うなんて珍しい","昨天去过城里的图书馆"),
            ("少し考えさせてください。","明天到车站坐火车。"),
            ("こんなにも嬉しい。","上周在商店买了新衣服。")]:
            self.assertIn("内容偏离待核",sc.flags(src,dst))
            self.assertTrue(lq.translation_ok(src,dst))
        for src,dst in [
            ("そこまで言うなんて珍しい","居然这么说，真少见"),
            ("昨日は市内の図書館へ行ってきた","昨天去过城里的图书馆"),
            ("明日は駅から列車に乗る","明天到车站坐火车"),
            ("昨日、店で買ってきたよ","昨天在商店买的啊")]:
            self.assertNotIn("内容偏离待核",sc.flags(src,dst))

    def test_whole_dictionary_checks_same_line_but_does_not_invent_neighbors(self):
        import story_external as se, story_window as window, unity_xuat as xu
        with TemporaryDirectory() as d:
            base=Path(d)
            game=base/"game"
            folder=xu.text_dir(game)
            folder.mkdir(parents=True)
            (game/"Demo_Data").mkdir()
            key="遠くの山を眺めている"
            tag="元気ですか<sprite=1>はい<sprite=2>"
            rows={key:"你在望着远山",key+"\nそろそろ帰ろう":"她在望着远山\n差不多该回去了",
                  "次はどこへ行こう？":"接下来去哪里呢？",tag:"好吗<sprite=2>好<sprite=1>"}
            xu.write_xuat(folder/"01_filled.txt",rows)
            st=se.open_state("unity",game,work_root=base/"review")
            report=st.story_report(terms={})
            by={r["source"]:r for r in report["rows"]}
            self.assertIn("同句指代不一致",by[key]["flags"])
            self.assertIn("她在望着远山",str(window._translation(by[key],None)))
            self.assertFalse(by[key]["previous"] or by[key]["following"] or by[key]["auto_allowed"])
            self.assertFalse(by["次はどこへ行こう？"]["flags"])
            self.assertTrue(by[tag]["protected"])
            self.assertIn("图形标记不符",by[tag]["flags"])
            self.assertIn("待核",window._label(by[tag],None))
            self.assertTrue(window.needs_priority(by[tag]))
            self.assertEqual(report["counts"]["protected_alerts"],1)
            self.assertEqual(xu.parse_xuat(folder/"01_filled.txt"),rows)

    def test_sprite_order_and_identity_survive_fresh_fill_reuse_and_runtime_callback(self):
        import unity_xuat as xu, unity_auto_play as play
        src="おはよう<sprite=0>元気かな<sprite=1>"
        good="早安<sprite=0>还好吗<sprite=1>"
        for bad in ["早安<sprite=0>还好吗","早安<sprite=1>还好吗<sprite=0>",
                    "早安<sprite=0>还好吗<sprite=1><sprite=1>","早安<sprite=3>还好吗<sprite=1>"]:
            with self.subTest(bad=bad),TemporaryDirectory() as d:
                root=Path(d)
                folder=xu.text_dir(root)
                folder.mkdir(parents=True)
                self.assertFalse(xu.variant_pairs(src,bad))
                self.assertTrue(xu.variant_pairs(src,good))
                xu.write_xuat(folder/xu.PREEXTRACT_NAME,{src:src})
                count,total=xu.fill_dump(root,lambda batch:[bad]*len(batch),preserve_existing=True)
                self.assertEqual((count,total),(0,1))
                self.assertNotEqual(xu.parse_xuat(folder/"01_filled.txt").get(src),bad)
                self.assertIsNone(xu.record_runtime_translation(root,src,bad))
                xu.write_xuat(folder/"01_filled.txt",{src:bad})
                self.assertIsNone(xu.runtime_known_translation(root,src))
                endpoint=play.RuntimeEndpoint(root,lambda batch:[bad]*len(batch))
                try:
                    self.assertEqual(endpoint.translate_text(src),src)
                finally:
                    endpoint.server.server_close()
                self.assertEqual(xu.parse_xuat(folder/"01_filled.txt")[src],bad)
                xu.fill_dump(root,lambda batch:self.fail(batch),preserve_existing=True)
                self.assertEqual(xu.parse_xuat(folder/xu.PREEXTRACT_NAME)[src],src)
                xu.write_xuat(folder/"01_filled.txt",{src:good})
                self.assertEqual(xu.runtime_known_translation(root,src),good)

    def test_private_glyphs_cannot_be_dropped_or_created_in_review_and_end_summary(self):
        import story_formats as fmt,unity_xuat as xu,one_click_unity as click
        src="今日も元気です\ue000"
        dst="今天也精神十足"
        row=fmt._row("xuat","01_filled.txt",1,src,dst)
        self.assertTrue(row["protection"])
        with self.assertRaises(ValueError):
            fmt.check_text(row,dst)
        fmt.check_text(row,dst+"\ue000")
        self.assertFalse(xu.sprites_match("ただいま", "我回来了<sprite=0>"))
        self.assertFalse(xu.sprites_match("ただいま\ue001", "我回来了\ue000"))
        with TemporaryDirectory() as d:
            game=Path(d)
            folder=xu.text_dir(game)
            folder.mkdir(parents=True)
            for name in ("00_preextract.txt","01_filled.txt"):
                xu.write_xuat(folder/name,{src:dst, "毎朝新聞を読んでいる":"你每天早上都在看报纸"})
            before={p:p.read_bytes() for p in folder.glob("*")}
            message=click.dictionary_notes(game)
            self.assertIn("图形标记不符 1 处",message)
            self.assertIn("指代待核 1 处",message)
            self.assertIn("剧情审校",message)
            self.assertEqual(before,{p:p.read_bytes() for p in folder.glob("*")})

    def test_fragment_cannot_borrow_a_number_and_split_line_may_borrow_a_subject(self):
        import story_external as se,story_context as sc
        self.assertIn("数字来源待核",sc.flags("日目、料理を作る","第3天，做饭"))
        self.assertIn("数字来源待核",sc.flags("キロの荷物","20公斤的行李"))
        self.assertNotIn("数字来源待核",sc.flags("三日目、料理を作る","第3天，做饭"))
        self.assertNotIn("数字来源待核",sc.flags("昼に食べる","12点吃饭"))
        single=dict(format="xuat",source="こんな関係になるなんて",translation="居然会发展成这样的关系")
        full=dict(format="xuat",source="君と\n"+single["source"],translation="真没想到\n会和你发展成这样的关系",place="example")
        se._parallel_lines([single,full])
        self.assertNotIn("parallel_reading",single)

    def test_runaway_cannot_spread_from_model_or_older_dictionary(self):
        import unity_xuat as xu, story_formats as fmt
        k="うまくいくかもしれない"
        for bad in ("啊"*500,GameDelivery.story,'["好的","明天见"]'):
            with self.subTest(text=bad[:3]),TemporaryDirectory() as d:
                self.assertEqual(len(xu.variant_pairs(k,bad)),0)
                self.assertIsNone(xu.compose_from_map(k+"！",{k:bad}))
                root=Path(d)
                folder=xu.text_dir(root)
                folder.mkdir(parents=True)
                self.assertEqual(xu.fill_term_dests(folder,{},lambda b:[bad],pending=[k]),0)
                xu.write_xuat(folder/xu.PREEXTRACT_NAME,{k:k})
                self.assertEqual(xu.fill_dump(root,lambda batch:[bad],preserve_existing=True),(0,1))
                self.assertIsNone(xu.record_runtime_translation(root,k,bad))
                xu.write_xuat(folder/"01_filled.txt",{k:bad})
                self.assertIsNone(xu.runtime_known_translation(root,k))
                with self.assertRaises(ValueError):
                    fmt.check_text({"format":"xuat","source":k},bad)
                self.assertTrue(xu.variant_pairs(k,"说不定能成功"))


    def test_font_charts_do_not_create_runtime_entries_or_punctuation_variants(self):
        import unity_xuat as xu
        charts = ["あいうえおかきくけこさしすせそたちつてと" + "あ"*18,
                  "ダヂヅデドナニヌネノハバパヒビピフブプヘベペホボポマミムメモ"]
        ordinary = "きょうのえきにはとてもおおきなねこがいました"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = xu.text_dir(root)
            folder.mkdir(parents=True)
            for text in charts:
                with self.subTest(text=text):
                    self.assertEqual(xu.variant_pairs(text,"假名字形"), [])
                    self.assertFalse(xu.runtime_source_allowed("……"+text+"？"))
                    self.assertIsNone(xu.record_runtime_translation(root,text,"假名字形"))
            xu.ingest_unmatched_log(root,"\n".join("unmatched "+s for s in charts+[ordinary]))
            self.assertEqual(set(xu.parse_xuat(folder/xu.UNMATCHED_NAME)),{ordinary})
            self.assertTrue(xu.runtime_source_allowed(ordinary))
            self.assertTrue(xu.variant_pairs(ordinary,"今天车站有一只很大的猫"))

    def test_source_evidence_survives_excluding_font_chart_from_new_display_dictionary(self):
        import unity_xuat as xu
        chart = "あいうえおかきくけこしすせそたちつてとなにぬねの"
        ordinary = "今日は駅の前で待っています。"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root/"Game_Data"/"StreamingAssets"
            assets.mkdir(parents=True)
            (assets/"dialogue.json").write_text(json.dumps(
                [{"text":v} for v in (chart,ordinary)],ensure_ascii=False),encoding="utf8")
            xu.dump_addressable_jp(root)
            folder=xu.text_dir(root)
            evidence=json.loads((folder/xu.PREEXTRACT_SOURCES_NAME).read_text(encoding="utf8"))
            self.assertIn(chart,evidence["sources"])
            self.assertIn(ordinary,xu.parse_xuat(folder/xu.PREEXTRACT_NAME))
            self.assertNotIn(chart,xu.parse_xuat(folder/xu.PREEXTRACT_NAME))
            xu.write_xuat(folder/"01_filled.txt",{chart:"假名字形",ordinary:"我今天在车站前等你。"})
            xu.expand_variant_keys(folder)
            self.assertFalse(any(chart in k for k in xu.parse_xuat(folder/xu.VARIANT_NAME)))
            self.assertIsNone(xu.runtime_known_translation(root,chart))
            self.assertEqual(xu.parse_xuat(folder/"01_filled.txt")[chart],"假名字形")


class AlbumDelivery(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        import image_text_review as im
        self.im = im
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)
        self.dest=self.work/"out"
        self.src=self.work/"typeset_in"
        self.ocr=self.work/"ocr_dump"
        for p in [self.dest,self.src,self.ocr]:
            p.mkdir()
        for i,name in enumerate(("legacy","modern","blank","unmade")):
            Image.new("RGB",(120,120),(205+i,200,202)).save(self.src/(name+".png"))
            if name!="unmade":
                Image.new("RGB",(120,120),(233+i,214,241)).save(self.dest/(name+".png"))
        im.record_outputs(self.work,[self.src/"modern.png",self.src/"blank.png"])
        (self.ocr/"legacy_ocr.json").write_text(json.dumps([{"text":"明日こそ"},{"text":"早く行こう！"}]),"utf8")
        (self.ocr/"blank_ocr.json").write_text('[{"skip":true}]',"utf8")
        (self.ocr/"modern_translations.txt").write_text(
            "[modern.png]\n-- 1 --\ntext:  おはよう\ntrans: \ncoords: [10,10,75,10,75,70,10,70]\n","utf8")
        (self.work/"translations.json").write_text(json.dumps({"おはよう":"早上好","明日こそ":"就明天"}),"utf8")

    def test_previous_output_is_not_an_automatic_baseline_on_first_open_or_resume(self):
        for stage in ("before","after","again"):
            with self.subTest(stage=stage):
                if stage!="before":
                    self.im.ImageReview(self.work)
                self.assertEqual(self.im.protected_pages(self.work),{"legacy.png"})

    def test_real_typeset_excludes_only_unknown_and_changed_outputs(self):
        import typeset_ocr_local as ty
        old=(self.dest/"legacy.png").read_bytes()
        (self.dest/"blank.png").write_bytes(old)
        staged=[]
        def capture(root,src,dest,images):
            staged.extend(x.name for x in images)
            return 23, {}
        with patch("sys.argv",["typeset_ocr_local.py",str(self.work)]),patch.object(ty,"render_initial",capture), \
             patch("bubble_recall_local.restore_source_art") as restore,patch.object(ty,"after_mit_passes"):
            self.assertNotEqual(ty.main(),0)
        self.assertEqual(set(staged),{"modern.png","unmade.png"})
        self.assertEqual((self.dest/"legacy.png").read_bytes(),old)
        restore.assert_not_called()

    def test_typeset_publishes_only_readable_matching_pages_and_retains_simultaneous_edits(self):
        import typeset_ocr_local as ty
        from PIL import Image
        target=self.dest/"modern.png"
        initial=target.read_bytes()
        for mode in ("corrupt","wrong_size","unexpected_copy","fail_late","edited","source_changed"):
            with self.subTest(mode=mode):
                target.write_bytes(initial)
                edited=(self.dest/"legacy.png").read_bytes()
                def replace(root,src,dest,images):
                    if mode=="edited":
                        target.write_bytes(edited)
                    if mode=="source_changed":
                        (self.src/"modern.png").write_bytes(edited)
                    if mode=="corrupt":
                        (dest/target.name).write_bytes(b"not an image")
                    else:
                        size=(117,120) if mode=="wrong_size" else (120,120)
                        Image.new("RGB",size,"green").save(dest/target.name)
                        if mode=="unexpected_copy":
                            Image.new("RGB",size,"red").save(dest/"modern.jpg")
                    return (6 if mode=="fail_late" else 0),{}
                with patch("sys.argv",["typeset","--pages","modern",str(self.work)]), \
                     patch.object(ty,"render_initial",replace),patch.object(lq,"emit") as emit:
                    self.assertNotEqual(ty.main(),0)
                    self.assertEqual(emit.call_args.args[0],"error")
                self.assertEqual(target.read_bytes(),edited if mode=="edited" else initial)
                self.assertFalse((self.dest/"modern.jpg").exists())
                self.assertEqual((self.dest/"legacy.png").read_bytes(),edited)

    def test_legacy_input_folder_is_protected_and_repeated_stems_are_rejected(self):
        import typeset_ocr_local as ty
        self.src.rename(self.work/"in")
        with patch("sys.argv",["typeset","--pages","legacy",str(self.work)]), \
             patch.object(ty,"render_initial",return_value=(7,{})) as render:
            self.assertEqual(ty.main(),0)
        render.assert_not_called()
        (self.work/"in").rename(self.src)
        (self.src/"unmade.jpg").write_bytes((self.src/"unmade.png").read_bytes())
        with patch("sys.argv",["typeset",str(self.work)]), \
             patch.object(ty,"render_initial",return_value=(0,{})) as render:
            self.assertNotEqual(ty.main(),0)
        render.assert_not_called()

    def test_missing_geometry_and_empty_pages_remain_visible_even_with_no_scan_hits(self):
        st=self.im.ImageReview(self.work)
        plain=qa.inspect_images(st,terms={})
        self.assertTrue(any(i["priority"] and i["kind"]=="缺少坐标" for i in plain["issues"]))
        self.assertEqual(plain["coverage"]["unlocated"],2)
        self.assertEqual(plain["coverage"]["unlocated_pages"],1)
        self.assertEqual(plain["coverage"]["no_boxes"],3)
        self.assertEqual(plain["coverage"]["scanned"],0)
        self.assertEqual(plain["coverage"]["untracked_outputs"],1)
        self.assertEqual(plain["coverage"]["outputs"],3)
        self.assertFalse(plain["coverage"]["scan_complete"])
        with patch.object(st,"detect_regions",return_value=[]) as detect:
            deep=qa._inspect_images(st,{},None,object(),lambda: None)
        self.assertEqual(detect.call_count,4)
        self.assertEqual(deep["coverage"]["scanned"],4)
        self.assertEqual(deep["coverage"]["unlocated"],2)
        self.assertTrue(any(i["priority"] and i["kind"]=="无定位文字" and i["file"]=="blank.png"
                            for i in deep["issues"]))
        self.assertEqual([r["source"] for r in st.rows()],["おはよう"])

    def test_headless_checks_never_promote_an_old_output_or_initialize_review(self):
        st=self.im.ImageReview(self.work,readonly=True)
        qa.inspect_images(st,terms={})
        self.assertFalse((self.work/self.im.REVIEW).exists())
        self.assertEqual(self.im.protected_pages(self.work),{"legacy.png"})

    def test_full_ocr_is_not_evidence_of_full_comic_position_coverage(self):
        from types import SimpleNamespace
        st=self.im.ImageReview(self.work,readonly=True)
        reader=SimpleNamespace()
        def read(name, **kw):
            reader.comic_checked=name!="legacy.png"
            return []
        with patch.object(st,"detect_regions",side_effect=read):
            result=qa._inspect_images(st,{},None,reader,lambda:None)
        self.assertEqual(result["coverage"]["scanned"],4)
        self.assertEqual(result["coverage"]["comic_scanned"],3)
        self.assertFalse(result["coverage"]["scan_complete"])
        self.assertTrue(any(i["kind"]=="漫画补充找框未完成" and i["file"]=="legacy.png" for i in result["issues"]))
        self.assertEqual(self.im.protected_pages(self.work),{"legacy.png"})


    def test_output_alone_or_failed_ocr_cannot_mark_a_page_empty(self):
        import ocr_extract_local as ocr
        image=self.src/"modern.png"
        for state in (None,"failed","skip-no-text"):
            with self.subTest(state=state):
                if state:
                    (self.dest/"modern_ocr-result.json").write_text(json.dumps({"state":state}),"utf8")
                self.assertEqual(ocr.split_empty_and_failed([image],[self.dest]),([],[image]))

    def test_mit_receipt_distinguishes_real_empty_from_swallowed_error_and_stale_input(self):
        import asyncio,mit_review_local as bridge,ocr_extract_local as ocr
        import shutil
        class Local:
            def __init__(self,fail=False):
                self.ignore_errors=True
                self.fail=fail
            async def _report_progress(self,*args):
                pass
            async def _translate_file(self,path,dest,config,ctx):
                if self.fail and not self.ignore_errors:
                    raise RuntimeError("detector offline")
                await self._report_progress("skip-no-regions",True)
                shutil.copyfile(path,dest)
                return True
        bridge.track_ocr(Local)
        path=self.src/"blank.png"
        output=self.dest/path.name
        async def page(fail):
            worker=Local(fail)
            try:
                await worker._translate_file(str(path),str(output),None,None)
            finally:
                self.assertTrue(worker.ignore_errors)
        asyncio.run(page(False))
        self.assertEqual(ocr.split_empty_and_failed([path],[self.dest]),([path],[]))
        others=self.work/"others"
        others.mkdir()
        shutil.copyfile(self.src/"legacy.png",others/path.name)
        self.assertEqual(ocr.split_empty_and_failed([others/path.name],[self.dest]),([],[others/path.name]))
        with self.assertRaises(RuntimeError):
            asyncio.run(page(True))
        self.assertEqual(ocr.split_empty_and_failed([path],[self.dest]),([],[path]))

    def test_source_change_in_untracked_album_fails_before_copy(self):
        import ocr_extract_local as ocr
        other=self.work/"replacement"
        other.mkdir()
        prior=(self.src/"legacy.png").read_bytes()
        (other/"legacy.png").write_bytes((self.src/"blank.png").read_bytes())
        # This job predates *both* review and output ledgers.
        (self.work/self.im.MANIFEST).unlink()
        with patch("sys.argv",["ocr_extract_local.py","--missing-only",str(other),str(self.work)]), \
             patch.object(lq,"probe",return_value=(True,"busy")),patch("bubble_recall_local.launch_with_mit",return_value=0):
            self.assertNotEqual(ocr.main(),0)
        self.assertEqual((self.src/"legacy.png").read_bytes(),prior)


    def supplemental(self,reading="", *, score=.765):
        self.word="おっかって、可愛いです"
        self.saved="妈妈，好可爱"
        box=[7,6,81,87]
        item={"text":self.word, "score":score, "covered":False,"xyxy":box}
        if reading:
            item.update(local_reading=reading,recheck="agrees")
        (self.work/"bubble_recall.json").write_text(json.dumps({
            "modern":{"regions":[item]}}),"utf8")
        return box

    def test_new_extension_cannot_reuse_stale_geometry_or_duplicate_an_old_page(self):
        import ocr_extract_local as ocr
        incoming=self.work/"incoming"
        incoming.mkdir()
        (incoming/"legacy.jpg").write_bytes((self.src/"blank.png").read_bytes())
        with patch("sys.argv",["ocr","--missing-only",str(incoming),str(self.work)]), \
             patch.object(lq,"probe",return_value=(True,"busy")),patch("bubble_recall_local.launch_with_mit",return_value=0):
            self.assertNotEqual(ocr.main(),0)
        self.assertFalse((self.src/"legacy.jpg").exists())

    def test_stale_uncovered_list_cannot_undo_supplementary_hold(self):
        import bubble_recall_local as recall
        self.supplemental()
        (self.work/"uncovered_dialogue.json").write_text(json.dumps({"items":[
            {"text":self.word,"reason":"untranslated"},{"text":"終わりです","reason":"untranslated"}]}),"utf8")
        recall.merge_cached_recall_keys(self.work)
        table=json.loads((self.work/"translations.json").read_text("utf8"))
        self.assertIn("終わりです",table)
        self.assertNotIn(self.word,table)

    def test_damaged_ledger_cannot_authorize_unattended_translation(self):
        import bubble_recall_local as recall
        self.supplemental()
        ledger=self.work/"bubble_recall.json"
        for bad in ("{", "[]", '{"p":{"regions":null}}'):
            ledger.write_text(bad,"utf8")
            for fn in (recall.held_keys,recall.held_regions,recall.merge_cached_recall_keys):
                with self.subTest(bad=bad,fn=fn.__name__), self.assertRaises(ValueError):
                    fn(self.work)
            self.assertEqual(ledger.read_text("utf8"),bad)

    def test_recall_failure_is_not_reported_as_no_missing_pages(self):
        import ocr_extract_local as ocr
        src=self.work/"incoming"
        src.mkdir()
        (src/"legacy.png").write_bytes((self.src/"legacy.png").read_bytes())
        with patch("sys.argv",["ocr","--missing-only",str(src),str(self.work)]), \
             patch("bubble_recall_local.launch_with_mit",return_value=7), patch.object(lq,"emit") as emit:
            self.assertNotEqual(ocr.main(),0)
        self.assertEqual(emit.call_args.args[0],"error")
        self.assertIn("补检",emit.call_args.kwargs["message"])

    def test_resume_with_ocr_but_no_table_rebuilds_it_and_never_erases_a_broken_table(self):
        import ocr_extract_local as ocr
        src=self.work/"incoming"
        src.mkdir()
        (src/"legacy.png").write_bytes((self.src/"legacy.png").read_bytes())
        table=self.work/"translations.json"
        table.unlink()
        with patch("sys.argv",["ocr","--missing-only",str(src),str(self.work)]), \
             patch("bubble_recall_local.launch_with_mit",return_value=0),patch.object(ocr,"retry_missing_ocr") as retry:
            self.assertEqual(ocr.main(),0)
            self.assertTrue(table.exists())
            self.assertIn("明日こそ",json.loads(table.read_text("utf8")))
            retry.assert_not_called()
            table.write_bytes(b'{"incomplete":')
            self.assertNotEqual(ocr.main(),0)
            self.assertEqual(table.read_bytes(),b'{"incomplete":')

    def test_failed_supplement_does_not_start_an_unverified_fill(self):
        import fill_ocr_local as fill
        with patch("sys.argv",["fill",str(self.work)]),patch("bubble_recall_local.launch_with_mit",return_value=4), \
             patch.object(fill,"translate_mapping") as fill_now,patch.object(lq,"emit") as emit:
            self.assertNotEqual(fill.main(),0)
        fill_now.assert_not_called()
        self.assertEqual(emit.call_args.args[0],"error")
        self.assertIn("补检",emit.call_args.kwargs["message"])

    def test_late_fill_reply_does_not_overwrite_intervening_review(self):
        import fill_ocr_local as fill
        f=self.work/"translations.json"
        original={"大丈夫ですか":""}
        f.write_text(json.dumps(original),"utf8")
        edit={"大丈夫ですか":"你还好吗？"}
        def reply(batch):
            f.write_text(json.dumps(edit),"utf8")
            return ["没事吧？"]
        with self.assertRaisesRegex(ValueError,"变化"):
            fill.translate_mapping(original,f,translate_fn=reply)
        self.assertEqual(json.loads(f.read_text("utf8")),edit)

    def test_legacy_cache_cannot_replace_an_unreadable_translation_table(self):
        import bubble_recall_local as recall
        self.supplemental()
        self.supplemental(self.word)
        f=self.work/"translations.json"
        damaged=b'{"p":'
        f.write_bytes(damaged)
        with self.assertRaises(ValueError):
            recall.merge_cached_recall_keys(self.work)
        self.assertEqual(f.read_bytes(),damaged)

    def test_publication_failure_restores_every_prior_page_and_ledger(self):
        import typeset_ocr_local as ty
        from PIL import Image
        original={p:p.read_bytes() for p in [*self.dest.glob("*.png"),self.work/self.im.MANIFEST]}
        def render(root,src,dest,images):
            for p in images:
                Image.new("RGB",(120,120),"yellow").save(dest/p.name)
            return 0,{}
        self.im.ImageReview(self.work)
        original[self.work/self.im.REVIEW]=(self.work/self.im.REVIEW).read_bytes()
        write=self.im._atomic_json
        def fail_on_second_ledger(path, data):
            if path.name==self.im.REVIEW:
                raise OSError("mock write failure")
            return write(path,data)
        with patch("sys.argv",["typeset",str(self.work)]), patch.object(ty,"render_initial",render), \
             patch.object(self.im,"_atomic_json",fail_on_second_ledger):
            self.assertNotEqual(ty.main(),0)
        self.assertFalse((self.dest/"unmade.png").exists())
        for path,data in original.items():
            self.assertEqual(path.read_bytes(),data,path.name)

    def test_one_ocr_guess_and_a_fluent_old_value_do_not_authorize_a_crop_or_model_request(self):
        import fill_ocr_local as fill,crop_mit_local as crop
        import bubble_recall_local as recall
        for reading in ("","これはちがう"):
            box=self.supplemental(reading)
            file=self.work/"translations.json"
            table={self.word:self.saved,"おはよう":"早上好"}
            file.write_text(json.dumps(table),"utf8")
            self.assertTrue(lq.translation_ok(self.word,self.saved))
            self.assertIn(self.word,recall.held_keys(self.work))
            self.assertEqual(crop.uncovered_translated_boxes(self.work,"modern"),[])
            for leftover in (False,True):
                for value in ("",self.saved):
                    table[self.word]=value
                    with patch.object(lq,"emit") as emit:
                        fill.translate_mapping(table,file,translate_fn=lambda batch:self.fail(batch),leftover_only=leftover)
                    self.assertEqual(json.loads(file.read_text("utf8"))[self.word],value)
                    self.assertIn("补检",emit.call_args.kwargs["message"])
            file.write_text(json.dumps({**table,self.word:self.saved}),"utf8")
            st=self.im.ImageReview(self.work,readonly=True)
            report=qa.inspect_images(st,terms={})
            self.assertTrue(any(i["kind"]=="补检待核" and i["priority"] and i["box"]==box for i in report["issues"]))

    def test_agreement_or_an_independently_located_other_page_is_not_lost(self):
        import bubble_recall_local as recall
        self.supplemental()
        self.supplemental(self.word,score=.95)
        self.assertNotIn(self.word,recall.held_keys(self.work))
        self.supplemental()
        (self.ocr/"unmade_ocr.json").write_text(json.dumps([{"text":self.word}]),"utf8")
        self.assertNotIn(self.word,recall.held_keys(self.work))
        region=json.loads((self.work/"bubble_recall.json").read_text("utf8"))["modern"]["regions"][0]
        self.assertTrue(recall.needs_confirmation(region))

    def test_shape_of_secondary_reading_never_confirms_adjacent_or_partial_text(self):
        import bubble_recall_local as recall
        row={"text":"明日こそ会いましょう","score":.98,"covered":False,"xyxy":[50,50,150,180]}
        for result,held in (([],True),([("明日こそ",[50,50,150,180])],True),
                            ([(row["text"],[0,0,40,40])],True),([(row["text"],row["xyxy"])],False)):
            candidate=dict(row)
            recall.compare_reading(candidate,[dict(text=t,box=b,confidence=.99,recheck="agrees") for t,b in result])
            self.assertEqual(recall.needs_confirmation(candidate),held)

    def test_typeset_passes_only_renderable_values_and_does_not_rewrite_the_archive(self):
        import sys, typeset_ocr_local as ty
        self.supplemental()
        f=self.work/"translations.json"
        data=json.dumps({self.word:self.saved,"おはよう":"早上好","SUNRISE":""})
        f.write_text(data,"utf8")
        def capture(cmd,*,env,**unused):
            self.assertNotIn("--ignore-errors",cmd)
            selected=json.loads(Path(env["MIT_TRANSLATIONS_JSON"]).read_text("utf8"))
            self.assertNotIn(self.word,selected)
            self.assertEqual(selected["おはよう"],"早上好")
            self.assertEqual(selected["SUNRISE"],"SUNRISE")
            return 0
        with patch.object(ty,"mit_paths",return_value=(self.work,Path(sys.executable),f)), \
             patch.object(lq,"ports_that_block_gpu",return_value=[]),patch.object(lq,"run_mit_with_page_progress",capture):
            self.assertEqual(ty.run_mit_folder(self.work,self.src,self.dest,config_file=f),0)
        self.assertEqual(f.read_text("utf8"),data)

    def test_invalid_old_value_cannot_reach_the_renderer_or_exact_lookup(self):
        import sys, typeset_ocr_local as ty, bubble_recall_local as br
        file=self.work/"translations.json"
        cases={"そうですね。":"没错。\n根据以上术语表的对应关系和备注，将下面的文本从日文翻译成简体中文：",
               "ずいぶん遅かったね。":"来得真晚。"+"啊哈\n"*120,
               "汽車が来た。":"列车到了。<|im_end|>"}
        good={"用語集を使ってください。":"请使用术语表。","おはよう":"早上好"}
        table={**cases,**good}
        file.write_text(json.dumps(table),"utf8")
        def capture(cmd,*,env,**unused):
            self.assertEqual(json.loads(Path(env["MIT_TRANSLATIONS_JSON"]).read_text("utf8")),good)
            return 0
        with patch.object(ty,"mit_paths",return_value=(self.work,Path(sys.executable),file)), \
             patch.object(lq,"ports_that_block_gpu",return_value=[]),patch.object(lq,"run_mit_with_page_progress",capture):
            self.assertEqual(ty.run_mit_folder(self.work,self.src,self.dest,config_file=file),0)
        for key, value in cases.items():
            self.assertFalse(lq.translation_ok(key,value))
            self.assertFalse(br.lookup_translation(table,key))
        self.assertEqual(json.loads(file.read_text("utf8")),table)
        self.assertFalse(lq.payload_problem("用語集を使ってください。","请使用术语表。"))

    def test_readback_separates_clear_unreadable_weak_and_conflicting_from_visible_errors(self):
        from unittest.mock import Mock
        state=self.im.ImageReview(self.work,readonly=True)
        box=[10,10,75,70]
        reader=Mock(comic_checked=True)
        for value,confidence,check,result in [
            ("早上好",.99,"agrees","match"), ("早上好",.48,"unknown","uncertain"),
            ("早上她",.39,"unknown","uncertain"),("早上好",.98,"conflict","uncertain"),
            ("早上",.99,"agrees","alert"),("",.0,"","missing")]:
            reader.read_output.return_value=[dict(text=value,box=box,confidence=confidence,recheck=check)] if value else []
            with patch.object(state,"detect_regions",return_value=[]),patch("texture_quality.region",return_value=[]):
                report=qa._inspect_images(state,{},None,reader,lambda:None)
            c=report["coverage"]
            self.assertEqual(c["readback_attempts"],1)
            self.assertEqual(c["readback_hits"],int(bool(value)))
            self.assertEqual(sum(c["readback_"+k] for k in ("matched","uncertain","missing","alerts")),1)
            self.assertEqual(c[{"match":"readback_matched","uncertain":"readback_uncertain",
                                "missing":"readback_missing","alert":"readback_alerts"}[result]],1)
            alerts=[i for i in report["issues"] if i["file"]=="modern.png"]
            self.assertEqual(bool(alerts),result!="match")
            if result in ("uncertain","missing"):
                self.assertTrue(any(i["kind"]=="回读未确认" and i["box"]==box for i in alerts))

    def test_same_key_on_another_page_or_far_from_the_untrusted_box_is_still_rendered(self):
        import mit_review_local as runner, bubble_recall_local as recall
        from types import SimpleNamespace as NS
        self.supplemental()
        (self.ocr/"unmade_ocr.json").write_text(json.dumps([{"text":self.word}]),"utf8")
        def region(text,left):
            return NS(text=text,lines=[NS(ravel=lambda:[left,9,left+65,9,left+65,80,left,80])])
        a,b,c=region(self.word,10),region(self.word,150),region("おはよう",10)
        rules=recall.held_regions(self.work)
        self.assertEqual(runner.confirmed_regions([a,b,c],"modern.png",rules),[b,c])
        self.assertEqual(runner.confirmed_regions([a,b,c],"unmade.png",rules),[a,b,c])

    def test_no_changes_or_exclusively_protected_still_report_unscanned_coverage_without_writes(self):
        import typeset_ocr_local as ty
        f=self.work/"translations.json"
        f.write_text('{"SUNRISE":""}',"utf8")
        old=f.read_bytes()
        with patch("sys.argv",["typeset","--pages","legacy",str(self.work)]), \
             patch.object(lq,"emit") as emit,patch.object(ty,"run_mit_folder") as render:
            self.assertEqual(ty.main(),0)
        render.assert_not_called()
        self.assertEqual(f.read_bytes(),old)
        self.assertFalse((self.work/self.im.REVIEW).exists())
        msg=emit.call_args.kwargs["message"]
        for expected in ("保留 1 页","无定位框 3 页","缺坐标 2 处","未做全书找框","批量质检"):
            self.assertIn(expected,msg)

    def test_direct_batch_postprocessing_respects_unknown_outputs(self):
        import crop_mit_local as crop, bubble_recall_local as recall
        with patch.object(crop,"tiny_font_column_jobs",return_value=[("a","b",[2,2,10,10])]), \
             patch.object(crop,"crop_mit_page",return_value=1) as called:
            self.assertEqual(crop.crop_mit_pages(self.work,["legacy","modern"],contents=False,
                                                bubbles=False,tiny_font=True),1)
        self.assertEqual(called.call_args.args[1],"modern")
        with patch.object(recall,"sidecar_labeled_boxes") as inspect:
            recall.restore_source_art(self.work,["legacy"])
        inspect.assert_not_called()

    def test_stale_legacy_skip_is_neither_a_completion_nor_a_progress_increment(self):
        p=self.src/"blank.png"
        self.assertEqual(lq.missing_ocr_pages([p],[self.ocr]),[p])
        self.assertEqual(lq.completed_image_pages([p],ocr_dirs=[self.ocr]),0)
        import ocr_extract_local as ocr
        ocr.mark_empty_ocr([p],self.ocr)
        self.assertEqual(lq.missing_ocr_pages([p],[self.ocr]),[])
        p.write_bytes(b"new file")
        self.assertEqual(lq.completed_image_pages([p],ocr_dirs=[self.ocr]),0)
        self.assertEqual(lq.completed_image_pages([self.src/"legacy.png"],ocr_dirs=[self.ocr]),1)
