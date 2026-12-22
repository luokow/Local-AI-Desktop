"""Exercise deletion and clearing of disposable chat history through installed UI controls."""

import argparse
import tempfile
import time
import traceback
from pathlib import Path

import run
from footer_actions import menu_item
from operations import wait_for_workspace


def wait_until(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.08)
    raise AssertionError("Timed out waiting for conversation history to persist")


def prepare(root):
    sessions = {
        "version": 1,
        "activeId": "remove",
        "sessions": [
            {
                "id": "keep",
                "title": "保留的计划",
                "isDefaultTitle": False,
                "draftInput": "保留草稿",
                "history": [{"role": "user", "content": "保留的提问"}],
                "transcript": [{"label": "你", "text": "保留的提问"}],
            },
            {
                "id": "remove",
                "title": "删除的计划",
                "isDefaultTitle": False,
                "draftInput": "待删除草稿",
                "history": [{"role": "user", "content": "应被删除的提问"}],
                "transcript": [{"label": "你", "text": "应被删除的提问"}],
            },
        ],
    }
    run.put(root / "local-chat" / "data" / "sessions.json", sessions)


def run_journey(exe, root, desktop, out):
    client = run.Client(exe, root, False, desktop=desktop)
    sessions_path = root / "local-chat" / "data" / "sessions.json"
    try:
        client.start(configure=prepare)
        wait_for_workspace(client)
        client.resize(960, 740)

        assert client.req("selected", "SessionPicker")["id"] == "remove"
        assert client.info("DeleteSessionButton")["enabled"]
        client.click("DeleteSessionButton")
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        time.sleep(.28)
        assert client.req("selected", "SessionPicker")["id"] == "remove"
        client.click("DeleteSessionButton")
        assert client.req("dialog-choice", "primary")["result"] == "Primary"
        time.sleep(.36)

        def deletion_saved():
            document = run.get(sessions_path)
            return document["activeId"] == "keep" and [s["id"] for s in document["sessions"]] == ["keep"]

        wait_until(deletion_saved)
        assert client.req("selected", "SessionPicker")["id"] == "keep"
        assert client.req("value", "MessageInput")["value"] == "保留草稿"
        assert not client.info("DeleteSessionButton")["enabled"], "The final remaining chat can still be deleted"
        client.shot(out / "after-delete.png")

        clear_item = menu_item(client, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
        client.click("ClearConversationButton")
        assert client.req("dialog-choice", "cancel")["result"] == "None"
        time.sleep(.28)
        menu_item(client, "MoreActionsButton", "ClearConversationButton", "清空当前会话")
        client.click("ClearConversationButton")
        assert client.req("dialog-choice", "primary")["result"] == "Primary"
        time.sleep(.36)

        def clear_saved():
            session = run.get(sessions_path)["sessions"][0]
            return (session["id"] == "keep" and session["title"] == "新会话"
                    and session.get("isDefaultTitle") is True and not session["history"]
                    and not session["transcript"] and session["draftInput"] == "保留草稿")

        wait_until(clear_saved)
        assert client.req("selected", "SessionPicker")["id"] == "keep"
        assert client.req("value", "MessageInput")["value"] == "保留草稿", (
            "Clearing a conversation discarded its unsent draft")
        client.shot(out / "after-clear.png")
        client.stop()
        client = run.Client(exe, root, False, desktop=desktop)
        client.start()
        wait_for_workspace(client)
        assert client.req("selected", "SessionPicker")["id"] == "keep"
        assert client.req("value", "MessageInput")["value"] == "保留草稿", (
            "The cleared session did not preserve its draft after restart")
        return {"deleted": "remove", "remaining": "keep", "clearMenu": clear_item}
    finally:
        client.stop()


def main(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    name = "LocalAIHistory" + run.uuid.uuid4().hex[:8]
    desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
    receipt = {"status": "FAIL", "sha256": run.sha(exe)}
    try:
        with tempfile.TemporaryDirectory(prefix="localai-history-management-", ignore_cleanup_errors=True) as temp:
            receipt["journey"] = run_journey(exe, Path(temp), desktop, out)
        receipt["status"] = "PASS"
    finally:
        desktop[1].CloseDesktop()
        run.put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        main(args.exe, args.out)
    except Exception:
        args.out.mkdir(parents=True, exist_ok=True)
        run.put(args.out / "receipt.json", {"status": "FAIL", "exception": traceback.format_exc()})
        raise
