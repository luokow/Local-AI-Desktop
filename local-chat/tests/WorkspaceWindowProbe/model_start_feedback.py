"""Verify model-start feedback through the real workspace buttons on a private desktop."""
import argparse
import json
from pathlib import Path
import re
import tempfile
import time
import traceback

import operations
import chat_continuity as chat
import design_parity
import run


BUTTON = "ComposerModelButton"
ACTION = "QuickModel_Action"
PERSISTENT_STATUS = {"QwenStatusText", "VideoModelStatusText", "QwenStatusBorder", "VideoStatusBorder"}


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
    return {"button": client.info(BUTTON)}


def check_power_hint(client, button, *, busy=False, retry=False):
    """Inspect the real popup independently of physical pointer delivery."""
    def read():
        return client.req("model-power", button, "read")

    before = read()
    assert not before["open"] and before["enabled"], before
    assert before["itemStatus"] and before["itemStatus"] in before["text"], before
    assert before["help"] == before["text"] and "右键" in before["help"] and before["accessibleName"], before
    # FontIcon can contain its own TextBlock. No visible action caption.
    assert before["accessibleName"] in before["visibleText"], before
    assert before["itemStatus"] not in before["visibleText"] and "\ue7e8" not in before["glyphs"], before
    if busy:
        assert not before["hostHint"], before
        assert before["progress"] or "\ue917" in before["glyphs"], before
        assert not operations.open_model_menu(client)["enabled"], before
        client.req("close-flyout", BUTTON)
    else:
        assert not before["progress"] and not before["hostHint"], before
        assert ("\ue72c" in before["glyphs"]) == retry, before
    try:
        client.req("model-power", button, "open")
        shown = wait_until(lambda: popup if (popup := read())["open"] and
                           before["text"] in popup["popupText"] else None, seconds=2, diagnostic=read)
    finally:
        client.req("model-power", button, "close")
    wait_until(lambda: not (popup := read())["open"] and not popup["popupText"], seconds=2, diagnostic=read)
    return {"control": before, "popupText": shown["popupText"], "closed": True}


def wait_starting(client, role):
    expected_status = f"{role}模型正在启动"

    def observed():
        current = state(client)
        button = current["button"]
        action = operations.open_model_menu(client)
        client.req("close-flyout", BUTTON)
        if (button["enabled"] and button["itemStatus"] == expected_status
            and expected_status in button["tooltip"] and "左键" in button["tooltip"]
            and "右键" in button["tooltip"] and not action["enabled"]):
            bounds = client.req("rects")["bounds"]
            assert not PERSISTENT_STATUS.intersection(bounds), bounds
            button_bounds = bounds[BUTTON]
            assert button_bounds["w"] > 32 and button_bounds["h"] >= 31 and "StartTextModelPageButton" not in bounds, bounds
            current["position"] = {"button": button_bounds}
            return current
        return None

    return wait_until(observed, diagnostic=lambda: state(client))


def preparation_clock(client, request):
    """While the model health check is held, observe two live ticks and no delivery."""
    def read():
        text = client.info("ChatWorkspaceStatus")["text"]
        if request.exists():
            raise AssertionError("Chat was sent before the model was ready")
        match = re.fullmatch(r"正在准备回复… +([0-9]{2,}):([0-5][0-9]):([0-5][0-9])", text)
        if not match:
            raise AssertionError(f"Expected preparation and elapsed time, got {text!r}")
        hours, minutes, seconds = map(int, match.groups())
        return text, hours * 3600 + minutes * 60 + seconds

    initial, start = read()

    def next_tick():
        text, elapsed = read()
        if elapsed < start:
            raise AssertionError(f"Preparation clock went backwards: {initial!r} -> {text!r}")
        return text if elapsed > start else None

    return {"initial": initial, "later": wait_until(next_tick, seconds=5, diagnostic=read),
            "submittedWhileStarting": False}


def click_again_while_disabled(client):
    try:
        client.req("context-menu-open", BUTTON)
        client.req("click", ACTION)
        return {"accepted": True, "after": state(client)}
    except RuntimeError as error:
        return {"accepted": False, "error": str(error), "after": state(client)}
    finally:
        client.req("close-flyout", BUTTON)


