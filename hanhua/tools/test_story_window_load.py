"""The user may close a review as soon as its title bar appears."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from queue import Queue
from threading import Event

import story_window as sw


class ReadingWindow(TestCase):
    def test_character_batch_has_no_dialogue_keys_and_refreshes_after_each_action(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from story_external import open_state
        from character_memory import profile
        with TemporaryDirectory() as temp:
            base=Path(temp).resolve()
            game=base/"work1"
            (game/"Work_Data").mkdir(parents=True)
            folder=game/"BepInEx/Translation/zh-CN/Text"
            folder.mkdir(parents=True)
            (folder/"01_filled.txt").write_text("明日はメイと一緒です。=明天和小梅一起。\n",encoding="utf8")
            d=self.launch("profile")
            d.state=open_state("unity",game,work_root=base/"records")
            card=profile("メイ","小梅",label="邻居")
            d.worker("profile",[card])
            _,(message,fresh,_,_)=d.events.get_nowait()
            self.assertIsNotNone(fresh,message)
            self.assertEqual(d.state.state["characters"][card["id"]]["label"],"邻居")
            d.running=False
            with patch.object(sw.messagebox,"askokcancel",return_value=True) as ask,patch.object(d,"_launch") as launch:
                d.revert()
                self.assertIn("角色档案",ask.call_args.args[1])
                launch.assert_called_once_with("undo",[])
            d.worker("undo",[])
            _,(message,fresh,_,_)=d.events.get_nowait()
            self.assertIsNotNone(fresh,message)
            self.assertFalse(d.state.state.get("characters"))

    def launch(self,job):
        d=sw.StoryWindow.__new__(sw.StoryWindow)
        for key in ('win','enable','refresh','meter','status','auto','cast','tree','cancel'):
            setattr(d,key,Mock(name=key))
        d.tree.get_children.return_value=()
        d.owner=SimpleNamespace(root=Mock(),engine="unity",load_story=Mock())
        d.standalone=True
        d.report={}
        d.answers={}
        d.stop=Event()
        d.events=Queue()
        d.request="审校剧情"
        d.mode=d.session=d.after_close=d.filter_after=None
        d.committing=d.running=False
        with patch.object(sw.threading,"Thread"):
            d._launch(job,[])
        return d

    def finish(self,d,job,fresh=True):
        result=(dict(rows=[{"id":"x","protected":False}],voices={}),{}) if fresh else None
        d.events.put(("done",("done",result,[],job)))
        d.poll()

    def test_close_while_reading_is_honored_after_io_and_never_launches_a_model(self):
        for job in ("load","model"):
            for fresh in (True,False):
                with self.subTest(job=job,fresh=fresh):
                    d=self.launch(job)
                    d.close()
                    d.close()
                    self.assertTrue(d.stop.is_set())
                    d.win.destroy.assert_not_called()
                    self.finish(d,job,fresh)
                    d.win.destroy.assert_called_once()
                    d.win.after_idle.assert_not_called()
                    d.refresh.assert_not_called()

    def test_skips_expensive_second_read_if_already_closing(self):
        d=self.launch("load")
        d.close()
        with patch.object(sw.sr,"analyze",return_value={}) as analyze,patch.object(sw.sr,"saved",return_value={}):
            d.worker("load",[])
        analyze.assert_not_called()
        d.poll()
        d.win.destroy.assert_called_once()

    def test_done_load_and_cancel_button_are_independent(self):
        d=self.launch("load")
        self.finish(d,"load")
        d.win.destroy.assert_not_called()
        d.win.after_idle.assert_called_once()
        d.refresh.assert_called_once()
        d.close()
        d.win.destroy.assert_called_once()
        d=self.launch("model")
        d.cancel_run()
        self.finish(d,"model")
        d.win.destroy.assert_not_called()

    def test_stop_preserves_an_active_review_and_writes_are_not_interrupted(self):
        d=self.launch("selected")
        d.session=Mock()
        d.close()
        d.session.cancel.assert_called_once()
        self.finish(d,"selected",False)
        d.win.destroy.assert_not_called()
        for job in ("write","undo"):
            d=self.launch(job)
            d.close()
            self.assertFalse(d.stop.is_set())
            d.win.destroy.assert_not_called()
            self.finish(d,job,False)
            d.win.destroy.assert_not_called()
