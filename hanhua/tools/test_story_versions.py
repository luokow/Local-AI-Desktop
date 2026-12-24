"""Confirmed notes, forgotten examples, later edits and face identity at upgrade time."""
from pathlib import Path
import json
import os
import shutil
from unittest.mock import patch
import unittest

import rm_text_review as rr
from test_story_review import Fixture,speech


class Versions(Fixture):
    def test_interrupted_text_transfer_restores_pair_but_preserves_foreign_write(self):
        import rm_version_bridge as bridge
        import story_changes as sc
        cur,old=self.both()
        src="この店は安くない。"
        old.set_translation(src,"这里不便宜。")
        before=cur.translation_path.read_bytes()
        actual=sc._put
        def crash(path,data,expected):
            if path==cur.review_path:raise KeyboardInterrupt()
            actual(path,data,expected)
        with patch.object(sc,"_put",side_effect=crash),self.assertRaises(KeyboardInterrupt):
            cur.accept_inheritance(old.work,[src])
        self.assertNotEqual(before,cur.translation_path.read_bytes())
        self.assertTrue((cur.work/bridge.PENDING).exists())
        cur=rr.load(cur.source,cur.dest,cur.work)
        self.assertEqual(before,cur.translation_path.read_bytes())
        with patch.object(sc,"_put",side_effect=crash),self.assertRaises(KeyboardInterrupt):
            cur.accept_inheritance(old.work,[src])
        cur.translation_path.write_text('{"手工":"不要覆盖"}',"utf8")
        with self.assertRaisesRegex(ValueError,"新修改"):rr.load(cur.source,cur.dest,cur.work)
        self.assertEqual('{"手工":"不要覆盖"}',cur.translation_path.read_text("utf8"))

    def both(self,face=""):
        if face:
            current=self.game([speech("ユナ","右を見て。",face=face)+speech("ユナ","ここだよ。",face=face)],
                              {"右を見て。":"看右边。","ここだよ。":"这边呀。"})
        else:
            current=self.base()
        root=self.src.parent
        src=root/"older"
        dest=self.dest.parent/"older-cn"
        work=dest.parent/"work"/dest.name
        shutil.copytree(self.src,src)
        shutil.copytree(self.dest,dest)
        shutil.copytree(self.work,work)
        (work/"source.txt").write_text(str(src),"utf8")
        (dest/"来源.txt").write_text(str(src),"utf8")
        record=json.loads((work/"正文复核.json").read_text("utf8"))
        record.update(source=str(src),dest=str(dest))
        self.put(work/"正文复核.json",record)
        return current,rr.load(src,dest,work)

    def test_manual_sample_and_opt_out_follow_the_confirmed_move(self):
        cur,old=self.both()
        first,second="北へ進んでください。","この店は安くない。"
        old.set_translation(first,"请向北方前进。",scope="location",note="说话人是向导")
        old.set_translation(second,"这家店并不便宜。")
        old.forget_example(next(r["id"] for r in old.rows() if r["source"]==second))
        cur.accept_inheritance(old.work,[first,second])
        cur=rr.load(self.src,self.dest,self.work)
        self.assertEqual([first],[r["source"] for r in cur.memory_records()])
        self.assertEqual("说话人是向导",cur.memory_records()[0]["note"])
        self.assertIn(second,cur.state["forgotten_global"])
        cur.undo_inheritance()
        self.assertFalse(cur.memory_records())
        self.assertNotIn(second,cur.state.get("forgotten_global",[]))

    def test_later_unrelated_edits_survive_undo_and_related_edits_block_undo(self):
        cur,old=self.both()
        src="北へ進んでください。"
        old.set_translation(src,"请往北走。",scope="location")
        cur.accept_inheritance(old.work,[src])
        cur.set_translation("この店は安くない。","这儿不便宜。",scope="location")
        cur.set_translation("セーブしますか？","确定存档吗？")
        cur.undo_inheritance()
        cur=rr.load(self.src,self.dest,self.work)
        self.assertEqual([r["translation"] for r in cur.rows() if r["source"]=="この店は安くない。"],["这儿不便宜。"])
        self.assertIn("セーブしますか？",cur.state["global_locks"])
        cur.accept_inheritance(old.work,[src])
        cur.set_translation(src,"改过的方向。",scope="location")
        with self.assertRaisesRegex(ValueError,"后续|另行|新修改"):
            cur.undo_inheritance()
        self.assertEqual([r["translation"] for r in cur.rows() if r["source"]==src],["改过的方向。"])

    def test_changed_previous_record_cannot_be_accepted_from_cached_list(self):
        import rm_version_window as vw
        cur,old=self.both()
        src="北へ進んでください。"
        _,stamp=vw.preview(cur,old.work)
        old.set_translation(src,"地名改了。",scope="location")
        with self.assertRaisesRegex(ValueError,"变化|重新"):
            cur.accept_inheritance(old.work,[src],expected=stamp)
        self.assertNotIn(src,cur.state["global_previous"])
        _,stamp=vw.preview(cur,old.work)
        cur.accept_inheritance(old.work,[src],expected=stamp)
        self.assertIn(src,cur.state["global_previous"])

    def test_user_glossary_overrides_legacy_translation(self):
        cur,old=self.both()
        src="北へ進んでください。"
        old.set_translation(src,"向北前进。",scope="location")
        with patch.dict(os.environ,HANHUA_GLOSSARY="北=北侧"):
            self.assertNotIn(src,cur.inheritance_candidates(old.work)["safe"])
            with self.assertRaises(ValueError):cur.accept_inheritance(old.work,[src])
        self.assertNotIn(src,cur.state["global_previous"])

    def test_face_changes_prevent_manual_reuse_and_same_face_preserves_anchors(self):
        import character_memory as cm
        cur,old=self.both("ActorOld")
        src="右を見て。"
        row=next(r for r in old.rows() if r["source"]==src)
        stamp=cm.Book(old).anchors[row["id"]]
        old.state["characters"]={"u":dict(id="u",source="ユナ",target="尤娜",style="郑重",forms="",auto=False,
                                            label="",previous="",voices=[stamp],mentions=[])}
        old.save()
        self.assertIn("u",cur.inheritance_candidates(old.work)["characters"])
        before=json.loads((old.work/"locations.json").read_text("utf8"))
        before["locations"][src][0].pop("face")
        self.put(old.work/"locations.json",before)
        plan=cur.inheritance_candidates(old.work)
        self.assertIn("u",plan["characters"])
        self.assertIn(src,plan["safe"])
        self.assertNotIn("face",json.loads((old.work/"locations.json").read_text("utf8"))["locations"][src][0])
        before["locations"][src][0]["face"]=["Other",2]
        self.put(old.work/"locations.json",before)
        plan=cur.inheritance_candidates(old.work)
        self.assertNotIn(src,plan["safe"])
        self.assertNotIn("u",plan["characters"])

    def test_older_extraction_without_portraits_uses_live_original_in_prefill(self):
        from rm_version_prefill import prefill
        cur,old=self.both("ActorA")
        src="右を見て。"
        loc=json.loads(old.locations_path.read_text("utf8"))
        loc["locations"][src][0].pop("face")
        self.put(old.locations_path,loc)
        cur.translations[src]=""
        prefill(cur,old.work,[])
        self.assertEqual(cur.translations[src],"看右边。")
        doc=json.loads((old.source_data/"Map001.json").read_text("utf8"))
        doc["events"][1]["pages"][0]["list"][0]["parameters"][0]="Other"
        self.put(old.source_data/"Map001.json",doc)
        cur.translations[src]=""
        prefill(cur,old.work,[])
        self.assertFalse(cur.translations[src])
        self.assertNotIn(src,cur.inheritance_candidates(old.work)["safe"])

    def test_character_cards_from_another_project_do_not_follow_a_same_id(self):
        cur,old=self.both()
        old.state["characters"]={"any":dict(id="any",source="ユナ",target="另一个人",voices=[],mentions=[])}
        old.save()
        self.put(old.source_data/"System.json",dict(gameTitle="別の世界"))
        plan=cur.inheritance_candidates(old.work)
        self.assertFalse(plan["characters"])
        self.assertIn("any",plan["character_review"])


if __name__=="__main__":
    unittest.main()

