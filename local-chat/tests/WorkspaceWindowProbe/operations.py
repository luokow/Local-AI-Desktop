"""Drive the real workspace controls with loopback-only, private model processes."""
import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
import traceback
import urllib.request
import win32api

import run
import explorer_probe

COMPOSER_MODEL = "ComposerModelButton"
MODEL_ACTION = "QuickModel_Action"
VIDEO_FREE = "QuickModel_FreeVideo"


def open_model_menu(client, item=MODEL_ACTION):
    """Open the actual ComposerModelButton ContextFlyout and return one item."""
    # A preceding poll may have left the native flyout up.  Close it before
    # reopening so a page change or later click is never intercepted by it.
    client.req("close-flyout", COMPOSER_MODEL)
    client.req("context-menu-open", COMPOSER_MODEL)
    deadline = time.monotonic() + 2
    last = None
    while time.monotonic() < deadline:
        try:
            last = client.info(item)
            return last
        except RuntimeError:
            time.sleep(.06)
    raise AssertionError(f"Composer model menu did not expose {item}: {last}")


def wait_model_action(client, label, seconds=18):
    limit = time.monotonic() + seconds
    last = None
    while time.monotonic() < limit:
        last = open_model_menu(client)
        if last.get("enabled") and last.get("label") == label:
            client.req("close-flyout", COMPOSER_MODEL)
            return last
        client.req("close-flyout", COMPOSER_MODEL)
        time.sleep(.13)
    raise AssertionError(f"Expected an enabled {label} composer action: {last}")


def click_model_action(client, label):
    wait_model_action(client, label)
    action = open_model_menu(client)
    assert action["enabled"] and action["label"] == label, action
    client.click(MODEL_ACTION)
    return action


def prepare_services(root):
    settings_file = root / "local-chat/data/settings.json"
    settings = run.get(settings_file)
    settings["stream_responses"] = False
    run.put(settings_file, settings)
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    text_exe = root / "llama-server.exe"
    compiled = subprocess.run([str(compiler), "/nologo", "/target:exe", f"/out:{text_exe}",
                               str(run.HERE / "fixtures/service/ModelFixture.cs")],
                              encoding="mbcs", errors="replace", capture_output=True)
    if compiled.returncode:
        raise RuntimeError(f"Model fixture compilation failed:\n{compiled.stdout}{compiled.stderr}")
    comfy = root / "test-comfy"
    python = comfy / ".venv/Scripts/python.exe"
    python.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(text_exe, python)
    (comfy / "main.py").touch()
    path = root / "runtime/video-model-profiles.json"
    profiles = run.get(path)
    profiles["profiles"][0]["Service"].update(comfyUiRoot=str(comfy), outputDirectory=str(comfy / "output"))
    run.put(path, profiles)
    (root / "enable-model-fixture").touch()


def wait_button(client, id, label, seconds=18):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        info = client.info(id)
        if info.get("enabled") and label == info.get("label"):
            return info
        time.sleep(.13)
    raise AssertionError(f"Expected an enabled {label} button: {info}")


def wait_for_workspace(client):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if client.req("workspace-ready")["loaded"]:
            return
        time.sleep(.15)
    raise AssertionError("The workspace did not finish initializing")


def listening(port):
    with socket.socket() as connection:
        connection.settimeout(.3)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def open_folder_from_settings(client, button, target, success_message):
    before = explorer_probe.windows(client)
    try:
        client.click(button)
        view = explorer_probe.finish(client, before, target)
    except Exception as exc:
        raise explorer_probe.ExplorerError(f"Opening {target} failed: {exc}") from exc
    assert client.req("contains", success_message)["contains"], success_message
    return dict(view, windowsAccepted=True)


def open_logs(client):
    return open_folder_from_settings(client, "OpenLogsDirectorySetting", client.dir / "local-chat/logs", "已打开日志目录。")


