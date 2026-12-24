"""Use the normal UI review approval, encrypted asset and linked copy in both versions."""
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

import game_texture_files as files
import rm_ui_session as ui
import rm_version_textures as legacy
import test_rm_ui_session as fixture


class Transfer(unittest.TestCase):
    def setUp(self):
        self.case=c=fixture.Decisions()
        c.setUp()
        self.addCleanup(c.doCleanups)
        root=c.src.parent
        self.src=root/"new"
        self.dest=c.dest.parent/"new-cn"
        self.work=c.work.parent/self.dest.name
        self.work.mkdir()
        self.name=c.rel
        for p in (c.src,c.dest,self.src,self.dest):
            fixture.put(p/"data/System.json",dict(encryptionKey=c.key.hex(),gameTitle="海辺の宿"))
            fixture.put(p/"data/Actors.json",[None,dict(id=1,name="アリス"),dict(id=2,name="ノア")])
        self.origin=self.src/"img"/self.name
        self.origin.parent.mkdir(parents=True)
        self.origin.write_bytes(c.original)
        files._link_dir(self.src/"img", self.dest/"img")
        self.target=self.dest/"img"/self.name
        (self.dest/"来源.txt").write_text(str(self.src),"utf8")
        (self.work/"source.txt").write_text(str(self.src),"utf8")
        self.args=(c.work,self.work,self.dest)
        self.book=self.work/"ui-decisions/decisions.json"

    def approved(self):
        session=self.case.open()
        session.apply(0)
        return session

    def test_encrypted_linked_same_asset_and_undo_without_an_active_scan(self):
        import rm_texture_transfer as tr
        self.approved()
        c=self.case
        self.assertTrue(files.linked(self.dest/"img"))
        old=(c.work/"ui-decisions/decisions.json").read_bytes()
        plan=tr.assess(*self.args)
        self.assertEqual([self.name],plan["groups"]["reuse"])
        self.assertEqual([self.name],legacy.compare(*self.args)["reuse"])
        self.assertFalse(self.book.parent.exists(),"Comparison created a decision directory")
        result=tr.transfer(*self.args,expected=plan["tokens"])
        self.assertEqual(result["applied"],[self.name])
        self.assertEqual(self.target.read_bytes(),c.draft)
        self.assertEqual(self.origin.read_bytes(),c.original)
        self.assertEqual(c.source.read_bytes(),c.original)
        self.assertEqual(c.target.read_bytes(),c.draft)
        self.assertEqual(old,(c.work/"ui-decisions/decisions.json").read_bytes())
        self.assertEqual([self.name],tr.assess(*self.args)["groups"]["inherited"])
        self.assertEqual(1,ui.prepare(self.src,self.dest,self.work)["applied"])
        self.target.write_bytes(c.original)
        self.assertEqual(1,ui.prepare(self.src,self.dest,self.work)["restored"])
        self.assertEqual(c.draft,self.target.read_bytes())
        self.assertEqual([self.name],tr.undo(self.work,self.dest))
        self.assertEqual(c.original,self.target.read_bytes())
        self.assertEqual({},json.loads(self.book.read_text("utf8"))["choices"])
        self.assertEqual(0,ui.prepare(self.src,self.dest,self.work)["restored"])

    def test_assistant_scope_is_explicit_and_one_click_obeys_it(self):
        import one_click_rm
        import game_assistant as assistant
        self.approved()
        for text in ("仅沿用旧版文字","沿用旧版，但不改图片","沿用旧版手改，先别改图",
                     "只继承译文和角色","对比旧版","新版翻译新增文本，图片保持原样","新版本新增剧情翻译下",
                     "迁移旧版，但图片不用动","沿用之前的译文，图片我自己来","沿用旧版，暂缓贴图"):
            self.assertFalse(assistant.include_textures(text),text)
        for text in ("沿用旧版，翻译新增剧情","手改和贴图都继承","把之前汉化迁移过来"):
            self.assertTrue(assistant.include_textures(text),text)
        with patch.dict("os.environ",HANHUA_INHERIT_TEXTURES="0"):
            self.assertFalse(one_click_rm.inherit_textures(self.case.work,self.work,self.dest))
            self.assertEqual(self.case.original,self.target.read_bytes())
        with patch.dict("os.environ",HANHUA_INHERIT_TEXTURES="1"):
            self.assertIn("1 张",one_click_rm.inherit_textures(self.case.work,self.work,self.dest))
            self.assertEqual(self.case.draft,self.target.read_bytes())
        self.assertEqual(self.case.original,self.origin.read_bytes())

    def test_www_layout_and_kept_decision_duplicate_protection(self):
        import rm_texture_transfer as tr
        c=self.case
        c.open().keep(0)
        for p in (self.src,self.dest):
            (p/"www").mkdir()
            (p/"data").rename(p/"www/data")
        # Move neither a junction nor the source it references. Recreate an independent www copy.
        for p in (self.src,self.dest):
            item=p/"www/img"/self.name
            item.parent.mkdir(parents=True)
            item.write_bytes(c.original)
        plan=tr.assess(*self.args)
        self.assertEqual([self.name],plan["groups"]["reuse"])
        self.assertEqual([self.name],tr.transfer(*self.args,expected=plan["tokens"])["kept"])
        self.assertEqual(1,ui.prepare(self.src,self.dest,self.work)["kept"])
        with self.assertRaises(ValueError):
            tr.transfer(*self.args,expected=plan["tokens"])
        self.assertEqual([self.name],tr.undo(self.work,self.dest))

    def test_changed_image_copy_choice_bad_old_proof_or_glossary_never_copied(self):
        import rm_texture_transfer as tr
        self.approved()
        c=self.case
        plan=tr.assess(*self.args)
        for path,category in ((self.origin,"changed"),(c.source,"invalid"),(c.target,"invalid")):
            before=path.read_bytes()
            try:
                path.write_bytes(b"changed")
                self.assertEqual([self.name],tr.assess(*self.args)["groups"][category])
                with self.assertRaises(ValueError):
                    tr.transfer(*self.args,expected=plan["tokens"])
                self.assertFalse(self.book.exists())
            finally:
                path.write_bytes(before)
        with patch.dict("os.environ",HANHUA_GLOSSARY="戻る=回去"):
            self.assertEqual([self.name],tr.assess(*self.args)["groups"]["conflict"])
            with self.assertRaises(ValueError):
                tr.transfer(*self.args,expected=plan["tokens"])
        with files.texture_access(self.dest):
            files.replace_texture_bytes(self.dest,self.target,c.original,b"external")
        self.assertEqual([self.name],tr.assess(*self.args)["groups"]["copy_changed"])
        self.target.write_bytes(c.original)
        store=ui._Store(self.src,self.dest,self.work)
        store.record({},self.name,dict(status="kept"))
        self.assertEqual([self.name],tr.assess(*self.args)["groups"]["existing"])
        self.assertEqual(c.original,self.target.read_bytes())

    def test_tampered_old_cache_and_different_project_are_not_eligible(self):
        import rm_texture_transfer as tr
        c=self.case
        self.approved()
        draft=c.work/"ui-decisions"/(c.item["draft_sha256"]+".png")
        draft.write_bytes(b"changed cache")
        self.assertEqual([self.name],tr.assess(*self.args)["groups"]["invalid"])
        fixture.put(self.src/"data/Actors.json",[None,dict(id=1,name="アリス")])
        self.assertTrue(tr.assess(*self.args)["groups"]["different_project"])
        self.assertFalse(self.book.exists())

    def test_drafts_and_unfinished_writes_are_not_approvals(self):
        import rm_texture_transfer as tr
        self.case.open()
        self.assertFalse(tr.assess(*self.args)["tokens"])
        self.assertFalse(self.book.exists())
        journal=self.case.work/"ui-decisions/writing.json"
        fixture.put(journal,dict(owner={},before="not mine"))
        with self.assertRaises(ValueError):tr.assess(*self.args)
        self.assertTrue(journal.is_file())

    def test_undo_refuses_external_touch_or_modified_decision(self):
        import rm_texture_transfer as tr
        self.approved()
        plan=tr.assess(*self.args)
        tr.transfer(*self.args,expected=plan["tokens"])
        self.target.write_bytes(b"newer")
        with self.assertRaises(ValueError):tr.undo(self.work,self.dest)
        self.assertEqual(b"newer",self.target.read_bytes())
        self.target.write_bytes(self.case.draft)
        rec=json.loads(self.book.read_text("utf8"))
        rec["choices"][self.name]["rows"][0]["target"]="别的"
        fixture.put(self.book,rec)
        with self.assertRaises(ValueError):tr.undo(self.work,self.dest)
        self.assertEqual(self.case.draft,self.target.read_bytes())

    def test_mixed_path_traversal_and_invalid_approved_record_are_not_writes(self):
        import rm_texture_transfer as tr
        self.approved()
        old=self.case.work/"ui-decisions/decisions.json"
        rec=json.loads(old.read_text("utf8"))
        rec["choices"]["../foreign.png"]=dict(rec["choices"][self.name])
        rec["choices"][self.name]["approved"]="0"*64
        fixture.put(old,rec)
        self.assertEqual(set(rec["choices"]),set(tr.assess(*self.args)["groups"]["invalid"]))
        self.assertFalse(self.book.exists())


if __name__=="__main__":
    unittest.main()

