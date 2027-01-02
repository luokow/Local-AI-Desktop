"""Private-window helper for the API context change; call from the chat API journey.

The caller supplies its existing private UIA client and loopback fixtures; never connect
this probe to an ordinary user workspace. No test has run merely by importing this file.
"""
import chat_api as api


def inspect_preview(client, expected_question, included, excluded):
    """Open the normal More menu, then inspect exactly the visible prepared context."""
    api.click(client, "MoreActionsButton")
    client.expose_chat_menu_item("ApiContextPreviewItem")
    api.wait(lambda: "ApiContextPreviewItem" in api.bounds(client), "missing_api_context_menu")
    api.click(client, "ApiContextPreviewItem")
    api.wait(lambda: "ApiContextQuestion" in api.bounds(client), "missing_api_context_dialog")
    api.require(client.req("value", "ApiContextQuestion")["value"] == expected_question, "wrong_question")
    seen = []
    index = 0
    while f"ApiContextRow{index}" in api.bounds(client):
        seen.append(client.req("value", f"ApiContextRow{index}")["value"])
        index += 1
    api.require(seen == included, "wrong_or_missing_prior_rows")
    api.require(all(secret not in "\n".join(seen) for secret in excluded), "private_context_exposed")
    return seen


def inspect_selected_reference(client, selected, forbidden):
    """After Send, inspect the selected excerpt before the caller accepts or cancels."""
    api.wait(lambda: "ApiSelectedExcerpt0" in api.bounds(client), "missing_excerpt_confirmation")
    actual = client.req("value", "ApiSelectedExcerpt0")["value"]
    api.require(actual == selected, "wrong_excerpt")
    api.require(all(value not in actual for value in forbidden), "unselected_text_shown")
    return actual


def inspect_boundary(client, present):
    """Check the composer before send; ordinary short chats must not gain a modal."""
    shown = "ApiContextBoundaryChip" in api.bounds(client)
    api.require(shown == present, "wrong_boundary_indicator")
    return shown


def inspect_selected_file(client, selected, forbidden):
    """After selecting and accepting file text, inspect confirmation before sending."""
    api.wait(lambda: "ApiSelectedFile" in api.bounds(client), "missing_file_confirmation")
    actual = client.req("value", "ApiSelectedFile")["value"]
    api.require(actual == selected, "wrong_file_excerpt")
    api.require(all(value not in actual for value in forbidden), "unselected_file_text_shown")
    return actual


def inspect_image_confirmation(client):
    """Check that the frozen picture is present in the explicit confirmation."""
    api.wait(lambda: "ApiSelectedImage" in api.bounds(client), "missing_image_confirmation")
    return client.info("ApiSelectedImage")


def inspect_previous_parameter_rows(client, expected):
    """Capture exactly what the old-parameter confirmation offers."""
    api.wait(lambda: "ApiPreviousParameterRow0" in api.bounds(client), "missing_parameter_confirmation")
    actual = []
    index = 0
    while f"ApiPreviousParameterRow{index}" in api.bounds(client):
        actual.append(client.req("value", f"ApiPreviousParameterRow{index}")["value"])
        index += 1
    api.require(actual == expected, "wrong_previous_parameter_rows")
    return actual


def inspect_limit_info(client, expected_terms, forbidden_terms):
    """Verify configured API values and the unset control without using local model limits."""
    api.click(client, "ChatInputInfoButton")
    api.wait(lambda: "ChatComposerMetaText" in api.bounds(client), "missing_limit_info")
    actual = client.req("value", "ChatComposerMetaText")["value"]
    api.require(all(term in actual for term in expected_terms), "api_limit_info_missing")
    api.require(all(term not in actual for term in forbidden_terms), "local_limit_shown_as_api")
    return actual

# Standalone trip through the shipping WinUI entry points. Nothing here redirects a normal client.
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading

from workspace_api_flow import arrange, dialog, opened, proof, run
from model_quick_switch import open_quick_menu

