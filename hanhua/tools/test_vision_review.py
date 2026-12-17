"""Small text fixtures and generated images for the two review surfaces. No private pages."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from PIL import Image

import vision_review as vr
import vision_service as vs


class LineAuditTests(unittest.TestCase):
    def test_short_repeated_sound_omitted_despite_preserved_long_lines(self):
        """Both long lines match but dropping one of the two sound effects must leave a visible gap."""
        lines = ["雨が降っている。", "トン", "トン", "誰か来ました。"]
        audit = vr.audit_lines(lines, "01|||雨が降っている。|||下雨了。\n02|||トン|||咚\n04|||誰か来ました。|||有人来了。")
        self.assertEqual([r.source for r in audit.rows], lines)
        self.assertEqual([(r.number, r.issues) for r in audit.rows if r.issues], [("03", ["缺号"])])
        self.assertEqual((audit.short, audit.matched_short), (2, 1))
        self.assertFalse(audit.complete)

    def test_duplicates_moved_lines_malformed_rows_and_untranslated_values(self):
        """A complete ID set is insufficient. Identical or kana targets must still be flagged."""
        data = ["はい", "いいえ"]
        for bad, issue in [
            ("01|||はい|||是\n01|||はい|||嗯\n02|||いいえ|||否", "重复编号"),
            ("02|||いいえ|||否\n01|||はい|||是", "顺序变化"),
            ("01|||いいえ|||否\n02|||はい|||是", "原文不符"),
            ("01|||はい|||是\n02|||いいえ|||否\n03|||よ|||哟", "未知编号"),
            ("01|||はい|||是\n02|||いいえ|||否\n？", "格式异常"),
            ("01|||はい|||是\n02|||いいえ|||", "空译文"),
        ]:
            with self.subTest(issue=issue):
                a = vr.audit_lines(data, bad)
                self.assertFalse(a.complete)
                self.assertIn(issue, a.issues + [s for r in a.rows for s in r.issues])
        a = vr.audit_lines(["ドン", "夜", "行く", "はい"], "01|||ドン|||ドン\n02|||夜|||夜。\n03|||行く|||去呀ね\n04|||はい|||□")
        self.assertTrue(a.complete)
        self.assertIn("原文照抄", a.rows[1].issues)
        self.assertIn("残留假名", a.rows[2].issues)
        self.assertIn("未看清", a.rows[3].issues)
        self.assertFalse(a.usable)
        self.assertTrue(vr.audit_lines(["トン","トン"], "01|||トン|||咚\n02|||トン|||咚").usable)
        self.assertFalse(vr.audit_lines(["行く？"], "01|||行く！|||去！").usable)
        self.assertFalse(vr.audit_lines(["はい"], "01|||はい|||yes").usable)


class ServiceTests(unittest.TestCase):
    """A real local HTTP boundary must refuse non-visual servers before sending any image."""
    def setUp(self):
        test = self
        self.calls = []
        self.capable = False
        self.alias = "test-vision"
        self.value = "はーい"
        self.finish = "stop"
        self.pause = threading.Event()
        self.waiting = threading.Event()
        self.release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                content = {"/props": {"modalities": {"vision": test.capable}},
                           "/v1/models": {"data": [{"id": test.alias}]}}[self.path]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(content).encode())

            def do_POST(self):
                test.calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                if test.pause.is_set():
                    test.waiting.set()
                    test.release.wait(5)
                self.send_response(200)
                self.end_headers()
                try:
                    value = dict(choices=[dict(delta={"content": test.value}, finish_reason=test.finish)])
                    self.wfile.write(b"data: " + json.dumps(value).encode() + b"\n\ndata: [DONE]\n\n")
                except OSError:
                    pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.addCleanup(self.release.set)
        self.endpoint = vs.Endpoint(self.http.server_port, self.alias, "profile-1")

    def test_live_identity_and_capability_precede_image_upload(self):
        session = vs.Session(self.endpoint)
        with self.assertRaisesRegex(ValueError, "看图"):
            session.ask("原文", b"png", 80)
        self.capable = True
        self.alias = "other-model"
        with self.assertRaisesRegex(ValueError, "模型"):
            session.ask("原文", b"png", 80)
        self.assertEqual(self.calls, [])
        self.alias = "test-vision"
        self.assertEqual(session.ask("原文", b"png", 80), "はーい")
        path, body = self.calls[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(len(body["messages"]), 1)
        self.assertEqual(body["messages"][0]["content"][0]["image_url"]["url"], "data:image/png;base64,cG5n")
        self.assertEqual(body["messages"][0]["content"][1]["text"], "原文")

    def test_cancel_while_waiting_for_first_token_and_reuse_completed_step_only(self):
        """One finished request may be reused. An interrupted or truncated request must run again."""
        self.capable = True
        cache = {}
        session = vs.Session(self.endpoint, cache=cache)
        self.assertEqual(session.ask("逐字", b"png"), "はーい")
        self.pause.set()
        errors = []

        def wait_for_answer():
            try:
                session.ask("逐字", b"next")
            except Exception as exc:
                errors.append(type(exc))

        thread = threading.Thread(target=wait_for_answer, daemon=True)
        thread.start()
        self.assertTrue(self.waiting.wait(2))
        session.cancel()
        thread.join(1.5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [vs.Cancelled])
        self.release.set()
        self.pause.clear()
        again = vs.Session(self.endpoint, cache=cache)
        self.value = "いいえ"
        self.assertEqual(again.ask("逐字", b"png"), "はーい")
        self.assertEqual(again.ask("逐字", b"next"), "いいえ")
        self.assertEqual(len(self.calls), 3)
        self.finish = "length"
        with self.assertRaisesRegex(ValueError, "截断"):
            again.ask("另一问", b"png")
        self.finish = "stop"
        self.assertEqual(again.ask("另一问", b"png"), "いいえ")
        other = vs.Session(vs.Endpoint(self.http.server_port, self.alias, "profile-2"), cache=cache)
        self.assertEqual(other.ask("逐字", b"png"), "いいえ")
        self.assertEqual(len(self.calls), 6)

    def test_incomplete_text_review_is_distinct_from_image_retry(self):
        self.capable=True
        self.finish="length"
        session=vs.Session(self.endpoint)
        with self.assertRaises(vs.IncompleteReply) as error:
            session.ask("只核对剧情")
        self.assertNotIn("小框",str(error.exception))
        with self.assertRaisesRegex(ValueError,"小框"):
            session.ask("识别图片",b"image")
        self.finish="stop"
        self.assertTrue(session.ask("只核对剧情"))

    def test_retry_after_bad_schema_and_mismatched_number_repeats_only_bad_request(self):
        """'stop' is a transport boundary, not proof of a valid transcription or line alignment."""
        self.capable=True
        session=vs.Session(self.endpoint)
        pic=Image.new("RGB",(60,80))
        self.value='{}'
        with self.assertRaisesRegex(ValueError,"字段"):
            vr.review_game(session,pic,[],[])
        self.assertFalse(session.cache)
        self.value='{"name":"","dialogue":"","choices":[],"other":["店へ"]}'
        first=vr.review_game(session,pic,[],[])
        self.assertFalse(first.rows[0].candidate)
        self.assertEqual(len(session.cache),1)
        self.value="01|||店へ|||去商店"
        retry=vr.review_game(session,pic,[],[])
        self.assertEqual(retry.rows[0].candidate,"去商店")
        self.assertEqual(session.hits,1)
        self.assertEqual(len(self.calls),4)

    def test_only_unfinished_page_loops_are_cut_off_and_never_cached(self):
        self.capable=True
        session=vs.Session(self.endpoint)
        self.value='{"lines":[' + '"ドン",'*41
        self.finish=None
        with self.assertRaisesRegex(ValueError,"重复"):
            session.ask("整页",b"page",page=True)
        self.assertFalse(session.cache)
        self.value=json.dumps(dict(lines=["ドン"]*4,context=""),ensure_ascii=False)
        self.finish="stop"
        self.assertEqual(session.ask("整页",b"page",page=True),self.value)
        self.assertEqual(len(session.cache),1)
        self.assertNotIn("repeat_penalty",self.calls[-1][1])
        session.ask("整页",b"page",page=True,sparse=True)
        self.assertEqual(self.calls[-1][1]["repeat_penalty"],1.1)
        self.assertEqual(len(session.cache),2)
        # The guard also copes with a multi-line cycle and keeps a short genuine echo intact.
        self.assertTrue(vs.page_loop('{"lines":['+'"ドン","カッ",'*14))
        self.assertFalse(vs.page_loop('{"lines":['+'"ドン",'*7))
        self.assertFalse(vs.page_loop('{"lines":['+''.join(f'"第{i}行", ' for i in range(80))))

    def test_pause_releases_next_request_without_losing_progress(self):
        self.capable = True
        session = vs.Session(self.endpoint)
        session.pause()
        result = []
        worker = threading.Thread(target=lambda: result.append(session.ask("测试")), daemon=True)
        worker.start()
        worker.join(.15)
        self.assertEqual(self.calls, [])
        self.assertTrue(worker.is_alive())
        session.resume()
        worker.join(1)
        self.assertEqual(result, ["はーい"])


class GameTests(unittest.TestCase):
    def test_three_log_rows_match_one_readout_without_counting_the_name_or_the_whole_again(self):
        """The first and last lines really are the same. Keep both physical occurrences."""
        parts=["シドニーの攻撃！","スライムは硬くなった！","シドニーの攻撃！"]
        hits=[dict(text=v,box=[9,8+19*i,160,28+19*i]) for i,v in enumerate(parts)]
        view=dict(name="シドニー",dialogue="\n".join(parts),choices=[],other=[])
        img=Image.new("RGB",(320,200))
        report=vr.game_report(img,list(reversed(hits)),view,[])
        findings=[r for r in report.rows if r.suspect]
        self.assertEqual([r.box for r in findings],[h["box"] for h in hits])
        self.assertEqual([r.vision for r in findings],parts)
        self.assertTrue(all(r.ocr==r.vision and not r.binding for r in findings))
        self.assertTrue(any(r.vision==view["name"] and not r.suspect for r in report.rows))
        # A separate, located name is a fourth occurrence, even if it also appears inside a line.
        hits.append(dict(text=view["name"],box=[8,135,70,158]))
        report=vr.game_report(img,hits,view,[])
        self.assertEqual(sum(x.suspect for x in report.rows),4)
        # Disconnected fragments cannot be glued together into a confidently localized line.
        hits[1]["box"]=[190,27,305,47]
        self.assertFalse(any(r.vision==parts[0] and r.ocr==parts[0] for r in vr.game_report(img,hits,view,[]).rows))

    def test_consistent_stack_with_one_different_letter_keeps_both_readings_and_one_count(self):
        labels=["この戦闘のポイント","撤退したい","特にない"]
        hits=[dict(text=v,box=[68,70+i*75,218,108+i*75]) for i,v in enumerate(labels)]
        hits.append(dict(text="メイド",box=[700,300,780,338]))
        view=dict(name="メイド",dialogue="",choices=[*labels[:2],"特になし"],other=["メイド"])
        img=Image.new("RGB",(800,440))
        report=vr.game_report(img,hits,view,[])
        self.assertEqual(sum(r.suspect for r in report.rows),4)
        item=next(x for x in report.rows if x.kind=="选项 3")
        self.assertEqual((item.ocr,item.vision,item.box),(labels[-1],view["choices"][-1],hits[2]["box"]))
        self.assertIn("识别分歧",item.notes)
        self.assertEqual(item.reference,labels[-1])
        self.assertFalse(item.can_fill)
        self.assertFalse(any(r.binding for r in report.rows))
        self.assertEqual(sum(r.vision=="メイド" for r in report.rows),2)
        # A similar word elsewhere, or two possible boxes, must remain separate.
        extra=dict(text="特にない",box=[74,225,217,255])
        both=vr.game_report(img,[*hits,extra],view,[])
        self.assertIsNone(next(x for x in both.rows if x.kind=="选项 3").box)
        hits[2]["box"]=[400,214,540,252]
        shifted=vr.game_report(img,hits,view,[])
        self.assertIsNone(next(x for x in shifted.rows if x.kind=="选项 3").box)

    def test_new_stack_with_middle_mismatch_does_not_merge_same_name_two_distinct_boxes(self):
        labels=["町へ行く","海へ行く","家へ帰る"]
        hits=[dict(text=v,box=[20,y,132,y+22]) for v,y in zip(labels,[26,66,106])]
        hits.extend([dict(text="ミミ",box=[x,171,x+45,191]) for x in [33,166]])
        view=dict(name="ミミ",dialogue="",choices=[labels[0],"湖へ行く",labels[2]],other=["ミミ"])
        report=vr.game_report(Image.new("RGB",(360,210)),hits,view,[])
        self.assertEqual(sum(r.suspect for r in report.rows),5)
        self.assertEqual(len([r for r in report.rows if r.suspect and r.ocr=="ミミ" and r.box]),2)
        self.assertFalse(any(r.binding for r in report.rows))
        item=next(r for r in report.rows if r.kind=="选项 2")
        self.assertEqual((item.ocr,item.vision),("海へ行く","湖へ行く"))
        self.assertIn("识别分歧",item.notes)

    def scene(self, n=5):
        def make(role, jp, cn, k=-1):
            loc = {"file":"Map001.json", "owner":f"event:{n}:page:0", "kind":role, "index":2 if k>=0 else 0}
            if k >= 0:
                loc.update(choice=k, branch="verified")
            if role == "message":
                loc.update(count=1, after=["はい", "いいえ"])
            return dict(id=f"{n}-{role}{k}", location=loc, kind=role, source=jp, translation=cn, status="translated")
        return [make("speaker", "案内の人", "向导"), make("message","入りますか？","要进来吗？"),
                make("choice","はい","是",0),make("choice","いいえ","否",1)]

    def test_mixed_scene_match_by_live_event_and_second_option_control(self):
        """Selecting the second option must leave both labels distinct and preserve the Chinese line."""
        from PIL import ImageDraw
        view = {"name":"案内の人","dialogue":"要进来吗？","choices":["はい","いいえ"],"other":[]}
        ocr = [dict(text=t,box=b) for t,b in zip(("はい","いいえ","案内の人","要进来吗？"),
               ([100,10,135,34],[100,40,160,64],[10,90,80,114],[10,120,170,144]))]
        img = Image.new("RGB",(200,160), "#302f30")
        ImageDraw.Draw(img).rectangle((92,36,170,68), fill="#297392")
        other = self.scene(6)
        other[0].update(source="医者さん",translation="医生")
        r = vr.game_report(img, ocr, view, self.scene()+other)
        self.assertEqual([x.vision for x in r.rows if x.suspect],["案内の人","はい","いいえ"])
        self.assertEqual([x.target_id for x in r.rows if x.suspect],["5-speaker-1","5-choice0","5-choice1"])
        self.assertEqual(r.highlight, 2)
        self.assertEqual(next(x for x in r.rows if x.vision=="いいえ").box,[100,40,160,64])
        self.assertFalse(next(x for x in r.rows if x.vision=="要进来吗？").can_fill)
        self.assertFalse(any(x.can_fill for x in vr.game_report(img,ocr,view,self.scene()+self.scene(7)).rows))
        rev=dict(view,choices=["いいえ","はい"])
        self.assertFalse(any(x.can_fill for x in vr.game_report(img,ocr,rev,self.scene()).rows))
        all_cn=dict(name="向导",dialogue="要进来吗？",choices=["是","否"],other=[])
        merged=vr.game_report(img,[dict(text="是否",box=[100,10,135,64])],all_cn, self.scene())
        self.assertEqual([r.vision for r in merged.rows if r.kind.startswith("选项")],["是","否"])
        self.assertFalse(any(x.suspect for x in merged.rows))
        self.assertIsNone(merged.highlight)
        self.assertFalse(vr.game_report(img,[],dict(name="",dialogue="",choices=[],other=[]),[]).rows)

    def test_selected_game_image_only_has_kana_translated_then_binds_one_action(self):
        """The model sees a picture first. A separate request translates only Japanese, never existing Chinese."""
        from unittest.mock import Mock
        session = Mock()
        session.ask.side_effect=[
            '{"name":"案内の人","dialogue":"要进来吗？","choices":["はい","いいえ"],"other":[]}',
            "01|||案内の人|||向导\n02|||はい|||是\n03|||いいえ|||否"]
        controls = [dict(text=t,box=[0,y,40,y+20]) for t,y in zip(["案内の人","要进来吗？","はい","いいえ"], range(0,100,25))]
        entries = self.scene()
        entries[-1]["locked"]=True
        entries[-2]["translation"]=""
        preset = vr.review_game(session, Image.new("RGB",(120,120)), controls, entries)
        first, second = session.ask.call_args_list
        self.assertTrue(first.args[1].startswith(b"\x89PNG"))
        self.assertNotIn("案内の人",first.args[0])
        self.assertNotIn("要进来吗",second.args[0])
        self.assertIsNone(second.kwargs.get("image"))
        self.assertEqual([row.candidate for row in preset.rows],["向导","","是","否"])
        self.assertTrue(preset.rows[2].can_fill)
        self.assertFalse(preset.rows[3].can_fill)
        self.assertEqual(entries[-2]["translation"],"")
        session.ask.side_effect=['{"name":"","dialogue":"","choices":[],"other":["もう一度"]}',
                                 "01|||もう一度|||再试一次"]
        report=vr.review_game(session,Image.new("RGB",(60,20)),[],[])
        self.assertFalse(report.rows[0].can_fill)
        self.assertTrue(report.rows[0].suspect)
        self.assertEqual(report.rows[0].candidate, "再试一次")


class ComicTests(unittest.TestCase):
    def setUp(self):
        from test_image_text_review import ImageMemoryTests
        from unittest.mock import Mock
        self.fixture = ImageMemoryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.state = self.fixture.state
        self.session = Mock()

    def test_crop_keeps_ocr_and_compares_neighbours_without_sharing_translation(self):
        """Two identical strings, one context each. A different reading must stay visible and unbound."""
        import io
        original=self.state.review_path.read_bytes()
        targets=vr.comic_targets(self.state,"a.png")
        self.assertEqual([t.number for t in targets],[1,2,3,4])
        self.session.ask.side_effect=['{"lines":["いいよ"],"context":"答应邀请"}',"01|||いいよ|||好啊",
                                     '{"lines":["いいよ"],"context":"接受道歉"}',"01|||いいよ|||没事",
                                     '{"lines":["いよ"],"context":""}', "01|||いよ|||走吧"]
        first,second,dispute=[vr.review_balloon(self.session, self.state, targets[n]).rows[0] for n in (1,3,1)]
        self.assertEqual([first.candidate, second.candidate], ["好啊","没事"])
        self.assertEqual((first.target_id,second.target_id),(self.fixture.lines[0]["id"],self.fixture.lines[1]["id"]))
        self.assertNotEqual(first.target_id,second.target_id)
        self.assertTrue(first.can_fill)
        self.assertEqual((dispute.ocr,dispute.vision),("いいよ","いよ"))
        self.assertFalse(dispute.can_fill)
        self.assertIn("识别分歧",dispute.notes)
        calls=self.session.ask.call_args_list
        crop=Image.open(io.BytesIO(calls[0].args[1]))
        self.assertLess(crop.width,360)
        self.assertGreater(crop.width,70)
        self.assertNotIn("いいよ",calls[0].args[0])
        self.assertIn("行きますか？",calls[1].args[0])
        self.assertIn("すみません",calls[1].args[0])
        self.assertNotIn("行きますか？",calls[3].args[0])
        self.assertNotEqual(calls[0].kwargs["scope"],calls[2].kwargs["scope"])
        self.assertEqual(self.state.review_path.read_bytes(),original)
        self.assertEqual(self.state.memory_records(),[])

    def test_identical_album_content_does_not_transfer_a_finding_across_works(self):
        from test_image_text_review import ImageMemoryTests
        other = ImageMemoryTests()
        other.setUp()
        self.addCleanup(other.doCleanups)
        target = vr.comic_targets(self.state,"a.png")[1]
        self.session.ask.side_effect=['{"lines":["いいよ"],"context":""}', "01|||いいよ|||好啊"]
        found = vr.review_balloon(self.session,self.state,target).rows[0]
        self.assertEqual(vr.fill_target(self.state,found,{})["id"],target.row["id"])
        self.assertEqual(target.row,vr.comic_targets(other.state,"a.png")[1].row)
        with self.assertRaisesRegex(ValueError, "任务"):
            vr.fill_target(other.state,found,{})

    def test_page_never_treats_output_order_as_coordinates(self):
        """One missing repeat, one new sound, one transposed pair. No line may acquire a guessed box."""
        self.session.ask.side_effect=[
            '{"lines":["すみません","ドン","いいよ","行きますか？"],"context":""}',
            "01|||すみません|||抱歉\n02|||ドン|||咚\n03|||いいよ|||好啊\n04|||行きますか？|||去吗？"]
        result=vr.review_page(self.session,self.state,"a.png")
        self.assertEqual(sum(r.ocr=="いいよ" for r in result.rows),2)
        self.assertTrue(any("重复待核" in r.notes for r in result.rows))
        self.assertEqual(sum("仅看图" in r.notes and r.vision=="ドン" for r in result.rows),1)
        self.assertTrue(all(not r.can_fill for r in result.rows))
        self.assertFalse(any(r.box for r in result.rows if not r.ocr))
        self.assertEqual(self.state.memory_records(),[])


    def test_old_crop_or_replaced_sidecar_cannot_be_used(self):
        """The OCR text can be unchanged while the coordinates or image were replaced."""
        target = vr.comic_targets(self.state, "a.png")[1]
        self.session.ask.side_effect=['{"lines":["いいよ"],"context":""}',"01|||いいよ|||好的"]
        suggestion = vr.review_balloon(self.session, self.state, target).rows[0]
        self.assertEqual(vr.fill_target(self.state, suggestion, {})["id"], target.row["id"])
        with self.assertRaisesRegex(ValueError, "草稿"):
            vr.fill_target(self.state, suggestion, {target.row["id"]:"我先改的"})
        sidecar = self.fixture.work / "ocr_sidecars/a_translations.txt"
        original = sidecar.read_text("utf8")
        sidecar.write_text(original.replace("-- 2 --", "-- 99 --"), "utf8")
        with self.assertRaisesRegex(ValueError, "文字框"):
            vr.fill_target(self.state, suggestion, {})
        with self.assertRaisesRegex(ValueError, "文字框"):
            vr.review_page(self.session, self.state, "a.png")
        sidecar.write_text(original, "utf8")
        self.state.edit(target.row["id"],"此处已定")
        with self.assertRaisesRegex(ValueError, "变化|保护"):
            vr.fill_target(self.state, suggestion, {})
        Image.new("RGB",(360,420),"red").save(self.state.pages["a.png"]["path"])
        with self.assertRaisesRegex(ValueError,"原图"):
            vr.review_balloon(self.session,self.state,target)
        self.assertEqual(self.session.ask.call_count, 2)


class TransferTests(unittest.TestCase):
    def test_already_equal_translation_is_an_explanation_not_a_pending_edit(self):
        from vision_window import _state
        same=vr.Finding("框 1","はい","はい",binding=dict(id="x",translation="是"),candidate="是")
        self.assertFalse(same.can_fill)
        self.assertIn("现译",_state(same))
        same.candidate="好的"
        self.assertTrue(same.can_fill)

    def test_table_and_locations_are_checked_beside_game_source(self):
        """An operator can edit any of the three inputs during a long local model request."""
        from test_rm_text_review import TextReviewTests
        import rm_text_review
        fixture=TextReviewTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state=rm_text_review.load(fixture.source,fixture.dest,fixture.work)
        target=state.rows()[0]
        finding=vr.Finding("正文",target["source"],target["source"],binding=target,candidate="不用了")
        with self.assertRaisesRegex(ValueError, "任务"):
            vr.fill_target(state,finding,{})
        finding.work_id=vr.work_id(state)
        self.assertEqual(vr.fill_target(state,finding,{})["id"],target["id"])
        for path in [state.translation_path,state.locations_path,state.source_data/"Map001.json",state.dest_data/"Map001.json"]:
            with self.subTest(path=path):
                original=path.read_bytes()
                path.write_bytes(b"{}")
                with self.assertRaises(ValueError):
                    vr.fill_target(state,finding,{})
                path.write_bytes(original)
        self.assertEqual(state.rows()[0]["translation"],"可以")

    def test_order_and_uncertain_ocr_prevent_false_game_bindings(self):
        """A correct model transcription cannot make reversed OCR positions or a guessed dialogue trustworthy."""
        view=dict(name="案内の人",dialogue="要进来吗？",choices=["はい","いいえ"],other=[])
        img=Image.new("RGB",(180,200))
        cases=GameTests().scene()
        hits=[dict(text=t,box=[10,y,80,y+20]) for t,y in zip(
            ["案内の人","要进来吗？","はい","いいえ"],[110,140,47,13])]
        for ocr in (hits, hits[:1]+hits[2:], [dict(h,confidence=.4) if i==1 else h for i,h in enumerate(hits)]):
            report=vr.game_report(img,ocr,view,cases)
            self.assertFalse(any(r.binding for r in report.rows))
        hits[2]["box"],hits[3]["box"]=hits[3]["box"],hits[2]["box"]
        self.assertEqual(sum(bool(r.binding) for r in vr.game_report(img,hits,view,cases).rows),3)


class HostTests(unittest.TestCase):
    def test_current_request_has_a_lease_but_a_cached_response_does_not_start_a_model(self):
        """Even cloud text jobs must use a local lease and release it after every request."""
        import io
        from unittest.mock import patch
        desc=json.dumps(dict(port=18140,model="look",profile="hash"))
        pipe=io.StringIO()
        with patch.dict("os.environ",{"HANHUA_REVIEW_VISION":desc}):
            session=vs.for_review({},lambda s: None, reader=io.StringIO("ready\nbusy\nchanged\nready\n"),writer=pipe)
        with patch.object(session,"_generate",return_value="好") as generate:
            self.assertEqual("好",session.ask("图一",b"img"))
            self.assertEqual("好",session.ask("图一",b"img"))
            with self.assertRaisesRegex(ValueError,"占用"):
                session.ask("图二",b"img")
            with self.assertRaisesRegex(ValueError,"更换|变化"):
                session.ask("图二",b"img")
            generate.side_effect=ValueError("服务中断")
            with self.assertRaisesRegex(ValueError,"服务中断"):
                session.ask("图二",b"img")
            self.assertEqual(generate.call_count,2)
        self.assertEqual([json.loads(row)["type"] for row in pipe.getvalue().splitlines()],
            ["prepare_vision","render_done","prepare_vision","prepare_vision","prepare_vision","render_done"])

    def test_unsupported_or_invalid_host_does_not_fallback(self):
        """Closed image support or a bad descriptor cannot silently switch to another workspace."""
        from unittest.mock import patch
        for value in ("off","bad",json.dumps(dict(port=0,model="x",profile="y"))):
            with patch.dict("os.environ",{"HANHUA_REVIEW_VISION":value}):
                with self.assertRaisesRegex(ValueError,"看图"):
                    vs.for_review({},lambda msg: None)

    def test_cancel_before_model_ready_sends_one_cancellation_then_waits_for_release(self):
        """A late response must never be reused as the next job's grant."""
        import io
        from unittest.mock import patch
        stream=io.StringIO()
        started,finish=threading.Event(),threading.Event()
        class Slow:
            def readline(inner):
                started.set()
                finish.wait(3)
                return "ready\n"
        desc=json.dumps(dict(port=18140,model="look",profile="hash"))
        with patch.dict("os.environ",{"HANHUA_REVIEW_VISION":desc}):
            session=vs.for_review({},lambda s:None, reader=Slow(),writer=stream)
        def work():
            try:
                session.ask("图一",b"img")
            except Exception as ex:
                caught.append(type(ex))
        caught=[]
        with patch.object(session,"_generate") as model:
            thread=threading.Thread(target=work,daemon=True)
            thread.start()
            self.assertTrue(started.wait(1))
            session.cancel()
            session.cancel()
            finish.set()
            thread.join(1)
            model.assert_not_called()
        self.assertEqual(caught,[vs.Cancelled])
        self.assertEqual([json.loads(s)["type"] for s in stream.getvalue().splitlines()],
                         ["prepare_vision","cancel_vision","render_done"])

    def test_older_client_accepts_only_its_own_running_vision_profile(self):
        from unittest.mock import patch
        import os
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{},clear=True):
            base=Path(root)
            (base/"runtime").mkdir()
            (base/"local-chat/data").mkdir(parents=True)
            os.environ["QWEN_LOCAL_CHAT_ROOT"]=str(base/"local-chat")
            os.environ["HANHUA_REVIEW_PREPARE"]="1"
            settings=base/"local-chat/data/settings.json"
            service=base/"runtime/model-service.json"
            data=dict(hanhua_pack_root=str(Path(vs.__file__).resolve().parents[1]),
                      chat_attachments={"allow_image":True},selected_text_profile_id="look")
            cfg=dict(port=18137,model_alias="test",bind_host="127.0.0.1",runtime_flags=["--mmproj","file"])
            settings.write_text(json.dumps(data),"utf8")
            service.write_text(json.dumps(cfg),"utf8")
            self.assertEqual(vs.for_review({},lambda msg:None).endpoint.port,18137)
            for change in [dict(runtime_flags=[]),dict(bind_host="1.2.3.4")]:
                service.write_text(json.dumps(dict(cfg,**change)),"utf8")
                with self.assertRaises(ValueError): vs.for_review({},lambda msg:None)
            service.write_text(json.dumps(cfg),"utf8")
            settings.write_text(json.dumps(dict(data,hanhua_pack_root=str(base))),"utf8")
            with self.assertRaises(ValueError): vs.for_review({},lambda msg:None)