def model_cycle(client, out, mode, port, record):
    start = "启动视频服务" if mode == "video" else "提前加载模型"
    stop = "停止视频服务" if mode == "video" else "释放当前模型"
    retry_stop = "重试停止视频服务" if mode == "video" else "重试释放模型"
    client.click(run.MODES[mode][0])
    wait_model_action(client, start)
    assert not listening(port), f"Unexpected listener on private {mode} port before start"
    click_model_action(client, start)
    ready = wait_model_action(client, stop)
    if mode == "video":
        free = open_model_menu(client, VIDEO_FREE)
        assert free["enabled"] and free["label"] == "释放显存", free
        client.click(VIDEO_FREE)
        free_marker = client.dir / "video-free-request"
        deadline = time.monotonic() + 5
        while not free_marker.exists() and time.monotonic() < deadline:
            time.sleep(.06)
        assert free_marker.exists(), "The owned video service did not receive /free"
        body = free_marker.read_text(encoding="utf-8")
        assert run.json.loads(body) == {"unload_models": True, "free_memory": True} and listening(port), body
        record["memoryReleasedWithServiceRunning"] = True
        ready = wait_model_action(client, stop)
    pid = int((client.dir / f"listener-{port}.pid").read_text())
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{port}/{'system_stats' if mode == 'video' else 'health'}", timeout=2) as response:
        assert response.status == 200
    if mode == "chat":
        client.click("HanhuaModeItem")
        wait_model_action(client, "提前加载模型")
        assert listening(port), "Switching pages closed a running chat model"
        client.click("ChatModeItem")
        wait_model_action(client, stop)
        client.set_value("MessageInput", "Private lifecycle check")
        client.click("SendButton")
        deadline = time.monotonic() + 10
        while not (client.dir / "chat-request-received").exists() and time.monotonic() < deadline:
            time.sleep(.07)
        assert (client.dir / "chat-request-received").exists(), "The installed chat did not send the test turn"
        active_action = open_model_menu(client)
        assert not active_action["enabled"], active_action
        client.req("close-flyout", COMPOSER_MODEL)
        assert listening(port), "The close action interrupted an active chat request"
        (client.dir / "reply-to-chat").touch()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not client.req("contains", "private-window-ok")["contains"]:
            time.sleep(.1)
        assert client.req("contains", "private-window-ok")["contains"], "No completed reply in the actual transcript"
        wait_model_action(client, stop)
    client.shot(out / f"{mode}-model-ready.png")
    process = win32api.OpenProcess(run.con.SYNCHRONIZE, False, pid)
    try:
        if mode == "video":
            active_job = client.dir / "private-video-job"
            active_job.touch()
            try:
                click_model_action(client, stop)
                wait_model_action(client, retry_stop)
                assert run.event.WaitForSingleObject(process, 0) == run.con.WAIT_TIMEOUT
            finally:
                active_job.unlink()
        click_model_action(client, retry_stop if mode == "video" else stop)
        stopped = wait_model_action(client, start)
        assert run.event.WaitForSingleObject(process, 3000) == run.con.WAIT_OBJECT_0 and not listening(port), (mode, pid)
    finally:
        process.Close()
    record[mode] = dict(pid=pid, port=port, ready=ready, stopped=stopped)


