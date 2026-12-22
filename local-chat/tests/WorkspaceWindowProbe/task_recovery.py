"""Check recovery through real editor, submit and exit controls using disposable drafts."""
import argparse
from pathlib import Path
import tempfile
import time
import json

import close_prompt
from overlay_theme import enter_video_studio
import chat_recovery_menu
import run
from operations import wait_for_workspace
from footer_actions import menu_item
from window_layout import normal_close


def open_client(exe, root, desktop, prepare=None):
    client = run.Client(exe, root, False, desktop=desktop)
    try:
        client.start(configure=prepare)
        wait_for_workspace(client)
        client.resize(1100, 800)
        return client
    except Exception:
        client.stop()
        raise


def check_editor(exe, desktop, page, collapse):
    video = page == "video"
    editor = "VideoPromptInput" if video else "MessageInput"
    expand = "ExpandVideoInputButton" if video else "ExpandChatInputButton"
    final_text = "修订后的草稿 B"
    with tempfile.TemporaryDirectory(prefix="localai-editor-recovery-", ignore_cleanup_errors=True) as tmp:
        client = open_client(exe, Path(tmp), desktop)
        try:
            if video:
                client.click("VideoModeItem")
                enter_video_studio(client)
            client.set_value(editor, "原草稿 A")
            client.click(expand)
            client.set_value("ExpandedEditorText", final_text)
            if collapse:
                client.click("ExpandedEditorCloseButton")
                run.wait_value(client, editor, final_text)
            else:
                run.gui.PostMessage(client.hwnd, run.con.WM_CLOSE, 0, 0)
                close_prompt.wait_for_close_prompt(client)
                client.click("CloseCancelButton")
                run.wait_value(client, "ExpandedEditorText", final_text)
            normal_close(client)
            client = open_client(exe, Path(tmp), desktop)
            if video:
                client.click("VideoModeItem")
            return run.wait_value(client, editor, final_text)
        finally:
            client.stop()


