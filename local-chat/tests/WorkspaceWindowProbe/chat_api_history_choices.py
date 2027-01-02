"""Privacy regression through real composer, edit, preview and parameter review entry points."""
import argparse
import hashlib
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading

import chat_api as api
from chat_api_context_probe import inspect_preview, inspect_previous_parameter_rows, inspect_selected_reference
from model_quick_switch import open_quick_menu
from workspace_api_flow import arrange, dialog, opened, proof, run


@contextmanager
def received():
    log = {"passed": False, "received": [], "failures": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            try:
                api.require(self.path == "/A/v1/chat/completions", "misroute")
                api.require(self.headers.get_all("Authorization") == ["Bearer " + api.KEYS["A"]], "credential")
                payload = json.loads(api.read_body(self), object_pairs_hook=api.distinct_fields)
                api.require(payload["model"] == "same" and api.only_options(payload)
                            and not payload.get("stream"), "unexpected_fields")
                texts = []
                for i, item in enumerate(payload["messages"]):
                    api.require(item == dict(role=("user", "assistant")[i % 2], content=item["content"])
                                and type(item["content"]) is str, "unexpected_message")
                    texts.append(item["content"])
                api.require(all(k not in str(texts) for k in api.KEYS.values()), "key_in_text")
                calls = log["received"]
                calls.append(dict(texts=texts, temperature=payload.get("temperature")))
                response = {"choices": [{"message": {"role": "assistant", "content": f"Reply-{len(calls)}"},
                                         "finish_reason": "stop"}]}
                code = 200
            except Exception as exc:
                log["failures"].append(type(exc).__name__)
                response, code = {"error": {"code": "fixture_rejected"}}, 400
            body = json.dumps(response).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/A/v1", log
        finally:
            server.shutdown()
            worker.join(timeout=4)


def verify(exe, out, case, language):
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="private-history-") as temp, received() as (address, log):
        root = Path(temp)
        data = root / "local-chat/data"
        calls = log["received"]
        raw, edited = "Unapproved-original-314", "Reviewed-ending-315"

        def stage(name):
            log["stage"] = name
            run.put(out/"receipt.json", log)

        def prepare(home, packaged):
            arrange(home, packaged)
            (data/"ui-language.txt").write_text(language, encoding="utf-8")
            settings = run.get(data/"settings.json")
            settings.update(startup_page="chat", startup_model="none", use_memos=False,
                            save_chat_logs=False, stream_responses=False, max_history_rounds=6)
            run.put(data/"settings.json", settings)
            owner = dict(id="A", title="渡口", isDefaultTitle=False)
            if case in ("web", "regenerate"):
                owner["draftReference"] = dict(sessionId="A", title="渡口", row=-1, turnId=None, speaker="网页",
                    excerpt=edited, digest=hashlib.sha256(raw.encode()).hexdigest().upper(), purpose="raw",
                    webUrl="https://example.com/story?chapter=2#fragment", webOriginalExcerpt=raw,
                    webRetrievedAt="2026-01-01T00:00:00+00:00")
            others = [dict(id="other", title="渡口", isDefaultTitle=False, draftInput=api.SIBLING)]
            if case == "regenerate":
                owner["project"] = "Travel"
                others.append(dict(id="sibling", title="春游", isDefaultTitle=False, project="Travel",
                                   history=[dict(role="user", content="集合定在八点")],
                                   transcript=[dict(label="你", text="集合定在八点")]))
            run.put(data/"sessions.json", dict(version=1, activeId="A", sessions=[owner, *others]))

        def see(key):
            api.wait(lambda: key in api.bounds(c), "missing_" + key)

        def configure(temperature=None):
            stage("configure-" + str(temperature))
            api.click(c, "SettingsButton")
            api.click(c, "ChatApiOpen")
            see("ChatApiAddress")
            if temperature is None:
                c.select("ChatApiPresetBox", "1")
                c.set_value("ChatApiName", "Private A")
                c.set_value("ChatApiAddress", address)
                c.set_value("ChatApiModel", "same")
                c.select("ChatApiStream", "2")
                api.require(c.req("fixture-chat-api-key", "ChatApiKey", "A"), "synthetic_key")
            else:
                c.set_value("ChatApiTemperature", str(temperature))
            api.done(c, "ChatApiApply")
            api.wait(lambda: "API" in c.info("SendButton")["accessibleName"], "not_selected")

        def history():
            return api.chat(api.sessions(root), "A").get("history", [])

        def check(index, texts, temperature=None):
            api.wait(lambda: history() and history()[-1]["content"] == f"Reply-{index}", "answer", 12)
            api.require(len(calls) == index and not log["failures"], "request_count")
            api.require(calls[-1] == dict(texts=texts, temperature=temperature), "received_context_" + str(index))

        def send(text):
            c.set_value(api.INPUT, text)
            api.click(c, "SendButton")

        def skip(rows):
            inspect_preview(c, "", rows, [api.SIBLING])
            dialog(c, "secondary")
            see("AnswerEvidenceSkipChip")

        def approve(rows):
            see("ApiParameterCandidateChip")
            api.click(c, "ApiParameterCandidateChip")
            inspect_previous_parameter_rows(c, rows)
            dialog(c)

        def temporary():
            stage("private-chat")
            api.click(c, "MoreActionsButton")
            c.expose_chat_menu_item("TemporaryChatMenu")
            see("TemporaryChatMenu")
            api.click(c, "TemporaryChatMenu")
            dialog(c)
            see("TemporaryChatChip")
            open_quick_menu(c, "ChatApiCompare")
            api.require(not c.info("ChatApiCompare")["enabled"], "comparison_creates_saved_chats")
            api.click(c, "QuickChatApi_0_0")
            api.wait(lambda: "API" in c.info("SendButton")["accessibleName"], "private_api")
            send("Temporary-314")
            api.wait(lambda: c.req("contains", "Reply-1")["contains"], "temporary_reply", 14)
            api.require(calls == [dict(texts=["Temporary-314"], temperature=None)], "wrong_private_text")
            api.click(c, "TemporaryChatChip")
            dialog(c, "cancel")
            see("TemporaryChatChip")
            api.require(not list((data / "api-usage").glob("*.json")), "temporary_usage")
            for path in (root / "local-chat").rglob("*"):
                if path.is_file() and path.suffix.lower() in (".json", ".md", ".txt"):
                    payload = path.read_bytes()
                    api.require(b"Temporary-314" not in payload and b"Reply-1" not in payload, "temporary_persisted")
            stage("promote")
            api.click(c, "TemporaryChatChip")
            dialog(c)
            api.wait(lambda: "TemporaryChatChip" not in api.bounds(c), "promotion")
            api.require(len(api.sessions(root)["sessions"]) == 3, "wrong_saved_count")
            api.require(not list((data / "api-usage").glob("*.json")), "retroactive_usage")
            open_quick_menu(c, "ChatApiCompare")
            api.require(c.info("ChatApiCompare")["enabled"], "comparison_after_promotion")
            api.click(c, "ChatApiCompare")
            see("ApiCompareSetupDialog")
            dialog(c, "cancel")
            send("Saved-315")
            api.wait(lambda: c.req("contains", "Reply-2")["contains"], "promoted_reply")
            api.require(len(calls) == 2 and calls[1]["texts"] == ["Temporary-314","Reply-1","Saved-315"],
                        "wrong_saved_text")
            rows = [run.get(p) for p in (data / "api-usage").glob("*.json")]
            api.require(len(rows) == 1 and rows[0].get("Received") == 1, "promoted_usage")
            log.update(temporaryUsage=0, afterPromotion=1, comparisonBlockedUntilPromotion=True)

        def paste_selection():
            stage("paste-instead-of-read")
            api.click(c, "MoreActionsButton")
            c.expose_chat_menu_item("ChatWebReadMenu")
            api.click(c, "ChatWebReadMenu")
            c.set_value("ChatWebUrl", "https://example.com/story?chapter=2#fragment")
            dialog(c, "secondary")
            see("ChatWebPaste")
            api.require(not c.req("dialog-primary-enabled")["enabled"], "blank_paste_accepted")
            c.set_value("ChatWebPaste", raw)
            dialog(c)
            see("ChatWebEdit")
            api.require(c.req("value", "ChatWebEdit")["value"] == raw, "wrong_original")
            c.set_value("ChatWebEdit", edited)
            dialog(c)
            api.wait(lambda: (api.chat(api.sessions(root), "A").get("draftReference") or {}).get("webPastedAt"),
                     "no_pasted_draft")
            api.require(not calls, "unexpected_model_request")

        def inspect_paste_notice():
            notice = c.req("value", "ApiPastedSourceNotice0")["value"]
            expected = "未联网核验" if language == "zh-CN" else "not verified online"
            api.require(expected in notice and "https://example.com/story" in notice
                        and all(t not in notice for t in (raw, "chapter=2", "fragment")), "misleading_source_notice")

        def examine_sources(turn, pasted):
            from chat_reference import read
            stage("source-review")
            api.click(c, "AnswerEvidenceButton_" + turn)
            basis = read(c, "AnswerEvidenceBody", edited)
            marker = ("未联网核验" if language == "zh-CN" else "not verified online") if pasted else (
                "读取时间" if language == "zh-CN" else "Retrieved")
            log.update(sourceShown=marker in basis and "https://example.com/story" in basis,
                       basisDoesNotContainRaw=raw not in basis and "chapter=2" not in basis and "fragment" not in basis)
            dialog(c, "cancel")

        def regenerate(turn):
            stage("repeat-with-named-sibling")
            c.req("edit-question", turn)
            see("EditUserMessageInput")
            api.click(c, "RegenerateUserMessageButton")
            inspect_selected_reference(c, edited, [raw, "chapter=2", "fragment"])
            name = "ApiSelectedExcerpt1"
            extra = c.req("value", name)["value"] if name in api.bounds(c) else None
            log.update(additionalSource=extra, requestsBeforeCancel=len(calls))
            proof(c, out, "regeneration-boundary")
            dialog(c, "cancel")
            see("EditUserMessageInput")
            api.require(len(calls) == 1 and history()[-1]["content"] == "Reply-1", "cancel_changed_answer")

        def retry_after_close():
            stage("reopen-cancelled-edit")
            name = "ApiSelectedExcerpt1"
            state = api.chat(api.sessions(root), "A")
            retry = json.dumps([state.get("retryEdit"), state.get("questionDraft")], ensure_ascii=False)
            log.update(siblingInSavedEdit="集合定在八点" in retry, cancelledWithoutSending=len(calls) == 1)
            see("EditUserMessageInput")
            api.click(c, "RegenerateUserMessageButton")
            inspect_selected_reference(c, edited, [raw, "chapter=2", "fragment"])
            log.update(additionalAfterRestart=name in api.bounds(c))
            if log["additionalSource"] or log["siblingInSavedEdit"] or log["additionalAfterRestart"]:
                dialog(c, "cancel")
                raise AssertionError("unselected_source_added")
            api.require(log["sourceShown"] and log["basisDoesNotContainRaw"], "web_basis_disclosure")
            dialog(c)
            check(2, calls[0]["texts"])
            api.require("集合定在八点" not in str(calls) and len(history()) == 2, "sibling_in_retry")
            log.update(onlyReviewedExcerpt=True, retryRequestAfterApproval=True)

        def web():
            pasted = case == "pasted"
            if pasted:
                paste_selection()
            stage("review-web")
            question = "参考《春游》的时间" if case == "regenerate" else "Revise this selection."
            c.set_value(api.INPUT, question)
            inspect_preview(c, question, [], [])
            api.require(c.req("value", "ApiContextReference0")["value"] == edited, "raw_preview")
            if pasted:
                inspect_paste_notice()
            dialog(c)
            for action in ("cancel", "primary"):
                api.click(c, "SendButton")
                inspect_selected_reference(c, edited, [raw, "chapter=2", "fragment"])
                if pasted:
                    inspect_paste_notice()
                proof(c, out, "web-selection-" + action)
                dialog(c, action)
                if action == "cancel":
                    api.require(not calls, "web_sent_on_cancel")
                    api.require(c.req("value", api.INPUT)["value"] == question, "web_prompt_lost")
            api.wait(lambda: history() and history()[-1]["content"] == "Reply-1", "answer_with_web")
            texts = calls[0]["texts"]
            api.require(len(texts) == 1 and all(texts[0].count(t) == 1 for t in
                        [question, edited, "https://example.com/story"]) and
                        all(t not in texts[0] for t in (raw, "chapter=2", "fragment", api.SIBLING)), "raw_web_sent")
            api.require(history()[-2]["sources"]["reference"]["webOriginalExcerpt"] == raw, "lost_local_reference")
            if case in ("regenerate", "pasted"):
                turn = history()[-2]["turnId"]
                examine_sources(turn, pasted)
                if case == "regenerate":
                    regenerate(turn)
                    return
                api.require(log["sourceShown"] and log["basisDoesNotContainRaw"], "pasted_basis_disclosure")
            if pasted:
                src = history()[-2]["sources"]["reference"]
                api.require(src.get("webPastedAt") and not src.get("webRetrievedAt")
                            and src.get("webUrl") == "https://example.com/story?chapter=2#fragment", "unverified_source_lost")
                api.require("未联网核验" in texts[0] and "用户整理" in texts[0], "unverified_source_not_disclosed")
                log.update(pasteNotRetrieved=True, noticeConfirmedTwice=True, cancelBlockedRequest=True)
            send("After-316")
            check(2, ["After-316"])
            log.update(originalKeptLocally=True, sentEditedOnly=True, followUpEmpty=True)

        try:
            stage("launch")
            if case in ("temporary", "web", "pasted", "regenerate"):
                with opened(exe, root, out, True, prepare) as c:
                    c.resize(1080, 820)
                    configure()
                    (temporary if case == "temporary" else web)()
                if case == "regenerate":
                    with opened(exe, root, out, False) as c:
                        retry_after_close()
                api.require(len(calls) == 2 and not log["failures"], "extra_request")
                api.require(api.chat(api.sessions(root), "other")["draftInput"] == api.SIBLING, "sibling")
                log.update(passed=True, stage="complete")
                return
            with opened(exe, root, out, True, prepare) as c:
                c.resize(1080, 820)
                configure()
                stage("first")
                send("First")
                check(1, ["First"])
                prior = ["First", "Reply-1"]
                if case == "edit":
                    stage("ordinary")
                    send("Second")
                    check(2, prior + ["Second"])
                    stage("skip-before-edit")
                    skip(prior + ["Second", "Reply-2"])
                    c.req("edit-question", history()[-2]["turnId"])
                    see("EditUserMessageInput")
                    c.set_value("EditUserMessageInput", "Revised")
                    api.click(c, "RegenerateUserMessageButton")
                    check(3, ["Revised"])
                    api.require([r["content"] for r in history()] == prior + ["Revised", "Reply-3"], "branch")
                    stage("next-ordinary")
                    send("Third")
                    check(4, prior + ["Revised", "Reply-3", "Third"])
                    stage("followup-on-earlier-branch")
                    followup = "重写之前的结尾。"
                    c.req("edit-question", history()[2]["turnId"])
                    see("EditUserMessageInput")
                    c.set_value("EditUserMessageInput", followup)
                    api.click(c, "RegenerateUserMessageButton")
                    check(5, prior + [followup])
                    api.require([r["content"] for r in history()] == prior + [followup, "Reply-5"], "edit_included_later_turns")
                else:
                    configure(0.4)
                    stage("skip-then-approve")
                    skip([])
                    approve(prior)
                    followup = "重写之前的结尾。"
                    c.set_value(api.INPUT, followup)
                    inspect_preview(c, followup, prior, [api.SIBLING])
                    warning = ("自动检索引用暂不支持，发送会被阻止。" if language == "zh-CN"
                               else "Automatic reference lookup is not supported and will block sending.")
                    api.require(not c.req("contains", warning)["contains"], "reviewed_followup_blocked")
                    proof(c, out, "approved")
                    dialog(c)
                    api.click(c, "SendButton")
                    check(2, prior + [followup], 0.4)
                    configure(0.7)
                    stage("approve-then-skip")
                    approve([followup, "Reply-2"])
                    skip([followup, "Reply-2"])
                    inspect_preview(c, "", [], prior + [followup, "Reply-2"])
                    dialog(c)
                    send("Third")
                    check(3, ["Third"], 0.7)
                    stage("next-ordinary")
                    send("Fourth")
                    check(4, ["Third", "Reply-3", "Fourth"], 0.7)
            expected = 5 if case == "edit" else 4
            api.require(len(calls) == expected and not log["failures"], "extra_request")
            api.require(api.chat(api.sessions(root), "other")["draftInput"] == api.SIBLING, "sibling")
            log.update(passed=True, stage="complete")
        finally:
            run.put(out/"receipt.json", log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--language", choices=["zh-CN", "en-US"], default="zh-CN")
    parser.add_argument("--case", choices=["edit", "parameters", "web", "temporary", "pasted", "regenerate", "all"], default="all")
    args = parser.parse_args()
    for name in (("edit", "parameters", "web", "temporary", "pasted", "regenerate") if args.case == "all" else [args.case]):
        verify(args.exe.resolve(), args.out/name, name, args.language)
