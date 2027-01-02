"""Chapter -> one reviewed API request. Use only a private WinUI probe build and loopback."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading

import chat_api as api
from book_chapters import chapters
from chat_api_context_probe import PLAIN, AFTER, illustrate_reply, inspect_boundary
from chat_reference import read
from footer_actions import menu_item
from model_quick_switch import open_quick_menu
from workspace_api_flow import arrange, dialog, opened, proof, run


WORK, PERSON, TWIN = "work-ferry", "captain", "captain-other"
ORIGINAL = "结局甲，只在岸上等。"
ALTERNATE = "结局乙，手改前的原文。"
TRIAL = "未采用的试稿，留在书中。"
PASSAGE = "小满收起红伞，划向北岸。"
EDITED = "结局乙🔶，不公开的开头。\r" + PASSAGE + "\r保密的尾声。"
CARD = "船长怕水，随身带救生绳。"
RAW, LATEST = "原始摘录，只供本机。", "新版 v2，船长会游泳。"
QUESTION = "把这段改成一句对白。"
REPLIES = ["船长说，别忘了救生绳。", "天晴了。", "东边码头。"]
MANUSCRIPT, REFERENCE = "聊天里的另一篇未发稿。", "独立聊天引用，不是这张卡。"
AFTER_DRAFT = "另一条尚未发送的消息。"


def lf(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def expected_text(english, include_card):
    # Independently specify the entire content, including line breaks and section titles.
    parts = [("Passage" if english else "选段") + "\n" + PASSAGE]
    if include_card:
        parts.append(("Pinned detail" if english else "固定资料") + "\n" + CARD)
    parts.append(("Request" if english else "本次要求") + "\n" + QUESTION)
    return "\n\n".join(parts)


def book():
    def chapter(key, text, number=2):
        return dict(id=key, number=number, title="结局" if number == 2 else "前章", text=text,
                    sourceName="渡口.md", sourceStart=0, final=number == 1, pins=[])

    def person(key, versions):
        source = dict(area="Chat", session="work/" + WORK, item="note/" + key,
                      version=sha256(RAW.encode()).hexdigest(), caption="船长", text=RAW, onlyChapter=2)
        return dict(id=key, versions=[
            dict(id=key, revision=i, kind="Person", name="船长", source=source,
                 card=dict(appearance=text, state="不发送的本镜状态", trial="不发送的尝试"))
            for i, text in enumerate(versions, 1)])

    work = dict(id=WORK, number=1, name="渡口", items=[person(PERSON, [CARD, LATEST]), person(TWIN, ["同名另一人"])],
                chapters=[chapter("earlier", "前章定稿，不在授权内。", 1), chapter("ending-a", ORIGINAL),
                          chapter("ending-b", ALTERNATE), chapter("unused-trial", TRIAL)])
    return dict(works=[work])


def prepare(home, packaged, english):
    arrange(home, packaged)
    data = home / "local-chat/data"
    (data / "ui-language.txt").write_text("en-US" if english else "zh-CN", encoding="utf-8")
    if english:
        reading = run.get(data / "reading-layout.json")
        reading.update(UiFontSize=22, InputFontSize=20)
        run.put(data / "reading-layout.json", reading)
    settings = run.get(data / "settings.json")
    settings.update(startup_page="chat", startup_model="none", use_memos=False, save_chat_logs=False,
                    stream_responses=False, max_history_rounds=4)
    run.put(data / "settings.json", settings)
    attachment = home / api.OLD_FILE
    attachment.write_text(api.OLD_BODY, encoding="utf-8")
    ref = dict(sessionId="source", title="聊天引用", turnId="ref", row=1, speaker="AI", purpose="raw",
               excerpt=REFERENCE, digest=sha256(REFERENCE.encode()).hexdigest().upper())

    def chat(key, title, turn, question, answer):
        return dict(id=key, title=title, isDefaultTitle=False,
                    history=[dict(role="user", content=question, turnId=turn), dict(role="assistant", content=answer, turnId=turn)],
                    transcript=[dict(label="你", text=question, turnId=turn), dict(label="AI", text=answer, turnId=turn)])

    source = chat("source", ref["title"], "ref", "前一问", REFERENCE)
    owner = chat("A", "渡口", "prior", api.OLD_QUESTION, api.OLD_REPLY)
    owner.update(draftInput=PLAIN, draftReference=ref, draftAttachmentPaths=[str(attachment)],
                 systemInstruction=api.RULE, memosSessionId=api.MEMORY_ID,
                 manuscript=dict(parts=[dict(id="draft", text=MANUSCRIPT, source=ref)], undo=[]))
    other = dict(id="unused", title="渡口", isDefaultTitle=False, draftInput=api.SIBLING,
                 draftAttachmentPaths=[str(attachment)], draftReference=ref)
    run.put(data / "sessions.json", dict(version=1, activeId="A", sessions=[owner, source, other]))
    run.put(data / "creative-studio.json", book())


@contextmanager
def receiver(log, *, reject_first=False):
    """Require the independently checked preview, one complete user message and the right account."""
    approved = []
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def check(self):
            site = self.path.strip("/").split("/")[0]
            api.require(site in ("A", "B") and self.headers.get_all("Authorization") == ["Bearer " + api.KEYS[site]],
                        "wrong_credential")
            api.require(not any(self.headers.get_all(h) for h in
                        ("X-Api-Key", "Api-Key", "X-Goog-Api-Key", "Cookie", "Proxy-Authorization")), "extra_credential")
            api.require(not any(secret in value for header, value in self.headers.items()
                                if header.lower() != "authorization" for secret in api.KEYS.values()), "credential_echo")
            if self.command == "GET":
                api.require(self.path == f"/{site}/v1/models", "unexpected_lookup")
                log["directories"].append(site)
                return {"data": [{"id": "same", "context_length": 48000, "input_modalities": ["text"],
                                  "output_modalities": ["text"]}]}
            api.require(self.command == "POST" and self.path == f"/{site}/v1/chat/completions", "wrong_route")
            body = json.loads(api.read_body(self), object_pairs_hook=api.distinct_fields)
            n = len(log["received"])
            api.require(n < len(approved) and n < len(REPLIES) and site == "AAB"[n], "not_approved_or_repeated")
            api.require(body.get("model") == "same" and body.get("stream") is False and api.only_options(body),
                        "wrong_model_or_extra_fields")
            api.require(body["messages"] == [{"role": "user", "content": approved[n]}], "different_text_or_history")
            log["received"].append(dict(site=site, messages=1, credentialMatched=True,
                                        exactText=True, kind="chapter" if reject_first else ("chapter", "ordinary", "switch")[n]))
            return {"choices": [{"message": {"role": "assistant", "content": REPLIES[n]}, "finish_reason": "length" if n == 0 else "stop"}],
                    "usage": {"prompt_tokens": 11 + n, "completion_tokens": 2}}

        def do_GET(self):
            with lock:
                if self.command == "POST":
                    log["posts"] += 1
                try:
                    result, status = self.check(), 200
                    if reject_first and self.command == "POST" and log["posts"] == 1:
                        result, status = {"error": {"message": "Request declined"}}, 403
                except Exception as error:
                    log["failures"].append(str(error) if isinstance(error, api.ProbeError) else type(error).__name__)
                    result, status = {"error": {"code": "rejected"}}, 400
            raw = json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", approved
        finally:
            server.shutdown()
            thread.join(timeout=4)


def connect(c, base, site):
    api.click(c, "SettingsButton")
    api.click(c, "ChatApiOpen")
    api.wait(lambda: "ChatApiAddress" in api.bounds(c), "editor_not_open")
    if site == "B":
        api.click(c, "ChatApiNewService")
    c.select("ChatApiPresetBox", "1")
    c.set_value("ChatApiName", "Same")
    c.set_value("ChatApiAddress", base + "/" + site + "/v1")
    c.set_value("ChatApiModel", "same")
    c.select("ChatApiStream", "2")
    api.require(c.req("fixture-chat-api-key", "ChatApiKey", site), "synthetic_key")
    api.click(c, "ChatApiFetchButton")
    c.expand("ChatApiEvidence")
    api.wait(lambda: "context_length" in c.req("value", "ChatApiFacts")["value"], "not_listed")
    api.done(c, "ChatApiApply")
    api.wait(lambda: "API" in c.info("SendButton")["accessibleName"], "not_selected")


def open_chapters(c, english):
    if english:
        menu_item(c, "MoreActionsButton", "ChatManuscriptMenuButton", "Current draft…")
        c.click("ChatManuscriptMenuButton")
        read(c, "ManuscriptBody", MANUSCRIPT)
        c.click("ManuscriptChapters")
        c.select("BookWork", WORK)
        dialog(c)
    else:
        chapters(c, WORK)
    read(c, "BookText", "前章定稿")


def edit_second(c, ledger, english):
    open_chapters(c, english)
    c.select("BookChapter", "ending-b")
    read(c, "BookText", ALTERNATE)
    c.click("BookEdit")
    read(c, "ManuscriptEdit", ALTERNATE)
    c.set_value("ManuscriptEdit", EDITED)
    dialog(c)
    read(c, "BookText", PASSAGE)
    version = c.req("selected", "BookChapter")["id"]
    c.click("BookLinks")
    c.select("BookPrevious", "earlier")
    for card in (PERSON, TWIN):
        c.select("BookPin_" + card, "1")
    dialog(c)
    read(c, "BookStatus", "v2")
    saved = run.get(ledger)["works"][0]["chapters"]
    api.require(len(saved) == 5, "unexpected_trial_count")
    versions = {ch["id"]: ch for ch in saved}
    api.require(versions[version]["parentId"] == "ending-b" and lf(versions[version]["text"]) == lf(EDITED)
                and versions[version]["previousId"] == "earlier"
                and {(p["itemId"], p["revision"]) for p in versions[version]["pins"]} == {(PERSON, 1), (TWIN, 1)}
                and versions["ending-a"]["text"] == ORIGINAL and versions["ending-b"]["text"] == ALTERNATE
                and versions["unused-trial"]["text"] == TRIAL, "source_modified_or_wrong_pins")
    api.require(not c.info("BookWrite")["enabled"] and not c.info("BookApiSelection")["enabled"], "implicit_chapter")
    entire = read(c, "BookText", PASSAGE)
    api.require(c.req("select-range", "BookText", entire)["selected"] == entire, "full_selection_failed")
    api.require(c.info("BookApiSelection")["enabled"], "explicit_selection_not_reviewable")
    api.click(c, "BookApiSelection")
    api.require(lf(read(c, "BookApiRange", PASSAGE)) == lf(EDITED), "full_selection_changed")
    c.set_value("BookApiRequest", QUESTION)
    dialog(c)
    api.require(("Entire chapter selected" if english else "已选整章正文") in read(c, "BookApiSource"),
                "entire_chapter_not_disclosed")
    api.require(lf(read(c, "BookApiPreview", QUESTION)) ==
                expected_text(english, False).replace(PASSAGE, lf(EDITED)), "whole_chapter_included_more")
    dialog(c, "cancel")
    read(c, "BookText", PASSAGE)
    api.require(not c.info("BookApiSelection")["enabled"], "implicit_reselection")
    c.req("select-range", "BookText", PASSAGE)
    api.require(c.info("BookApiSelection")["enabled"], "range_disabled")
    c.select("BookChapter", "ending-a")
    read(c, "BookText", ORIGINAL)
    api.require(not c.info("BookApiSelection")["enabled"], "range_survived_switch")
    c.select("BookChapter", version)
    read(c, "BookText", PASSAGE)
    return version


def review(c, out, version, base, english, cancel):
    api.require(c.req("select-range", "BookText", PASSAGE)["selected"] == PASSAGE, "wrong_passage")
    if cancel:
        proof(c, out, "selected-range")
    api.click(c, "BookApiSelection")
    api.require(read(c, "BookApiRange", PASSAGE) == PASSAGE and c.info("BookApiRange")["readOnly"], "wrong_range")
    api.require(not read(c, "BookApiRequest") and not c.req("dialog-primary-enabled")["enabled"]
                and c.req("selected", "BookApiCard")["id"] == "", "material_preselected")
    api.require(c.focus("BookApiRequest")["focused"], "request_not_focusable")
    c.set_value("BookApiRequest", "  ")
    api.require(not c.req("dialog-primary-enabled")["enabled"], "whitespace_enabled")
    c.set_value("BookApiRequest", QUESTION)
    if cancel:
        dialog(c)
        api.require(lf(read(c, "BookApiPreview", QUESTION)) == expected_text(english, False), "default_included_card")
        proof(c, out, "without-card")
        dialog(c, "secondary")
        api.require(read(c, "BookApiRequest") == QUESTION, "back_lost_request")
    c.select("BookApiCard", PERSON)
    if cancel:
        proof(c, out, "selected-card")
    dialog(c)
    text = lf(read(c, "BookApiPreview", QUESTION))
    target = read(c, "BookApiTarget")
    source = read(c, "BookApiSource")
    api.require(c.info("BookApiPreview")["readOnly"] and text == expected_text(english, True), "wrong_preview")
    api.require(target.startswith("1. Same  same  " + base.split("//")[1]) and
                all(key not in target for key in api.KEYS.values()), "ambiguous_target")
    api.require("#" + version[:7] in source and "v1" in source and "v2" in source, "wrong_source_version")
    proof(c, out, "cancel-review" if cancel else "send-review")
    return text


def assert_drafts(root, before_plain, after_switch=False):
    state = api.sessions(root)
    owner, sibling = (api.chat(state, key) for key in ("A", "unused"))
    path = root / api.OLD_FILE
    api.require(path.read_text(encoding="utf-8") == api.OLD_BODY, "original_file_changed")
    api.require(sibling["draftInput"] == api.SIBLING and sibling["draftReference"]["excerpt"] == REFERENCE
                and sibling["draftAttachmentPaths"] == [str(path)], "unrelated_draft_changed")
    api.require(owner["manuscript"]["parts"][0]["text"] == MANUSCRIPT and owner["systemInstruction"] == api.RULE
                and owner["history"][1]["content"] == api.OLD_REPLY, "manuscript_or_previous_turn_changed")
    if before_plain:
        api.require(owner["draftInput"] == PLAIN and owner["draftReference"]["excerpt"] == REFERENCE
                    and owner["draftAttachmentPaths"] == [str(path)], "pending_composer_changed")
    if after_switch:
        api.require(owner["draftInput"] == AFTER_DRAFT, "later_draft_lost")
    return owner


def saved_selection(owner, version):
    question, answer = owner["history"][2:4]
    turn_id = answer["turnId"]
    api.require(question["turnId"] == turn_id and question["content"] == QUESTION
                and answer["content"] == REPLIES[0] and owner["transcript"][3]["text"] == REPLIES[0]
                and question["apiScopeId"] == answer["apiScopeId"], "saved_wrong_answer")
    api.require(question.get("chapterSelection") is True and answer.get("chapterSelection") is True,
                "one_time_boundary_not_saved")
    receipt = owner["answerEvidence"][turn_id]
    api.require(receipt["Mode"] == "explicit" and
                [(i["Kind"], i["Id"], i["Text"]) for i in receipt["Items"]] ==
                [("book", WORK + "/" + version, PASSAGE), ("book", WORK + "/" + PERSON + "/1", CARD)],
                "lost_book_provenance")
    return turn_id


def check_ledger(data, owner, log):
    rows = [run.get(path) for path in (data / "api-usage").glob("*.json")]
    rows.sort(key=lambda r: r["PromptTokens"])
    api.require(len(rows) == 3 and [r["PromptTokens"] for r in rows] == [11, 12, 13] and
                [r["ScopeId"] for r in rows] == [owner["history"][i]["apiScopeId"] for i in (3, 5, 7)]
                and rows[0]["ScopeId"] == rows[1]["ScopeId"] != rows[2]["ScopeId"], "wrong_ledger_scope")
    for row in rows:
        api.require(row["Attempted"] == row["Received"] == 1 and row["Unknown"] == row["Rejected"] == 0
                    and row["SessionId"] == "A", "wrong_counts")
        api.require(not any(s in json.dumps(row, ensure_ascii=False) for s in
                    (PASSAGE, CARD, LATEST, QUESTION, MANUSCRIPT, api.OLD_BODY, REFERENCE, *api.KEYS.values())),
                    "sensitive_ledger")
    log.update(attempted=3, completeReplies=3, unknown=0, rejected=0, savedReplies=len([
        r for r, expected in zip(owner["history"][3::2], REPLIES) if r["content"] == expected]))
    api.require(log["savedReplies"] == 3, "reply_missing_on_reopen")


def retrieve_reply(c, turn_id):
    # The last answer is from B. Locate the earlier A turn first, then select its unique text.
    target = "AnswerEvidenceButton_" + turn_id
    scroll = c.req("transcript-scroll-state")
    c.req("scroll-transcript-offset", value=str(scroll["maximum"] * .4))
    api.wait(lambda: target in api.bounds(c), "original_turn_not_found")
    c.req("scroll-into-view", target, "center")
    api.wait(lambda: c.req("contains", REPLIES[0])["contains"], "original_reply_not_available")
    result = c.req("select-rich-range", "", REPLIES[0])
    api.require(result["selected"] == REPLIES[0], "selected_wrong_reply")
    api.wait(lambda: "SendSelectedTextToImage" in api.bounds(c), "image_draft_action_not_available")
    api.require(c.info("SendSelectedTextToImage")["enabled"], "image_draft_action_disabled")


def verify(exe, out, english=False):
    """Choose a passage, retrieve the original reply and pass it to a local image draft."""
    out.mkdir(parents=True, exist_ok=True)
    api.require(not any(out.iterdir()), "use_empty_output_folder")
    log = dict(english=english, passed=False, stage="start", directories=[], posts=0, received=[], failures=[])

    def stage(name):
        log["stage"] = name
        run.put(out / "receipt.json", log)

    try:
        with tempfile.TemporaryDirectory(dir=out, prefix="private-") as temp, receiver(log) as (base, approved):
            root = Path(temp)
            data = root / "local-chat/data"
            ledger = data / "creative-studio.json"

            def answered(index):
                def persisted():
                    row = api.chat(api.sessions(root), "A")
                    return len(row["history"]) == 4 + 2 * index and row["history"][-1]["content"] == REPLIES[index]
                api.wait(persisted, "reply_" + str(index), 14)
                api.require(log["posts"] == len(log["received"]) == index + 1 and not log["failures"], "extra_post")

            stage("start-local")
            with opened(exe, root, out, True, lambda home, packaged: prepare(home, packaged, english)) as c:
                api.require("API" not in c.info("SendButton")["accessibleName"], "local_default_changed")
                open_chapters(c, english)
                api.require(c.info("BookWrite")["enabled"] and "BookApiSelection" not in api.bounds(c),
                            "changed_local_writing")
                dialog(c, "cancel")
                read(c, "ManuscriptBody", MANUSCRIPT)
                dialog(c, "cancel")
                api.require(not log["posts"], "local_open_sent")
                connect(c, base, "A")
                stage("edit-and-pin")
                version = edit_second(c, ledger, english)
                snapshot = ledger.read_bytes()
                log["chapter"] = version
                proof(c, out, "edited-trial")
                if english:
                    c.resize(600, 780)
                stage("cancel")
                review(c, out, version, base, english, True)
                dialog(c, "cancel")
                read(c, "BookText", PASSAGE)
                api.require(not c.info("BookApiSelection")["enabled"] and not log["posts"] and not log["failures"]
                            and not list((data / "api-usage").glob("*.json")), "cancel_submitted")
                log.update(cancelPosts=0, unsentCancelledReviews=2, explicitEntireChapterPreview=True)
                assert_drafts(root, True)
                stage("confirm-once")
                text = review(c, out, version, base, english, False)
                api.require(not log["posts"], "posted_before_confirmation")
                approved.append(text)
                submit = c.req("dialog-choice", "primary")
                api.require(submit["result"] == "Primary" and submit["label"] == ("Send once" if english else "确认发送一次"),
                            "wrong_confirm_control")
                answered(0)
                turn_id = saved_selection(assert_drafts(root, True), version)
                log["turnId"] = turn_id
                api.require(read(c, api.INPUT) == PLAIN and ledger.read_bytes() == snapshot, "submission_consumed_draft")
            stage("reopen-with-draft")
            with opened(exe, root, out, False) as c:
                api.selected(c)
                api.require(saved_selection(assert_drafts(root, True), version) == turn_id and read(c, api.INPUT) == PLAIN
                            and log["posts"] == 1 and ledger.read_bytes() == snapshot, "reopen_changed_material")
                c.req("scroll-transcript-bottom")
                api.wait(lambda: c.req("contains", REPLIES[0])["contains"], "result_not_visible")
                api.click(c, "AnswerEvidenceButton_" + turn_id)
                basis = read(c, "AnswerEvidenceBody", CARD)
                api.require(all(s in basis for s in (PASSAGE, "v1", QUESTION)) and
                            not any(s in basis for s in (LATEST, RAW, TRIAL, ORIGINAL, MANUSCRIPT, REFERENCE)), "wrong_receipt")
                proof(c, out, "reopened-sources")
                dialog(c, "cancel")
                log["draftPreservedThroughReopen"] = True
                stage("edit-chapter-after-reopen")
                c.req("edit-question", turn_id)
                read(c, "BookText", PASSAGE)
                api.require(c.req("selected", "BookChapter")["id"] == version
                            and not c.info("BookApiSelection")["enabled"], "edit_reused_approval")
                c.req("select-range", "BookText", PASSAGE)
                api.click(c, "BookApiSelection")
                api.require(read(c, "BookApiRequest", QUESTION) == QUESTION and c.req("selected", "BookApiCard")["id"] == "",
                            "edit_missing_request_or_silent_card")
                changed = QUESTION + " / 改写本句"
                c.set_value("BookApiRequest", changed)
                dialog(c)
                api.require(lf(read(c, "BookApiPreview", changed)) == expected_text(english, False).replace(QUESTION, changed),
                            "edit_scope_included_old_text")
                proof(c, out, "reopened-edit-review")
                dialog(c, "cancel")
                read(c, "BookText", PASSAGE)
                dialog(c, "cancel")
                api.require(log["posts"] == 1 and not log["failures"] and read(c, api.INPUT) == PLAIN and
                            saved_selection(assert_drafts(root, True), version) == turn_id, "edit_cancellation_dispatched")
                log.update(editReviewed=True, editCancelledPosts=0, originalReplyKept=True)
                stage("ordinary-question")
                # Only now explicitly dismiss the two unrelated chips and send the waiting ordinary question.
                api.click(c, "RemoveChatReference")
                api.click(c, "RemoveChatAttachment_0")
                api.wait(lambda: "ApiContextBoundaryChip" in api.bounds(c), "no_history_boundary")
                inspect_boundary(c, True)
                api.require(read(c, api.INPUT) == PLAIN, "waiting_input_changed")
                approved.append(PLAIN)
                api.click(c, "SendButton")
                answered(1)
                api.require(c.req("dialog-surface", "count")["count"] == 0, "ordinary_question_added_dialog")
                stage("switch-to-B")
                connect(c, base, "B")
                api.enter(c, api.INPUT, AFTER)
                approved.append(AFTER)
                api.click(c, "SendButton")
                answered(2)
                api.enter(c, api.INPUT, AFTER_DRAFT)
                open_quick_menu(c, "QuickChatApi_0_0")
                api.click(c, "QuickChatApi_0_0")
                api.wait(lambda: api.chat(api.sessions(root), "A")["apiScopeId"] ==
                         api.chat(api.sessions(root), "A")["history"][3]["apiScopeId"], "not_back_on_A")
            stage("retrieve-original-reply")
            with opened(exe, root, out, False) as c:
                api.selected(c)
                owner = assert_drafts(root, False, after_switch=True)
                api.require(saved_selection(owner, version) == turn_id and read(c, api.INPUT) == AFTER_DRAFT
                            and ledger.read_bytes() == snapshot, "wrong_version_after_restart")
                check_ledger(data, owner, log)
                retrieve_reply(c, turn_id)
                log.update(retrievedTurnId=turn_id, selectedTranscriptRow=3, relayControl="SendSelectedTextToImage")
                c.shot(out / "reopened-chat.png")
                stage("transfer-to-image")
                illustrate_reply(c, data, "A", REPLIES[0], log, out, selected_turn=turn_id)
                api.require(read(c, api.INPUT) == AFTER_DRAFT, "lost_waiting_draft")
            stage("reopen-illustration")
            with opened(exe, root, out, False) as c:
                target = log["illustration"]["target"]
                art, = [s for s in run.get(data / "image-sessions.json")["sessions"] if s["id"] == target]
                source = art["chatSource"]
                api.require(art["draft"] == REPLIES[0] and art["state"] == "Draft"
                            and source["sessionId"] == "A" and source["turnId"] == turn_id
                            and source["excerpt"] == REPLIES[0] and source["row"] == 3, "wrong_restored_illustration")
                api.require(run.get(ledger)["works"] == json.loads(snapshot)["works"], "changed_book")
                assert_drafts(root, False, after_switch=True)
                log.update(relayReturned=True, artState=art["state"], verifiedTurn=source["turnId"])
        api.require(log["directories"] == ["A", "B"] and not log["failures"] and log["posts"] == 3,
                    "unexpected_traffic")
        log.update(passed=True, stage="complete", chapterSubmissions=1, ordinarySubmissions=2, originalsPreserved=True)
    finally:
        run.put(out / "receipt.json", log)
    return log


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    args = parser.parse_args()
    verify(args.exe.resolve(), args.out.resolve(), args.english)
