"""Verify model-start feedback through the real workspace buttons on a private desktop."""
import argparse
import json
from pathlib import Path
import tempfile
import time
import traceback

import operations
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


def run_slow_start(client, root, page, role, report):
    client.click(page)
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
            client = run.Client(executable, root, False, desktop=desktop)
            client.start(configure)
            client.resize(960, 740)
            operations.wait_for_workspace(client)
            rail = client.req("rail-guidance")
            report["navigationRail"] = rail["modes"]
            run_slow_start(client, root, "ChatModeItem", "聊天", report)
            run_slow_start(client, root, "HanhuaModeItem", "填字", report)
            run_failure(client, root, report)
        report["status"] = "PASS"
    except Exception as error:
        report.update(status="FAIL", error=str(error), trace=traceback.format_exc())
        raise
    finally:
        run.put(output / "receipt.json", report)
        if client:
            client.stop()
        if desktop:
            desktop[1].CloseDesktop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    arguments = parser.parse_args()
    check(arguments.exe, arguments.out)
