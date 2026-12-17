"""Game-copy contracts, including partial writes, late replies and exact reversal."""
from pathlib import Path
import json
import shutil
from unittest.mock import patch

from test_story_review import Fixture,speech
import story_review as sr
import rm_text_review as rr
import review_quality


class StoryChangesTests(Fixture):
    def answers(self,state):
        report=sr.analyze(state)
        results=[]
        for row in report["rows"]:
            proposed={"北へ進んでください。":"请往北走。","ここに入ってはいけません。":"不可以进入这里。"}.get(row["source"])
            proposed=proposed or sr.rule_suggestion(row)
            if proposed and not row["protected"]:
                proof=sr.auto_evidence(row,proposed)
                results.append(sr._answer(row,"change","独立核对指令和方向",proposed,auto=bool(proof),proof=proof))
        return results

    @staticmethod
    def files(folder):
        return {p.name:p.read_bytes() for p in folder.glob("*.json")}

    def test_exact_targets_preserve_other_choice_memory_and_undo_after_reopening(self):
        import story_changes as changes
        st=self.base()
        before=self.files(st.dest_data)
        original=self.files(st.source_data)
        table=st.translation_path.read_bytes()
        answers=self.answers(st)
        self.assertEqual(len(answers),3)
        result=changes.write(st,answers,automatic=True)
        self.assertEqual(3,result["verified"])
        self.assertEqual(["Map001.json"],result["files"])
        self.assertEqual(original,self.files(st.source_data))
        self.assertEqual(table,st.translation_path.read_bytes())
        state=rr.load(self.src,self.dest,self.work)
        self.assertEqual(["打开存档","打开菜单"],[r["translation"] for r in state.rows() if r["source"]=="はい"])
        self.assertEqual([],list(state.memory_records()))
        self.assertEqual(3,len(state.state["overrides"]))
        actual=review_quality.inspect_game(state)
        self.assertEqual(actual['positions'],actual['verified'])
        self.assertNotIn("剧情方向待核",actual["counts"])
        self.assertTrue(changes.can_undo(state))
        self.assertEqual(changes.undo(state)["verified"],3)
        self.assertEqual(before,self.files(st.dest_data))
        self.assertEqual({},state.state["overrides"])
        self.assertFalse(changes.can_undo(state))
        self.assertEqual([],list(state.memory_records()))

    def test_unconfirmed_suggestions_never_auto_apply_and_stale_locks_block_manual(self):
        import story_changes as changes
        st=self.base()
        candidates=self.answers(st)
        before=self.files(st.dest_data)
        with self.assertRaises(ValueError):
            changes.write(st,[dict(candidates[0],auto=False)],automatic=True)
        with self.assertRaises(ValueError):
            changes.write(st,[dict(candidates[0],proposal="变成毫不相干的长句。")],automatic=True)
        with self.assertRaises(ValueError):
            changes.write(st,[dict(candidates[0],proposal="蛇\\V[2]")])
        self.assertEqual(before,self.files(st.dest_data))
        st.set_translation("北へ進んでください。","这句是本版手改",scope="location")
        with self.assertRaises(ValueError):
            changes.write(st,candidates)
        self.assertEqual(before,self.files(st.dest_data))
        self.assertNotIn("story_undo",st.state)

    def test_unrelated_draft_is_not_written_and_manual_repair_can_be_undone(self):
        import story_changes as changes
        st=self.base()
        before=self.files(st.dest_data)
        st.set_translation("この店は安くない。","未提交的新稿",scope="location")
        changes.write(st,[self.answers(st)[0]])
        self.assertNotIn("未提交的新稿",(st.dest_data/"Map001.json").read_text("utf8"))
        changes.undo(st)
        self.assertEqual(before,self.files(st.dest_data))
        self.assertEqual("未提交的新稿",next(r for r in st.rows() if r["source"]=="この店は安くない。")["translation"])

    def test_changed_copy_or_external_review_reject_a_stale_batch(self):
        import story_changes as changes
        st=self.base()
        replies=self.answers(st)
        file=st.dest_data/"Map001.json"
        backup=file.read_bytes()
        file.write_bytes(backup+b"\n")
        with self.assertRaises(ValueError):changes.write(st,replies)
        self.assertEqual(file.read_bytes(),backup+b"\n")
        file.write_bytes(backup)
        other=rr.load(self.src,self.dest,self.work)
        other.keep("はい")
        with self.assertRaises(ValueError):changes.write(st,replies)
        self.assertEqual(backup,file.read_bytes())

    def test_failure_after_write_rolls_back_and_allows_retry(self):
        import story_changes as changes
        st=self.base()
        replies=self.answers(st)
        backup=self.files(st.dest_data)
        review=st.review_path.read_bytes()
        with patch.object(changes,"_verify",side_effect=ValueError("模拟写回核对失败")):
            with self.assertRaisesRegex(ValueError,"模拟写回"):changes.write(st,replies)
        self.assertEqual(backup,self.files(st.dest_data))
        self.assertEqual(st.review_path.read_bytes(),review)
        self.assertFalse(st.state["overrides"])
        self.assertFalse((st.work/changes.JOURNAL).exists())
        changes.write(st,replies)
        changes.undo(st)
        self.assertEqual(backup,self.files(st.dest_data))

    def test_abrupt_interruption_recovers_on_reopen_and_conflicts_stop(self):
        import story_changes as changes
        st=self.base()
        replies=self.answers(st)
        backup=self.files(st.dest_data)
        with patch.object(changes,"_verify",side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):changes.write(st,replies)
        self.assertTrue((st.work/changes.JOURNAL).is_file())
        changed=(st.dest_data/"Map001.json").read_bytes()
        self.assertNotEqual(backup["Map001.json"],changed)
        (st.dest_data/"Map001.json").write_bytes(changed+b" ")
        with self.assertRaises(ValueError):rr.load(self.src,self.dest,self.work)
        self.assertEqual((st.dest_data/"Map001.json").read_bytes(),changed+b" ")
        (st.dest_data/"Map001.json").write_bytes(changed)
        reopened=rr.load(self.src,self.dest,self.work)
        self.assertEqual(backup,self.files(reopened.dest_data))
        self.assertFalse(reopened.state["overrides"])
        self.assertFalse((st.work/changes.JOURNAL).exists())

    def test_multiline_changes_do_not_move_following_identical_header(self):
        import story_changes as changes
        first="この道です。"
        second="私も行きます。"
        st=self.game([speech("ユナ",first)+speech("ユナ",second)],{first:"甲\n乙\n丙\n丁\n戊",second:"我也去。"})
        before=self.files(st.dest_data)
        wanted={first:"就是这条路。",second:"我也要去。\n一起走吧。"}
        results=[sr._answer(r,"change","测试替换",wanted[r["source"]]) for r in sr.analyze(st)["rows"]]
        changes.write(st,results)
        actual=review_quality.inspect_game(st)
        self.assertEqual(actual["positions"],actual["verified"])
        changes.undo(st)
        self.assertEqual(before,self.files(st.dest_data))

    def test_cannot_undo_through_a_newer_edit(self):
        import story_changes as changes
        st=self.base()
        changes.write(st,self.answers(st))
        st.set_translation("北へ進んでください。","往北！",scope="location")
        before=self.files(st.dest_data)
        with self.assertRaises(ValueError):changes.undo(st)
        self.assertEqual(before,self.files(st.dest_data))