class ScreenshotInputTests(unittest.TestCase):
    def test_local_text_is_read_only_before_vision_and_not_shared_with_final_result(self):
        import vision_ocr as vo
        from unittest.mock import patch
        session = vs.Session(vs.Endpoint(18137, "local", "vision"))
        preview = []
        def started(*args, **kwargs):
            self.assertEqual(len(preview), 1)
            self.assertEqual(preview[0].rows[0].ocr, "メニュー")
            self.assertEqual(preview[0].rows[0].box, [10, 8, 117, 50])
            self.assertFalse(preview[0].rows[0].can_fill)
            self.assertIsNone(preview[0].rows[0].binding)
            raise ValueError("看图未开启")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "sample.png"
            Image.new("RGB", (180, 120), "white").save(file)
            shot = vo.read_screenshot(file)
            hit = dict(text="メニュー", box=[10, 8, 117, 50])
            with patch.object(vo, "_detect", return_value=[hit]), patch.object(session, "ask", side_effect=started):
                result = vo.inspect_game(session, shot, None, preview=preview.append)
            self.assertIsNot(result, preview[0])
            self.assertEqual(result.partial, "仅 OCR")
            self.assertFalse(result.rows[0].can_fill)
            self.assertNotIn("看图未开启", "".join(preview[0].notices))

    def test_text_preview_does_not_offer_empty_or_changed_files(self):
        import vision_ocr as vo
        from unittest.mock import patch
        preview = []
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "empty.png"
            Image.new("RGB", (180, 120), "white").save(file)
            shot = vo.read_screenshot(file)
            session = vs.Session(vs.Endpoint(18137, "local", "vision"))
            with patch.object(vo, "_detect", return_value=[]), patch.object(session, "ask",
                      return_value='{"name":"","dialogue":"","choices":[],"other":[]}'):
                result = vo.inspect_game(session, shot, None, preview=preview.append)
            self.assertFalse(result.rows or preview)
            session.cache.clear()
            def changed(*args):
                Image.new("RGB", (180, 120), "black").save(file)
                return [dict(text="設定", box=[10, 8, 117, 50])]
            with patch.object(vo, "_detect", side_effect=changed), patch.object(session, "ask") as ask:
                with self.assertRaises(ValueError):
                    vo.inspect_game(session, shot, None, preview=preview.append)
                self.assertFalse(preview)
                ask.assert_not_called()

    def test_preview_uses_original_pixel_coordinates_and_caches_ocr_by_content(self):
        """Two selections of identical pixels only run OCR once. A new screenshot re-runs detection."""
        import vision_ocr as vo
        from unittest.mock import patch
        session=vs.Session(vs.Endpoint(18137,"local","vision"))
        with tempfile.TemporaryDirectory() as folder, patch.object(vo,"_detect",return_value=[dict(text="ひ",box=[1,2,5,10])]) as detect:
            file=Path(folder)/"a.png"
            image=Image.new("RGB",(192,110),"#fff")
            image.save(file)
            first=vo.read_screenshot(file)
            self.assertEqual(first.image.size,(192,110))
            hits=vo.ocr_for(session,first)
            image.save(file)
            self.assertEqual(vo.ocr_for(session,vo.read_screenshot(file)),hits)
            self.assertEqual(1,detect.call_count)
            image.putpixel((0,0),(0,0,1))
            image.save(file)
            self.assertRaisesRegex(ValueError,"变化", first.check_current)
            self.assertEqual(vo.ocr_for(session,vo.read_screenshot(file)),hits)
            self.assertEqual(2,detect.call_count)
            file.write_bytes(b"invalid")
            self.assertRaisesRegex(ValueError,"图片",vo.read_screenshot,file)

    def test_missing_detector_and_vision_provider_keep_independent_observations(self):
        """No model may be launched when disabled. Preserve existing position evidence for manual checks."""
        import vision_ocr as vo
        from unittest.mock import patch
        session=vs.Session(vs.Endpoint(18137,"local","vision"))
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/"b.png"
            Image.new("RGB",(120,80),"#eee").save(file)
            shot=vo.read_screenshot(file)
            with patch.object(vo,"_detect",side_effect=ValueError("OCR 未安装")),patch.object(session,"ask",
                    side_effect=['{"name":"","dialogue":"","choices":[],"other":["メニュー"]}',"01|||メニュー|||菜单"]):
                r=vo.inspect_game(session,shot,None)
                self.assertEqual(r.rows[0].candidate,"菜单")
                self.assertFalse(r.rows[0].can_fill)
                self.assertIn("OCR 未安装"," ".join(r.notices))
                self.assertEqual(r.partial, "仅看图")
            with patch.object(vo,"_detect",return_value=[dict(text="オフ",box=[1,1,70,50])]),patch.object(session,"ask",side_effect=ValueError("看图未开启")):
                r=vo.inspect_game(session,shot,None)
                self.assertEqual(r.rows[0].ocr,"オフ")
                self.assertFalse(r.rows[0].can_fill)
                self.assertIn("看图未开启"," ".join(r.notices))
                self.assertEqual(r.partial, "仅 OCR")


