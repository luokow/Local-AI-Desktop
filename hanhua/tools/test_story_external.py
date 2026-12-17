"""End-to-end file changes for story review outside RPG Maker."""
from pathlib import Path
from unittest import TestCase, mock
import json
import os
import tempfile

import renpy_text as rp
import story_review as sr
import story_changes as changes
import story_external as ext
import story_formats as fmt
import unity_xuat as xu

NORTH="北へ進んでください。"
INSIDE="ここに入ってはいけません。"
MARKED="{b}[hero!q]{/b}、行きましょう！"
TABLE={NORTH:"请往南走。",INSIDE:"可以进入这里。",MARKED:"{b}[hero!q]{/b}，走吧！","家に帰る":"回家"}
RPY='''define e = Character("Erin")
label hall:
    e "北へ進んでください。"   # keep me
    f "ここに入ってはいけません。"
    menu:
        "家に帰る":
            e "北へ進んでください。"
    python:
        e "ここに入ってはいけません。"
    e "{b}[hero!q]{/b}、行きましょう！"
    return
'''

def answer(r,text="请往北走。"):
    proof=sr.auto_evidence(r,text)
    return sr._answer(r,"change","核对方向",text,auto=bool(proof),proof=proof)

def rows(st):
    return sr.analyze(st)["rows"]

