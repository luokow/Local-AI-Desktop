"""Check that a failed edit-and-regenerate keeps the old conversation branch."""

import argparse
import json
from pathlib import Path
import tempfile
import time
import traceback

import run
from operations import prepare_services, wait_for_workspace
from window_layout import normal_close


def _seed_session(root):
    session = {
        "id": "edit-history",
        "title": "编辑回退验收",
        "history": [
            {"role": "user", "content": "第一问"},
            {"role": "assistant", "content": "第一答"},
            {"role": "user", "content": "第二问"},
            {"role": "assistant", "content": "第二答"},
        ],
        "transcript": [
            {"label": "你", "text": "第一问"},
            {"label": "Qwen", "text": "第一答"},
            {"label": "你", "text": "第二问"},
            {"label": "Qwen", "text": "第二答"},
        ],
    }
    run.put(root / "local-chat/data/sessions.json", {
        "version": 1, "activeId": "edit-history", "sessions": [session],
    })


def _seed_success_session(root):
    prepare_services(root)
    _seed_session(root)


def _wait_for_failed_request(client, data):
    deadline = time.monotonic() + 22
    while time.monotonic() < deadline:
        # The notice is absent between clearing the previous message and
        # asynchronous model failure. Only a visible failure completes the wait.
        if "ChatWorkspaceStatus" not in client.req("rects")["bounds"]:
            time.sleep(.12)
            continue
        status = client.req("value", "ChatWorkspaceStatus")["value"]
        session = run.get(data)["sessions"][0]
        if "失败" in status or "Could not" in status:
            return status, session
        time.sleep(.12)
    raise AssertionError("The deliberately unavailable text model did not report failure")


def _reply_visible_after_reading_to_end(client, reply):
    """Treat a reopened conversation as a reader would, rather than querying an unrealized list item."""
    initial_scroll = client.req("transcript-scroll-state")
    initial_bounds = client.req("rects")["bounds"].get("TranscriptList")
    initial_reply = client.req("text-bounds", value=reply)
    reached_end = client.req("scroll-transcript-bottom")
    tail_scroll = client.req("transcript-scroll-state")
    reply_bounds = client.req("text-bounds", value=reply)
    viewport = client.req("rects")["bounds"].get("TranscriptList")
    visible = (initial_bounds is not None and viewport is not None
               and reached_end["offset"] >= reached_end["maximum"] - 1
               and reply_bounds["found"])
    if visible:
        visible = (reply_bounds["x"] >= viewport["x"]
                   and reply_bounds["x"] + reply_bounds["w"] <= viewport["x"] + viewport["w"]
                   and reply_bounds["y"] >= viewport["y"]
                   and reply_bounds["y"] + reply_bounds["h"] <= viewport["y"] + viewport["h"])
    return {
        "visible": visible,
        "initialScroll": initial_scroll,
        "initialViewport": initial_bounds,
        "initialReplyBounds": initial_reply,
        "tailScroll": tail_scroll,
        "tailViewport": viewport,
        "replyBounds": reply_bounds,
    }


def _persisted_session(data):
    session = run.get(data)["sessions"][0]
    return {
        "id": session.get("id"),
        "title": session.get("title"),
        "history": [row.get("content") for row in session.get("history", [])],
        "transcript": [row.get("text") for row in session.get("transcript", [])],
    }


