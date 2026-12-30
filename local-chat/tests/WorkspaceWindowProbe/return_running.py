"""Exercise the actual navigation button in a private WinUI window. No user profile."""
from pathlib import Path
import argparse
import hashlib
import json
import time
from chat_continuity import fixture, session, request, find, wait_json, normal_close, wait_for_workspace
from footer_actions import wait_until
import run

def visible(c, key):
    return key in c.req("interactive-rects")["bounds"]


def check_expanded_failure(exe, *, regenerate=False, empty=False):
    """Fail a request while the expanded editor still owns the independent draft."""
    original = ["上个问题，写一句关于山顶的短诗。", "山顶仍有雪。"]
    prompt = "把山顶的短诗改为三行，保留山风。" if regenerate else "按两份材料写一则到站提醒。"
    draft = "" if empty else "新稿先写琥珀色路灯，地点另定。"
    passages = ["渡口旁停着两艘船。", "桥边的芦苇随风低垂。"]
    attachment = "换乘站的站台是十三号。"
    source = session("B", passages, draftInput="书店的独立草稿")
    for row in source["history"] + source["transcript"]:
        row["turnId"] = "turn-B"

    def quote(index, purpose):
        text = passages[index]
        return dict(sessionId="B", title=source["title"], row=index, turnId="turn-B",
                    speaker=source["transcript"][index]["label"], excerpt=text,
                    digest=hashlib.sha256(text.encode()).hexdigest().upper(), purpose=purpose)

    reference = None if regenerate else dict(quote(0, "raw"), additional=[quote(1, "style")])

    def seed(root):
        run.put(root / "private-advice-response.json", {"choices": []})
        owner = session("A", original, project="山行")
        if not regenerate:
            path = root / "站台.txt"
            path.write_text(attachment, encoding="utf-8")
            owner.update(draftInput=prompt, draftAttachmentPaths=[str(path)], draftReference=reference)
        return [owner, source]

    with fixture(exe, seed) as (c, root, doc, req):
        paths = [] if regenerate else [str(root / "站台.txt")]
        if regenerate:
            c.click("EditUserMessageButton")
            c.set_value("EditUserMessageInput", prompt)
            c.click("RegenerateUserMessageButton")
        else:
            c.click("SendButton")
        sent = request(req)[-1]["content"]
        assert prompt in sent and (regenerate or all(part in sent for part in [*passages, attachment])), sent
        c.click("ExpandChatInputButton")
        if draft:
            c.set_value("ExpandedEditorText", draft)
        run.wait_value(c, "ExpandedEditorText", draft)
        (root / "reply-to-chat").touch()

        def check_draft(data, *, exchanged=False):
            owner = find(data)
            assert data["activeId"] == "A" and owner["project"] == "山行"
            assert find(data, "B")["draftInput"] == source["draftInput"], data
            assert [m["content"] for m in owner["history"]] == original, owner
            assert [t["text"] for t in owner["transcript"]] == original, owner
            assert owner["draftInput"] == draft and not owner.get("draftReference"), owner
            assert not owner.get("draftAttachmentPaths") and not owner.get("retryEdit"), owner
            saved, = owner["pendingRecoveries"]
            assert saved["input"] == prompt and (exchanged or saved["isFailedSubmission"]), saved
            assert saved["attachmentPaths"] == paths and saved.get("reference") == reference, saved

        # Collapsing first would copy the new text to the footer and mask the bug.
        check_draft(wait_json(doc, lambda d: find(d).get("pendingRecoveries")
                              or (draft and find(d).get("draftInput") == draft), seconds=8))
        run.wait_value(c, "ExpandedEditorText", draft)
        c.click("ExpandedEditorCloseButton")
        run.wait_value(c, "MessageInput", draft)
        c.select("SessionPicker", "B")
        run.wait_value(c, "MessageInput", source["draftInput"])
        c.select("SessionPicker", "A")
        run.wait_value(c, "MessageInput", draft)
        normal_close(c)
        c.start(preserve_settings=True)
        wait_for_workspace(c)
        run.wait_value(c, "MessageInput", draft)
        check_draft(run.get(doc))
        key = "RestoreSavedChatSubmissionInlineButton"
        wait_until(c, lambda: visible(c, key))
        c.click(key)
        run.wait_value(c, "MessageInput", prompt)
        restored = find(run.get(doc))
        assert restored["draftInput"] == prompt, restored
        assert restored["draftAttachmentPaths"] == paths and restored.get("draftReference") == reference, restored
        if draft:
            c.click(key)
            run.wait_value(c, "MessageInput", draft)
            check_draft(run.get(doc), exchanged=True)
        else:
            assert not restored.get("pendingRecoveries"), restored
        return dict(prompt=prompt, draft=draft, reopened=True)


