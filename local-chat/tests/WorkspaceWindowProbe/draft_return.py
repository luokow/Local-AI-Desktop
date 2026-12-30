"""Real-window coverage for the inline saved-chat-submission control."""

import argparse
import json
from pathlib import Path
import tempfile
import time

import run
from chat_continuity import find, session, wait_json
from footer_actions import wait_until
from operations import wait_for_workspace
from recall_drafts import _arrow, _at_end
from window_layout import normal_close


def _open(exe, root, desktop, configure=None):
    client = run.Client(exe, root, False, desktop=desktop)
    client.extra_env["LOCAL_AI_USER_ROOT"] = str(root / "test-user")
    try:
        client.start(configure=configure)
        wait_for_workspace(client)
        client.resize(1100, 800)
        return client
    except Exception:
        client.stop()
        raise


def _restore_inline(client):
    info = client.info("RestoreSavedChatSubmissionInlineButton")
    assert info["control"] == "Button" and info["enabled"], info
    client.click("RestoreSavedChatSubmissionInlineButton")


def check_inline_draft_return(exe, desktop, out):
    """Exchange input plus attachment twice through the visible inline control.

    The initial data deliberately contains a newer draft and an earlier failed
    submission. A faulty one-way restore would pass the first click but fail the
    second click or lose an attachment after restart.
    """
    with tempfile.TemporaryDirectory(prefix="localai-draft-return-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        earlier_file = root / "earlier.txt"
        later_file = root / "later.txt"
        earlier_file.write_text("earlier", encoding="utf-8")
        later_file.write_text("later", encoding="utf-8")
        earlier = "附有早先附件的原提问"
        later = "已经写到一半的新草稿"

        def configure(directory):
            run.put(directory / "local-chat/data/sessions.json", {
                "version": 1,
                "activeId": "draft-return",
                "sessions": [{
                    "id": "draft-return", "isDefaultTitle": True,
                    "draftInput": later, "draftAttachmentPaths": [str(later_file)],
                    "pendingRecoveries": [{"input": earlier, "attachmentPaths": [str(earlier_file)],
                                           "isFailedSubmission": True}],
                }],
            })

        client = _open(exe, root, desktop, configure)
        try:
            run.wait_value(client, "MessageInput", later)
            assert "ChatDraftRecoverySurface" in client.req("rects")["bounds"]
            client.resize(715, 750)
            client.shot(out / "recover.png")
            _restore_inline(client)
            run.wait_value(client, "MessageInput", earlier)
            client.shot(out / "switch-back.png")
            assert "ChatDraftRecoverySurface" in client.req("rects")["bounds"]
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"]
            _restore_inline(client)
            run.wait_value(client, "MessageInput", later)
            normal_close(client)

            session = run.get(root / "local-chat/data/sessions.json")["sessions"][0]
            assert session["draftInput"] == later
            assert session["draftAttachmentPaths"] == [str(later_file)]
            assert session["pendingRecoveries"][0]["input"] == earlier
            assert session["pendingRecoveries"][0]["attachmentPaths"] == [str(earlier_file)]

            client = _open(exe, root, desktop)
            run.wait_value(client, "MessageInput", later)
            assert "ChatDraftRecoverySurface" in client.req("rects")["bounds"]
            return {"earlier": earlier, "later": later}
        finally:
            client.stop()


def check_unsent_edits(exe, desktop):
    """Observe the file before navigation or a normal close can flush the editor."""
    with tempfile.TemporaryDirectory(prefix="localai-unsent-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        path = root / "local-chat/data/sessions.json"
        file = root / "甲.txt"
        file.write_text("附件原文", encoding="utf-8")
        past = ["甲旧问题", "甲旧答复"]
        peer = "乙独有"
        pending = "待取回的甲稿"

        def configure(directory):
            (directory / "local-chat/data/ui-language.txt").write_text("zh-CN", encoding="utf-8")
            run.put(path, dict(version=1, activeId="A", sessions=[
                session("B", ["乙问", "乙答"], draftInput=peer),
                session("A", past, draftInput="甲手改", draftAttachmentPaths=[str(file)],
                        pendingRecoveries=[dict(input=pending, isFailedSubmission=True)])]))

        def saved(text, *, swapped=False):
            doc = wait_json(path, lambda d: find(d)["draftInput"] == text, seconds=6)
            assert doc["activeId"] == "A" and len(doc["sessions"]) == 2, doc
            owner, other = find(doc), find(doc, "B")
            assert owner["title"] == other["title"] and other["draftInput"] == peer, other
            assert [m["content"] for m in owner["history"]] == past, owner
            assert [m["content"] for m in other["history"]] == ["乙问", "乙答"], other
            assert [m["text"] for m in owner["transcript"]] == past, owner
            assert [m["text"] for m in other["transcript"]] == ["乙问", "乙答"], other
            assert owner["draftAttachmentPaths"] == ([] if swapped else [str(file)]), owner
            kept, = owner["pendingRecoveries"]
            assert kept["input"] == ("展开后续写" if swapped else pending), kept
            assert kept["attachmentPaths"] == ([str(file)] if swapped else []), kept
            assert kept["isFailedSubmission"] is (not swapped), kept
            return doc

        def save_warning():
            return ("ChatWorkspaceStatus" in client.req("rects")["bounds"]
                    and "会话保存失败" in client.req("value", "ChatWorkspaceStatus")["value"])

        client = _open(exe, root, desktop, configure)
        try:
            run.wait_value(client, "MessageInput", "甲手改")
            client.set_value("MessageInput", "粘贴正文")
            saved("粘贴正文")
            # Keep typing until an intermediate draft has reached the file.
            for i in range(1, 25):
                text = f"粘贴正文，修改第{i}次"
                client.set_value("MessageInput", text)
                checkpoint = find(run.get(path))["draftInput"]
                if checkpoint != "粘贴正文":
                    break
            assert checkpoint in [f"粘贴正文，修改第{j}次" for j in range(1, i + 1)], checkpoint
            before = saved(text)
            # Append through the focused text box, then release the file without editing again.
            with path.open("rb"):
                _at_end(client, "MessageInput")
                client.window_text("续")
                run.wait_value(client, "MessageInput", text + "续")
                wait_until(client, save_warning)
                assert run.get(path) == before
            saved(text + "续")
            wait_until(client, lambda: not save_warning())
            client.set_value("MessageInput", "")
            saved("")
            client.set_value("MessageInput", "切换前最后一笔")
            client.select("SessionPicker", "B")
            run.wait_value(client, "MessageInput", peer)
            switched = run.get(path)
            assert switched["activeId"] == "B" and find(switched, "B")["draftInput"] == peer, switched
            assert find(switched)["draftInput"] == "切换前最后一笔", switched
            client.select("SessionPicker", "A")
            run.wait_value(client, "MessageInput", "切换前最后一笔")
            client.click("ExpandChatInputButton")
            client.set_value("ExpandedEditorText", "展开后续写")
            before = saved("展开后续写")
            client.click("ExpandedEditorCloseButton")
            # Deny replacement of this fixture only. The exchange stays in memory.
            with path.open("rb"):
                _restore_inline(client)
                run.wait_value(client, "MessageInput", pending)
                wait_until(client, save_warning)
                assert run.get(path) == before
            saved(pending, swapped=True)
            client.ensure_running()
            client.stop()  # No normal-close save.
            client = _open(exe, root, desktop)
            run.wait_value(client, "MessageInput", pending)
            saved(pending, swapped=True)
            _restore_inline(client)
            run.wait_value(client, "MessageInput", "展开后续写")
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"]
            restored = run.get(path)
            assert find(restored)["draftAttachmentPaths"] == [str(file)] and find(restored, "B")["draftInput"] == peer
            assert find(restored)["pendingRecoveries"][0]["input"] == pending
            return dict(checkpoint=checkpoint, latest=text, reopened=pending, recovered="展开后续写")
        finally:
            client.stop()


def check_browse_edits(exe, desktop, out, *, attachments_only=False):
    """Keep a hand-edited preview and checkpoint attachment-only changes after a failed write."""
    with tempfile.TemporaryDirectory(prefix="browse-", dir=out) as tmp:
        root = run.picker_root(tmp)
        path = root / "local-chat/data/sessions.json"
        first, extra, peer = root / "A.txt", root / "A2.txt", root / "B.txt"
        for item in (first, extra, peer):
            item.write_text(item.stem, encoding="utf-8")
        draft, other, preview = "甲手改稿", "乙独立稿", "甲原提问"
        history = {"A": [preview, "甲原回答"], "B": ["乙原提问", "乙原回答"]}
        trace = []

        def configure(directory):
            (directory / "local-chat/data/ui-language.txt").write_text("zh-CN", encoding="utf-8")
            run.put(path, dict(version=1, activeId="A", sessions=[
                session("A", history["A"], draftInput=draft, draftAttachmentPaths=[str(first)]),
                session("B", history["B"], draftInput=other, draftAttachmentPaths=[str(peer)])]))

        def saved(step, active, text, files):
            expected = [str(p) for p in files]
            try:
                doc = wait_json(path, lambda d: d["activeId"] == active and find(d)["draftInput"] == text
                                and find(d)["draftAttachmentPaths"] == expected, seconds=5)
            except AssertionError as error:
                raise AssertionError((step, active, text, expected, run.get(path))) from error
            a, b = find(doc), find(doc, "B")
            assert len(doc["sessions"]) == 2 and a["title"] == b["title"] == "同名测试", doc
            assert b["draftInput"] == other and b["draftAttachmentPaths"] == [str(peer)], b
            for row in (a, b):
                assert [m["content"] for m in row["history"]] == history[row["id"]], row
                assert [m["text"] for m in row["transcript"]] == history[row["id"]], row
            trace.append(dict(step=step, active=doc["activeId"], draft=a["draftInput"],
                              files=[Path(p).name for p in a["draftAttachmentPaths"]]))
            run.put(out / "browse-edits.json", trace)

        def warning():
            return ("ChatWorkspaceStatus" in client.req("rects")["bounds"]
                    and "会话保存失败" in client.req("value", "ChatWorkspaceStatus")["value"])

        def change_files(button, picked, files, *, switch=False):
            before = run.get(path)
            with path.open("rb"):  # Allow reads, deny replacement of only this fixture.
                client.click(button)
                if picked is not None:
                    result = run.drive_native_file_picker(client, picked)
                    assert result == "selected", result
                wait_until(client, warning)
                if switch:
                    client.req("select", "SessionPicker", "B")
                assert run.get(path) == before, button
            # No typing, navigation or normal close to flush a missing retry.
            run.wait_value(client, "MessageInput", other if switch else preview)
            saved(button, "B" if switch else "A", preview, files)
            wait_until(client, lambda: not warning())

        def edit_preview():
            client.req("seedRecall", "MessageInput", preview)
            for edit in (False, True):
                recalled = _arrow(client, "MessageInput", run.con.VK_UP)
                assert recalled == preview, recalled
                client.click("ExpandChatInputButton")
                run.wait_value(client, "ExpandedEditorText", preview)
                if edit:
                    _at_end(client, "ExpandedEditorText")
                    client.window_text("改")
                    run.wait_value(client, "ExpandedEditorText", preview + "改")
                    client.window_key(run.con.VK_BACK)
                    run.wait_value(client, "ExpandedEditorText", preview)
                    saved("edited while expanded", "A", preview, [first])
                client.click("ExpandedEditorCloseButton")
                expected = preview if edit else draft
                actual = _arrow(client, "MessageInput", run.con.VK_DOWN)
                assert actual == expected, (edit, actual, expected)
                saved("edited" if edit else "preview only", "A", expected, [first])

        client = _open(exe, root, desktop, configure)
        try:
            run.wait_value(client, "MessageInput", draft)
            if attachments_only:  # Isolate the attachment failure on an older build.
                client.set_value("MessageInput", preview)
                saved("text checkpoint", "A", preview, [first])
            else:
                edit_preview()
            # The text checkpoint has finished. Each subsequent change
            # must reach disk on its own, with no change to the body.
            change_files("RemoveChatAttachment_0", None, [])
            change_files("AttachChatFileButton", extra, [extra])
            change_files("ReselectChatAttachment_0", first, [first])
            change_files("AttachChatFileButton", extra, [first, extra], switch=True)
            client.ensure_running()
            client.stop()  # Do not let a normal close repair an unsaved draft.
            client = _open(exe, root, desktop)
            run.wait_value(client, "MessageInput", other)
            saved("reopen", "B", preview, [first, extra])
            wait_until(client, lambda: peer.name in client.info("RemoveChatAttachment_0")["accessibleName"])
            client.select("SessionPicker", "A")
            run.wait_value(client, "MessageInput", preview)
            saved("return", "A", preview, [first, extra])
            for i, item in enumerate((first, extra)):
                wait_until(client, lambda: item.name in client.info(f"RemoveChatAttachment_{i}")["accessibleName"])

            # Deny the one-second retry too. Another idle interval after release
            # must not write anything until a new user action triggers a save.
            before = run.get(path)
            with path.open("rb"):
                client.click("RemoveChatAttachment_1")
                wait_until(client, warning)
                time.sleep(1.5)
                assert warning() and run.get(path) == before
            time.sleep(1.5)
            assert warning() and run.get(path) == before
            client.select("SessionPicker", "B")
            run.wait_value(client, "MessageInput", other)
            saved("save after exhausted retry", "B", preview, [first])
            return trace
        finally:
            client.stop()


def main(exe, out, case=None):
    """Run the private-desktop test and leave a concise receipt for the release check."""
    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAIDraftReturn" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    report = {"status": "FAIL", "sha256": run.sha(exe)}
    try:
        if case is None:
            report["exchange"] = check_inline_draft_return(exe, desktop, out)
            report["unsent"] = check_unsent_edits(exe, desktop)
        report["case"] = case or "all"
        report["browseEdits"] = check_browse_edits(exe, desktop, out, attachments_only=case == "attachments")
        report["status"] = "PASS"
    finally:
        desktop[1].CloseDesktop()
        (out / "receipt.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--case", choices=("edits", "attachments"),
                        help="Run just the combined draft edits or isolate the attachment-only regression.")
    args = parser.parse_args()
    main(args.exe, args.out, args.case)
