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