def verify_replaced_listener(client, port, receipt):
    """A different model can replace a crashed listener between showing Ready and clicking Close."""
    client.click("ChatModeItem")
    wait_model_action(client, "提前加载模型")
    click_model_action(client, "提前加载模型")
    wait_model_action(client, "释放当前模型")
    pid = int((client.dir / f"listener-{port}.pid").read_text())
    owned = win32api.OpenProcess(run.con.SYNCHRONIZE, False, pid)
    try:
        (client.dir / f"exit-fixture-{pid}").touch()
        assert run.event.WaitForSingleObject(owned, 3000) == run.con.WAIT_OBJECT_0
    finally:
        owned.Close()
    other = subprocess.Popen([str(client.dir / "llama-server.exe"), "--port", str(port),
                              "--alias", "different-private-model"],
                             env=dict(os.environ, LOCAL_AI_FRAME_TEST=str(client.dir)),
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        until = time.monotonic() + 4
        while not listening(port) and time.monotonic() < until:
            time.sleep(.07)
        assert listening(port)
        click_model_action(client, "释放当前模型")
        refusal = wait_model_action(client, "重试释放模型")
        assert other.poll() is None and listening(port), "The replacement service was terminated"
    finally:
        (client.dir / f"exit-fixture-{other.pid}").touch()
        other.wait(timeout=4)
    click_model_action(client, "重试释放模型")
    recovered = wait_model_action(client, "提前加载模型")
    receipt["replacedListener"] = dict(rejected=refusal, recovered=recovered, replacementSurvived=True)


def prepare_shared_profile(root):
    prepare_services(root)
    settings_file = root / "local-chat/data/settings.json"
    settings = run.get(settings_file)
    profiles = run.get(root / "runtime/model-profiles.json")["profiles"]
    settings["hanhua_fill_profile_id"] = profiles[0]["id"]
    run.put(settings_file, settings)


def verify_independent_service_switch(client, ports, receipt):
    released = {}
    receipt["independentServices"] = {"released": released}
    for previous, active in (("chat", "hanhua"), ("hanhua", "chat")):
        client.click(run.MODES[previous][0])
        wait_model_action(client, "提前加载模型")
        click_model_action(client, "提前加载模型")
        wait_model_action(client, "释放当前模型")
        client.click(run.MODES[active][0])
        wait_model_action(client, "提前加载模型")
        click_model_action(client, "提前加载模型")
        wait_model_action(client, "释放当前模型")
        assert listening(ports[active]) and not listening(ports[previous])
        client.click(run.MODES[previous][0])
        role = "聊天" if previous == "chat" else "填字"
        observed = released[previous] = {}
        try:
            wait_model_action(client, "提前加载模型")
        finally:
            observed.update(button=client.info(COMPOSER_MODEL),
                            running=listening(ports[previous]), otherRunning=listening(ports[active]))
        assert not observed["running"] and observed["otherRunning"], observed
        assert observed["button"]["itemStatus"] == f"{role}模型已释放", observed
        assert f"{role}模型已释放" in observed["button"]["tooltip"], observed
        assert f"左键" in observed["button"]["tooltip"] and f"{role}模型已释放" in observed["button"]["tooltip"], observed
        client.click(run.MODES[active][0])
        wait_model_action(client, "释放当前模型")
        click_model_action(client, "释放当前模型")
        wait_model_action(client, "提前加载模型")
    receipt["independentServices"]["buttonsFollowRunningModel"] = True


def verify_resident_video(client, receipt):
    service = run.get(client.dir / "runtime/video-model-profiles.json")["profiles"][0]["Service"]
    root = Path(service["comfyUiRoot"])
    port = service["port"]
    client.click("VideoModeItem")
    wait_model_action(client, "启动视频服务")
    for main in (client.dir / "other-project/main.py", root / "main.py"):
        other = subprocess.Popen([str(root / ".venv/Scripts/python.exe"), str(main), "--listen",
                                  "127.0.0.1", "--port", str(port)],
                                 env=dict(os.environ, LOCAL_AI_FRAME_TEST=str(client.dir)),
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 4
            while not listening(port) and time.monotonic() < deadline:
                time.sleep(.06)
            assert listening(port)
            click_model_action(client, "启动视频服务")
            wait_model_action(client, "停止视频服务")
            click_model_action(client, "停止视频服务")
            if main.parent == root:
                wait_model_action(client, "启动视频服务")
                other.wait(timeout=3)
                assert not listening(port)
            else:
                wait_model_action(client, "重试停止视频服务")
                assert other.poll() is None
        finally:
            if other.poll() is None:
                (client.dir / f"exit-fixture-{other.pid}").touch()
                other.wait(timeout=4)
        if main.parent != root:
            click_model_action(client, "重试停止视频服务")
            wait_model_action(client, "启动视频服务")
    receipt["residentVideo"] = dict(matchingProjectStopped=True, otherProjectPreserved=True)


def verify_shared_service(client, receipt):
    profile = run.get(client.dir / "runtime/model-profiles.json")["profiles"][0]
    port = profile["service"]["port"]
    alias = profile["service"]["model_alias"]
    for start, stop in (("ChatModeItem", "HanhuaModeItem"), ("HanhuaModeItem", "ChatModeItem")):
        client.click(start)
        wait_model_action(client, "提前加载模型")
        click_model_action(client, "提前加载模型")
        wait_model_action(client, "释放当前模型")
        client.click(stop)
        wait_model_action(client, "释放当前模型")
        assert listening(port)
        click_model_action(client, "释放当前模型")
        wait_model_action(client, "提前加载模型")
        assert not listening(port)
        client.click(start)
        wait_model_action(client, "提前加载模型")
    client.click("ChatModeItem")
    # Simulate the configured chat service left resident by a previous session.
    other = subprocess.Popen([str(client.dir / "llama-server.exe"), "--port", str(port), "--alias", alias],
                             env=dict(os.environ, LOCAL_AI_FRAME_TEST=str(client.dir)),
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline = time.monotonic() + 4
        while not listening(port) and time.monotonic() < deadline:
            time.sleep(.06)
        assert listening(port)
        click_model_action(client, "提前加载模型")
        wait_model_action(client, "释放当前模型")
        click_model_action(client, "释放当前模型")
        wait_model_action(client, "提前加载模型")
        other.wait(timeout=3)
        assert not listening(port)
    finally:
        if other.poll() is None:
            (client.dir / f"exit-fixture-{other.pid}").touch()
            other.wait(timeout=4)
    receipt["sharedService"] = dict(closedFromBothPages=True, matchingResidentModelStopped=True)


def inspect(exe, out, root, receipt):
    name = "LocalAIOperations" + run.uuid.uuid4().hex[:8]
    desk = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    client = run.Client(exe, root, False, history=True, desktop=(name, desk))
    def configure(directory):
        prepare_services(directory)
        path = directory / "local-chat/data/settings.json"
        settings = run.get(path)
        settings["hanhua_fill_profile_id"] = run.get(directory / "runtime/model-profiles.json")["profiles"][1]["id"]
        run.put(path, settings)
    try:
        client.start(configure=configure)
        client.resize(960, 740)
        wait_for_workspace(client)
        profiles = run.get(root / "runtime/model-profiles.json")["profiles"]
        video = run.get(root / "runtime/video-model-profiles.json")["profiles"][0]
        ports = {"chat": profiles[0]["service"]["port"], "hanhua": profiles[1]["service"]["port"],
                 "video": video["Service"]["port"]}
        # The manual lifecycle commands are the ComposerModelButton's real
        # context flyout on all three working views.
        for mode, picker in (("chat", "SessionPicker"), ("video", "VideoSessionPicker"),
                             ("hanhua", "HanhuaSessionPicker")):
            client.click(run.MODES[mode][0])
            client.select(picker, mode + "-history")
            assert COMPOSER_MODEL in client.req("rects")["bounds"], mode
        client.history = False  # On restart use the saved selections.
        for mode in ports:
            model_cycle(client, out, mode, ports[mode], receipt["models"])
        verify_resident_video(client, receipt)
        verify_replaced_listener(client, ports["chat"], receipt)
        client.click("ChatModeItem")
        client.click("SettingsButton")
        client.click("TextSettingsSectionItem")
        memory, logs = "UseMemosSetting", "SaveChatLogsSetting"
        original_alias = client.req("value", "ModelAliasSetting")["value"]
        client.set_value("ModelAliasSetting", "unsaved-private-model-draft")
        client.toggle(memory)
        client.toggle(logs)
        settings_path = root / "local-chat/data/settings.json"
        settings = run.get(settings_path)
        assert settings["use_memos"] and settings["save_chat_logs"]
        assert "unsaved-private-model-draft" not in settings_path.read_text("utf-8")
        assert client.req("value", "ModelAliasSetting")["value"] == "unsaved-private-model-draft"
        client.set_value("ModelAliasSetting", original_alias)
        client.req("scroll-into-view", memory)
        client.shot(out / "memory-logs-settings.png")
        assert client.info("OpenLogsDirectorySetting")["enabled"]
        receipt["openedLogs"] = open_logs(client)
        client.click("CloseSettingsButton")
        for mode in ports:
            client.click(run.MODES[mode][0])
            ids = client.req("rects")["bounds"]
            assert not set(ids).intersection({"UseMemosToggle", "SaveLogsToggle", memory, logs, "OpenLogsDirectorySetting"})
        verify_independent_service_switch(client, ports, receipt)
        client.stop()
        client.start(configure=prepare_shared_profile, preserve_settings=True)
        wait_for_workspace(client)
        client.click("SettingsButton")
        client.click("TextSettingsSectionItem")
        assert client.toggle_state(memory)["isOn"] and client.toggle_state(logs)["isOn"]
        client.toggle(memory)
        client.toggle(logs)
        settings = run.get(settings_path)
        assert not settings["use_memos"] and not settings["save_chat_logs"]
        receipt["settings"] = {"reopened": True, "restoredAfterRestart": True, "switchedOff": True}
        client.click("CloseSettingsButton")
        verify_shared_service(client, receipt)
    except Exception:
        try:
            client.shot(out / "failure-window.png")
        except Exception:
            pass
        session_file = root / "local-chat/data/sessions.json"
        if session_file.is_file():
            shutil.copyfile(session_file, out / "fixture-sessions.json")
        raise
    finally:
        (root / "enable-model-fixture").unlink(missing_ok=True)
        client.stop()
        run.close_desktop(desk)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(args.exe), "models": {}}
    run.put(args.out / "receipt.json", receipt)
    try:
        with explorer_probe.workspace("localai-model-controls-") as temp:
            inspect(args.exe, args.out, Path(temp), receipt)
        receipt["status"] = "PASS"
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        run.put(args.out / "receipt.json", receipt)
    raise SystemExit(int(receipt["status"] != "PASS"))