def check_retry(exe, desktop):
    prompt = "请核对修订通知"
    with tempfile.TemporaryDirectory(prefix="localai-retry-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        attachment = root / "修订通知.txt"
        attachment.write_text("报告会改为16:30", encoding="utf-8")
        def prepare(directory):
            # Exercise the recent row on the persistent side rail explicitly.
            layout = directory / "local-chat/data/reading-layout.json"
            run.put(layout, {**run.get(layout), "NavigationDock": "left"})
            draft = dict(id="retry", isDefaultTitle=True, draftInput=prompt, draftAttachmentPaths=[str(attachment)])
            run.put(directory / "local-chat/data/sessions.json", dict(version=1, activeId="retry", sessions=[draft]))
        client = open_client(exe, root, desktop, prepare)
        try:
            run.wait_value(client, "MessageInput", prompt)
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"]
            client.click("NewSessionButton")
            recent = "RailHistory_Chat_retry"
            assert prompt in client.info(recent)["accessibleName"]
            client.click(recent)
            assert client.req("selected", "SessionPicker")["id"] == "retry"
            run.wait_value(client, "MessageInput", prompt)
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"]
            client.click("SendButton")
            deadline = time.monotonic() + 18
            while time.monotonic() < deadline:
                # The status is collapsed between sending and the first model update.
                if ("ChatWorkspaceStatus" in client.req("rects")["bounds"]
                        and "失败" in client.req("value", "ChatWorkspaceStatus")["value"]):
                    break
                time.sleep(.12)
            else:
                raise AssertionError("The intentionally unavailable model did not fail")
            run.wait_value(client, "MessageInput", prompt)
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"], "The attachment was dropped after failure"
            normal_close(client)
            item = next(s for s in run.get(root / "local-chat/data/sessions.json")["sessions"] if s["id"] == "retry")
            assert item["draftInput"] == prompt and item["draftAttachmentPaths"] == [str(attachment)]
            return attachment.name
        finally:
            client.stop()


def check_english_exit(exe, desktop):
    with tempfile.TemporaryDirectory(prefix="localai-english-exit-", ignore_cleanup_errors=True) as tmp:
        def prepare(directory):
            (directory / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")
        client = open_client(exe, Path(tmp), desktop, prepare)
        try:
            run.gui.PostMessage(client.hwnd, run.con.WM_CLOSE, 0, 0)
            close_prompt.wait_for_close_prompt(client)
            body = client.req("value", "ClosePromptMessage")["value"]
            hint = client.req("value", "CloseStopModelHint")["value"]
            assert "exit" in body.lower() and "model" in hint.lower(), (body, hint)
            return [body, hint]
        finally:
            client.stop()


def _save_reply_snapshot(client, destination, reply, *, known_status=None):
    """Record the observable state before a picker or status failure is cleaned up."""
    if known_status is not None:
        status = known_status
    else:
        try:
            status = (client.req("value", "ChatWorkspaceStatus").get("value")
                      if "ChatWorkspaceStatus" in client.req("rects")["bounds"] else None)
        except Exception as error:  # The diagnostic must not hide the original assertion.
            status = f"<unavailable: {type(error).__name__}: {error}>"
    item = {"status": status, "destination": str(destination), "exists": destination.exists()}
    try:
        item["visibleDialogCount"] = sum(
            1 for hwnd in client.desk.EnumDesktopWindows()
            if run.gui.IsWindowVisible(hwnd) and run.gui.GetClassName(hwnd) == "#32770")
    except (AttributeError, run.pywintypes.error):
        item["visibleDialogCount"] = None
    if item["exists"]:
        try:
            actual = destination.read_text(encoding="utf-8-sig")
            item.update(bytes=destination.stat().st_size, contentMatches=(actual == reply))
        except Exception as error:
            item["readError"] = f"{type(error).__name__}: {error}"
    return item


def check_save_reply(exe, desktop, evidence):
    reply = "## 最终安排\n\n16:30 在柳杉室集合。"
    with tempfile.TemporaryDirectory(prefix="localai-save-reply-", ignore_cleanup_errors=True) as tmp:
        root = run.picker_root(tmp)
        evidence.update(status="FAIL", expectedStatus=f"已保存：{root / '会议安排.md'}")

        def prepare(directory):
            transcript = [dict(label="你", text="请核对内部草稿。"), dict(label="Qwen", text=reply)]
            session = dict(id="export", title="会议", transcript=transcript)
            run.put(directory / "local-chat/data/sessions.json", dict(version=1, activeId="export", sessions=[session]))

        client = open_client(exe, root, desktop, prepare)
        try:
            assert client.info("AssistantMessageCopyAction")["textArgument"] == reply
            menu_item(client, "MoreActionsButton", "ExportConversationButton", "导出对话")
            client.click("ExportConversationButton")
            run.drive_native_folder_picker(client)
            run.wait_value(client, "ChatWorkspaceStatus", "已取消导出。")
            menu_item(client, "MoreActionsButton", "SaveLatestReplyButton", "另存最新回复…")
            client.click("SaveLatestReplyButton")
            destination = root / "会议安排.md"
            evidence["picker"] = run.drive_native_folder_picker(client, destination)
            # The installed export probe already allows this native save operation
            # twelve seconds.  Keep the same observable status condition here.
            saved_status = run.wait_value(client, "ChatWorkspaceStatus", f"已保存：{destination}", seconds=12)
            evidence["afterStatus"] = _save_reply_snapshot(client, destination, reply, known_status=saved_status)
            assert destination.read_text(encoding="utf-8-sig") == reply
            evidence["status"] = "PASS"
            print("Save reply verified:", json.dumps(evidence), flush=True)
            return destination.name
        except Exception:
            evidence["failureSnapshot"] = _save_reply_snapshot(client, root / "会议安排.md", reply)
            print("Save reply diagnostics:", json.dumps(evidence), flush=True)
            raise
        finally:
            client.stop()


def check_save_reply_only(exe, out):
    """Run the reported sequence alone and preserve evidence for a failed save."""
    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAISaveReply" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    report = {"status": "FAIL", "sha256": run.sha(exe)}
    try:
        report["saveDiagnostics"] = {}
        report["savedReply"] = check_save_reply(exe, desktop, report["saveDiagnostics"])
        report["status"] = "PASS"
    finally:
        desktop[1].CloseDesktop()
        run.put(out / "receipt.json", report)


def main(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAITaskRecovery" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    report = dict(status="FAIL", sha256=run.sha(exe), editors={})
    try:
        for page in ("chat", "video"):
            for collapse in (False, True):
                key = f"{page}-{'collapse' if collapse else 'direct'}"
                report["editors"][key] = check_editor(exe, desktop, page, collapse)
        report["retriedAttachment"] = check_retry(exe, desktop)
        report["savedSubmissions"] = chat_recovery_menu.check_failed_submission_recovery_menu(exe, desktop)
        report["englishExit"] = check_english_exit(exe, desktop)
        report["saveDiagnostics"] = {}
        report["savedReply"] = check_save_reply(exe, desktop, report["saveDiagnostics"])
        report["status"] = "PASS"
    finally:
        desktop[1].CloseDesktop()
        run.put(out / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--save-reply-only", action="store_true")
    args = parser.parse_args()
    if args.save_reply_only:
        check_save_reply_only(args.exe, args.out)
    else:
        main(args.exe, args.out)
