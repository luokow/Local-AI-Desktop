"""No user credentials or provider calls."""
import json
import io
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
    def test_unity_runtime_does_not_resend_unknown_in_new_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "c" * 32
            config = dict(directory=str(root / "hanhua-api-batches"), job_id="a" * 12,
                          session_id="b" * 12, scope_id=scope, limit=4, domains="", tm_list=[])
            endpoint = object.__new__(unity_auto_play.RuntimeEndpoint)
            endpoint.root = root
            endpoint.folder = root / "text"
            endpoint.english = False
            endpoint.contextual_only = set()
            endpoint.confirmed_table_keys = {"こんにちは"}
            endpoint.dictionary_stamp = ()
            endpoint.dictionary = {}
            endpoint.translate = mock.Mock(side_effect=TimeoutError())
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":json.dumps(config), "HANHUA_API_SCOPE":scope}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(unity_auto_play.unity_xuat, "dictionary_paths", return_value=[]), \
                 mock.patch.object(unity_auto_play.unity_xuat, "record_runtime_unmatched"), \
                 mock.patch.object(unity_auto_play, "session_log"):
                self.assertEqual("こんにちは", endpoint.translate_text("こんにちは"))
                self.assertEqual(1, endpoint.translate.call_count)
                config["job_id"] = "d" * 12
                os.environ["HANHUA_API_BATCH"] = json.dumps(config)
                workspace_api._batch = workspace_api._batch_config = None
                workspace_api._positions_checked = False
                self.assertEqual("こんにちは", endpoint.translate_text("こんにちは"))
                self.assertEqual(1, endpoint.translate.call_count)

    def test_image_resume_skips_third_unknown_and_sends_fourth(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "c" * 32
            config = json.dumps(dict(directory=str(root / "hanhua-api-batches"), job_id="a" * 12,
                                     session_id="b" * 12, scope_id=scope, limit=4, domains="", tm_list=[]))
            item = workspace_api.Selection(root / "hanhua-api.bin", scope,
                "https://example.invalid/v1/chat/completions", "model", "QwenMt")
            response = json.dumps({"choices":[{"finish_reason":"stop", "message":{"content":'["中文"]'}}]}).encode()
            sources = ["文章" + str(i) + "です" for i in range(4)]
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":config, "HANHUA_API_SCOPE":scope}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(workspace_api, "_selection", return_value=(item, "synthetic-key")), \
                 mock.patch.object(translate_direct, "load_upstream", return_value=(item.endpoint, item, item.model)), \
                 mock.patch.object(translate_direct, "CHUNK", 1), \
                 mock.patch.object(workspace_api.urllib.request, "build_opener") as opener:
                result = opener.return_value.open.return_value.__enter__.return_value
                result.read.return_value = response
                opener.return_value.open.side_effect = [opener.return_value.open.return_value] * 2 + [TimeoutError()]
                dest = root / "translations.json"
                with self.assertRaises(workspace_api.ApiFailure):
                    fill_ocr_local.translate_mapping(dict.fromkeys(sources, ""), dest, engine="mt")
                workspace_api._batch = workspace_api._batch_config = None
                workspace_api._positions_checked = False
                opener.return_value.open.side_effect = None
                before = opener.return_value.open.call_count
                with self.assertRaisesRegex(workspace_api.ApiFailure, "待核"):
                    fill_ocr_local.translate_mapping(json.loads(dest.read_text(encoding="utf-8")), dest, engine="mt")
                self.assertEqual(1, opener.return_value.open.call_count - before)
                table = json.loads(dest.read_text(encoding="utf-8"))
                self.assertEqual("", table[sources[2]])
                self.assertTrue(all(table[s] == "中文" for s in sources[:2] + sources[3:]))

    def test_game_resume_skips_unknown_and_translates_only_unsent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "c" * 32
            config = json.dumps(dict(directory=str(root / "hanhua-api-batches"), job_id="a" * 12,
                                     session_id="b" * 12, scope_id=scope, limit=10, domains="", tm_list=[]))
            item = workspace_api.Selection(root / "hanhua-api.bin", scope,
                "https://example.invalid/v1/chat/completions", "model", "QwenMt")
            response = json.dumps({"choices":[{"finish_reason":"stop", "message":{"content":'["中文"]'}}]}).encode()
            sources = ["原文" + str(i) + "です" for i in range(10)]
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":config, "HANHUA_API_SCOPE":scope}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(workspace_api, "_selection", return_value=(item, "synthetic-key")), \
                 mock.patch.object(translate_direct, "load_upstream", return_value=(item.endpoint, item, item.model)), \
                 mock.patch.object(translate_direct, "CHUNK", 1), \
                 mock.patch.object(workspace_api.urllib.request, "build_opener") as opener:
                result = opener.return_value.open.return_value.__enter__.return_value
                result.read.return_value = response
                opener.return_value.open.side_effect = [opener.return_value.open.return_value] * 6 + [TimeoutError()]
                dest = root / "table.json"
                with self.assertRaises(workspace_api.ApiFailure):
                    translate_direct.translate_mapping(dict.fromkeys(sources, ""), dest, engine="mt")
                workspace_api._batch = workspace_api._batch_config = None
                workspace_api._positions_checked = False
                opener.return_value.open.side_effect = None
                before = opener.return_value.open.call_count
                with self.assertRaisesRegex(RuntimeError, "待核"):
                    translate_direct.translate_mapping(json.loads(dest.read_text(encoding="utf-8")), dest, engine="mt")
                self.assertEqual(3, opener.return_value.open.call_count - before)
                table = json.loads(dest.read_text(encoding="utf-8"))
                self.assertEqual("", table[sources[6]])
                self.assertTrue(all(table[s] == "中文" for s in sources[:6] + sources[7:]))
                row = json.loads((root / "hanhua-api-batches" / ("a" * 12 + ".json")).read_text())
                self.assertEqual((10, 9, 9, 1), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))

    def test_game_limit_stops_after_saved_batch_and_keeps_manual_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "c" * 32
            config = json.dumps(dict(directory=str(root / "hanhua-api-batches"), job_id="a" * 12,
                                     session_id="b" * 12, scope_id=scope, limit=1, domains="", tm_list=[]))
            item = workspace_api.Selection(root / "hanhua-api.bin", scope,
                "https://example.invalid/v1/chat/completions", "model", "QwenMt")
            response = json.dumps({"choices":[{"finish_reason":"stop", "message":{"content":'["中文"]'}}]}).encode()
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":config, "HANHUA_API_SCOPE":scope}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(workspace_api, "_selection", return_value=(item, "synthetic-key")), \
                 mock.patch.object(translate_direct, "load_upstream", return_value=(item.endpoint, item, item.model)), \
                 mock.patch.object(translate_direct, "CHUNK", 1), \
                 mock.patch.object(workspace_api.urllib.request, "build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value.read.return_value = response
                dest = root / "table.json"
                with self.assertRaisesRegex(workspace_api.ApiFailure, "上限"):
                    translate_direct.translate_mapping({"手改":"保留", "一つ":"", "二つ":""}, dest, engine="mt")
                result = json.loads(dest.read_text(encoding="utf-8"))
                self.assertEqual("保留", result["手改"])
                self.assertEqual("中文", result["一つ"])
                self.assertEqual("", result["二つ"])
                self.assertEqual(1, opener.return_value.open.call_count)

    def test_confirmed_429_is_recorded_as_rejected_not_unknown(self):
        import urllib.error
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "c" * 32
            config = json.dumps(dict(directory=str(root / "hanhua-api-batches"), job_id="a" * 12,
                                     session_id="b" * 12, scope_id=scope, limit=2, domains="", tm_list=[]))
            item = workspace_api.Selection(root / "hanhua-api.bin", scope,
                "https://example.invalid/v1/chat/completions", "model", "QwenMt")
            payload = {"model":"model", "messages":[{"role":"user", "content":"x"}],
                       "translation_options":{"source_lang":"Japanese", "target_lang":"Chinese"}}
            error = urllib.error.HTTPError(item.endpoint, 429, "", {}, io.BytesIO(b'{"error":{"code":"rate_limit_exceeded"}}'))
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":config}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(workspace_api, "_selection", return_value=(item, "synthetic-key")), \
                 mock.patch.object(workspace_api.urllib.request, "build_opener") as opener:
                opener.return_value.open.side_effect = error
                with self.assertRaises(workspace_api.ApiFailure) as caught:
                    item.post(item.endpoint, payload, 4)
                self.assertTrue(caught.exception.not_sent)
                row = json.loads((root / "hanhua-api-batches" / ("a" * 12 + ".json")).read_text())
                self.assertEqual((1, 0, 0, 0), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))

    def test_limit_reasons_survive_distinct_submissions_and_reopen(self):
        import urllib.error
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = "c" * 32
            folder = root / "hanhua-api-batches"
            cfg = json.dumps(dict(directory=str(folder), job_id="a" * 12, session_id="b" * 12,
                                  scope_id=scope, limit=6, domains="", tm_list=[]))
            row_path = folder / ("a" * 12 + ".json")
            target = workspace_api.Selection(root / "hanhua-api.bin", scope,
                "https://example.invalid/v1/chat/completions", "model", "QwenMt")
            sample = {"model":"model","translation_options":{"target_lang":"Chinese","source_lang":"Japanese"}}
            reasons = ["rate_limit_exceeded","credit_balance_exhausted","project_spend_limit_exceeded","unknown-fixture"]
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH":cfg}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(workspace_api, "_selection", return_value=(target, "synthetic-key")), \
                 mock.patch.object(workspace_api.urllib.request, "build_opener") as opener:
                send = opener.return_value.open
                # Each call has a distinct input and a fresh owner of the same batch lock.
                for i, code in enumerate([*reasons, None, "other-auth"]):
                    sample["messages"] = [{"role":"user","content":f"synthetic-request-{i}"}]
                    if code:
                        body = json.dumps({"error":{"code":code,"message":"synthetic-private"}}).encode()
                        send.side_effect = urllib.error.HTTPError(target.endpoint, 429 if i < 4 else 401, "",
                                                                   {"Retry-After":"17"},io.BytesIO(body))
                        with self.assertRaises(workspace_api.ApiFailure) as caught:
                            target.post(target.endpoint, sample, 5)
                        self.assertEqual("rejected", caught.exception.disposition)
                        self.assertEqual(i == 0, "17 秒" in str(caught.exception))
                        self.assertNotIn("synthetic", str(caught.exception))
                    else:
                        send.side_effect = None
                        send.return_value.__enter__.return_value.read.return_value = (
                            b'{"choices":[{"finish_reason":"stop","message":{"content":"translated"}}]}')
                        target.post(target.endpoint, sample, 5)
                        workspace_api.saved_batch()
                    workspace_api._batch.close()
                    workspace_api._batch = workspace_api._batch_config = None
                    raw = row_path.read_text(encoding="utf-8")
                    self.assertFalse(any(k in raw for k in ["synthetic", "17 秒", "Retry-After", *reasons]))
                    self.assertEqual(i + 1, send.call_count)
                    if i == 4:
                        row = json.loads(raw)
                        self.assertEqual((5, 1, 1, 0), tuple(row[k] for k in ("sent", "received", "saved", "unknown")))
                final = json.loads(raw)
                self.assertEqual((6, 1, 1, 0), tuple(final[k] for k in ("sent", "received", "saved", "unknown")))
                self.assertEqual([1, 1, 1, 1, 0, 0, 0, 0], final.get("rejected_429"))

    def test_limit_headers_and_untrusted_body(self):
        import urllib.error
        def message(payload, wait="17"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            error = urllib.error.HTTPError("https://example.invalid",429,"",{"Retry-After":wait},io.BytesIO(body))
            return workspace_api._http_failure(error)
        self.assertIn("项目", message({"error":{"code":"project_spend_limit_exceeded","type":"rate_limit_error"}}))
        self.assertIn("余额", message({"code":"credit_balance_exhausted"}))
        self.assertIn("过快", message({"error":{"code":"Throttling.RateQuota"}}))
        self.assertNotIn("17 秒", message({"error":{"code":"Throttling.AllocationQuota"}}))
        self.assertIn("17 秒", message({"error":{"type":"rate_limit_error"}}))
        from datetime import datetime, timedelta, timezone
        from email.utils import format_datetime
        now = datetime(2030, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        def http_date(seconds):
            return format_datetime(now + timedelta(seconds=seconds), usegmt=True)

        with mock.patch.object(workspace_api, "datetime") as utc_clock:
            utc_clock.now.return_value = now
            self.assertIn("77 秒", message({"code":"requests"}, http_date(77)))
            self.assertNotIn("秒", message({"code":"requests"}, http_date(-5)))
            self.assertNotIn("秒", message({"code":"requests"}, http_date(86401)))
        for wait in ("0", "999999", "-2", "private-header"):
            self.assertNotIn("秒", message({"code":"rate_limit_error"},wait))
        for body in (b'{"error":{}}', b"!" * 66000, b'[' * 1200 + b']' * 1200, {"message":"rate_limit_error"}):
            self.assertIn("可能", message(body))

    def test_six_saved_then_seventh_unknown_never_reposts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "hanhua-api-batches"
            scope = "c" * 32
            config = json.dumps(dict(directory=str(folder), job_id="a" * 12, session_id="b" * 12,
                                     scope_id=scope, limit=10, domains="", tm_list=[]))
            item = workspace_api.Selection(Path("fake"), scope, "https://example.invalid/v1/chat/completions", "model", "QwenMt")
            payload = {"model":"model", "messages":[{"role":"user", "content":"synthetic"}],
                       "translation_options":{"source_lang":"Japanese", "target_lang":"Chinese"}}
            reply = b'{"choices":[{"finish_reason":"stop","message":{"content":"translated"}}]}'
            with mock.patch.dict(os.environ, {"HANHUA_API_BATCH": config}), \
                 mock.patch.object(workspace_api, "_batch", None), mock.patch.object(workspace_api, "_batch_config", None), \
                 mock.patch.object(workspace_api, "_positions_checked", False), \
                 mock.patch.object(workspace_api, "_selection", return_value=(item, "private-test-token")), \
                 mock.patch.object(workspace_api.urllib.request, "build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value.read.return_value = reply
                for _ in range(6):
                    item.post(item.endpoint, payload, 4)
                    workspace_api.saved_batch()
                opener.return_value.open.side_effect = TimeoutError()
                with self.assertRaises(workspace_api.ApiFailure):
                    item.post(item.endpoint, payload, 4)
                workspace_api._batch = workspace_api._batch_config = None  # simulate a process restart
                before = opener.return_value.open.call_count
                with self.assertRaisesRegex(workspace_api.ApiFailure, "未确认"):
                    item.post(item.endpoint, payload, 4)
                self.assertEqual(before, opener.return_value.open.call_count)
                record = json.loads((folder / ("a" * 12 + ".json")).read_text(encoding="utf-8"))
                self.assertEqual((7, 6, 6, 1), tuple(record[k] for k in ("sent", "received", "saved", "unknown")))
                self.assertNotIn("synthetic", json.dumps(record))

    def test_image_main_emits_api_failure_instead_of_generic_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "translations.json"
            path.write_text('{"test":""}', encoding="utf-8")
            with mock.patch.object(fill_ocr_local.sys, "argv", ["fill_ocr_local.py", "--mt", str(path)]), \
                 mock.patch.object(fill_ocr_local, "translate_mapping", side_effect=workspace_api.ApiFailure("汉化 API 结果未知。")), \
                 mock.patch.object(fill_ocr_local.local_qwen, "emit") as emit:
                self.assertEqual(1, fill_ocr_local.main())
                emit.assert_called_with("error", "fill", message="汉化 API 结果未知。")

    def test_qwen_optional_examples_are_protocol_scoped(self):
        item = workspace_api.Selection(Path("fake"), "a" * 32, "https://example.invalid/v1/chat/completions", "model", "QwenMt")
        with mock.patch.object(translate_direct.local_qwen, "post_chat", return_value={}) as post, \
             mock.patch.object(translate_direct.local_qwen, "message_text", return_value='["译"]'):
            self.assertEqual(["译"], translate_direct.call(item.endpoint, item, item.model, ["原"], engine="mt",
                mt_examples=[{"source": "一", "target": "二"}], mt_domain="fiction"))
            options = post.call_args.args[1]["translation_options"]
            self.assertEqual([{"source": "一", "target": "二"}], options["tm_list"])
            self.assertEqual("fiction", options["domains"])
            other = workspace_api.Selection(item.path, item.scope, item.endpoint, item.model, "TranslationChat")
            with self.assertRaises(ValueError):
                translate_direct.call(item.endpoint, other, item.model, ["原"], engine="mt", mt_domain="fiction")
            self.assertEqual(1, post.call_count)

    def test_http_error_classification_never_exposes_provider_text(self):
        import urllib.error
        for code, payload, expected in (
            (429, {"error": {"code": "insufficient_quota", "message": "private-token"}}, "额度"),
            (429, {"error": {"type": "rate_limit_error", "message": "private-token"}}, "过快"),
            (429, {"error": {"code": "unknown", "message": "private-token"}}, "可能"),
            (401, {}, "身份"), (404, {}, "模型"), (500, {}, "未知"),
        ):
            exc = urllib.error.HTTPError("https://example.invalid", code, "ignored", {},
                                         io.BytesIO(json.dumps(payload).encode()))
            result = workspace_api._http_failure(exc)
            self.assertIn(expected, result)
            self.assertNotIn("private-token", result)

        exc = urllib.error.HTTPError("https://example.invalid", 429, "ignored", {"Retry-After": "42"},
            io.BytesIO(b'{"error":{"code":"rate_limit_error","type":"insufficient_quota"}}'))
        self.assertIn("42 秒", workspace_api._http_failure(exc))
        exc = urllib.error.HTTPError("https://example.invalid", 429, "ignored", {"Retry-After": "private-token"},
            io.BytesIO(b'{"error":{"code":"project_spend_limit_exceeded","type":"rate_limit_error"}}'))
        result = workspace_api._http_failure(exc)
        self.assertIn("额度", result)
        self.assertNotIn("private-token", result)
        for code in ("credit_balance_exhausted", "organization_spend_limit_exceeded",
                     "project_spend_limit_exceeded", "api_key_spend_limit_exceeded",
                     "organization_usage_limit_exceeded"):
            body = json.dumps({"error": {"code": code, "type": "rate_limit_error"}}).encode()
            exc = urllib.error.HTTPError("https://example.invalid", 429, "ignored", {}, io.BytesIO(body))
            self.assertIn("额度", workspace_api._http_failure(exc), code)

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
            "HANHUA_CLOUD_CONFIG":"private-file", "HANHUA_API_SCOPE":"0"*32, "HANHUA_API_BATCH":"private-batch",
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
            self.assertFalse({"HANHUA_API_SCOPE","HANHUA_API_BATCH","HANHUA_CLOUD_CONFIG","HANHUA_GLOSSARY"} &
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