class ReviewPriorityTests(unittest.TestCase):
    def test_duplicate_or_missing_numbers_are_not_silently_assigned_new_box_ids(self):
        from test_image_text_review import ImageMemoryTests
        from memory_window import place
        from unittest.mock import Mock
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        fx.page("d","#fffbed",["はい","はい","はい"])
        path=fx.work/"ocr_sidecars/d_translations.txt"
        path.write_text(path.read_text("utf8").replace("-- 2 --","-- 3 --"),"utf8")
        (fx.work/"ocr_dump").mkdir()
        (fx.work/"ocr_dump/c_ocr.json").write_text(json.dumps([{"text":"ドン"},{"text":"ドン"}]),"utf8")
        fx.reopen()
        unnamed=vr.comic_targets(fx.state,"c.png")
        self.assertEqual([t.number for t in unnamed],[None,None])
        self.assertEqual([t.kind for t in unnamed],["无框号 · 记录 1","无框号 · 记录 2"])
        group=vr.comic_targets(fx.state,"d.png")
        self.assertEqual([t.number for t in group],[1,3,3])
        self.assertEqual([t.kind for t in group],["框 1","框 3 · 记录 2","框 3 · 记录 3"])
        self.assertNotEqual(place(group[1].row),place(group[2].row))
        session=Mock()
        session.ask.side_effect=['{"lines":["はい"],"context":""}',"01|||はい|||是"]
        report=vr.review_balloon(session,fx.state,group[1])
        self.assertFalse(report.rows[0].can_fill)
        self.assertIn("原框号重复",report.rows[0].notes)

    def test_page_loop_falls_back_to_supplemental_crops_but_never_binds_them(self):
        from test_image_text_review import ImageMemoryTests
        from unittest.mock import Mock
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        (fx.work/"bubble_recall.json").write_text(json.dumps({"c":{"regions":[
            dict(xyxy=[4,10,60,55],text="ドン"),dict(xyxy=[6,75,90,128],text="はい")]}}),"utf8")
        fx.reopen()
        session=Mock()
        session.ask.side_effect=[vs.PageInterrupted("连续重复"),'{"lines":["ドン"],"context":""}',"01|||ドン|||咚",
                                 '{"lines":["はい"],"context":""}', "01|||はい|||好"]
        before=fx.state.review_path.read_bytes()
        report=vr.review_page(session,fx.state,"c.png")
        self.assertEqual(report.partial,"整页待核")
        self.assertEqual([r.vision for r in report.rows],["ドン","はい"])
        self.assertTrue(all(r.candidate and not r.can_fill and not r.binding for r in report.rows))
        self.assertTrue(any("重复" in s for s in report.notices))
        self.assertTrue(session.ask.call_args_list[0].kwargs["sparse"])
        self.assertFalse(session.ask.call_args_list[1].kwargs.get("sparse",False))
        self.assertEqual(fx.state.review_path.read_bytes(),before)

    def test_no_projection_does_not_trigger_per_box_retries(self):
        from test_image_text_review import ImageMemoryTests
        from unittest.mock import Mock
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        session=Mock()
        session.ask.side_effect=ValueError("未启用看图")
        with self.assertRaisesRegex(ValueError,"未启用"):
            vr.review_page(session,fx.state,"a.png")
        self.assertEqual(session.ask.call_count,1)

    def test_absence_of_ocr_is_visible_even_when_numbered_translation_is_complete(self):
        from test_image_text_review import ImageMemoryTests
        from unittest.mock import Mock
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        session=Mock()
        session.ask.side_effect=['{"lines":["はい","もう一度"],"context":""}',"01|||はい|||是\n02|||もう一度|||再来一次"]
        report=vr.review_page(session,fx.state,"c.png")
        self.assertEqual(report.partial,"缺少原框")
        self.assertTrue(all(not r.can_fill for r in report.rows))
        self.assertFalse(any("0/0" in n for n in report.notices))
        lines=["わ"]*4+["本当ですか","わ"]
        session.ask.side_effect=[json.dumps({"lines":lines,"context":""}),
                                 "\n".join(f"{i:02}|||{s}|||好" for i,s in enumerate(lines,1))]
        later=vr.review_page(session,fx.state,"c.png")
        self.assertEqual(["连续重复待核" in r.notes for r in later.rows],[True]*4+[False,False])

    def test_retry_a_mismatched_line_once_without_reordering_or_promoting_unverified_output(self):
        from unittest.mock import Mock
        session=Mock()
        session.ask.side_effect=["01|||シドニー|||悉尼\n02|||忍者|||忍者",
                                 '{"id":"02","source":"ニンジャ","translation":"忍者"}']
        audit=vr.translate_lines(session,["シドニー","ニンジャ"],"work",game=True)
        self.assertTrue(audit.usable)
        self.assertEqual(audit.rechecked, ["02"])
        self.assertEqual([(l.number,l.source,l.target) for l in audit.rows],
                         [("01","シドニー","悉尼"),("02","ニンジャ","忍者")])
        self.assertNotIn("シドニー",session.ask.call_args_list[1].args[0])
        self.assertIn("02",session.ask.call_args_list[1].args[0])
        self.assertEqual(session.ask.call_args.kwargs["schema"]["required"],["id","source","translation"])
        session.ask.side_effect=["01|||コミ|||垃圾","01|||ゴミ|||垃圾"]
        self.assertTrue(vr.translate_lines(session,["ゴミ"],"panel").usable)
        self.assertNotIn("schema",session.ask.call_args.kwargs)
        session.ask.side_effect=["01|||が|||哦", "01|||え|||额"]
        audit=vr.translate_lines(session,["わ"],"work")
        self.assertFalse(audit.usable)
        self.assertEqual(audit.rechecked,[])
        self.assertIn("原文不符",audit.rows[0].issues)
        session.ask.side_effect=["02|||はい|||是\n01|||はい|||嗯"]
        self.assertFalse(vr.translate_lines(session,["はい","はい"],"work").complete)

    def test_game_retry_does_not_invent_or_fix_evidence(self):
        from unittest.mock import Mock
        for reply in ['{"id":"01","source":"ニンジャ","translation":"忍者"}',
                      '{"id":"02","source":"忍者","translation":"忍者"}',
                      '{"id":"02","source":"ニンジャ","translation":"忍者|||改"}',
                      '{"id":"02","source":"ニンジャ","translation":"忍者\\n伪造"}',
                      '{"id":"02","source":"ニンジャ","translation":null}',
                      '{"id":"01","id":"02","source":"ニンジャ","translation":"忍者"}',
                      '{"id":"02","source":"ニンジャ","translation":""}',
                      '{"id":"02","source":"ニンジャ","translation":"忍者","other":"乱入"}',
                      '[]','01|||ニンジャ|||忍者']:
            with self.subTest(reply=reply):
                session=Mock()
                session.ask.side_effect=["01|||シドニー|||悉尼\n02|||ニン ninja|||忍者",reply]
                audit=vr.translate_lines(session,["シドニー","ニンジャ"],"demo",game=True)
                self.assertFalse(audit.complete)
                self.assertEqual(audit.rechecked,[])
                self.assertFalse(audit.rows[1].target)
                self.assertEqual(session.ask.call_count,2)
                self.assertEqual(session.reject_last.call_count,2)
        session=Mock()
        session.ask.side_effect=["01|||ニンニン|||忍忍",'{"id":"01","source":"ニンジャ","translation":"ニンジャ"}']
        audit=vr.translate_lines(session,["ニンジャ"],"demo",game=True)
        self.assertTrue(audit.complete)
        self.assertFalse(audit.usable)
        self.assertIn("原文照抄",audit.rows[0].issues)

    def test_ambiguous_game_ids_never_trigger_retry(self):
        from unittest.mock import Mock
        for answer in ("02|||はい|||是","03|||はい|||是","01|||はい|||是\n01|||はい|||是",
                       "02|||はい|||是\n01|||はい|||是","01|||はい|||是\n02|||はい|||是\n03|||はい|||是",
                       "01|||わ|||啊\n02|||わ|||啊"):
            session=Mock()
            session.ask.return_value=answer
            self.assertFalse(vr.translate_lines(session,["はい","はい"],"demo",game=True).complete)
            session.ask.assert_called_once()

    def test_unlocated_json_and_extra_remain_visible_without_displacing_regular_ids(self):
        """The only source in an older job can be an OCR JSON array. Its id is not a coordinate."""
        from test_image_text_review import ImageMemoryTests
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        (fx.work/"ocr_dump").mkdir()
        (fx.work/"ocr_dump/c_ocr.json").write_text(json.dumps([{"id":18,"text":"バッ"},{"id":23,"text":"バッ"}]),"utf8")
        (fx.work/"bubble_recall.json").write_text(json.dumps({"c":{"regions":[
            dict(xyxy=[3,3,20,40],text="ドン",covered=False),dict(xyxy=[-3,19,8,55],text="かな",covered=False),
            dict(xyxy=[2,2,30,30],text="はい",covered=True)]}}),"utf8")
        fx.reopen()
        targets=vr.comic_targets(fx.state,"c.png")
        self.assertEqual([t.number for t in targets],[None,None,18,23])
        self.assertEqual(sum(bool(t.box) for t in targets),1)
        self.assertTrue(all(t.row is None for t in targets))
        self.assertFalse(any(r["file"]=="c.png" for r in fx.state.rows()))
        self.assertEqual(vr.review_priorities(targets),[0,None])

    def test_priority_skips_protected_and_normal_rows_and_checks_gaps_once(self):
        """An automatic pass is scoped to the active page, and never silently includes the chapter."""
        targets=[vr.Target("a.png",i,str(i),"あ",[1,1,20,30],{"locked":i==3},["短行"] if i in (2,3) else [])
                 for i in range(1,5)]
        self.assertEqual(vr.review_priorities(targets),[1])
        self.assertEqual(vr.review_priorities([]),[None])
        targets[2].box=None
        self.assertEqual(vr.review_priorities(targets),[1,None])

    def test_supplementary_detections_alone_do_not_replace_full_page_reading(self):
        extra = vr.Target("x.jpg",None,"补检 1","ドン",[10,20,60,80],None,["未确认补检框"])
        self.assertEqual(vr.review_priorities([extra]),[0,None])

    def test_repeated_vision_reads_do_not_count_as_full_ocr_coverage(self):
        """Four repeats might be genuine sounds or model loops. Keep all four and flag the disagreement."""
        from test_image_text_review import ImageMemoryTests
        from unittest.mock import Mock
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        session=Mock()
        session.ask.side_effect=['{"lines":["トン","トン","トン","トン"],"context":""}',
             "\n".join(f"{i:02d}|||トン|||咚" for i in range(1,5))]
        report=vr.review_page(session,fx.state,"a.png")
        self.assertEqual(sum(bool(r.vision) for r in report.rows),4)
        self.assertEqual(sum("连续重复待核" in r.notes for r in report.rows),4)
        self.assertTrue(any("连续重复" in n and "4" in n for n in report.notices))
        msg=" ".join(report.notices)
        self.assertIn("原框逐字相符 0/4",msg)
        self.assertIn("原文逐号相符 4/4",msg)
        self.assertIn("原框短行 0/2",msg)
        self.assertTrue(all(not r.can_fill for r in report.rows))

    def test_ocr_disagreement_does_not_hide_matched_original_or_unreliable_read(self):
        """A coordinate-bearing OCR item can hold several short lines even if the visual reply merges them."""
        from test_image_text_review import ImageMemoryTests
        from unittest.mock import Mock
        fx=ImageMemoryTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        fx.page("d","#ffffff",["はい\nいいえ","次へ"])
        fx.reopen()
        t=vr.comic_targets(fx.state,"d.png")[0]
        session=Mock()
        session.ask.side_effect=['{"lines":["はいいいえ"],"context":""}', "01|||はい|||是\n02|||いいえ|||否"]
        row=vr.review_balloon(session,fx.state,t).rows[0]
        self.assertEqual(row.candidate,"是\n否")
        self.assertEqual(row.audit.matched_short,2)
        self.assertIn("换行不同",row.notes)
        self.assertTrue(row.can_fill)


