"""End-to-end checks for carrying a confirmed correction to a new edition."""
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase, mock

import renpy_text as rp
import story_changes as changes
import story_external as external
import story_formats as fmt
import story_review as review
import unity_xuat as xu

LINE="明日は北門で待っていてください。"
FIRST="明天请在南门等。"
FIX="明天请在北门等。"
SECOND="朝ご飯はもう食べましたか？"
THIRD="帰りに図書館へ寄りましょう。"
TABLE={LINE:FIRST,SECOND:"吃过早饭了吗？",THIRD:"回去的时候去图书馆吧。"}
SCRIPT=f'''define ann = Character("杏奈")
define yu = Character("優子")
label start:
    ann "{SECOND}"
    ann "{LINE}"
    yu "{THIRD}"
    return
label elsewhere:
    yu "{LINE}"
    return
'''


def edit(state,source=LINE,target=FIX,which=0):
    row=[r for r in review.analyze(state)["rows"] if r["source"]==source][which]
    return changes.write(state,[dict(id=row["id"],signature=row["signature"],
                                    verdict="change",reason="人工核对",proposal=target)])


def contents(root):
    return {p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}


class Editions(TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base=Path(folder.name).resolve()
        self.work=self.base/"work"
        env=mock.patch.dict(os.environ,HANHUA_GLOSSARY="")
        env.start()
        self.addCleanup(env.stop)

    def unity(self,version,*,product="Night Train",table=None,file="01_filled.txt"):
        root=self.base/version
        data=root/"NightTrain_Data"
        data.mkdir(parents=True)
        (data/"app.info").write_text("Rain Studio\n"+product,encoding="utf8")
        path=xu.text_dir(root)/file
        path.parent.mkdir(parents=True)
        body="".join(k+"="+v+"\r\n" for k,v in (table or TABLE).items())
        path.write_bytes(body.encode("utf-8-sig"))
        return external.open_state("unity",root,work_root=self.work)

    def reopen(self,st):
        return external.open_state(st.engine,st.source,st.dest,work_root=self.work)

    def renpy(self,version,script=SCRIPT,*,save="train-21008",table=TABLE):
        src=self.base/version
        dst=external.candidate("renpy",src)
        for root in src,dst:
            game=root/"game"
            game.mkdir(parents=True)
            (game/"options.rpy").write_text('define config.name = _("夜の列車")\n'+
                      'define config.save_directory = '+json.dumps(save)+'\n',encoding="utf8")
            (game/"script.rpy").write_bytes(script.replace("\n","\r\n").encode("utf-8-sig"))
        rp.write_translation(dst,table)
        info=dict(schema_version=1,items=[dict(source=k,translation=v) for k,v in table.items()],
                  story=fmt.renpy_receipt(src,manual=False))
        (dst/fmt.MANIFEST).write_text(json.dumps(info),encoding="utf8")
        return external.open_state("renpy",src,dst,work_root=self.work)

    def test_shifted_scene_keeps_the_single_edit_and_preserves_neighbor_and_other_speaker(self):
        old=self.renpy("previous")
        edit(old)
        new=self.renpy("patch",script=SCRIPT.replace("label start:","# prologue\nlabel start:"))
        file=new.dest/"game/script.rpy"
        before=file.read_bytes()
        p=new.compare_edition(old.dest)
        item,=p["rows"]
        self.assertEqual(("ready",False,FIX), (item["status"],item["shared"],item["target"]))
        self.assertIn("第 5 行",item["previous"])
        self.assertIn("第 6 行",item["place"])
        self.assertEqual(1,new.accept_edition(old.dest,[item["id"]],expected=p["stamp"])["verified"])
        self.assertEqual(before.replace(FIRST.encode(),FIX.encode(),1),file.read_bytes())
        self.assertEqual(1,changes.undo(self.reopen(new))["verified"])
        self.assertEqual(file.read_bytes(),before)

    def test_assistant_only_opens_comparison_for_requests_to_compare_existing_text(self):
        import game_assistant as ga
        for st in (self.renpy("script"),self.unity("dictionary")):
            if st.engine=="unity":
                (st.source/"UnityPlayer.dll").touch()
            for request in ("游戏更新了，沿用旧版人工改译","对比旧版","核对上一版的手改对白","游戏更新了，想复用旧译"):
                with self.subTest(engine=st.engine,request=request):
                    p=ga.plan(request,st.source)
                    self.assertEqual("compare_story_editions",p["action"])
                    self.assertEqual("story_external.py",p["handler"])
                    self.assertEqual("ready_for_confirmation",p["status"])
                    self.assertIn("不调用模型",p["boundary"])
                    self.assertIn("旧版",ga.ACTIONS[p["action"]])
                    self.assertIn(str(st.source),ga._materialize_args(p,review_dir=None,work_dir=None))
                    self.assertFalse(p["writes"])
            for request in ("不要沿用旧版","只迁移旧版贴图","是否有新版？","暂不迁移人工改译","只是想知道更新了什么","只检查沿用旧版的条件，不改文件"):
                self.assertNotEqual("story_external.py",ga.plan(request,st.source)["handler"],request)
        (st.source/"BepInEx/Translation/zh-CN/Text/01_filled.txt").unlink()
        self.assertIsNone(ga.plan("沿用旧版人工改译",st.source)["handler"])

    def test_unapproved_suggestion_and_a_real_auto_fix_do_not_become_hand_edits(self):
        from test_story_external import NORTH,answer
        script=SCRIPT.replace(LINE,NORTH)
        table={NORTH:"请往南走。",SECOND:TABLE[SECOND],THIRD:TABLE[THIRD]}
        old=self.renpy("previous",script,table=table)
        new=self.renpy("patch",script,table=table)
        report=review.analyze(old)
        row=next(r for r in report["rows"] if r["source"]==NORTH)
        review.save_results(old,report,[answer(row)])
        self.assertEqual([],new.compare_edition(old.source)["rows"])
        changes.write(old,[answer(row)],automatic=True)
        self.assertEqual([],new.compare_edition(old.source)["rows"])
        edit(old,source=SECOND,target="你已经吃过早餐了吗？")
        self.assertEqual([SECOND],[v["source"] for v in new.compare_edition(old.source)["rows"]])

    def test_untrusted_edit_and_changed_identity_after_preview_block_the_write(self):
        old=self.unity("old")
        edit(old)
        new=self.unity("new")
        plan=new.compare_edition(old.source)
        file=old.source/"NightTrain_Data/app.info"
        original=file.read_bytes()
        file.write_text("Rain Studio\nA New Game",encoding="utf8")
        with self.assertRaisesRegex(ValueError,"作品"):
            new.accept_edition(old.source,[plan["rows"][0]["id"]],expected=plan["stamp"])
        file.write_bytes(original)
        raw=json.loads(old.review_path.read_bytes())
        key=plan["rows"][0]["id"]
        raw["overrides"][key]["note"]="篡改后的说明"
        old.review_path.write_text(json.dumps(raw),encoding="utf8")
        self.assertEqual("review",new.compare_edition(old.source)["rows"][0]["status"])
        self.assertEqual(TABLE,xu.load_all_maps(xu.text_dir(new.source)))

    def test_old_record_change_during_readback_rolls_back_new_files_and_keeps_external_edit(self):
        old=self.unity("old")
        edit(old)
        new=self.unity("new")
        original=contents(new.source)
        current_record=new.review_path.read_bytes()
        p=new.compare_edition(old.source)
        verify=new.verify_story
        external=old.review_path.read_bytes()+b"\n"
        def other_window(rows,values):
            result=verify(rows,values)
            old.review_path.write_bytes(external)
            return result
        with mock.patch.object(new,"verify_story",other_window),self.assertRaisesRegex(ValueError,"重新|变化"):
            new.accept_edition(old.source,[p["rows"][0]["id"]],expected=p["stamp"])
        self.assertEqual(external,old.review_path.read_bytes())
        self.assertEqual(current_record,new.review_path.read_bytes())
        self.assertEqual(original,contents(new.source))
        self.assertFalse(changes.can_undo(self.reopen(new)))

    def test_preview_never_trusts_replaced_text_and_a_newer_lock_rejects_the_batch(self):
        old=self.unity("old")
        edit(old)
        new=self.unity("new")
        p=new.compare_edition(old.source)
        item,=p["rows"]
        item["target"]="这条文字来自被修改的预览。"
        new.accept_edition(old.source,[item["id"]],expected=p["stamp"])
        self.assertEqual(FIX,xu.load_all_maps(xu.text_dir(new.source))[LINE])
        changes.undo(new)
        p=new.compare_edition(old.source)
        sibling=self.reopen(new)
        edit(sibling,target="明天我们在北门见。")
        before=contents(self.base)
        with self.assertRaisesRegex(ValueError,"窗口|修改"):
            new.accept_edition(old.source,[item["id"]],expected=p["stamp"])
        self.assertEqual(before,contents(self.base))

    def test_branch_action_changes_and_hash_in_condition_do_not_hide_new_destination(self):
        branch=SCRIPT.replace("    ann", "        ann").replace('    yu "'+THIRD, '        yu "'+THIRD)
        branch=branch.replace("label start:",'label start:\n    if tint == "#ffeeaa":')
        old=self.renpy("old",script=branch)
        edit(old)
        new=self.renpy("new",script=branch.replace("#ffeeaa","#aaffee"))
        result=new.compare_edition(old.source)["rows"][0]
        self.assertEqual("review",result["status"])
        self.assertTrue(result.get("candidates"))

    def test_changed_choice_jump_is_not_a_match(self):
        script=SCRIPT.replace('    ann "'+LINE+'"',f'    menu:\n        "{LINE}":\n            $ b = 9\n            jump north')
        old=self.renpy("old",script=script)
        edit(old)
        new=self.renpy("new",script=script.replace("jump north","jump south"))
        self.assertEqual("review",new.compare_edition(old.source)["rows"][0]["status"])
        same=self.renpy("same",script="# extra line\n"+script)
        self.assertEqual("ready",same.compare_edition(old.source)["rows"][0]["status"])

    def test_changed_cues_and_duplicate_dialogue_stay_unselected(self):
        old=self.renpy("v1")
        edit(old)
        for tag,script in {
            "different-person":SCRIPT.replace('ann "'+LINE,'yu "'+LINE),
            "different-name":SCRIPT.replace("杏奈","杏子"),
            "different-question":SCRIPT.replace(SECOND,THIRD).replace("label elsewhere:",f'label elsewhere:\n    yu "{SECOND}"'),
            "different-label":SCRIPT.replace("label start:", "label home:"),
            "different-branch":SCRIPT.replace("    ann","        ann").replace("label start:","label start:\n    if checked:"),
            "ambiguous":SCRIPT.replace("    return",f'    ann "{SECOND}"\n    ann "{LINE}"\n    yu "{THIRD}"\n    return',1)
        }.items():
            with self.subTest(tag=tag):
                current=self.renpy(tag,script)
                snap=contents(self.base)
                p=current.compare_edition(old.source)
                self.assertEqual("review",p["rows"][0]["status"])
                with self.assertRaises(ValueError):
                    current.accept_edition(old.source,[p["rows"][0]["id"]],expected=p["stamp"])
                self.assertEqual(snap,contents(self.base))
        wrong=self.renpy("other",save="different-900")
        with self.assertRaisesRegex(ValueError,"作品"):
            wrong.compare_edition(old.source)

    def test_unity_preview_manual_only_select_one_reread_and_undo(self):
        old=self.unity("old")
        edit(old)
        edit(old,SECOND,"你吃过早饭了吗？")
        new=self.unity("new",table=dict(reversed(list(TABLE.items()))))
        before=contents(self.base)
        plan=new.compare_edition(old.source)
        self.assertEqual(before,contents(self.base))
        self.assertCountEqual([LINE,SECOND],[r["source"] for r in plan["rows"]])
        item=next(r for r in plan["rows"] if r["source"]==LINE)
        self.assertEqual(("ready",FIX,FIRST,True),
            (item["status"],item["target"],item["current"],item["shared"]))
        self.assertEqual(1,new.accept_edition(old.source,[item["id"]],expected=plan["stamp"])["verified"])
        actual=xu.load_all_maps(xu.text_dir(new.source))
        self.assertEqual({**TABLE,LINE:FIX},actual)
        self.assertEqual(1,changes.undo(self.reopen(new))["verified"])
        self.assertEqual(xu.load_all_maps(xu.text_dir(new.source)),TABLE)
        for name,data in before.items():
            if not (self.base/name).is_relative_to(new.work):
                self.assertEqual((self.base/name).read_bytes(),data,name)

    def test_changed_shared_key_is_a_conflict_unless_new_translation_is_already_confirmed(self):
        old=self.unity("old")
        edit(old)
        new=self.unity("new",table={**TABLE,LINE:"明天在北门会合，别迟到。"})
        snapshot=contents(self.base)
        p=new.compare_edition(old.source)
        self.assertEqual("review",p["rows"][0]["status"])
        with self.assertRaises(ValueError):
            new.accept_edition(old.source,[p["rows"][0]["id"]],expected=p["stamp"])
        self.assertEqual(snapshot,contents(self.base))
        edit(new,target="明天请在北门等我。")
        self.assertEqual("protected",new.compare_edition(old.source)["rows"][0]["status"])
        same=self.unity("same",table={**TABLE,LINE:FIX})
        self.assertEqual("same",same.compare_edition(old.source)["rows"][0]["status"])

    def test_other_game_shared_slogan_and_outdated_preview_are_never_adopted(self):
        old=self.unity("old")
        edit(old)
        other=self.unity("other",product="Evening Train")
        with self.assertRaisesRegex(ValueError,"作品"):
            other.compare_edition(old.source)
        lookalike=self.unity("other-project",table={LINE:FIRST,SECOND:TABLE[SECOND]})
        self.assertEqual("review",lookalike.compare_edition(old.source)["rows"][0]["status"])
        new=self.unity("v2")
        p=new.compare_edition(old.source)
        edit(old,SECOND,"你吃过早饭了吗？")
        with self.assertRaisesRegex(ValueError,"变化|重新"):
            new.accept_edition(old.source,[p["rows"][0]["id"]],expected=p["stamp"])
        self.assertEqual(TABLE,xu.load_all_maps(xu.text_dir(new.source)))
        with mock.patch.dict(os.environ,HANHUA_GLOSSARY="北門=北边的大门"):
            self.assertEqual("protected",next(r for r in new.compare_edition(old.source)["rows"]
                                                if r["source"]==LINE)["status"])
        with self.assertRaisesRegex(ValueError,"重叠"):
            new.compare_edition(new.source)

    def test_same_template_title_and_a_few_common_prompts_do_not_prove_a_whole_game_matches(self):
        one={f"図書館で本を選ぶ場面です。{n}":"挑书。" for n in range(42)}
        two={f"駅で切符を買う場面です。{n}":"买票。" for n in range(42)}
        old=self.unity("old",table={**TABLE,**one})
        edit(old)
        different=self.unity("different",table={**TABLE,**two})
        self.assertEqual("review",different.compare_edition(old.source)["rows"][0]["status"])
        expanded=self.unity("larger-patch",table={**TABLE,**two,**one})
        self.assertEqual("ready",expanded.compare_edition(old.source)["rows"][0]["status"])

    def test_orphaned_deleted_and_damaged_records_remain_review_only(self):
        old=self.unity("old")
        edit(old)
        new=self.unity("v2",table={SECOND:TABLE[SECOND],THIRD:TABLE[THIRD]})
        self.assertEqual("missing",new.compare_edition(old.source)["rows"][0]["status"])
        unreviewed=self.unity("unused")
        unreviewed.review_path.unlink()
        snapshot=contents(self.base)
        with self.assertRaisesRegex(ValueError,"旧版"):
            new.compare_edition(unreviewed.source)
        self.assertEqual(snapshot,contents(self.base))
        (old.work/changes.JOURNAL).write_text("{}",encoding="utf8")
        snapshot=contents(self.base)
        with self.assertRaisesRegex(ValueError,"未完成"):
            new.compare_edition(old.source)
        self.assertEqual(snapshot,contents(self.base))

    def test_renpy_character_card_moves_without_old_voice_or_mention_anchors_and_undoes(self):
        from character_memory import profile
        from rm_text_review import _atomic_json
        line="杏奈は北門で待っています。"
        script=SCRIPT.replace(SECOND,line)
        table={**TABLE,line:TABLE[SECOND]}
        table.pop(SECOND)
        old=self.renpy("old",script=script,table=table)
        card=profile("杏奈","安娜",label="学生",style="郑重",forms="@あんな=安娜",
                     id="anna-card",voices=["old-voice"],mentions=["old-mention"])
        old.state["characters"]={card["id"]:card}
        _atomic_json(old.review_path,old.state)
        new=self.renpy("new",script="# moved\n"+script,table=table)
        plan=new.compare_edition(old.source)
        item=next(r for r in plan["rows"] if r.get("kind")=="character")
        self.assertEqual(("ready","杏奈","安娜"),(item["status"],item["source"],item["target"]))
        self.assertEqual(1,new.accept_edition(old.source,[item["id"]],expected=plan["stamp"])["verified"])
        reopened=self.reopen(new)
        inherited=reopened.state["characters"]["anna-card"]
        self.assertEqual(("安娜",[],[]),(inherited["target"],inherited["voices"],inherited["mentions"]))
        applied=next(r for r in review.analyze(reopened)["rows"] if "杏奈" in r["source"])
        self.assertEqual(("anna-card",{"杏奈":"安娜"}),
                         (applied["character_mentions"][0],applied["role_terms"]))
        self.assertFalse(applied["protected"])
        self.assertEqual(reopened._revision,fmt.digest(reopened.review_path))
        changed=dict(inherited,style="随和")
        self.assertEqual(1,reopened.save_character_profiles([changed],replace=True)["verified"])
        reopened=self.reopen(new)
        self.assertEqual("随和",reopened.state["characters"]["anna-card"]["style"])
        self.assertEqual(1,changes.undo(reopened)["verified"])
        reopened=self.reopen(new)
        self.assertEqual("郑重",reopened.state["characters"]["anna-card"]["style"])
        self.assertEqual(1,changes.undo(reopened)["verified"])
        reopened=self.reopen(new)
        self.assertNotIn("anna-card",reopened.state.get("characters",{}))
        self.assertEqual(reopened._revision,fmt.digest(reopened.review_path))

    def test_unmatched_or_conflicting_character_cards_remain_review_only(self):
        from character_memory import profile
        from rm_text_review import _atomic_json
        line="杏奈は北門で待っています。"
        script=SCRIPT.replace(SECOND,line)
        table={**TABLE,line:TABLE[SECOND]}
        table.pop(SECOND)
        old=self.renpy("old",script=script,table=table)
        card=profile("杏奈","安娜",id="anna-card")
        old.state["characters"]={card["id"]:card}
        _atomic_json(old.review_path,old.state)
        missing=self.renpy("missing")
        self.assertEqual("review",next(r for r in missing.compare_edition(old.source)["rows"]
                                       if r.get("kind")=="character")["status"])
        conflict=self.renpy("conflict",script=script,table=table)
        current=profile("杏奈","小安",id="different")
        conflict.state["characters"]={current["id"]:current}
        _atomic_json(conflict.review_path,conflict.state)
        conflict=self.reopen(conflict)
        self.assertEqual("review",next(r for r in conflict.compare_edition(old.source)["rows"]
                                       if r.get("kind")=="character")["status"])

    def test_card_requires_complete_name_and_unambiguous_identity(self):
        from character_memory import profile
        from story_editions import _character_rows
        old=self.unity("old")
        new=self.unity("new")
        card=profile("杏奈","安娜",label="大学生",style="郑重",id="p")
        old.state["characters"]={"p":card}
        def compare(text="杏奈が来ました。"):
            return [r["status"] for r in _character_rows(old,new,[dict(source="杏奈は元気です。")],
                                                        [dict(source=text)],enough_context=True)]
        self.assertEqual(["ready"],compare())
        self.assertEqual(["review"],compare("美杏奈が来ました。"))
        for change in (dict(label="中学生"),dict(style="随和"),dict(previous="小安")):
            new.state["characters"]={"p":dict(card,**change)}
            self.assertEqual(["review"],compare())
        new.state["characters"]={"q":dict(card,id="q",voices=["different"])}
        self.assertEqual(["same"],compare())
        new.state["characters"]={}
        old.state["characters"]={"broken":card}
        self.assertEqual(["review"],compare())
        old.state["characters"]={"p":card,"q":dict(card,id="q",label="中学生")}
        self.assertEqual(["review","review"],compare())

    def test_name_collision_and_duplicate_batch_cannot_shadow_undo(self):
        from character_memory import profile
        st=self.unity("same")
        card=profile("杏奈","安娜",id="p")
        for extra in (card,dict(card,id="q",label="其他人")):
            with self.assertRaises(ValueError):
                st.save_character_profiles([card,extra],replace=True)
        self.assertFalse(self.reopen(st).state.get("characters"))

    def test_unity_character_card_is_a_separate_reversible_batch(self):
        from character_memory import profile
        from rm_text_review import _atomic_json
        old=self.unity("old")
        card=profile("北門","北门",label="地点称呼",id="north-card",voices=["old-position"])
        old.state["characters"]={card["id"]:card}
        _atomic_json(old.review_path,old.state)
        new=self.unity("new")
        plan=new.compare_edition(old.source)
        item=next(r for r in plan["rows"] if r.get("kind")=="character")
        self.assertEqual("ready",item["status"])
        result=new.accept_edition(old.source,[item["id"]],expected=plan["stamp"])
        self.assertEqual((1,[]),(result["verified"],result["files"]))
        reopened=self.reopen(new)
        self.assertEqual([],reopened.state["characters"]["north-card"]["voices"])
        self.assertEqual(1,changes.undo(reopened)["verified"])
        self.assertNotIn("north-card",self.reopen(new).state.get("characters",{}))

    def test_external_card_does_not_apply_self_reference_or_short_alias_without_a_new_anchor(self):
        from character_memory import profile
        from rm_text_review import _atomic_json
        script=SCRIPT.replace(SECOND,"私は待つ。").replace(LINE,"あんは待つ。")
        table={"私は待つ。":"我会等。","あんは待つ。":"小安会等。",THIRD:TABLE[THIRD]}
        state=self.renpy("external",script=script,table=table)
        card=profile("杏奈","安娜",forms="私=本人\n@あん=小安",id="anna-card")
        state.state["characters"]={card["id"]:card}
        _atomic_json(state.review_path,state.state)
        rows=review.analyze(self.reopen(state))["rows"]
        self.assertFalse(any(r.get("character_mentions") for r in rows if r["source"] in ("私は待つ。","あんは待つ。")))
