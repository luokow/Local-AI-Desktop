"""Real-window checks for retaining and exchanging failed chat submissions."""

from pathlib import Path
import tempfile

import run
from operations import wait_for_workspace
from window_layout import normal_close


def _open_client(exe, root, desktop, prepare=None):
    client = run.Client(exe, root, False, desktop=desktop)
    try:
        client.start(configure=prepare)
        wait_for_workspace(client)
        client.resize(1100, 800)
        return client
    except Exception:
        client.stop()
        raise


def _open_recovery_menu(client):
    client.click("ChatInputInfoButton")
    assert client.info("RestoreFailedChatSubmissionButton")["enabled"]
    client.click("RestoreFailedChatSubmissionButton")
    return client.info("RestoreSavedChatSubmissionItem_0")


def _restore_first_available(client):
    item = _open_recovery_menu(client)
    assert item["control"] == "MenuFlyoutItem", item
    client.click("RestoreSavedChatSubmissionItem_0")


def check_failed_submission_recovery_menu(exe, desktop):
    """Exchange two real composer drafts, then prove the recovery slot survives restart.

    The unavailable-model state is represented by the same persisted failed-submission
    record written by MainPage. The menu actions and both attachment chips are exercised
    in the real window; this avoids needing a model process solely to force an error.
    """
    with tempfile.TemporaryDirectory(prefix="localai-chat-recovery-menu-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        failed_attachment = root / "first-failed.txt"
        newer_attachment = root / "second-draft.txt"
        failed_attachment.write_text("first failed attachment", encoding="utf-8")
        newer_attachment.write_text("second draft attachment", encoding="utf-8")
        failed_prompt = "第一次失败的请求"
        newer_prompt = "第二份已编辑草稿"

        def prepare(directory):
            session = {
                "id": "chat-recovery",
                "isDefaultTitle": True,
                "draftInput": newer_prompt,
                "draftAttachmentPaths": [str(newer_attachment)],
                "pendingRecoveries": [{
                    "input": failed_prompt,
                    "attachmentPaths": [str(failed_attachment)],
                    "isFailedSubmission": True,
                }],
            }
            run.put(directory / "local-chat/data/sessions.json", {
                "version": 1,
                "activeId": "chat-recovery",
                "sessions": [session],
            })

        client = _open_client(exe, root, desktop, prepare)
        try:
            run.wait_value(client, "MessageInput", newer_prompt)
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"], "newer attachment chip is absent"
            _restore_first_available(client)
            run.wait_value(client, "MessageInput", failed_prompt)
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"], "failed attachment chip was not restored"
            normal_close(client)

            saved = next(item for item in run.get(root / "local-chat/data/sessions.json")["sessions"]
                         if item["id"] == "chat-recovery")
            assert saved["draftInput"] == failed_prompt
            assert saved["draftAttachmentPaths"] == [str(failed_attachment)]
            assert saved["pendingRecoveries"][0]["input"] == newer_prompt
            assert saved["pendingRecoveries"][0]["attachmentPaths"] == [str(newer_attachment)]

            client = _open_client(exe, root, desktop)
            run.wait_value(client, "MessageInput", failed_prompt)
            _restore_first_available(client)
            run.wait_value(client, "MessageInput", newer_prompt)
            assert "ChatAttachmentsHost" in client.req("rects")["bounds"], "newer attachment chip was not restored after restart"
            normal_close(client)
            return {"failed": failed_prompt, "newer": newer_prompt}
        finally:
            client.stop()
