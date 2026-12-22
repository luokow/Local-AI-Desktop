"""Verify reading position through two gated private loopback streams."""

import argparse
import json
from pathlib import Path
import tempfile
import time
import traceback

import win32con as con
import win32service as svc

import operations
import run


LINE_TOLERANCE_DIP = 32


def prepare_stream_fixture(root):
    operations.prepare_services(root)
    settings_path = root / "local-chat/data/settings.json"
    settings = run.get(settings_path)
    settings["stream_responses"] = True
    run.put(settings_path, settings)
    (root / "enable-stream-reading").touch()


def wait_for_file(path, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(.05)
    raise AssertionError(f"Timed out waiting for fixture signal: {path.name}")


def wait_for_scrollable(client):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        state = client.req("transcript-scroll-state")
        if state["maximum"] > 80:
            return state
        time.sleep(.06)
    raise AssertionError("stream did not produce a scrollable response")


def start_chat_fixture(client):
    operations.wait_for_workspace(client)
    client.click("ChatModeItem")
    if "StartTextModelPageButton" in client.req("rects")["bounds"]:
        operations.wait_button(client, "StartTextModelPageButton", "启动模型")
        client.click("StartTextModelPageButton")
        operations.wait_button(client, "StartTextModelPageButton", "关闭模型")
        return
    # The blank composer hosts model commands in its visible overflow menu.
    # Its labels are populated when the flyout opens.
    client.click("MoreActionsButton")
    operations.wait_button(client, "ModelStartFromComposer", "启动模型")
    client.click("ModelStartFromComposer")
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        client.click("MoreActionsButton")
        info = client.info("ModelStartFromComposer")
        client.req("close-flyout", "MoreActionsButton")
        time.sleep(.2)
        if info["enabled"] and info["label"] == "关闭模型":
            return
    raise AssertionError(f"Chat model did not become ready in the composer: {info}")


def reset_stream_gate(root):
    for name in ("stream-awaiting-finish", "stream-continue"):
        (root / name).unlink(missing_ok=True)


def send_until_ready(client, root, prompt):
    reset_stream_gate(root)
    client.set_value("MessageInput", prompt)
    client.click("SendButton")
    wait_for_file(root / "stream-awaiting-finish")
    return wait_for_scrollable(client)


def complete_stream(root):
    (root / "stream-continue").touch()


def assistant_body_for_prompt(root, prompt):
    data = json.loads((root / "local-chat/data/sessions.json").read_text(encoding="utf-8"))
    active_id = data["activeId"]
    session = next(item for item in data["sessions"] if item["id"] == active_id)
    transcript = session["transcript"]
    for index, turn in enumerate(transcript[:-1]):
        if turn.get("label") != "你" or turn.get("text") != prompt:
            continue
        reply = transcript[index + 1]
        body = reply.get("text")
        if isinstance(body, str) and "最终一段。" in body:
            return body[-80:]
    return None


def wait_for_completed_generation(client, root, prompt):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        marker = assistant_body_for_prompt(root, prompt)
        if marker:
            status = client.req("value", "ChatWorkspaceStatus")["value"]
            return {"workspaceStatus": status, "finalBodyMarker": marker}
        time.sleep(.08)
    raise AssertionError(f"The persisted assistant body did not finish for {prompt!r}")


def wait_for_stable_scroll_geometry(client):
    deadline = time.monotonic() + 5
    stable = 0
    previous = None
    while time.monotonic() < deadline:
        state = client.req("transcript-scroll-state")
        geometry = (state["offset"], state["maximum"])
        if previous and all(abs(now - before) <= .5 for now, before in zip(geometry, previous)):
            stable += 1
            if stable >= 4:
                return state
        else:
            stable = 0
        previous = geometry
        time.sleep(.1)
    raise AssertionError(f"Transcript geometry did not settle after completion: {previous}")


def check(executable, output):
    output.mkdir(parents=True, exist_ok=True)
    report = {"status": "FAIL", "sha256": run.sha(executable)}
    desktop_name = "LocalAIStreamReading" + run.uuid.uuid4().hex[:8]
    desktop = (desktop_name, svc.CreateDesktop(desktop_name, 0, con.MAXIMUM_ALLOWED, None))
    client = None
    try:
        with tempfile.TemporaryDirectory(prefix="localai-stream-reading-", ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            client = run.Client(executable, root, False, desktop=desktop)
            client.start(configure=prepare_stream_fixture)
            client.resize(720, 640)
            start_chat_fixture(client)

            middle_prompt = "mid-reply reading position"
            initial = send_until_ready(client, root, middle_prompt)
            middle_before = client.req("scroll-transcript-offset", value=str(initial["maximum"] * .45))
            assert middle_before["returnToLatestAvailable"], middle_before
            complete_stream(root)
            middle_completion = wait_for_completed_generation(client, root, middle_prompt)
            middle_after = wait_for_stable_scroll_geometry(client)
            middle_error = abs(middle_after["offset"] - middle_before["offset"])
            assert middle_error <= LINE_TOLERANCE_DIP, (middle_before, middle_after, middle_error)
            report["middle"] = {
                "before": middle_before,
                "after": middle_after,
                "offsetErrorDip": middle_error,
                "toleranceDip": LINE_TOLERANCE_DIP,
                "completion": middle_completion,
            }

            client.click("NewSessionButton")
            tail_prompt = "return to latest before completion"
            send_until_ready(client, root, tail_prompt)
            client.req("scroll-transcript-offset", value="0")
            before_click = client.req("transcript-scroll-state")
            assert before_click["returnToLatestAvailable"], before_click
            client.click("GoToLatestTranscriptButton")
            after_click = client.req("transcript-scroll-state")
            click_distance = after_click["maximum"] - after_click["offset"]
            assert click_distance <= 2 and not after_click["returnToLatestAvailable"], after_click
            complete_stream(root)
            tail_completion = wait_for_completed_generation(client, root, tail_prompt)
            tail_after = wait_for_stable_scroll_geometry(client)
            tail_distance = tail_after["maximum"] - tail_after["offset"]
            assert tail_distance <= LINE_TOLERANCE_DIP, (after_click, tail_after, tail_distance)
            report["tail"] = {
                "beforeClick": before_click,
                "afterButtonClick": after_click,
                "after": tail_after,
                "distanceFromMaximumAfterDip": tail_distance,
                "toleranceDip": LINE_TOLERANCE_DIP,
                "completion": tail_completion,
            }

            client.click("NewSessionButton")
            opt_out_prompt = "scroll away after returning to latest"
            opt_out_initial = send_until_ready(client, root, opt_out_prompt)
            client.req("scroll-transcript-offset", value="0")
            assert client.req("transcript-scroll-state")["returnToLatestAvailable"]
            client.click("GoToLatestTranscriptButton")
            opted_in = client.req("transcript-scroll-state")
            assert opted_in["maximum"] - opted_in["offset"] <= 2, opted_in
            client.req(
                "scroll-transcript-offset", value=str(opt_out_initial["maximum"] * .45))
            opt_out_before = client.req("transcript-scroll-state")
            assert opt_out_before["returnToLatestAvailable"], opt_out_before
            complete_stream(root)
            opt_out_completion = wait_for_completed_generation(client, root, opt_out_prompt)
            opt_out_after = wait_for_stable_scroll_geometry(client)
            opt_out_error = abs(opt_out_after["offset"] - opt_out_before["offset"])
            assert opt_out_error <= LINE_TOLERANCE_DIP, (opt_out_before, opt_out_after, opt_out_error)
            report["optOutAfterLatest"] = {
                "afterButtonClick": opted_in,
                "before": opt_out_before,
                "after": opt_out_after,
                "offsetErrorDip": opt_out_error,
                "toleranceDip": LINE_TOLERANCE_DIP,
                "completion": opt_out_completion,
            }
            report["status"] = "PASS"
    except Exception as error:
        report["error"] = str(error)
        report["trace"] = traceback.format_exc()
        raise
    finally:
        if client:
            client.stop()
        desktop[1].CloseDesktop()
        run.put(output / "receipt.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check(args.exe, args.out)