class InteractiveQueueTests(unittest.TestCase):
    def test_single_file_queue_pauses_between_requests_keeps_completed_work(self):
        """On stopping a paused batch, resume from the next item without touching the earlier result."""
        from vision_window import run_queue
        sess=vs.Session(vs.Endpoint(18285,"test","mocked"))
        run,done=[],[]
        first=threading.Event()
        def inspect(item):
            run.append(item)
            if item=="1":
                sess.pause()
                first.set()
            return "report "+item
        def emit(kind,key,value):
            if kind=="result":done.append((key,value))
        worker=threading.Thread(target=run_queue,args=(sess,["1","2","3"],inspect,emit),daemon=True)
        worker.start()
        self.assertTrue(first.wait(1))
        worker.join(.18)
        self.assertEqual(run,["1"])
        self.assertEqual(done,[("1","report 1")])
        sess.cancel()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(run,["1"])
        sess=vs.Session(sess.endpoint)
        run_queue(sess,["2","3"],inspect,emit)
        self.assertEqual(run,["1","2","3"])

    def test_reviewer_logs_progress_and_isolates_bad_image(self):
        """A corrupt screenshot must not stop the other screenshots or leave a misleading empty success."""
        from vision_window import run_queue
        sess=vs.Session(vs.Endpoint(18137,"local","mocked"))
        log=[]
        def inspect(key):
            if key==0: raise ValueError("图片损坏")
            return "ok"
        run_queue(sess,[0,1],inspect,lambda *args:log.append(args))
        self.assertIn(("error",0,"图片损坏"),log)
        self.assertIn(("result",1,"ok"),log)
        self.assertEqual(log[-1][0],"end")
        self.assertEqual(sum(x[0]=="start" for x in log),2)

    def test_draft_and_target_state_are_specific_to_the_selected_location(self):
        from vision_window import _state
        row=vr.Finding("框 3","はい","はい",binding={"id":"only","translation":"可以"},candidate="是")
        self.assertEqual(_state(row,{"other":"手写"}),"可填入")
        for suspect in (False,True):
            row.suspect=suspect
            self.assertEqual(_state(row,{"only":("未确认","备注")}),"已有草稿")
            self.assertEqual(_state(row,{"only":"改完一半"}),"已有草稿")
        self.assertEqual(_state(row,{}),"疑似漏译")
        row.notes.append("已保护")
        row.binding["locked"]=True
        self.assertEqual(_state(row,{"only":"手写"}),"已保护")

    def test_continue_totals_include_previous_results_and_exclude_pending_stale_findings(self):
        from unittest.mock import Mock
        from vision_window import VisionWindow
        view=object.__new__(VisionWindow)
        for attr in ("_buttons","_clock","progress","show","choices","session"):
            setattr(view,attr,Mock())
        view.items={k:k for k in ("one","two","three","four")}
        view.reports={k:vr.Report([vr.Finding("正文","かな","かな",suspect=True)]) for k in view.items}
        view.current,view.closing,view.game="one",False,True
        view.unity_root=view.switch_to=None
        view.session.hits=1
        view.failures={}
        view._loading(list(view.items))
        view.pending.remove("one")
        view.finish(True)
        self.assertIn("保留 1 项",view.phase)
        self.assertIn("剩余 3 项",view.phase)
        view._loading(view.pending,resume=True)
        self.assertEqual(view.index,2)
        view.progress.configure.assert_called_with(value=1,maximum=4)
        view.session.hits=2
        view.pending.remove("two")
        view.finish(True)
        self.assertIn("保留 2 项",view.phase)
        view._loading(view.pending,resume=True)
        view.session.hits=0
        view.pending.clear()
        view.reports.pop("three")
        view.failures["three"]="图片不完整"
        view.finish(False)
        for expected in ("已核对 3 项","未完成 1 项","疑似漏译 3 处","复用 3 步"):
            self.assertIn(expected,view.phase)
        view.show.assert_called_with("four")
        view._loading(["one"])
        view.pending.clear()
        view.finish(False)
        self.assertEqual(view.phase,"已核对 1 项")
        self.assertEqual(view.batch,["one"])

    def test_visible_state_includes_the_missing_id_and_translated_value(self):
        """If a source or target was lost, the operator must be able to see the exact missing line."""
        from vision_window import describe_finding
        finding=vr.Finding("框 17","行く\nドン","行く\nドン",
                           audit=vr.audit_lines(["行く","ドン"],"01|||行く|||去"))
        line=describe_finding(finding)
        for text in ("01","02","ドン","去","缺号"):
            self.assertIn(text,line)


class FocusViewportTests(unittest.TestCase):
    def test_focus_uses_space_to_show_context_around_wide_and_vertical_boxes(self):
        """A slim horizontal line must not hide every other part of the panel in a shallow strip."""
        from vision_window import focus_region
        for box in ([263,685,642,736],[2,84,27,296],[1124,699,1214,731]):
            with self.subTest(box=box):
                l,t,r,b=focus_region(box,(1280,850),(380,340))
                self.assertTrue(0<=l<=box[0]<box[2]<=r<=1280)
                self.assertTrue(0<=t<=box[1]<box[3]<=b<=850)
                self.assertLess(abs((r-l)/(b-t)-380/340),.04)
                self.assertLess((r-l)*(b-t),1280*850*.45)
        self.assertEqual(focus_region([0,0,100,120],(100,120),(480,440)),(0,0,100,120))