SELECTED = "小满在桥下收好红伞，转身去渡口。"
ROLE = "人物卡第二版，小满是摆渡人。"
SECRET = "旧结局不公开-7632"
OTHER = "未采用的试稿-1793"
QUESTION = "根据所选人物说明修改我圈出的结局。"
PLAIN = "今天的天色如何？"
SECOND = "桥边有什么？"
AFTER = "黄昏在哪里会面？"
BACK = "渡口在哪里？"
REPLIES = ["她把伞放在船尾。", "晴朗。", "一棵树。", "南门。", "桥下。"]


def illustrate_reply(c, data, owner, answer, log, out, *, selected_turn=None):
    """Use the current selection for an earlier turn, or select the latest reply."""
    if selected_turn is None:
        c.resize(1100, 820)
        end = c.req("scroll-transcript-bottom")
        api.require(end["offset"] >= end["maximum"] - 1, "reply_not_in_view")
        selected = c.req("select-rich-context", answer, answer)
        api.require(selected["selected"] == answer, "wrong_reply_selection")
    api.click(c, "SendSelectedTextToImage")
    api.wait(lambda: "ImagePrompt" in api.bounds(c) and c.req("value", "ImagePrompt")["value"] == answer, "art_prompt")
    book = data / "creative-studio.json"
    api.wait(lambda: book.is_file() and run.get(book).get("trips"), "unsaved_trip")
    images = run.get(data / "image-sessions.json")
    target = images["activeId"]
    trip, = [r for r in run.get(book)["trips"] if r["targetSession"] == target and r["destination"] == "Image"]
    source = trip["source"]
    api.require(source["session"] == owner and source["text"] == answer
                and source["passage"]["excerpt"] == answer and source.get("locator"), "wrong_passage")
    if selected_turn is not None:
        api.require(source["passage"].get("turnId") == selected_turn, "wrong_reply_turn")
    log["illustration"] = dict(owner=owner, target=target, trip=trip["id"], row=source["passage"]["row"],
                               excerpt=source["text"])
    c.shot(out / "art-draft.png")
    api.click(c, "ImageActions")
    api.wait(lambda: api.INPUT in api.bounds(c) and c.req("selected", "SessionPicker")["id"] == owner,
             "did_not_return_to_source")


