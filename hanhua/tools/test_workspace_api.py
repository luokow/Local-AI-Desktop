"""No user credentials or provider calls."""
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase, mock
import translate_direct
import workspace_api
import fill_ocr_local
import unity_auto_play
import one_click_unity


class WorkspaceApi(TestCase):
    def test_unity_callback_and_ledger_share_one_attempt_per_live_session(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HANHUA_API_SCOPE":"1"*32}), \
             mock.patch.object(translate_direct,"load_upstream",return_value=("url","key","model")), \
             mock.patch.object(translate_direct,"call",side_effect=[["一"],workspace_api.ApiFailure("uncertain"),["二"]]) as post:
            root=Path(folder)
            with one_click_unity.live_translation(root):
                self.assertEqual(one_click_unity.cloud_lines(root,["one","one"],"","English"),["一","一"])
                with self.assertRaises(workspace_api.ApiFailure):
                    one_click_unity.cloud_lines(root,["one","two"],"","English")
                self.assertEqual(post.call_args.args[3],["two"])
                self.assertEqual(one_click_unity.cloud_lines(root,["two","one"],"","English"),["","一"])
                self.assertEqual(post.call_count,2)
            with one_click_unity.live_translation(root):
                self.assertEqual(one_click_unity.cloud_lines(root,["two"],"","English"),["二"])
                self.assertEqual(post.call_count,3)

    def test_missing_ocr_reply_is_not_billed_again(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HANHUA_API_SCOPE":"0"*32}):
            for engine, expected in (("aliyun", 1), ("local", 3)):
                translate = mock.Mock(return_value=[""])
                fill_ocr_local.translate_mapping({"こんにちは。":""}, Path(folder)/(engine+".json"),
                                                 engine=engine, translate_fn=translate)
                self.assertEqual(translate.call_count, expected, engine)

    def test_unity_managed_failure_pauses_auto_fill_and_hides_config_from_game(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {
            "HANHUA_CLOUD_CONFIG":"private-file", "HANHUA_API_SCOPE":"0"*32,
            "HANHUA_UNITY_ENGINE":"aliyun", "HANHUA_GLOSSARY":"names"}):
            root=Path(folder)
            game=mock.Mock()
            game.poll.side_effect=[None,None,0]
            fill=mock.Mock(return_value=3)
            with mock.patch.object(unity_auto_play,"capture_stamp",return_value=((1,10),)), \
                 mock.patch.object(unity_auto_play.time,"monotonic",side_effect=[0,0,25]), \
                 mock.patch.object(unity_auto_play,"session_log"):
                unity_auto_play.auto_fill_while_playing(root,game,fill=fill,sleep=lambda _:None)
            self.assertEqual(fill.call_count,1)
            self.assertFalse({"HANHUA_API_SCOPE","HANHUA_CLOUD_CONFIG","HANHUA_GLOSSARY"} &
                             unity_auto_play.community_game_env(root).keys())
            self.assertEqual(os.environ["HANHUA_GLOSSARY"],"names")

    def test_matching_managed_protocol_and_no_error_or_redirect_echo(self):
        scope="a"*32
        path=Path("fake")
        url="https://example.invalid/v1/chat/completions"
        def link(protocol):
            return workspace_api.Selection(path,scope,url,"qwen-mt-alias",protocol)
        item=link("TranslationChat")
        with mock.patch.object(workspace_api,"_selection",return_value=(item,"private-test-token")), \
             mock.patch.object(workspace_api.urllib.request,"build_opener") as build:
            with self.assertRaises(workspace_api.ApiFailure):
                link("QwenMt").post(url,{"model":item.model,"translation_options":{}},4)
            with self.assertRaises(workspace_api.ApiFailure):
                item.post(url,{"model":item.model,"translation_options":{}},4)
            build.assert_not_called()
            with mock.patch.object(workspace_api, "_selection",return_value=(item,"private-test-token")):
                for reply in (b'{"error":"private-test-token"}',b'{"choices":[]}',b'not JSON'):
                    result=build.return_value.open.return_value.__enter__.return_value
                    result.read.return_value=reply
                    before=build.call_count
                    with self.assertRaises(workspace_api.ApiFailure) as failure:
                        translate_direct._call_with_retry(url,item,item.model,["Hello"],engine="mt",source_language="English")
                    self.assertNotIn("private-test-token",str(failure.exception))
                    self.assertEqual(build.call_count,before+1)
                    self.assertIsInstance(build.call_args.args[0],workspace_api._NoRedirect)
                    self.assertIsNone(build.call_args.args[0].redirect_request(None,None,307,"",{},url))
            sent=json.loads(build.return_value.open.call_args.args[0].data)
            self.assertEqual(set(sent),{"model","messages"})
            self.assertIn("Hello",sent["messages"][-1]["content"])

    def test_legacy_json_does_not_change(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "legacy.json"
            path.write_text(json.dumps(dict(baseUrl="https://example.invalid/v1", apiKey="key", model="model")))
            with mock.patch.dict(os.environ, {"HANHUA_CLOUD_CONFIG": str(path)}, clear=True):
                self.assertEqual(("https://example.invalid/v1/chat/completions", "key", "model"),
                                 translate_direct.load_upstream())

    def test_managed_scope_cannot_fall_back_to_legacy(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "legacy.json"
            path.write_text(json.dumps(dict(baseUrl="https://example.invalid", apiKey="key", model="model")))
            with mock.patch.dict(os.environ, {"HANHUA_CLOUD_CONFIG": str(path), "HANHUA_API_SCOPE": "0"*32}):
                with self.assertRaisesRegex(RuntimeError, "API"):
                    translate_direct.load_upstream()
