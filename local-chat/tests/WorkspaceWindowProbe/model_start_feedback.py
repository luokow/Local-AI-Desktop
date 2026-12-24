"""Verify model-start feedback through the real workspace buttons on a private desktop."""
import argparse
import json
from pathlib import Path
import tempfile
import time
import traceback

import operations
import chat_continuity as chat
import design_parity
import run


BUTTON = "StartTextModelPageButton"
STATUS = "QwenStatusText"


def configure(root):
    operations.prepare_services(root)
    settings_path = root / "local-chat/data/settings.json"
    settings = run.get(settings_path)
    settings["hanhua_fill_profile_id"] = "sakura-galtransl-7b-v3-7"
    settings["startup_model"] = "none"
    run.put(settings_path, settings)
    run.put(settings_path.with_name("reading-layout.json"), {"NavigationDock": "top"})
    path = settings_path.with_name("sessions.json")
    doc = run.get(path)
    next(item for item in doc["sessions"] if item["id"] == doc["activeId"])["draftInput"] = ""
    run.put(path, doc)


def wait_until(predicate, seconds=8, diagnostic=None):
    deadline = time.monotonic() + seconds
    observed = None
    while time.monotonic() < deadline:
        observed = predicate()
        if observed:
            return observed
        time.sleep(.06)
    last = diagnostic() if diagnostic else observed
    raise AssertionError(f"Timed out waiting for expected feedback. Last observation: {last!r}")


def state(client):
    return {"button": client.info(BUTTON), "status": client.info(STATUS)}


def wait_starting(client, role):
    expected_status = f"• {role}模型正在启动"

    def observed():
        current = state(client)
        button, status = current["button"], current["status"]
        if (
            button["label"] == "模型启动中" and not button["enabled"]
            and status["visible"] and status["text"] == expected_status):
            bounds = client.req("rects")["bounds"]
            status_bounds, button_bounds = bounds[STATUS], bounds[BUTTON]
            assert status_bounds["x"] + status_bounds["w"] <= button_bounds["x"], bounds
            current["position"] = {"status": status_bounds, "button": button_bounds}
            return current
        return None

    return wait_until(observed, diagnostic=lambda: state(client))


def click_again_while_disabled(client):
    try:
        client.req("click", BUTTON)
        return {"accepted": True, "after": state(client)}
    except RuntimeError as error:
        return {"accepted": False, "error": str(error), "after": state(client)}


def run_home_start(client, root, output, report):
    assert "ChatEmptyState" in client.req("rects")["bounds"]
    marker = root / "delay-model-health"
    marker.touch()
    try:
        client.click("MoreActionsButton")
        client.req("click", "ModelStartFromComposer")
        home_id = "ChatHomeModelStatus"
        wait_until(lambda: home_id in client.req("rects")["bounds"])
        home = client.info(home_id)
        assert home["visible"] and home["text"] == "• 聊天模型正在启动", home
        client.shot(output / "manual-home-start.png")
        client.select("SessionPicker", "chat-history")
        assert home_id not in client.req("rects")["bounds"]
        report["home"] = {"waiting": home, "history": wait_starting(client, "聊天")}
    finally:
        marker.unlink(missing_ok=True)
    operations.wait_button(client, BUTTON, "关闭模型")
    client.click(BUTTON)
    operations.wait_button(client, BUTTON, "启动模型")


def run_slow_start(client, root, page, role, report):
    client.click(page)
    if page == "HanhuaModeItem":
        client.select("HanhuaSessionPicker", "hanhua-history")
    assert {BUTTON, STATUS} <= client.req("rects")["bounds"].keys(), state(client)
    operations.wait_button(client, BUTTON, "启动模型")
    marker = root / "delay-model-health"
    marker.touch()
    try:
        client.req("click", BUTTON)
        starting = wait_starting(client, role)
        repeated = click_again_while_disabled(client)
        assert repeated["after"]["button"]["label"] == "模型启动中"
        assert not repeated["after"]["button"]["enabled"]
        assert repeated["after"]["status"]["text"] == starting["status"]["text"]
        report[role] = {"starting": starting, "repeatedClick": repeated}
    finally:
        marker.unlink(missing_ok=True)
    ready = operations.wait_button(client, BUTTON, "关闭模型")
    final = state(client)
    assert final["status"]["text"] in (f"• {role}模型已启动", f"• {role}模型已复用"), final
    report[role]["ready"] = {"button": ready, "status": final["status"]}
    client.click(BUTTON)
    operations.wait_button(client, BUTTON, "启动模型")