@contextmanager
def inbox(*, meter=False):
    events, failures, calls = [], [], []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            site = self.path.strip("/").split("/")[0]
            api.require(site in ("A", "B") and
                self.headers.get_all("Authorization") == ["Bearer " + api.KEYS[site]], "credential_crossed")
            if self.command == "GET":
                api.require(self.path == f"/{site}/v1/models", "unexpected_directory")
                events.append(site + "-directory")
                return {"data":[{"id":"same", "context_length":48000,
                                 "input_modalities":["text","image"],"output_modalities":["text"]}]}
            api.require(self.path == f"/{site}/v1/chat/completions", "wrong_route")
            body = json.loads(api.read_body(self), object_pairs_hook=api.distinct_fields)
            api.require(body.get("model") == "same" and not body.get("stream") and api.only_options(body), "extra_fields")
            messages = body["messages"]
            n = len(calls)
            api.require(n < len(REPLIES) and site == "AAABA"[n], "resubmission_or_misroute")
            api.require(all(set(m) == {"role", "content"} and isinstance(m["content"], str) for m in messages), "invalid_text")
            all_text = "\n".join(m["content"] for m in messages)
            api.require(not any(value in all_text for value in (SECRET, OTHER, api.OLD_REPLY, api.RULE,
                        api.SIBLING, api.MEMORY_ID, *api.KEYS.values(), "isolated-context-")), "private_material_sent")
            if meter:
                # A visible but length-limited answer is still received and metered.
                # It cannot become automatic context for the next ordinary question.
                expected = QUESTION if n == 0 else SECOND
                api.require(n < 2 and messages == [{"role": "user", "content": expected}], "meter_retry_or_wrong_context")
                calls.append(dict(site=site, messages=len(messages), visible=n == 0))
                events.append(site + "-chat")
                answer = {"role": "assistant", "content": REPLIES[0] if n == 0 else ""}
                if n == 1:
                    answer["reasoning_content"] = "internal-only-6395"
                return {"choices": [{"message": answer, "finish_reason": "length"}],
                        "usage": {"prompt_tokens": 17, "completion_tokens": 8, "cost": .04}}
            if n == 0:
                api.require(len(messages) == 1 and messages[0]["role"] == "user"
                        and all(all_text.count(value) == 1 for value in (SELECTED, ROLE, QUESTION)), "bad_selection")
            else:
                expected = [[PLAIN], [PLAIN, REPLIES[1], SECOND], [AFTER], [BACK]][n-1]
                api.require(messages == [{"role":("user","assistant")[i%2],"content":text}
                           for i, text in enumerate(expected)], "old_context_leaked")
            calls.append(dict(site=site, messages=len(messages), selected=n == 0, history=(len(messages)-1)//2))
            events.append(site + "-chat")
            return {"choices":[{"message":{"role":"assistant","content":REPLIES[n]},"finish_reason":"stop"}],
                    "usage":{"prompt_tokens":10+n,"completion_tokens":2,"cost":0.001}}

        def do_GET(self):
            try:
                result, code = self.handle_request(), 200
            except Exception as error:
                failures.append(str(error) if isinstance(error, api.ProbeError) else type(error).__name__)
                result, code = {"error":{"code":"fixture_rejected"}}, 400
            body = json.dumps(result).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", events, calls, failures
        finally:
            server.shutdown()
            worker.join(timeout=4)


def verify(exe, out, language, *, meter=False):
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="isolated-context-") as temp, inbox(meter=meter) as (base, events, calls, failures):
        root = Path(temp)
        data = root / "local-chat/data"
        log = dict(language=language, passed=False, events=events, received=calls, failures=failures)
        def stage(name):
            log["stage"] = name
            run.put(out/"receipt.json", log)

        def prepare(home, packaged):
            arrange(home, packaged)
            (data/"ui-language.txt").write_text(language, encoding="utf-8")
            settings = run.get(data/"settings.json")
            settings.update(startup_page="chat", startup_model="none", use_memos=False, save_chat_logs=False,
                            stream_responses=False, max_output_tokens=8765, context_size=32000)
            run.put(data/"settings.json", settings)
            text = SECRET + "\n" + SELECTED + "\n" + OTHER
            file = root/"结局.txt"
            file.write_text(text, encoding="utf-8")
            reference = dict(sessionId="source", row=1, speaker="AI", title="人物说明", excerpt=ROLE, turnId="source-turn",
                             digest=hashlib.sha256(ROLE.encode()).hexdigest().upper(), purpose="raw")
            source = dict(id="source", title="人物说明", isDefaultTitle=False,
                history=[dict(role="user", content="角色", turnId="source-turn"), dict(role="assistant", content=ROLE, turnId="source-turn")],
                transcript=[dict(label="你", text="角色", turnId="source-turn"),dict(label="AI", text=ROLE, turnId="source-turn")])
            old = dict(id="A", title="渡口", isDefaultTitle=False, draftInput=QUESTION, draftAttachmentPaths=[str(file)],
                       memosSessionId=api.MEMORY_ID, draftReference=reference,
                       history=[dict(role="user", content=api.OLD_QUESTION),dict(role="assistant", content=api.OLD_REPLY)],
                       transcript=[dict(label="你", text=api.OLD_QUESTION),dict(label="AI", text=api.OLD_REPLY)])
            if meter:
                for k in ("draftInput", "draftAttachmentPaths", "draftReference"):
                    old.pop(k)
            run.put(data/"sessions.json", dict(version=1, activeId="A", sessions=[old,source,
                dict(id="unused", title="渡口", isDefaultTitle=False, draftInput=api.SIBLING)]))

        def value(key):
            return c.req("value", key)["value"]
        def see(key):
            api.wait(lambda: key in api.bounds(c), "missing_" + key)
        def connect(site):
            stage("configure-" + site)
            api.click(c,"SettingsButton")
            api.click(c,"ChatApiOpen")
            see("ChatApiAddress")
            if site == "B":
                api.click(c,"ChatApiNewService")
            c.select("ChatApiPresetBox", "1")
            c.set_value("ChatApiName", "Same")
            c.set_value("ChatApiAddress", base + "/" + site + "/v1")
            c.set_value("ChatApiModel", "same")
            c.select("ChatApiStream", "2")
            api.require(c.req("fixture-chat-api-key","ChatApiKey",site), "synthetic_key")
            api.click(c,"ChatApiFetchButton")
            c.expand("ChatApiEvidence")
            api.wait(lambda: "context_length" in value("ChatApiFacts"), "not_listed")
            api.done(c,"ChatApiApply")
            api.wait(lambda: "API" in c.info("SendButton")["accessibleName"], "not_selected")
        def select_excerpt(action):
            stage("choose-" + action)
            api.require(value(api.INPUT) == QUESTION, "draft_lost")
            api.click(c,"SendButton")
            see("ApiFileSelection")
            api.require(not c.req("dialog-primary-enabled")["enabled"], "automatic_selection")
            api.require(c.req("select-range","ApiFileSelection", SELECTED)["selected"] == SELECTED, "file_selection")
            dialog(c)
            inspect_selected_file(c, SELECTED,[SECRET,OTHER])
            inspect_selected_reference(c, ROLE,[SECRET,OTHER])
            api.require(value("ApiSelectedQuestion") == QUESTION, "confirmation_missing_prompt")
            api.require("48" in value("ApiSelectedBudget") and "8765" not in value("ApiSelectedBudget"), "wrong_limit")
            if action == "cancel":
                proof(c,out,"review")
            dialog(c,action)
        def answered(index):
            def finished():
                row = api.chat(api.sessions(root),"A")
                return len(row["history"]) == 4 + 2*index and row["history"][-1]["content"] == REPLIES[index]
            api.wait(finished, "answer_" + str(index), 14)
            api.require(len(calls) == index + 1 and not failures, "send_receipt")
        def send(text,index):
            stage("plain-" + str(index))
            api.wait(lambda:c.info("SendButton")["enabled"] or value(api.INPUT) == "", "busy")
            c.set_value(api.INPUT,text)
            api.click(c,"SendButton")
            answered(index)
        def usage(count):
            stage("usage-" + str(count))
            open_quick_menu(c,"WorkspaceApiUsage")
            api.click(c,"WorkspaceApiUsage")
            see("ApiUsageTotal")
            summary = value("ApiUsageTotal")
            api.require(summary.startswith(("尝试 " + str(count) + " 次","Attempts " + str(count) + " ")), "wrong_total")
            labels = value("ApiUsageByModel")
            api.require("same" in labels and ("0.08" if meter else "0.00") in labels, "cost_missing")
            if meter:
                api.require("34" in labels and "16" in labels, "partial_tokens_lost")
                api.require(("结果未知 1" if language == "zh-CN" else "unknown 1") in summary, "failure_billed_as_success")
                detail = value("ApiUsageRequests")
                api.require(detail.count("0.04") == 2, "missing_receipt_detail")
                log["amounts"] = labels
                log["detail"] = detail
            log["usage" + str(count)] = summary
            proof(c,out,log["stage"] + ("-open" if meter and "amountsVerified" not in log else ""))
            if meter:
                log["amountsVerified"] = True
            dialog(c,"cancel")
        try:
            stage("start")
            if meter:
                with opened(exe, root, out, True, prepare) as c:
                    connect("A")
                    send(QUESTION, 0)
                    stage("reasoning-only")
                    c.set_value(api.INPUT, SECOND)
                    api.click(c, "SendButton")
                    notice = "没有返回可显示的正文" if language == "zh-CN" else "no visible text"
                    api.wait(lambda: c.req("contains", notice)["contains"], "no_missing_answer_message", 12)
                    api.wait(lambda: "API" in c.info("SendButton")["accessibleName"], "busy_after_refusal")
                    c.shot(out / "empty-answer.png")
                    api.require(len(calls) == 2 and not failures, "wrong_call_count")
                    usage(2)
                stage("reopen-meter")
                with opened(exe, root, out, False) as c:
                    usage(2)
                    rows = [run.get(f) for f in (data / "api-usage").glob("*.json")]
                    api.require(len(rows) == 2 and sum(r["Received"] for r in rows) == 1
                                and all(r["PromptTokens"] == 17 and r["CompletionTokens"] == 8
                                        and r["ProviderCost"] == .04 for r in rows), "bad_receipt_after_reopen")
                    api.require(events == ["A-directory", "A-chat", "A-chat"] and not failures, "unexpected_post")
                    history = api.chat(api.sessions(root), "A")["history"]
                    api.require(len(history) == 4 and history[-1]["content"] == REPLIES[0], "empty_answer_in_history")
                    api.require(history[-1].get("apiInterrupted") is True, "limited_answer_marked_complete")
                    api.require("internal-only-6395" not in json.dumps([rows, api.sessions(root)]), "reasoning_saved")
                    log.update(passed=True, stage="complete", delivered=1, unknown=1, inputTokens=34, outputTokens=16)
                return
            with opened(exe, root, out, True, prepare) as c:
                connect("A")
                inspect_limit_info(c, ["48", "未知" if language == "zh-CN" else "unknown"], ["8765","8,765","32,000"])
                c.req("close-flyout","ChatInputInfoButton")
                c.resize(600,780)
                select_excerpt("cancel")
                api.require(events == ["A-directory"] and not calls and not failures, "cancel_sent")
                select_excerpt("primary")
                answered(0)
                api.wait(lambda:"ApiContextBoundaryChip" in api.bounds(c),"missing_material_boundary")
                stage("illustrate-reply")
                illustrate_reply(c, data, "A", REPLIES[0], log, out)
                api.require(len(calls) == 1 and not failures, "extra_submission_from_art_draft")
                c.resize(600, 780)
                send(PLAIN,1)
                c.set_value(api.INPUT,SECOND)
                stage("preview-history")
                inspect_preview(c,SECOND,[PLAIN,REPLIES[1]],[ROLE,SELECTED,SECRET])
                dialog(c,"primary")
                send(SECOND,2)
                usage(3)
                c.resize(1080,820)
                connect("B")
                send(AFTER,3)
            stage("reopen")
            with opened(exe,root,out,False) as c:
                target = log["illustration"]["target"]
                draft, = [r for r in run.get(data / "image-sessions.json")["sessions"] if r["id"] == target]
                api.require(draft.get("draft") == REPLIES[0] and draft["state"] == "Draft", "reopened_art_draft")
                open_quick_menu(c,"QuickChatApi_0_0")
                api.click(c,"QuickChatApi_0_0")
                send(BACK,4)
                usage(5)
            api.require(events == ["A-directory","A-chat","A-chat","A-chat","B-directory","B-chat","A-chat"]
                and not failures, "extra_request")
            files = list((data/"api-usage").glob("*.json"))
            rows = [run.get(p) for p in files]
            api.require(len(rows) == 5 and sum(r["PromptTokens"] for r in rows) == 60
                and sum(r["CompletionTokens"] for r in rows) == 10 and all(r["Received"] == 1 for r in rows), "meter")
            api.require(all(not any(word in json.dumps(r,ensure_ascii=False) for word in
                (SELECTED,SECRET,ROLE,OTHER,api.SIBLING,*api.KEYS.values())) for r in rows), "receipt_contains_content")
            api.require(api.chat(api.sessions(root),"unused")["draftInput"] == api.SIBLING, "sibling_changed")
            log.update(passed=True, stage="complete", noImplicitHistory=True, userChoiceOnly=True, inputTokens=60, outputTokens=10)
        finally:
            run.put(out/"receipt.json",log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--language",choices=["zh-CN","en-US","all"],default="all")
    parser.add_argument("--meter", action="store_true")
    args=parser.parse_args()
    for lang in (("zh-CN","en-US") if args.language == "all" else (args.language,)):
        verify(args.exe.resolve(),args.out/lang,lang,meter=args.meter)