def main(exe,out):
    out.mkdir(parents=True,exist_ok=True)
    button="ReturnRunningButton"
    def seed(_):
        return [session("A",["甲问题","渡船离开码头。"]),session("B",["乙问题","书店还亮着灯。"],draftInput="未送出的书店草稿")]
    with fixture(exe,seed) as (c,root,doc,req):
        assert not visible(c,button)
        c.set_value("MessageInput","写一段夜航")
        c.click("SendButton")
        assert request(req)[-1]["content"]=="写一段夜航"
        assert not visible(c,button)
        c.select("SessionPicker","B")
        run.wait_value(c,"MessageInput","未送出的书店草稿")
        c.set_value("MessageInput","换到书店后的草稿")
        end=time.monotonic()+2
        while not visible(c,button) and time.monotonic()<end:time.sleep(.08)
        report=dict(visible=visible(c,button),tasks=visible(c,"TasksDockButton"),
                    before=c.req("value","MessageInput")["value"])
        (out/"result.json").write_text(json.dumps(report,ensure_ascii=False),encoding="utf-8")
        assert report["visible"] and report["tasks"],report
        c.shot(out/"return.png")
        report["button"]=c.info(button)["accessibleName"]
        assert "草稿" not in report["button"]
        c.click(button)
        run.wait_value(c,"MessageInput","")
        assert "停止" in c.info("SendButton")["accessibleName"] and not visible(c,button)
        c.click("SendButton")
        wait_json(doc,lambda d:find(d).get("draftInput")=="写一段夜航")
        c.select("SessionPicker","B")
        run.wait_value(c,"MessageInput","换到书店后的草稿")
        assert not visible(c,button)
        report.update(returned=True,stopped=True,draft=c.req("value","MessageInput")["value"])
        (out/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print("PASS",report)
    # Also exercise a real stop before the first response while typing a new draft.
    with fixture(exe,seed) as (c,root,doc,req):
        question="原提问，夜航从哪里开始？"
        newer="刚输入的另一份草稿"
        c.set_value("MessageInput",question)
        c.click("SendButton")
        assert request(req)[-1]["content"]==question
        c.set_value("MessageInput",newer)
        run.wait_value(c,"MessageInput",newer)
        assert "停止" in c.info("SendButton")["accessibleName"]
        c.click("SendButton")
        key="RestoreSavedChatSubmissionInlineButton"
        end=time.monotonic()+6
        while not visible(c,key) and time.monotonic()<end:time.sleep(.08)
        assert visible(c,key)
        run.wait_value(c,"MessageInput",newer)
        c.shot(out/"stopped-before-first.png")
        c.click(key)
        run.wait_value(c,"MessageInput",question)
        c.click(key)
        run.wait_value(c,"MessageInput",newer)
        report.update(stoppedBeforeFirst=True,original=question,recovered=newer)
        run.put(out/"result.json",report)
        print("PASS stop exchange")
    report["expandedFailure"] = check_expanded_failure(exe)
    report["expandedEmpty"] = check_expanded_failure(exe, empty=True)
    report["expandedRegeneration"] = check_expanded_failure(exe, regenerate=True)
    run.put(out/"result.json",report)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--exe",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    main(args.exe,args.out)