def run_home_start(client, root, output, report):
    bounds = client.req("rects")["bounds"]
    assert {"ChatEmptyState", "ComposerModelButton", "TextModelSummaryText"} <= bounds.keys()
    assert not PERSISTENT_STATUS.intersection(bounds), bounds
    assert "ComposerModelName" not in bounds
    assert "ChatHomeModelStatus" not in bounds
    assert "ChatTaskStatusSurface" not in bounds
    report["idleHint"] = check_power_hint(client, BUTTON)
    marker = root / "delay-model-health"
    marker.touch()
    try:
        operations.click_model_action(client, "提前加载模型")
        home = wait_starting(client, "聊天")["button"]
        client.shot(output / "manual-home-start.png")
        client.select("SessionPicker", "chat-history")
        assert "ChatHomeModelStatus" not in client.req("rects")["bounds"]
        report["home"] = {"waiting": home, "history": wait_starting(client, "聊天")}
    finally:
        marker.unlink(missing_ok=True)
    operations.wait_model_action(client, "释放当前模型")
    assert "ChatTaskStatusSurface" not in client.req("rects")["bounds"], "startup echoed above the transcript"
    operations.click_model_action(client, "释放当前模型")
    operations.wait_model_action(client, "提前加载模型")
    # Switching conversations during startup must not leave a stale notice.
    wait_until(lambda: "ChatTaskStatusSurface" not in client.req("rects")["bounds"])
    bounds = client.req("rects")["bounds"]
    assert {"ComposerModelButton", "TextModelSummaryText"} <= bounds.keys()
    assert "ComposerModelName" not in bounds
    assert "ChatHomeModelStatus" not in bounds
    assert not design_parity.session_header_errors("chat", bounds)


def run_slow_start(client, root, page, role, report):
    client.click(page)
    if page == "HanhuaModeItem":
        client.select("HanhuaSessionPicker", "hanhua-history")
    bounds = client.req("rects")["bounds"]
    assert BUTTON in bounds and not PERSISTENT_STATUS.intersection(bounds), state(client)
    operations.wait_model_action(client, "提前加载模型")
    marker = root / "delay-model-health"
    marker.touch()
    try:
        operations.click_model_action(client, "提前加载模型")
        starting = wait_starting(client, role)
        repeated = click_again_while_disabled(client)
        assert repeated["after"]["button"]["enabled"]
        assert repeated["after"]["button"]["itemStatus"] == starting["button"]["itemStatus"]
        report[role] = {"starting": starting, "repeatedClick": repeated}
        report[role]["busyHint"] = check_power_hint(client, BUTTON, busy=True)
    finally:
        marker.unlink(missing_ok=True)
    ready = operations.wait_model_action(client, "释放当前模型")
    if page == "ChatModeItem":
        # Stay in the initiating conversation. Switching to another session
        # can hide a transient service address even when it is still emitted.
        visible = client.req("rects")["bounds"]
        assert "ChatTaskStatusSurface" not in visible, "startup echoed above the transcript"
        report[role]["sameSessionReadyWithoutNotice"] = True
    final = state(client)
    assert final["button"]["itemStatus"] in (f"{role}模型已启动", f"{role}模型已复用"), final
    assert final["button"]["itemStatus"] in final["button"]["tooltip"] and "左键" in final["button"]["tooltip"], final
    report[role]["ready"] = {"button": ready, "itemStatus": final["button"]["itemStatus"]}
    report[role]["runningHint"] = check_power_hint(client, BUTTON)
    operations.click_model_action(client, "释放当前模型")
    operations.wait_model_action(client, "提前加载模型")


def run_failure(client, root, report):
    client.click("HanhuaModeItem")
    operations.wait_model_action(client, "提前加载模型")
    for stale_pid in root.glob("listener-*.pid"):
        stale_pid.unlink()
    marker = root / "delay-model-health"
    marker.touch()
    try:
        operations.click_model_action(client, "提前加载模型")
        starting = wait_starting(client, "填字")
        pid_path = wait_until(lambda: next(root.glob("listener-*.pid"), None))
        pid = int(pid_path.read_text())
        (root / f"exit-fixture-{pid}").touch()
        def failure_state():
            action = operations.open_model_menu(client)
            client.req("close-flyout", BUTTON)
            # The service may exit while the menu is opening. Check the button
            # after the retry action appears, never against a pre-menu sample.
            return state(client) if action["label"] == "重试加载模型" else None
        failed = wait_until(failure_state, diagnostic=lambda: state(client))
        assert failed["button"]["enabled"], failed
        assert failed["button"]["itemStatus"] == "填字模型启动失败", failed
        assert "填字模型启动失败" in failed["button"]["tooltip"], failed
        report["failure"] = {"starting": starting, "failed": failed}
        report["failure"]["retryHint"] = check_power_hint(client, BUTTON, retry=True)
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
            waiting["clock"] = preparation_clock(client, request)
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
            action = operations.open_model_menu(client)
            client.req("close-flyout", BUTTON)
            assert action["label"] == "重试加载模型" and final["button"]["itemStatus"] == "聊天模型启动失败", final
        else:
            assert final["button"]["itemStatus"] not in ("聊天模型正在启动", "聊天模型启动失败"), final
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