def run_failure(client, root, report):
    client.click("HanhuaModeItem")
    operations.wait_button(client, BUTTON, "启动模型")
    for stale_pid in root.glob("listener-*.pid"):
        stale_pid.unlink()
    marker = root / "delay-model-health"
    marker.touch()
    try:
        client.req("click", BUTTON)
        starting = wait_starting(client, "填字")
        pid_path = wait_until(lambda: next(root.glob("listener-*.pid"), None))
        pid = int(pid_path.read_text())
        (root / f"exit-fixture-{pid}").touch()
        def failure_state():
            current = state(client)
            return current if current["button"]["label"] == "重新启动模型" else None
        failed = wait_until(failure_state, diagnostic=lambda: state(client))
        assert failed["button"]["enabled"], failed
        assert failed["status"]["text"] == "× 填字模型启动失败", failed
        report["failure"] = {"starting": starting, "failed": failed}
    finally:
        marker.unlink(missing_ok=True)


def first_turn_recovery(executable, output, case):
    """Hold startup before the first answer, not an already-running stream."""
    def configure_chat(root):
        run.put(root / "local-chat/data/reading-layout.json", {"NavigationDock": "top"})
        return [chat.session("A", []), chat.named("B", "历史记录", "旧问题", "正常的回复")]

    with chat.fixture(executable, configure_chat) as (client, root, doc, request):
        marker = root / "delay-model-health"
        marker.touch()
        try:
            text = "夜雨里，船家为什么要在桨上系一串铃铛？"
            client.set_value("MessageInput", text)
            client.req("click", "SendButton")
            pid = wait_until(lambda: next(root.glob("listener-*.pid"), None), seconds=12)
            waiting = wait_starting(client, "聊天")
            assert not design_parity.session_header_errors("chat", client.req("rects")["bounds"], expect_notice=True)
            assert client.info("ChatWorkspaceStatus")["text"] == "正在准备回复…"
            if case == "cancel":
                client.click("SendButton")
            else:
                # Only this private, loopback-only fixture process sees the file.
                (root / ("exit-fixture-" + pid.read_text().strip())).touch()
            wait_until(lambda: "ChatEmptyState" in client.req("rects")["bounds"], seconds=12)
            chat.committed(doc, lambda a: a.get("draftInput") == text and not a["history"])
            assert client.req("value", "MessageInput")["value"] == text
            assert "已恢复" in client.info("ChatWorkspaceStatus")["text"]
            assert not request.exists(), "interrupted startup delivered a message"
            client.shot(output / f"first-{case}.png")
        finally:
            marker.unlink(missing_ok=True)
        client.select("SessionPicker", "B")
        final = state(client)
        assert final["button"]["enabled"]
        if case == "exit":
            assert final["button"]["label"] == "重新启动模型" and final["status"]["text"] == "× 聊天模型启动失败", final
        else:
            assert final["status"]["text"] not in ("• 聊天模型正在启动", "× 聊天模型启动失败"), final
        return {"waiting": waiting, "recovered": True, "history": final}


def check(executable, output):
    report = {"status": "RUNNING", "exe": str(executable)}
    output.mkdir(parents=True, exist_ok=True)
    run.put(output / "receipt.json", report)
    desktop = None
    client = None
    try:
        name = "LocalAiModelFeedback" + run.uuid.uuid4().hex[:8]
        desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
        with tempfile.TemporaryDirectory(prefix="localai-model-feedback-", ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            client = run.Client(executable, root, False, history=True, desktop=desktop)
            client.start(configure)
            client.resize(960, 740)
            operations.wait_for_workspace(client)
            run_home_start(client, root, output, report)
            run_slow_start(client, root, "ChatModeItem", "聊天", report)
            run_slow_start(client, root, "HanhuaModeItem", "填字", report)
            run_failure(client, root, report)
            client.stop()
            client = None
        for case in ("cancel", "exit"):
            report[case] = first_turn_recovery(executable, output, case)
        report["status"] = "PASS"
        return report
    except Exception as error:
        report.update(status="FAIL", error=str(error), trace=traceback.format_exc())
        raise
    finally:
        run.put(output / "receipt.json", report)
        if client:
            client.stop()
        if desktop:
            run.close_desktop(desktop[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    arguments = parser.parse_args()
    check(arguments.exe, arguments.out)