def verify_failed_regeneration(exe, expect_old_loss, close_before_failure):
    with tempfile.TemporaryDirectory(prefix="localai-edit-regenerate-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        name = "LocalAIEditRegenerate" + run.uuid.uuid4().hex[:8]
        desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
        client = run.Client(exe, root, False, desktop=desktop)
        try:
            client.start(configure=_seed_session)
            wait_for_workspace(client)
            client.resize(1100, 800)
            client.click("EditUserMessageButton")
            client.set_value("EditUserMessageInput", "第一问已修改")
            client.click("RegenerateUserMessageButton")
            # Regeneration may spend a long time starting a real model. Its
            # proposed branch must not reach disk before it has a response.
            during_start = run.get(root / "local-chat/data/sessions.json")["sessions"][0]
            if close_before_failure:
                normal_close(client)
                status = "closed while model startup was pending"
                failed = run.get(root / "local-chat/data/sessions.json")["sessions"][0]
            else:
                status, failed = _wait_for_failed_request(client, root / "local-chat/data/sessions.json")
            history = failed.get("history", [])
            transcript = failed.get("transcript", [])
            kept_later_turn = any(row.get("content") == "第二答" for row in history)
            kept_later_visible = any(row.get("text") == "第二答" for row in transcript)
            visible_geometry = (None if close_before_failure
                                else _reply_visible_after_reading_to_end(client, "第二答"))
            visible = False if visible_geometry is None else visible_geometry["visible"]
            result = {
                "status": status,
                "historyCount": len(history),
                "transcriptCount": len(transcript),
                "duringStartHistoryCount": len(during_start.get("history", [])),
                "duringStartTranscriptCount": len(during_start.get("transcript", [])),
                "keptLaterTurn": kept_later_turn,
                "keptLaterVisible": kept_later_visible,
                "visibleLaterReply": visible,
                "visibleLaterReplyGeometry": visible_geometry,
                "editedDraft": "" if close_before_failure else client.req("value", "MessageInput")["value"],
            }
            client.stop()
            reopened = run.Client(exe, root, False, desktop=desktop)
            try:
                reopened.start(preserve_settings=True)
                wait_for_workspace(reopened)
                result["reopenedLaterReplyGeometry"] = _reply_visible_after_reading_to_end(reopened, "第二答")
                result["reopenedLaterReply"] = result["reopenedLaterReplyGeometry"]["visible"]
                result["reopenedEditedDraft"] = reopened.req("value", "MessageInput")["value"]
                result["reopenedPersistedSession"] = _persisted_session(root / "local-chat/data/sessions.json")
            finally:
                reopened.stop()
            if expect_old_loss:
                assert not kept_later_turn and not kept_later_visible, result
                assert not result["reopenedLaterReply"], result
            else:
                assert result["duringStartHistoryCount"] == 4 and result["duringStartTranscriptCount"] == 4, result
                assert kept_later_turn and kept_later_visible, result
                if not close_before_failure:
                    assert visible and result["editedDraft"] == "第一问已修改", result
                assert result["reopenedLaterReply"] and result["reopenedEditedDraft"] == "第一问已修改", result
            return result
        finally:
            client.stop()
            run.close_desktop(desktop[1])


def _wait_for_file(path, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(.08)
    raise AssertionError(f"Timed out waiting for {path.name}")


def verify_successful_regeneration(exe):
    """Exercise the complete commit path against the private loopback model fixture."""
    with tempfile.TemporaryDirectory(prefix="localai-edit-regenerate-success-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        name = "LocalAIEditRegenerateSuccess" + run.uuid.uuid4().hex[:8]
        desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
        client = run.Client(exe, root, False, desktop=desktop)
        try:
            client.start(configure=_seed_success_session)
            wait_for_workspace(client)
            client.resize(1100, 800)
            client.click("EditUserMessageButton")
            client.set_value("EditUserMessageInput", "first-edited")
            client.click("RegenerateUserMessageButton")
            request_path = root / "chat-request-body.json"
            _wait_for_file(request_path)
            request = json.loads(request_path.read_text(encoding="utf-8"))
            messages = request.get("messages", [])
            message_text = [item.get("content", "") for item in messages if isinstance(item, dict)]
            # Editing the first round must send its new wording, not the old
            # branch or its later rounds. The fixture delays its reply until
            # this assertion has observed the actual request body.
            assert "first-edited" in message_text, messages
            assert "第一问" not in message_text and "第二问" not in message_text, messages
            (root / "reply-to-chat").touch()
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                if client.req("contains", "private-window-ok")["contains"]:
                    break
                time.sleep(.1)
            else:
                raise AssertionError("The controlled model reply was not committed")
            saved = run.get(root / "local-chat/data/sessions.json")["sessions"][0]
            history = saved.get("history", [])
            transcript = saved.get("transcript", [])
            assert [row.get("content") for row in history] == ["first-edited", "private-window-ok"], saved
            assert [row.get("text") for row in transcript] == ["first-edited", "private-window-ok"], saved
            client.stop()
            reopened = run.Client(exe, root, False, desktop=desktop)
            try:
                reopened.start(preserve_settings=True)
                wait_for_workspace(reopened)
                result = _reply_visible_after_reading_to_end(reopened, "private-window-ok")
                assert result["visible"], result
                assert not reopened.req("contains", "第二答")["contains"]
            finally:
                reopened.stop()
            return {
                "requestContainsEditedPrompt": True,
                "requestExcludesOldBranch": True,
                "savedHistory": [row.get("content") for row in history],
                "savedTranscript": [row.get("text") for row in transcript],
                "reopenedReplacement": True,
                "reopenedReplacementGeometry": result,
            }
        finally:
            client.stop()
            run.close_desktop(desktop[1])


def verify_close_during_pending_regeneration(exe, expect_old_loss):
    """Close only after the controlled model has received, but not answered, the request."""
    with tempfile.TemporaryDirectory(prefix="localai-edit-regenerate-close-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        name = "LocalAIEditRegenerateClose" + run.uuid.uuid4().hex[:8]
        desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
        client = run.Client(exe, root, False, desktop=desktop)
        try:
            client.start(configure=_seed_success_session)
            wait_for_workspace(client)
            client.resize(1100, 800)
            client.click("EditUserMessageButton")
            client.set_value("EditUserMessageInput", "first-edited")
            client.click("RegenerateUserMessageButton")
            _wait_for_file(root / "chat-request-body.json")
            normal_close(client)
            saved = run.get(root / "local-chat/data/sessions.json")["sessions"][0]
            history = saved.get("history", [])
            transcript = saved.get("transcript", [])
            kept_later_turn = any(row.get("content") == "第二答" for row in history)
            kept_later_visible = any(row.get("text") == "第二答" for row in transcript)
            reopened = run.Client(exe, root, False, desktop=desktop)
            try:
                reopened.start(preserve_settings=True)
                wait_for_workspace(reopened)
                reopened_geometry = _reply_visible_after_reading_to_end(reopened, "第二答")
                reopened_later = reopened_geometry["visible"]
                reopened_draft = reopened.req("value", "MessageInput")["value"]
                reopened_persisted = _persisted_session(root / "local-chat/data/sessions.json")
            finally:
                reopened.stop()
            result = {
                "requestWasPending": True,
                "keptLaterTurn": kept_later_turn,
                "keptLaterVisible": kept_later_visible,
                "reopenedLaterReply": reopened_later,
                "reopenedLaterReplyGeometry": reopened_geometry,
                "reopenedEditedDraft": reopened_draft,
                "reopenedPersistedSession": reopened_persisted,
            }
            if expect_old_loss:
                assert not kept_later_turn and not kept_later_visible and not reopened_later, result
            else:
                assert kept_later_turn and kept_later_visible and reopened_later, result
                assert reopened_draft == "first-edited", result
            return result
        finally:
            client.stop()
            run.close_desktop(desktop[1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expect-old-loss", action="store_true")
    parser.add_argument("--close-before-failure", action="store_true", help="Run only the pending-start close branch.")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "FAIL", "executable": str(args.exe)}
    try:
        if args.close_before_failure:
            receipt["closeDuringStart"] = verify_close_during_pending_regeneration(args.exe, args.expect_old_loss)
        else:
            receipt["failure"] = verify_failed_regeneration(args.exe, args.expect_old_loss, False)
            # Keep the direct-exit regression in the normal installed-candidate
            # run: it is the case an in-memory rollback cannot protect.
            receipt["closeDuringStart"] = verify_close_during_pending_regeneration(args.exe, args.expect_old_loss)
            if not args.expect_old_loss:
                receipt["success"] = verify_successful_regeneration(args.exe)
        receipt["status"] = "PASS"
    except Exception as error:
        receipt["error"] = str(error)
        receipt["trace"] = traceback.format_exc()
        raise
    finally:
        run.put(args.out / "receipt.json", receipt)


if __name__ == "__main__":
    main()
