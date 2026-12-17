"""Local review runtime never borrows a user's active server or a chat lease."""
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import vision_service as vs
import game_local_session as local
import story_runtime as run


class ReviewRuntime(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=base=Path(temp.name).resolve()
        (base/'runtime').mkdir()
        (base/'bin').mkdir()
        (base/'models').mkdir()
        self.exe=base/'bin/llama-server.exe'
        self.model=base/'models/local.gguf'
        self.exe.touch()
        self.model.write_bytes(b"GGUF-comparison")
        self.manifest=base/'runtime/story-review.json'
        self.config=dict(version=1,model_path="models/local.gguf",server_executable="bin/llama-server.exe",
                         model_alias="local-test",context_size=8192,gpu_layers=99,label="轻量 9B",
                         runtime_flags=["--load-mode","none","--no-warmup","--cache-ram","0"],
                         size=self.model.stat().st_size,mtime_ns=self.model.stat().st_mtime_ns,
                         sha256="a"*64)
        self.save()
        self.stop=threading.Event()
        for ctx in (patch.dict(os.environ,HANHUA_REVIEW_PREPARE="0",HANHUA_REVIEW_STORY=""),
                    patch.object(local,"_workspace",return_value=base/'local-chat')):
            ctx.start()
            self.addCleanup(ctx.stop)

    def save(self,**attrs):
        self.manifest.write_text(json.dumps(dict(self.config,**attrs)),"utf8")

    def test_new_profile_is_opt_in_and_stale_file_is_rejected(self):
        self.assertEqual(run.available(),"轻量 9B")
        original=self.manifest.read_bytes()
        base,exe,model,cfg=run.profile()
        self.assertEqual((base,exe,model),(self.base,self.exe,self.model))
        self.assertEqual(cfg["bind_host"],"127.0.0.1")
        self.assertEqual(self.manifest.read_bytes(),original)
        self.model.write_bytes(b"GGUF-other")
        self.assertFalse(run.available())
        with self.assertRaises(ValueError):run.profile()
        self.manifest.unlink()
        self.assertFalse(run.available())

    def test_dont_load_arbitrary_files_or_network_options(self):
        for bad in [dict(model_path="../foreign.gguf"),dict(server_executable="other.exe"),
                    dict(model_path="bin/llama-server.exe"),dict(context_size=-1),dict(model_alias=""),
                    dict(runtime_flags=["--host","0.0.0.0"]),dict(runtime_flags=["--alias=look"]),
                    dict(runtime_flags=["--mmproj","other"]),dict(runtime_flags=["-hf","test"]),
                    dict(runtime_flags=["--chat-template-file","foreign"]),dict(runtime_flags=["--cache-ram","--host"])]:
            with self.subTest(case=bad):
                self.save(**bad)
                self.assertFalse(run.available())
                with self.assertRaises(ValueError):run.profile()

    def test_legacy_host_runs_only_the_original_protocol(self):
        with patch.dict(os.environ,HANHUA_REVIEW_PREPARE="1"),patch.object(vs,"for_review",return_value="old"),patch.object(local,"_service") as service:
            self.assertFalse(run.available())
            with run.open_review(print,self.stop,fast=False) as session:
                self.assertEqual(session,"old")
            with self.assertRaises(ValueError),run.open_review(print,self.stop,fast=True):
                self.fail()
            service.assert_not_called()

    def test_lease_spans_all_text_requests_and_releases_on_exception(self):
        out=io.StringIO()
        with patch.dict(os.environ,HANHUA_REVIEW_PREPARE="1",HANHUA_REVIEW_STORY="1"),patch.object(local,'_service') as service:
            service.return_value.__enter__.return_value=(18236,'local-test')
            with self.assertRaisesRegex(RuntimeError,"simulated"),run.open_review(lambda text:None,self.stop,fast=True,reader=io.StringIO("ready\n"),writer=out) as session:
                self.assertTrue(session.text_only)
                self.assertTrue(session.brief_review)
                with patch.object(session,"_generate",return_value="答复") as generate:
                    session.ask("甲");session.ask("乙");session.ask("甲")
                    self.assertEqual(generate.call_count,2)
                    with self.assertRaises(ValueError):session.ask("越界",b"png")
                    self.assertEqual(generate.call_count,2)
                self.assertNotIn("render_done",out.getvalue())
                raise RuntimeError("simulated")
            self.assertEqual([json.loads(x)["type"] for x in out.getvalue().splitlines()],["prepare_story","render_done"])
            service.return_value.__exit__.assert_called_once()

    def test_not_ready_or_cancel_before_launch_never_starts_new_process(self):
        with patch.dict(os.environ,HANHUA_REVIEW_PREPARE="1",HANHUA_REVIEW_STORY="1"),patch.object(local,"_service") as service:
            out=io.StringIO()
            with self.assertRaises(ValueError),run.open_review(print,self.stop,fast=True,reader=io.StringIO("busy\n"),writer=out):
                self.fail()
            self.assertNotIn("render_done",out.getvalue())
            self.stop.set()
            with self.assertRaises(vs.Cancelled),run.open_review(print,self.stop,fast=True,reader=io.StringIO("ready\n"),writer=out):
                self.fail()
            service.assert_not_called()

    def test_live_identity_must_match_even_for_text_only_session(self):
        session=vs.Session(vs.Endpoint(18236,'mine','isolated'),text_only=True)
        with patch.object(session,'_get',return_value={'data':[{'id':'someone-else'}]}),patch.object(session,'_request') as post:
            with self.assertRaisesRegex(ValueError,"所选模型"):
                session.ask("不可发出")
            post.assert_not_called()