class Files(TestCase):
    def setUp(self):
        box=tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        env=mock.patch.dict(os.environ,{"HANHUA_GLOSSARY":""})
        env.start()
        self.addCleanup(env.stop)
        self.base=Path(box.name).resolve()
        self.root=self.base/"test"
        self.copy=self.base/"test-简中"
        self.work=self.base/"work"
        self.source=self.root/"game/sub/story.rpy"
        self.output=self.copy/"game/sub/story.rpy"
        self.manifest=self.copy/"LocalAI-翻译结果.json"
        self.folder=xu.text_dir(self.root)
        self.filled=self.folder/"01_filled.txt"

    def renpy(self,mode="machine"):
        data=RPY.replace("\n","\r\n").encode("utf-8-sig")
        for p in self.source,self.output:
            p.parent.mkdir(parents=True)
            p.write_bytes(data)
        rp.write_translation(self.copy,TABLE)
        desc=dict(schema_version=1,items=[dict(source=k,translation=v) for k,v in TABLE.items()])
        if mode:
            desc["story"]=fmt.renpy_receipt(self.root,manual=mode=="manual")
        self.manifest.write_text(json.dumps(desc),"utf8")
        return self.open()

    def renpy_scripts(self,scripts,table):
        for relative,text in scripts.items():
            for root in (self.root,self.copy):
                path=root/"game"/relative
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(text.replace("\n","\r\n"),"utf8")
        rp.write_translation(self.copy,table)
        self.manifest.write_text(json.dumps(dict(schema_version=1,
            items=[dict(source=source,translation=translation) for source,translation in table.items()],
            story=fmt.renpy_receipt(self.root,manual=False))),"utf8")
        return self.open()

    def open(self,engine="renpy"):
        return ext.open_state(engine,self.root,self.copy if engine=="renpy" else None,work_root=self.work)

    def unity(self):
        self.folder.mkdir(parents=True)
        (self.root/"test_Data").mkdir()
        self.filled.write_bytes(("// header\r\n"+NORTH+"=请往南走。\r\n"+INSIDE+"=可以进入这里。\r\n"+
              "設定=设置\r\nr:テスト=测试\r\n"+MARKED+"="+TABLE[MARKED]+"\r\n").encode("utf-8-sig"))
        (self.folder/"00_preextract.txt").write_text(NORTH+"=请往南走。\n","utf8")
        (self.folder/"00_terms.txt").write_text("ここ=这里\n","utf8")
        return self.open("unity")

    def test_people_panel_can_render_and_search_script_lines_and_event_positions(self):
        import story_window as window
        report=sr.analyze(self.renpy())
        shown=window.people(report,"story.rpy")
        self.assertIn("第 3 行",str(shown))
        self.assertIn("label hall",str(shown))
        self.assertIn("指令 9",window._where(dict(file="Map001.json",owner="A",index=9)))
        self.assertIn("没有匹配",window.people(report,"no-such-line")[0][0])

    def test_renpy_each_occurrence_speaker_choice_and_reopen(self):
        st=self.renpy()
        before=self.output.read_bytes()
        orig=self.source.read_bytes()
        a,b,c,d,e=rows(st)
        self.assertEqual([a["speaker"],b["speaker"],c["kind"]],["e","f","choice"])
        self.assertEqual(a["following"][0]["source"],INSIDE)
        self.assertFalse(b["following"] or c["following"] or c["previous"] or d["previous"] or d["following"] or e["previous"])
        self.assertNotEqual(a["id"],d["id"])
        self.assertTrue(answer(a)["auto"])
        self.assertEqual(1,changes.write(st,[answer(a)],automatic=True)["verified"])
        self.assertEqual(self.output.read_bytes(),before.replace("请往南走。".encode(),"请往北走。".encode(),1))
        st=self.open()
        self.assertTrue(rows(st)[0]["protected"])
        self.assertFalse(rows(st)[3]["protected"])
        self.assertEqual(changes.undo(st)["verified"],1)
        self.assertEqual(self.output.read_bytes(),before)
        self.assertEqual(self.source.read_bytes(),orig)

    def test_new_light_pass_only_reopens_stale_person_and_name_evidence(self):
        st=self.renpy_scripts({"start.rpy":'''define m = Character("ユミ")
label room:
    n "ユミが泣いた。"
    n "ユミは去った。"
    n "ユミが戻った。"
    n "雨が降った。"
'''},{"ユミが泣いた。":"由美哭了。","ユミは去った。":"由美走了。","ユミが戻った。":"优米回来了。","雨が降った。":"下雨了。"})
        report=sr.analyze(st)
        _,_,alias,other=report["rows"]
        self.assertTrue(alias["name_check"])
        with mock.patch.object(sr.meaning,"REVISION",1):
            sr.save_results(st,report,[sr._answer(row,"keep","旧") for row in (alias,other)],model="light")
        self.assertEqual(set(sr.saved(st,report,model="light")),{other["id"]})
        sr.save_results(st,report,[sr._answer(alias,"uncertain","待核")],model="light")
        self.assertIn(alias["id"],sr.saved(st,report,model="light"))

    def _nickname_scene(self,extra="",follow="村田在哪里收到了信？",alias="小婷读了信。",name="夏木由子笑了。"):
        return self.renpy_scripts({"before.rpy":'''define a = Character("村田")
define b = Character("会長")
label entrance:
    a "夏木涼子さんは転校生です。"
    b "夏木涼子の愛称はリョウです。"
    a "リョウはここにいます。"
    a "手紙を預かったのは誰ですか？"
    b "夏木涼子です。"
    jump office
'''+extra,"office.rpy":'''label office:
    a "彼女はどこで手紙を受け取りましたか？"
    b "リョウが手紙を読みました。"
    a "夏木涼子が笑った。"
    return
'''},{"夏木涼子さんは転校生です。":"夏木凉子是转学生。","夏木涼子の愛称はリョウです。":"夏木凉子的昵称是小凉。",
     "リョウはここにいます。":"小凉在这里。","手紙を預かったのは誰ですか？":"谁保管了信？","夏木涼子です。":"是夏木凉子。",
     "彼女はどこで手紙を受け取りましたか？":follow,"リョウが手紙を読みました。":alias,"夏木涼子が笑った。":name})

    def test_nickname_without_character_caption_and_jump_after_answer(self):
        st=self._nickname_scene()
        report=sr.analyze(st)
        self.assertEqual(report["counts"]["priority"],3)
        first,alias,name=report["rows"][-3:]
        self.assertIn("跨场景指代待核",first["flags"])
        self.assertIn("夏木凉子",first["reference_hint"]["reason"])
        item,=sr.review(st,report,None,ids=[first["id"]])
        self.assertEqual(item["proposal"],"夏木凉子在哪里收到了信？")
        self.assertFalse(item["auto"])
        self.assertEqual(alias["name_hints"],{"リョウ":"小凉"})
        self.assertEqual(name["name_hints"],{"夏木涼子":"夏木凉子"})
        self.assertFalse(any(r["auto_allowed"] for r in (first,alias,name)))
        self.assertEqual(rows(self.open()),report["rows"])

    def test_nickname_must_not_cross_a_second_branch_entry_or_dynamic_route(self):
        for extra in ("label another:\n    jump office\n","label another:\n    jump expression dest\n"):
            self.assertEqual(sr.analyze(self._nickname_scene(extra))["counts"]["priority"],0)

    def test_nickname_normal_wording_and_neutral_pronoun_are_not_errors(self):
        st=self._nickname_scene(follow="她在哪里收到了信？",alias="小凉读了信。",name="夏木凉子笑了。")
        self.assertEqual(sr.analyze(st)["counts"]["priority"],0)
        st=self._nickname_scene(follow="村田家附近，她在哪里收到了信？",alias="小凉读了信。",name="夏木凉子笑了。")
        self.assertEqual(sr.analyze(st)["counts"]["priority"],0)

    def test_alias_shared_by_another_person_does_not_supply_a_name(self):
        st=self._nickname_scene('label other:\n    a "金田亮の愛称はリョウです。"\n    return\n')
        self.assertFalse(any(r.get("reference_hint") for r in rows(st)))

    def test_asking_about_a_different_object_does_not_carry_the_named_answer(self):
        st=self._nickname_scene()
        isolated=rows(st)[-3]
        self.assertIn("reference_hint",isolated)
        for root in (self.root,self.copy):
            p=root/"game"/"office.rpy"
            text=p.read_text("utf8").replace("どこで手紙を","どこで小包を").replace("收到了信","收到了包裹")
            p.write_text(text,"utf8")
        receipt=json.loads(self.manifest.read_text("utf8"))
        receipt["story"]=fmt.renpy_receipt(self.root,manual=False)
        for item in receipt["items"]:
            item["source"]=item["source"].replace("どこで手紙を","どこで小包を")
            item["translation"]=item["translation"].replace("收到了信","收到了包裹")
        self.manifest.write_text(json.dumps(receipt),"utf8")
        actual=rows(self.open())[-3]
        self.assertFalse(actual["protected"])
        self.assertNotIn("reference_hint",actual)

    def test_stored_nickname_only_proposal_cannot_override_the_current_route(self):
        st=self.renpy_scripts({"route.rpy":'''label north:
    a "こちらのナツは北館の夏川さんです。"
    b "ナツと呼んでね。"
    return
'''},{"こちらのナツは北館の夏川さんです。":"这位阿夏是北馆的夏川。","ナツと呼んでね。":"叫我阿夏吧。"})
        report=sr.analyze(st)
        first,second=report["rows"]
        sr.save_results(st,report,[sr._answer(first,"change","改名字","这位纳兹是北馆的夏川。"),
                                   sr._answer(second,"keep","保留")],model="light")
        self.assertEqual(set(sr.saved(st,report,model="light")),{second["id"]})

    def test_renpy_scene_bridge_exposes_one_question_without_extending_auto_write(self):
        question="ドアを閉めたのはレンですか？"
        answer_text="うん、閉めてたよ。"
        st=self.renpy_scripts({"scene.rpy":'''label hall:
    e "ドアを閉めたのはレンですか？"
    scene black
    with dissolve
    f "うん、閉めてたよ。"
    return
'''},{question:"门是莲关的吗？",answer_text:"嗯，是我关的。"})
        question_row,answer_row=rows(st)
        self.assertFalse(question_row.get("bridge"))
        self.assertEqual(answer_row["bridge"]["source"],question)
        self.assertIn("label hall",answer_row["bridge"]["place"])
        self.assertFalse(answer_row["auto_allowed"])
        self.assertFalse(answer_row["previous"] or answer_row["following"])

    def test_renpy_unique_cross_file_jump_bridges_only_the_target_opening_answer(self):
        question="鍵を持ったのはミカですか？"
        answer_text="はい、私が持ってたよ。"
        st=self.renpy_scripts({"ask.rpy":'''label ask:
    e "鍵を持ったのはミカですか？"
    jump reply
''',"reply.rpy":'''label reply:
    scene black
    f "はい、私が持ってたよ。"
    f "もう行こう。"
'''},{question:"钥匙是美香拿着吗？",answer_text:"是，我拿着。","もう行こう。":"走吧。"})
        found={row["source"]:row for row in rows(st)}
        self.assertEqual(found[answer_text]["bridge"]["source"],question)
        self.assertFalse(found[answer_text]["auto_allowed"])
        self.assertFalse(found["もう行こう。"].get("bridge"))

    def test_renpy_dynamic_entry_invalidates_an_otherwise_unique_jump(self):
        st=self.renpy_scripts({"ask.rpy":'''label ask:
    e "鍵を持ったのはミカですか？"
    jump reply
label elsewhere:
    jump expression destination
''',"reply.rpy":'''label reply:
    f "はい、私が持ってたよ。"
'''},{"鍵を持ったのはミカですか？":"钥匙是美香拿着吗？","はい、私が持ってたよ。":"是，我拿着。"})
        self.assertFalse(any(row.get("bridge") for row in rows(st)))

    def test_renpy_bridge_rejects_plain_adjacency_branch_menu_and_ambiguous_jump(self):
        question="レンが閉めたの？"
        answer_text="うん、閉めてたよ。"
        st=self.renpy_scripts({"main.rpy":'''label plain:
    e "レンが閉めたの？"
    f "うん、閉めてたよ。"
label branch:
    if ready:
        e "レンが閉めたの？"
        f "うん、閉めてたよ。"
label choices:
    e "レンが閉めたの？"
    menu:
        "進む":
            jump reply
label jump:
    e "レンが閉めたの？"
    jump reply
label reply:
    f "うん、閉めてたよ。"
''',"other.rpy":'''label reply:
    f "うん、閉めてたよ。"
'''},{question:"是莲关的吗？",answer_text:"嗯，他关的。","進む":"继续"})
        self.assertTrue(all(not row.get("bridge") for row in rows(st)))

    def test_renpy_bridge_rejects_multiple_dynamic_call_and_fallthrough_entries(self):
        question="ミカが閉めたの？"
        answer_text="うん、閉めてたよ。"
        st=self.renpy_scripts({"scene.rpy":'''label q1:
    e "ミカが閉めたの？"
    jump answer
label q2:
    e "ミカが閉めたの？"
    jump answer
label dynamic:
    e "ミカが閉めたの？"
    jump answer if ready
label caller:
    call answer
    return
label prior:
    e "ただの話だよ。"
label answer:
    f "うん、閉めてたよ。"
'''},{question:"是美香关的吗？",answer_text:"嗯，她关的。","ただの話だよ。":"只是说说。"})
        found={row["source"]:row for row in rows(st)}
        self.assertFalse(found[answer_text].get("bridge"))

    def test_legacy_no_auto_and_human_protected(self):
        st=self.renpy("")
        self.assertFalse(rows(st)[0]["protected"])
        self.assertFalse(answer(rows(st)[0])["auto"])
        with self.assertRaises(ValueError):
            changes.write(st,[answer(rows(st)[0])],automatic=True)
        desc=json.loads(self.manifest.read_bytes())
        desc["story"]=fmt.renpy_receipt(self.root,manual=True)
        self.manifest.write_text(json.dumps(desc),"utf8")
        self.assertTrue(all(r["protected"] for r in rows(self.open())))

    def test_renpy_cannot_change_expressions_or_tags_or_newline(self):
        st=self.renpy()
        r=rows(st)[-1]
        for proposal in ["{b}[hero]{/b}，走啊！","{b}[hero!q]{/b}，去吧[fn()]！",
                         "{b}[hero!q]{/b}\n，走呀！","{b}[hero!q]{/b}，走呀！{p}","{b}[hero!q]{/b}，走呀！["]:
            with self.subTest(proposal=proposal),self.assertRaises(ValueError):
                sr.checked_text(r,proposal)
        change='{b}[hero!q]{/b}，说"出发"！'
        changes.write(st,[answer(r,change)])
        self.assertEqual(rows(self.open())[-1]["translation"],change)

    def test_unrelated_copy_and_changed_files_cannot_write(self):
        st=self.renpy()
        first=rows(st)[0]
        original=self.output.read_bytes()
        self.output.write_bytes(original.replace(b"keep me",b"external"))
        with self.assertRaises(ValueError):
            changes.write(st,[answer(first)])
        with self.assertRaises(ValueError):
            rows(self.open())
        self.output.write_bytes(original)
        self.source.write_bytes(self.source.read_bytes().replace(b"label hall",b"label gate"))
        with self.assertRaises(ValueError):
            rows(self.open())
        with self.assertRaises(ValueError):
            ext.open_state("renpy",self.root,self.root,work_root=self.work)

    def test_external_revision_rollback_and_atomic_recovery(self):
        st=self.renpy()
        a=rows(st)[0]
        before=self.output.read_bytes()
        with mock.patch.object(st,"verify_story",side_effect=ValueError("fault")):
            with self.assertRaisesRegex(ValueError,"fault"):
                changes.write(st,[answer(a)])
        self.assertEqual(self.output.read_bytes(),before)
        self.assertFalse((st.work/changes.JOURNAL).exists())
        changes.write(st,[answer(a)])
        mutated=self.output.read_bytes()+b"# external\n"
        self.output.write_bytes(mutated)
        with self.assertRaises(ValueError):
            changes.undo(st)
        self.assertEqual(self.output.read_bytes(),mutated)

    def test_ui_reference_can_flag_a_protected_mirror_without_unlocking_it(self):
        import story_window as window
        self.unity()
        data="ライセンス=许可\nライセンス表記=许可声明\nオートセーブ=存档\n許可する=许可\n"
        self.filled.write_text(data,"utf8")
        other=self.folder/"_AutoGeneratedTranslations.txt"
        other.write_text(data,"utf8")
        st=self.open("unity")
        r={x["source"]:x for x in rows(st)}
        for src,dst in (("ライセンス","许可证"),("ライセンス表記","许可证声明"),("オートセーブ","自动存档")):
            self.assertTrue(r[src]["protected"])
            self.assertIn("界面用词待核",r[src]["flags"])
            self.assertIn(dst,str(window._translation(r[src],None)))
        self.assertFalse(r["許可する"].get("ui_hint"))
        self.assertEqual(other.read_text("utf8"),data)
        self.assertEqual(self.filled.read_text("utf8"),data)
        other.write_text("ライセンス=许可证\n","utf8")
        (self.folder/"00_terms.txt").write_text("オートセーブ=存档\n","utf8")
        r={x["source"]:x for x in rows(self.open("unity"))}
        self.assertFalse(r["ライセンス"].get("ui_hint") or r["オートセーブ"].get("ui_hint"))

    def test_unity_mirror_no_chronology_confirmation_and_undo(self):
        st=self.unity()
        a,b,c=rows(st)
        self.assertEqual([r["source"] for r in rows(st)],[NORTH,INSIDE,MARKED])
        self.assertFalse(any(r["previous"] or r["following"] or r["speaker"] for r in rows(st)))
        self.assertFalse(sr.analyze(st)["voices"])
        self.assertFalse(a["protected"])
        self.assertTrue(b["protected"])
        self.assertFalse(answer(a)["auto"])
        before={p:p.read_bytes() for p in self.folder.iterdir()}
        with self.assertRaises(ValueError):
            changes.write(st,[answer(a)],automatic=True)
        changes.write(st,[answer(a)])
        self.assertEqual(xu.load_all_maps(self.folder)[NORTH],"请往北走。")
        self.assertEqual(self.filled.read_bytes(),before[self.filled].replace("请往南走。".encode(),"请往北走。".encode()))
        self.assertTrue(rows(self.open("unity"))[0]["protected"])
        changes.undo(self.open("unity"))
        self.assertEqual(before,{p:p.read_bytes() for p in self.folder.iterdir()})

    def test_unity_new_override_duplicate_scope_and_links(self):
        st=self.unity()
        a=rows(st)[0]
        user=self.folder/"99_user.txt"
        user.write_text(NORTH+"=请向北方前进。\n","utf8")
        with self.assertRaises(ValueError):
            changes.write(st,[answer(a)])
        self.assertTrue(rows(self.open("unity"))[0]["protected"])
        user.write_text("","utf8")
        original=self.filled.read_bytes()
        self.filled.write_bytes(original+(NORTH+"=请往南走。\n").encode())
        self.assertTrue(rows(self.open("unity"))[0]["protected"])
        self.filled.write_bytes(original+b"#set level 1\n")
        self.assertTrue(all(r["protected"] for r in rows(self.open("unity"))))
        os.link(self.filled,self.base/"shared.txt")
        with self.assertRaises(ValueError):
            rows(self.open("unity"))

    def test_interruption_and_resume_are_location_specific(self):
        st=self.renpy()
        report=sr.analyze(st)
        a=report["rows"][0]
        sr.save_results(st,report,[answer(a)])
        second=self.open()
        restored=sr.saved(second,sr.analyze(second))
        self.assertEqual(list(restored),[a["id"]])
        self.assertFalse(restored[a["id"]]["auto"])
        changes.write(second,[restored[a["id"]]])
        self.assertFalse(sr.saved(second,sr.analyze(second)))

    def test_generated_overlay_only_exact_visible_strings_no_code_execution(self):
        from renpy_compiled import _overlay,_with_cjk_font
        (self.root/"game").mkdir(parents=True)
        (self.root/"game/scene.rpyc").write_bytes(b"opaque")
        overlay=self.copy/fmt.OVERLAY
        overlay.parent.mkdir(parents=True)
        original=_overlay({k:_with_cjk_font(v) for k,v in TABLE.items()},{INSIDE:TABLE[INSIDE]})
        overlay.write_text(original,encoding="utf8")
        receipt=fmt.renpy_receipt(self.root,manual=False)
        self.manifest.write_text(json.dumps(dict(schema_version=1,story=receipt,
            items=[dict(source=k,translation=v) for k,v in TABLE.items()])),"utf8")
        before=overlay.read_bytes()
        st=self.open()
        a=rows(st)[0]
        self.assertTrue(all(not r["speaker"] and not r["previous"] and not r["following"] for r in rows(st)))
        self.assertFalse(any(r["source"]==INSIDE and not r["protected"] for r in rows(st)))
        self.assertFalse(answer(a)["auto"])
        changes.write(st,[answer(a)])
        self.assertIn(_with_cjk_font("请往北走。"),overlay.read_text("utf8"))
        self.assertEqual(rows(st)[0]["translation"],"请往北走。")
        changes.undo(st)
        self.assertEqual(overlay.read_bytes(),before)
        overlay.write_text(original+"\n# changed filter\n","utf8")
        with self.assertRaises(ValueError):
            rows(self.open())
        overlay.write_text(original.replace("json.loads(","json.loads(side_effect()+",1),"utf8")
        with self.assertRaises(ValueError):
            rows(self.open())

    def test_review_model_switch_does_not_hide_unread_or_restore_write_authority(self):
        st=self.renpy()
        first=sr.analyze(st)
        a=first["rows"][0]
        sr.save_results(st,first,[answer(a)],model="light")
        self.assertFalse(sr.saved(st,first,model="original"))
        sr.save_results(st,first,[sr._answer(a,"keep","复查原译")])
        self.assertEqual(sr.saved(st,first,model="original")[a["id"]]["verdict"],"keep")
        cached=sr.saved(st,first,model="light")[a["id"]]
        self.assertEqual(cached["verdict"],"change")
        self.assertFalse(cached["auto"])

    def test_assistant_renpy_sibling_and_unity_never_install(self):
        import game_assistant as ga
        self.renpy()
        p=ga.plan("审校剧情",self.root)
        self.assertEqual(p["engine"],"renpy")
        self.assertEqual(p["handler"],"story_external.py")
        self.assertIn(str(self.copy),ga._materialize_args(p,review_dir=None,work_dir=None))
        self.assertIn("简中",p["boundary"])
        self.assertNotEqual(ga.plan("汉化游戏再审校剧情",self.root)["handler"],"one_click_game_text.py")
        self.unity()
        (self.root/"UnityPlayer.dll").write_bytes(b"")
        p=ga.plan("帮我审校剧情，自动修复",self.root)
        self.assertEqual(p["handler"],"story_external.py")
        self.assertIn("手动",p["boundary"])
        self.assertIn("unity",p["arguments"])
        self.assertFalse(ga.plan("汉化游戏",self.root)["handler"])
        self.assertIsNone(ga.plan("只检查，不要汉化",self.root)["handler"])

    def test_assistant_combined_first_translation_and_compiled_detection(self):
        import game_assistant as ga
        (self.root/"game").mkdir(parents=True)
        (self.root/"game/story.rpyc").write_bytes(b"fake")
        p=ga.plan("汉化游戏再审校剧情",self.root)
        self.assertEqual(p["engine"],"renpy")
        self.assertEqual(p["action"],"translate_game_then_review_story")
        self.assertIn("--local",p["arguments"])
        self.assertNotIn("--inspect-only",p["arguments"])
        self.assertIsNone(ga.plan("帮我审校剧情",self.root)["handler"])
        self.assertIn("--inspect-only",ga.plan("帮我汉化这个游戏",self.root)["arguments"])
