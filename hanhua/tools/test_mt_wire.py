"""Synthetic translation requests, checked at the recipient and in the saved RPG copy."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import threading
import unittest
from unittest.mock import patch

import local_qwen
import test_rm_upgrade_relay as relay
import translate_direct


TERMS = """灯台 = 旧称
灯台 -> 灯塔 #仅本机备注
岬 = 海角
未登場の岬 = 未选结局的私密译文
# 只在本机看 = 注释
#@context {"source":"灯台","target":"角色限定","speaker":"船長","note":"私人备注"}
"""


class ChatReceiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        response = {"choices": [{"message": {"content": self.server.reply}}]}
        data = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class TermDelivery(unittest.TestCase):
    def setUp(self):
        server = self.enterContext(HTTPServer(("127.0.0.1", 0), ChatReceiver))
        self.server = server
        server.reply = '["去灯塔。"]'
        self.bodies = server.bodies = []
        self.url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.enterContext(patch.dict(os.environ, HANHUA_GLOSSARY=""))

    def test_compatible_chat_omits_private_context_and_unrelated_terms(self):
        for model in ("chat", "sakura"):
            with self.subTest(model=model):
                result = translate_direct.call(
                    self.url, "synthetic", model, ["灯台へ行く。"], engine="mt", glossary=TERMS,
                    contexts=[{"speaker": "秘密の人", "previous": "未选文稿"}])
                self.assertEqual(["去灯塔。"], result)
                sent = json.dumps(self.bodies[-1], ensure_ascii=False)
                self.assertIn("灯塔", sent)
                self.assertIn("灯台へ行く。", sent)
                for private in ("秘密の人", "未选", "旧称", "海角", "岬", "仅本机", "角色限定", "私人备注", "只在本机看"):
                    self.assertNotIn(private, sent)
        self.assertEqual(2, len(self.bodies))

    def test_no_match_across_rows_or_in_remarks(self):
        self.server.reply = '["灯","台"]'
        translate_direct.call(self.url, "synthetic", "qwen-mt-plus", ["灯", "台"], engine="mt",
                              glossary=TERMS + "台 = #unpublished")
        self.assertNotIn("terms", self.bodies[0]["translation_options"])

    def test_local_sakura_still_has_glossary_notes_and_neighbours(self):
        result = translate_direct.call(self.url, "local", "sakura", ["灯台へ行く。"], engine="local",
                                       glossary=TERMS, contexts=[{"speaker": "船長", "previous": "船が来た。"}])
        self.assertEqual(["去灯塔。"], result)
        prompt = self.bodies[0]["messages"][-1]["content"]
        self.assertIn("灯台->灯塔 #仅本机备注", prompt)
        self.assertIn("船が来た。", prompt)
        self.assertIn("岬->海角", prompt)
        self.assertNotIn("角色限定", prompt)


class ReplyFormats(unittest.TestCase):
    def test_standard_escapes_in_envelopes_and_plain_array(self):
        targets = [relay.NEW_BASE, r"\\C[3]字面反斜线", r"\n[1]说话", '引号"与\n换行\t制表', "%1和@@RPG0@@"]
        data = json.dumps(targets, ensure_ascii=False)
        for raw in (data, json.dumps({"translations": targets}), "```json\n" + data + "\n```", "前缀 " + data + " 结束"):
            with self.subTest(raw=raw):
                self.assertEqual(targets, local_qwen.parse_reply(raw, len(targets)))

    def test_raw_and_escaped_controls_in_the_same_reply(self):
        raw = r'["\\C[3]蓝色\C[0]","\V[2]分钟","\u005CN[1]开口了。"]'
        self.assertEqual([r"\C[3]蓝色\C[0]", r"\V[2]分钟", r"\N[1]开口了。"],
                         local_qwen.parse_reply(raw, 3))

    def test_legacy_bare_codes_and_local_plain_lines(self):
        self.assertEqual([r"\c[2]【\N[1]】啊\C[27]♥", r"\n[1]\fs[24]说话"],
                         local_qwen.parse_reply(r'["\c[2]【\N[1]】啊\C[27]♥","\n[1]\fs[24]说话"]', 2))
        self.assertEqual([r"\n[1]说话"], local_qwen.parse_reply(r'["\n[1]说话"]', 1))
        self.assertEqual(["你好", "早上好。"], local_qwen.parse_galtransl_reply("你好\n早上好。", 2))
        with self.assertRaisesRegex(RuntimeError, "length"):
            local_qwen.parse_reply(json.dumps([relay.NEW_BASE]), 2)

    def test_plain_line_control_argument_is_not_a_reply_array(self):
        self.assertEqual([relay.NEW_BASE], local_qwen.parse_reply(relay.NEW_BASE, 1))


@relay.managed_api
class ManagedRpg(unittest.TestCase):
    def setUp(self):
        # Share the encrypted synthetic catalog and the real one_click_rm process.
        self.enterContext(patch.dict(os.environ, RM_UPGRADE_RELAY_EVIDENCE=""))
        self.case = relay.UpgradeRelay()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def translate(self, answers, glossary=""):
        lines = [cmd for text in answers for cmd in relay.speech("", text)]
        lines += [*relay.speech("", relay.GUARDED), relay.cmd(0)]
        prefilled = {src: value for src, value in relay.OLD.items() if src not in answers}
        state = relay.edition(self.case.root, "new", lines, prefilled)
        state.set_translation(relay.GUARDED, relay.MANUAL, lock=True)
        original = relay.hashes(state.source)
        self.case.start_receiver(answers, glossary=glossary)
        result = self.case.translate(state, "translate", 0)
        self.assertEqual("writeback_complete", result[-1]["outcome"])
        self.assertEqual(original, relay.hashes(state.source))
        ledger = relay.read(self.case.peer.ledger)
        batches = len(self.case.peer.receipts)
        self.assertEqual((batches, batches, batches, 0),
                         tuple(ledger[k] for k in ("sent", "received", "saved", "unknown")))
        expected = {**answers, relay.GUARDED: relay.MANUAL}
        saved = relay.read(state.translation_path)
        self.assertEqual(expected, {s: saved[s] for s in expected})
        events = relay.read(state.dest / "data/Map001.json")["events"][1]["pages"][0]["list"]
        self.assertEqual(list(expected.values()), [c["parameters"][0] for c in events if c["code"] == 401])
        return self.case.peer.receipts

    def test_single_control_reply_is_saved_as_one_line(self):
        receipt, = self.translate({relay.SHARED: relay.NEW_BASE}, TERMS)
        self.assertEqual([relay.SHARED], receipt["texts"])
        self.assertNotIn("terms", receipt["body"]["translation_options"])

    def test_multiple_control_replies_do_not_shift_neighbours(self):
        expected = {"到着したよ。": "到了。", relay.SHARED: relay.NEW_BASE,
                    r"残りは\V[2]個だ。": r"还剩\V[2]个。", "ありがとう。": "谢谢。"}
        receipt, = self.translate(expected)
        self.assertEqual(list(expected), receipt["texts"])

    def test_ten_batches_send_each_line_once_with_only_matching_general_terms(self):
        places = [("灯台", "灯塔"), ("岬", "海角"), ("雪原", "雪原")] * 3 + [("灯台", "灯塔")]
        answers = {}
        for batch, (place, target) in enumerate(places):
            for i in range(batch * 20 + 1, batch * 20 + 21):
                source = rf"第{i:03d}便は\C[3]{place}\C[0]へ向かう。あと\V[2]分だ。"
                answers[source] = rf"第{i:03d}班船开往\C[3]{target}\C[0]，还剩\V[2]分钟。"
        receipts = self.translate(answers, TERMS)
        self.assertEqual(10, len(receipts))
        for batch, (receipt, (place, target)) in enumerate(zip(receipts, places)):
            body = receipt["body"]
            self.assertEqual({"model", "messages", "translation_options"}, set(body))
            self.assertEqual("synthetic-mt", body["model"])
            message, = body["messages"]
            self.assertEqual({"role", "content"}, set(message))
            self.assertEqual("user", message["role"])
            self.assertEqual(list(answers)[batch * 20:batch * 20 + 20], json.loads(message["content"]))
            options = {"source_lang": "Japanese", "target_lang": "Chinese"}
            if place != "雪原":
                options["terms"] = [{"source": place, "target": target}]
            self.assertEqual(options, body["translation_options"])

    def test_image_fill_does_not_export_names_inferred_from_previous_pages(self):
        source, target = "アオと灯台へ行く。", "和小碧去灯塔。"
        old = {"アオ": "小碧", "ユイ": "旧页私名"}
        table = self.case.root / "pack" / "translations.json"
        relay.put(table, {**old, source: ""})
        self.case.start_receiver({source: target}, glossary=TERMS)
        self.case.peer.phase = "image"
        result = self.case.run_tool("fill_ocr_local.py", "--mt", table)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({**old, source: target}, relay.read(table))
        receipt, = self.case.peer.receipts
        self.assertEqual([source], receipt["texts"])
        self.assertEqual([{"source": "灯台", "target": "灯塔"}], receipt["body"]["translation_options"]["terms"])
