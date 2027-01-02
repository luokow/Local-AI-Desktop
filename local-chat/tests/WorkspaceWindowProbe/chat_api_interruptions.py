"""Run the real chat queue and interrupted history on a private desktop with two loopback routes."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading

import chat_api as api
from chat_api_catalog import in_transcript
from chat_api_context_probe import inspect_preview, inspect_selected_reference
from model_quick_switch import open_quick_menu
from workspace_api_flow import arrange, dialog, opened, proof, run


QUESTION = "核对当前稿的结尾"
CARD = "船长明持有黄铜钥匙-318"
LEFT, RIGHT = "未选开头-160。", "未选后记-803。"
ORIGINAL, FIRST, SECOND = "甲原件-511", "甲手改-512", "乙另选-613"
LATER = "后来输入的独立草稿-801"
RAW_EDIT, FOOTER = "  另拟一句-702  ", "编辑时的独立输入-703"
PROJECT = "仅本地章卡-421"
HOLD = "排队占位-431"
SHORT, HALF, TAIL = "江边有什么", "桥边有一艘", "小船"
NEXT, FULL = "天色如何", "天气晴朗"
BROKEN, FRAGMENT, REST = "船是什么颜色", "船身", "是蓝色的。"
CONTINUE = "请从上次中断处继续写，不要重复已经输出的内容。"


def fixture_sessions(case):
    def digest(text):
        return sha256(text.encode()).hexdigest().upper()

    source = dict(id="source", title="同一部作品", isDefaultTitle=False, history=[], transcript=[])
    def reference(name, text):
        for role, label, value in [("user", "你", name), ("assistant", "AI", text)]:
            source["history"].append(dict(role=role, content=value, turnId=name))
            source["transcript"].append(dict(label=label, text=value, turnId=name))
        return dict(sessionId="source", title=source["title"], turnId=name, speaker="AI", purpose="raw",
                    row=len(source["transcript"])-1, excerpt=text, digest=digest(text))

    def owner(key):
        return dict(id=key, title="同一部作品", isDefaultTitle=False,
                    history=[dict(role="user", content=api.OLD_QUESTION, turnId=key),
                             dict(role="assistant", content=api.OLD_REPLY, turnId=key)],
                    transcript=[dict(label="你", text=api.OLD_QUESTION, turnId=key),
                                dict(label="AI", text=api.OLD_REPLY, turnId=key)])

    main = owner("A")
    main["systemInstruction"] = PROJECT
    sessions = [main, dict(id="other", title="同一部作品", isDefaultTitle=False, draftInput=api.SIBLING)]
    if case == "selection":
        edited = LEFT + FIRST + RIGHT
        other = LEFT + SECOND + RIGHT
        main.update(draftInput=QUESTION, draftReference=reference("card", CARD), manuscript=dict(
            parts=[dict(id="ending-a", text=edited, source=reference("original", LEFT + ORIGINAL + RIGHT)),
                   dict(id="ending-b", text=other, source=reference("other-ending", other))],
            undo=[dict(kind="edit", part="ending-a", index=0, hash=digest(edited),
                       change=dict(Start=len(LEFT), Before=FIRST, After=ORIGINAL))]))
        sessions.extend([source, owner("hold")])
    return dict(version=1, activeId="A", sessions=sessions)


def expected_calls(case):
    if case == "selection":
        return [("A", [HOLD], "hold"), ("A", [FIRST, CARD], "fail"),
                ("B", [SECOND, CARD], "selected"), ("B", [NEXT], "full"),
                ("B", [RAW_EDIT.strip()], "edit-fail")]
    return [("A", [SHORT], "half"), ("A", [NEXT], "full"), ("A", [BROKEN], "eof"),
            ("A", [BROKEN, FRAGMENT, CONTINUE], "resume")]


def check_request(request, step, body):
    site, wanted, kind = step
    api.require(request.path == "/" + site + "/v1/chat/completions", "wrong_destination")
    api.require(request.headers.get_all("Authorization") == ["Bearer " + api.KEYS[site]], "wrong_credential")
    for name, value in request.headers.items():
        if name.lower() != "authorization":
            api.require(name.lower() not in ("cookie", "api-key", "x-api-key", "proxy-authorization")
                        and not any(key in value for key in api.KEYS.values()), "extra_credential")
    msg = json.loads(body, object_pairs_hook=api.distinct_fields)
    api.require(msg["model"] == "same" and msg["stream"] is True and api.only_options(msg), "request_options")
    texts = []
    for i, row in enumerate(msg["messages"]):
        api.require(row == dict(role=("user", "assistant")[i % 2], content=row["content"])
                    and isinstance(row["content"], str), "extra_message_field")
        texts.append(row["content"])
    forbidden = (LEFT, RIGHT, ORIGINAL, PROJECT, LATER, FOOTER, api.SIBLING, api.OLD_QUESTION, api.OLD_REPLY, *api.KEYS.values())
    api.require(not any(value in "\n".join(texts) for value in forbidden), "unselected_text")
    if kind in ("fail", "selected"):
        api.require(len(texts) == 1 and all(texts[0].count(value) == 1 for value in wanted + [QUESTION])
                    and (SECOND if kind == "fail" else FIRST) not in texts[0], "duplicate_or_stale_material")
    else:
        api.require(texts == wanted, "wrong_history")
    return dict(site=site, authMatched=True, messages=texts, response=kind)


@contextmanager
def receiver(case, log):
    steps = expected_calls(case)
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            log["failures"].append("unexpected_get")
            self.send_error(405)

        def do_POST(self):
            try:
                # Read a bounded request even on a negative control, so the peer can
                # receive the rejection before Windows closes this connection.
                body = api.read_body(self)
                api.require(len(log["received"]) < len(steps), "extra_post")
                item = check_request(self, steps[len(log["received"])], body)
                log["received"].append(item)
            except Exception as error:
                log["failures"].append(str(error) if isinstance(error, api.ProbeError) else type(error).__name__)
                self.send_error(400)
                return
            kind = item["response"]
            if kind in ("hold", "half", "eof"):
                chunks = {"hold": ["占位正在回复"], "half": [HALF, TAIL], "eof": [FRAGMENT]}[kind]
                data = "".join("data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n"
                               for text in chunks).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                if kind == "eof":
                    self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                self.wfile.flush()
                if kind != "eof" and not release.wait(120):
                    log["failures"].append("stream_not_stopped")
                return
            answer = {"fail": None, "edit-fail": None, "selected": "仅核对乙", "full": FULL, "resume": REST}[kind]
            body = json.dumps({} if answer is None else {"choices": [
                {"message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", release
        finally:
            release.set()
            server.shutdown()
            worker.join(timeout=4)


def verify(exe, out, case, language):
    out.mkdir(parents=True, exist_ok=False)
    log = dict(passed=False, language=language, case=case, received=[], failures=[])
    with tempfile.TemporaryDirectory(prefix="private-chat-interruptions-") as temp, receiver(case, log) as (base, release):
        root = Path(temp)
        data = root / "local-chat/data"
        calls = log["received"]
        marker = "Stopped (partial)" if language == "en-US" else "生成已停止（未完成）"
        queued = "Cancel queue" if language == "en-US" else "取消排队"
        stopping = "Stop generating" if language == "en-US" else "停止生成"

        def stage(name):
            log["stage"] = name
            run.put(out / "receipt.json", log)

        def prepare(home, packaged):
            arrange(home, packaged)
            (data / "ui-language.txt").write_text(language, encoding="utf-8")
            settings = run.get(data / "settings.json")
            settings.update(startup_page="chat", startup_model="none", use_memos=False, save_chat_logs=False,
                            stream_responses=True, max_history_rounds=6, parallel_slots=1, request_timeout_seconds=180)
            run.put(data / "settings.json", settings)
            run.put(data / "sessions.json", fixture_sessions(case))

        def see(key):
            api.wait(lambda: key in api.bounds(c), "missing_" + key)

        def value(key=api.INPUT):
            return c.req("value", key)["value"]

        def contains(text):
            return c.req("contains", text)["contains"]

        def saved(key="A"):
            return api.chat(api.sessions(root), key)

        def idle():
            api.wait(lambda: "API" in c.info("SendButton")["accessibleName"], "api_not_idle")

        def configure(site):
            stage("configure-" + site)
            api.click(c, "SettingsButton")
            api.click(c, "ChatApiOpen")
            see("ChatApiAddress")
            if site == "B":
                api.click(c, "ChatApiNewService")
            c.select("ChatApiPresetBox", "1")
            c.set_value("ChatApiName", "Private " + site)
            address = base + "/" + site + "/v1"
            c.set_value("ChatApiAddress", address)
            c.set_value("ChatApiModel", "same")
            c.select("ChatApiStream", "1")
            api.require(value("ChatApiAddress") == address, "not_loopback")
            api.require(c.req("fixture-chat-api-key", "ChatApiKey", site), "synthetic_key")
            api.done(c, "ChatApiApply")
            idle()

        def select_chat(key):
            c.select("SessionPicker", key)
            api.wait(lambda: c.req("selected", "SessionPicker")["id"] == key, "wrong_chat")

        def send(text):
            idle()
            api.enter(c, api.INPUT, text)
            api.click(c, "SendButton")

        def answered(count, answer):
            api.wait(lambda: saved()["history"][-1]["content"] == answer, "reply_" + str(count), 15)
            idle()
            api.require(len(calls) == count and not log["failures"], "wrong_request_count")

        def pick(text, action):
            idle()
            api.require(value() == QUESTION, "original_input_lost")
            api.click(c, "SendButton")
            see("ApiManuscriptSelection")
            if text == SECOND:
                c.select("ApiManuscriptPart", "ending-b")
            api.require(not c.req("dialog-primary-enabled")["enabled"], "implicit_selection")
            api.require(c.req("select-range", "ApiManuscriptSelection", text)["selected"] == text, "wrong_range")
            dialog(c)
            inspect_selected_reference(c, text, [LEFT, RIGHT, ORIGINAL, SECOND if text == FIRST else FIRST])
            see("ApiSelectedExcerpt1")
            api.require(value("ApiSelectedQuestion") == QUESTION and value("ApiSelectedExcerpt1") == CARD
                        and "ApiSelectedExcerpt2" not in api.bounds(c), "wrong_review")
            if action == "cancel" or text == SECOND:
                proof(c, out, "review-" + ("b" if text == SECOND else "a"))
            dialog(c, action)

        def restored():
            api.wait(lambda: value() == QUESTION and saved().get("draftInput") == QUESTION, "draft_missing")
            ref = saved().get("draftReference") or {}
            api.require(ref.get("excerpt") == CARD and not ref.get("additional")
                        and not ref.get("retained") and len(saved()["history"]) == 2, "stale_draft_reference")

        def selection_queue():
            stage("cancel-review")
            pick(FIRST, "cancel")
            restored()
            api.require(not calls, "sent_after_cancel")
            stage("hold")
            select_chat("hold")
            open_quick_menu(c, "QuickChatApi_0_0")
            api.click(c, "QuickChatApi_0_0")
            send(HOLD)
            api.wait(lambda: contains("占位正在回复"), "holder_not_started", 15)
            select_chat("A")
            for newer in (False, True):
                stage("cancel-with-newer" if newer else "cancel-empty")
                pick(FIRST, "primary")
                api.wait(lambda: c.info("SendButton")["accessibleName"] == queued and not value(), "not_queued")
                if newer:
                    api.enter(c, api.INPUT, LATER)
                api.click(c, "SendButton")
                idle()
                if newer:
                    api.require(value() == LATER, "overwrote_later_input")
                    pending = saved()["pendingRecoveries"][-1]
                    api.require(pending["input"] == QUESTION and pending["reference"]["excerpt"] == CARD
                                and not pending["reference"].get("additional"), "pending_contains_selection")
                    api.click(c, "RestoreSavedChatSubmissionInlineButton")
                    api.wait(lambda: saved()["pendingRecoveries"][-1]["input"] == LATER, "later_draft_missing")
                restored()
                api.require(len(calls) == 1 and not log["failures"], "cancelled_but_received")
            c.shot(out / "queue-restored.png")
            select_chat("hold")
            api.wait(lambda: c.info("SendButton")["accessibleName"] == stopping, "holder_already_finished")
            api.click(c, "SendButton")
            idle()
            release.set()
            select_chat("A")
            restored()
            log["notSent"] = dict(reviewCancelled=1, queueWithdrawn=2)

        def selection_retry():
            stage("reopen-original")
            restored()
            stage("failed-A")
            pick(FIRST, "primary")
            api.wait(lambda: len(calls) == 2, "failed_send_not_seen", 14)
            idle()
            restored()
            previous = saved()["apiScopeId"]
            configure("B")
            api.require(saved()["apiScopeId"] != previous, "did_not_switch")
            stage("reselect-B")
            pick(SECOND, "primary")
            answered(3, "仅核对乙")
            stage("ordinary-after-material")
            send(NEXT)
            answered(4, FULL)
            row = saved()
            book = row["manuscript"]
            api.require([part["text"] for part in book["parts"]] == [LEFT + FIRST + RIGHT, LEFT + SECOND + RIGHT]
                        and book["parts"][0]["source"]["excerpt"] == LEFT + ORIGINAL + RIGHT and book["undo"]
                        and row["pendingRecoveries"][-1]["input"] == LATER and not row.get("draftReference"),
                        "source_or_edit_changed")
            stage("edit-before-switch")
            turn = row["history"][-2]["turnId"]
            c.req("edit-question", turn)
            see("EditUserMessageInput")
            c.set_value("EditUserMessageInput", RAW_EDIT)
            api.require(value("EditUserMessageInput") == RAW_EDIT, "raw_edit_not_applied")
            open_quick_menu(c, "QuickChatApi_0_0")
            api.click(c, "QuickChatApi_0_0")
            api.wait(lambda: saved()["apiScopeId"] == previous, "did_not_return_to_A")
            api.click(c, "RegenerateUserMessageButton")
            warning = "此问题来自其他连接" if language == "zh-CN" else "This message belongs to another connection"
            api.wait(lambda: contains(warning), "edit_not_refused")
            see("EditUserMessageInput")
            refused = saved()
            draft = refused.get("questionDraft") or {}
            api.require(len(calls) == 4 and not log["failures"] and not value() and not refused.get("draftInput")
                        and value("EditUserMessageInput") == RAW_EDIT and draft.get("turnId") == turn
                        and draft.get("prompt") == RAW_EDIT and refused["history"] == row["history"]
                        and refused["pendingRecoveries"] == row["pendingRecoveries"], "edit_moved_to_other_connection")
            open_quick_menu(c, "QuickChatApi_1_0")
            api.click(c, "QuickChatApi_1_0")
            api.wait(lambda: saved()["apiScopeId"] == row["apiScopeId"], "did_not_return_to_B")
            stage("failed-edit-independent-footer")
            api.enter(c, api.INPUT, FOOTER)
            api.click(c, "RegenerateUserMessageButton")
            api.wait(lambda: len(calls) == 5, "edited_send_not_seen", 14)
            idle()
            restored_row = saved()
            pending = restored_row["pendingRecoveries"]
            api.require(value() == FOOTER and restored_row["draftInput"] == FOOTER
                        and restored_row["history"] == row["history"] and pending[-1]["input"] == RAW_EDIT
                        and not pending[-1].get("reference") and pending[-2]["input"] == LATER,
                        "failed_edit_changed_original_or_footer")
            c.shot(out / "failed-edit.png")

        def check_half():
            idle()
            see("ContinueButton")
            api.wait(lambda: contains(marker) and contains(HALF + TAIL), "stopped_reply_not_visible")
            row = saved()
            api.require(row["lastFinishReason"] == "cancelled" and row["history"][-1].get("apiInterrupted") is True
                        and row["history"][-1]["content"] == HALF + TAIL
                        and row["transcript"][-1]["text"] == HALF + TAIL, "incomplete_state_not_saved")

        def check_reading_position(answer):
            # Check the actual answer before any scroll. The session title or
            # an off-screen row can satisfy a text-only existence check.
            def visible():
                viewport = c.req("rects")["bounds"].get("TranscriptList")
                text = c.req("text-bounds", "", answer)
                log.setdefault("reading", {})[log["stage"]] = dict(viewport=viewport, text=text)
                return in_transcript(text, viewport)
            try:
                api.wait(visible, "new_api_answer_out_of_view")
            finally:
                run.put(out / "receipt.json", log)

        def stop_partial():
            stage("stop-half")
            send(SHORT)
            api.wait(lambda: contains(HALF) and c.info("SendButton")["accessibleName"] == stopping, "no_stream", 15)
            check_reading_position(HALF)
            c.shot(out / "receiving.png")
            api.click(c, "SendButton")
            check_half()
            release.set()
            c.shot(out / "stopped.png")

        def check_history():
            stage("reopen-half")
            check_half()
            c.shot(out / "reopened.png")
            api.enter(c, api.INPUT, NEXT)
            inspect_preview(c, NEXT, [], [HALF, SHORT, api.OLD_REPLY])
            proof(c, out, "next-question")
            dialog(c)
            stage("ordinary-after-stop")
            api.click(c, "SendButton")
            answered(2, FULL)
            check_reading_position(FULL)
            api.require(saved()["history"][-3]["apiInterrupted"], "later_answer_cleared_flag")
            stage("broken-stream-with-skipped-history")
            api.enter(c, api.INPUT, BROKEN)
            inspect_preview(c, BROKEN, [NEXT, FULL], [SHORT, HALF, api.OLD_REPLY])
            dialog(c, "secondary")
            see("AnswerEvidenceSkipChip")
            api.click(c, "SendButton")
            answered(3, FRAGMENT)
            check_reading_position(FRAGMENT)
            api.require(saved()["history"][-1]["apiInterrupted"] and saved()["lastFinishReason"] == "interrupted"
                        and value() == BROKEN, "transport_recovery")
            previous = saved()["history"][-1]["turnId"]
            c.shot(out / "disconnected.png")
            stage("explicit-continue")
            api.click(c, "ContinueButton")
            answered(4, FRAGMENT + REST)
            history = saved()["history"]
            api.require(history[-1]["turnId"] == previous and not history[-1].get("apiInterrupted")
                        and history[-5]["apiInterrupted"] and value() == BROKEN,
                        "wrong_continuation_or_composer")
            c.shot(out / "continued.png")

        try:
            stage("launch")
            with opened(exe, root, out, True, prepare) as c:
                configure("A")
                (selection_queue if case == "selection" else stop_partial)()
            stage("reopen")
            with opened(exe, root, out, False) as c:
                api.wait(lambda: c.req("selected", "SessionPicker")["id"] == "A", "wrong_reopened_chat")
                (selection_retry if case == "selection" else check_history)()
            api.require(len(calls) == len(expected_calls(case)) and not log["failures"], "unexpected_requests")
            api.require(saved("other")["draftInput"] == api.SIBLING, "changed_sibling")
            rows = [run.get(p) for p in (data / "api-usage").glob("*.json")]
            unknown = 3 if case == "selection" else 2
            api.require(len(rows) == len(calls) and sum(r["Unknown"] for r in rows) == unknown
                        and sum(r["Received"] for r in rows) == 2, "incomplete_counted_as_success")
            api.require(not any(key in json.dumps([rows, api.sessions(root), calls]) for key in api.KEYS.values()),
                        "credential_in_receipts")
            log.update(passed=True, stage="complete", completeReplies=2, unknown=unknown)
        finally:
            run.put(out / "receipt.json", log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--language", choices=["zh-CN", "en-US", "all"], default="all")
    parser.add_argument("--case", choices=["selection", "stream", "all"], default="all")
    args = parser.parse_args()
    for lang in (("zh-CN", "en-US") if args.language == "all" else (args.language,)):
        for name in (("selection", "stream") if args.case == "all" else (args.case,)):
            verify(args.exe.resolve(), args.out / lang / name, name, lang)
