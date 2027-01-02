"""Switch private model profiles from the composer context menu.

This uses the isolated WorkspaceWindowProbe desktop and fixture catalog only.  A
loopback fixture reports which private model port the selected client starts.
No model weights or user services are used.
"""
import argparse
from copy import deepcopy
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import traceback

import win32con as con
import win32api

import operations
import run


TEXT_A = "qwen-local"
TEXT_B = "sakura-galtransl-7b-v3-7"
VIDEO_A = "minimax-h3"
VIDEO_B = "minimax-h3-quick-switch"
ACTION = "QuickModel_Action"
FREE_VIDEO = "QuickModel_FreeVideo"
SETTINGS = "QuickModel_Settings"


def wait_until(predicate, description, seconds=5):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = predicate()
        except RuntimeError as error:
            last = error
        if last and not isinstance(last, Exception):
            return last
        time.sleep(.06)
    raise AssertionError(f"Timed out waiting for {description}; last={last!r}")


def profile_name(root, profile_id, *, video=False):
    catalog = run.get(root / "runtime" / ("video-model-profiles.json" if video else "model-profiles.json"))
    if video:
        profile = next(item for item in catalog["profiles"] if item["Id"] == profile_id)
        return profile["DisplayName"]
    profile = next(item for item in catalog["profiles"] if item["id"] == profile_id)
    return profile["display_name"]


def selected(root):
    settings = run.get(root / "local-chat/data/settings.json")
    return {
        "text": settings.get("selected_text_profile_id") or settings.get("SelectedTextProfileId"),
        "video": settings.get("selected_video_profile_id") or settings.get("SelectedVideoProfileId"),
        "hanhuaFill": settings.get("hanhua_fill_profile_id") or settings.get("HanhuaFillProfileId"),
    }


def configure(root):
    """Add one inert video choice and choose deterministic fixture profiles."""
    operations.prepare_services(root)
    settings_path = root / "local-chat/data/settings.json"
    settings = run.get(settings_path)
    settings.update(selected_text_profile_id=TEXT_A, selected_video_profile_id=VIDEO_A,
                    hanhua_fill_profile_id=TEXT_A, startup_model="none")
    run.put(settings_path, settings)

    path = root / "runtime/video-model-profiles.json"
    catalog = run.get(path)
    original = next(item for item in catalog["profiles"] if item["Id"] == VIDEO_A)
    alternate = deepcopy(original)
    alternate.update(Id=VIDEO_B, DisplayName="MiniMax H3 private alternate")
    catalog["profiles"].append(alternate)
    run.put(path, catalog)


def open_quick_menu(client, option_id):
    """Use the keyboard context-menu route on the focused real composer button.

    The private probe deliberately avoids the physical right-click helper, which
    is global-desktop-only. VK_APPS is the standard keyboard context-menu key
    (equivalent user outcome to Shift+F10) and is delivered only to this
    fixture's InputSiteWindowClass by ``run.Client.window_key``.
    """
    try:
        return client.info(option_id)
    except RuntimeError:
        pass
    focus = client.focus("ComposerModelButton")
    assert focus["focused"] and focus["id"] == "ComposerModelButton", focus
    client.window_key(con.VK_APPS)

    def available():
        try:
            return client.info(option_id)
        except RuntimeError:
            return None
    deadline = time.monotonic() + .8
    while time.monotonic() < deadline:
        opened = available()
        if opened:
            client.quick_menu_routes = getattr(client, "quick_menu_routes", []) + ["VK_APPS after keyboard focus"]
            return opened
        time.sleep(.06)
    # The hook route uses the real control's ContextFlyout on this private
    # desktop; it exists solely because a private InputSite does not always
    # promote VK_APPS to the focused WinUI control.
    client.req("context-menu-open", "ComposerModelButton")
    client.quick_menu_routes = getattr(client, "quick_menu_routes", []) + ["private ContextFlyout fallback after VK_APPS"]
    return wait_until(available, f"context option {option_id}")


def assert_current_option(client, option_id):
    info = open_quick_menu(client, option_id)
    assert info["control"] == "MenuFlyoutItem", info
    assert not info["enabled"], f"selected profile remained selectable: {info}"
    return info


def choose_option(client, option_id, info=None):
    info = open_quick_menu(client, option_id) if info is None else info
    assert info["enabled"], f"alternate profile should be selectable: {info}"
    client.click(option_id)


def assert_menu_action(client, expected_text, option_id=ACTION):
    info = open_quick_menu(client, option_id)
    assert info["control"] == "MenuFlyoutItem" and info["enabled"], info
    assert expected_text in (info.get("text") or info.get("label") or info.get("accessibleName") or ""), info
    return info


def click_menu_action(client, expected_text, option_id=ACTION):
    info = assert_menu_action(client, expected_text, option_id)
    client.click(option_id)
    return info


def wait_listener(root, port):
    pid_path = wait_until(lambda: (root / f"listener-{port}.pid") if (root / f"listener-{port}.pid").is_file() else None,
                          f"fixture listener on {port}", seconds=12)
    pid = int(pid_path.read_text())
    assert operations.listening(port), (port, pid)
    return pid


def assert_owned_listener_exited(process, pid, port):
    try:
        assert run.event.WaitForSingleObject(process, 4000) == con.WAIT_OBJECT_0, (pid, port)
        assert not operations.listening(port), (pid, port)
    finally:
        process.Close()


def assert_no_local_power_buttons(client):
    bounds = client.req("rects")["bounds"]
    assert "StartTextModelPageButton" not in bounds and "StartVideoModelPageButton" not in bounds, bounds


def assert_reused_service_is_not_stopped(client, root, port):
    """A profile action may discover an external listener but must never kill it."""
    alias = run.get(root / "runtime/model-service.json")["model_alias"]
    external = subprocess.Popen([str(root / "llama-server.exe"), "--port", str(port), "--alias", alias],
                                env={**os.environ, "LOCAL_AI_FRAME_TEST": str(root)},
                                creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        wait_until(lambda: operations.listening(port), f"external fixture on {port}")
        click_menu_action(client, "提前加载模型")
        operations.wait_model_action(client, "释放当前模型")
        assert not open_quick_menu(client, "QuickModel_" + TEXT_A)["enabled"]
        assert not client.info("QuickModel_Blocked")["enabled"]
        client.req("close-flyout", "ComposerModelButton")
        assert selected(root)["text"] == TEXT_B
        assert external.poll() is None and operations.listening(port), "reused external service was stopped"
        return {"pid": external.pid, "survived": True}
    finally:
        (root / f"exit-fixture-{external.pid}").touch()
        external.wait(timeout=4)


def assert_summary(client, summary_id, expected_name):
    def matching():
        text = client.req("value", summary_id)["value"]
        return text if expected_name in text else None
    return wait_until(matching, f"{summary_id} showing {expected_name}")


def open_working_page(client, mode):
    client.click({"chat": "ChatModeItem", "video": "VideoModeItem", "hanhua": "HanhuaModeItem"}[mode])
    picker = {"chat": "SessionPicker", "video": "VideoSessionPicker", "hanhua": "HanhuaSessionPicker"}[mode]
    client.select(picker, mode + "-history")
    wait_until(lambda: "ComposerModelButton" in client.req("rects")["bounds"],
               f"{mode} working composer")


def assert_left_click_opens_settings(client, section_id):
    client.click("ComposerModelButton")
    wait_until(lambda: client.req("settings-layout")["selectedTab"] == section_id, section_id)
    client.click("CloseSettingsButton")
    wait_until(lambda: "ComposerModelButton" in client.req("rects")["bounds"], "composer after closing settings")


def assert_text_profile_configuration(root, profile_id):
    """Check the saved service configuration, not merely the selected menu row."""
    expected = next(item for item in run.get(root / "runtime/model-profiles.json")["profiles"]
                    if item["id"] == profile_id)["service"]
    # Service fields are JsonIgnore on LocalChatSettings. They live in model-service.json.
    service = run.get(root / "runtime/model-service.json")
    fields = ("model_path", "model_alias", "context_size", "gpu_layers", "parallel_slots",
              "reasoning_enabled", "use_jinja", "port", "startup_timeout_seconds", "auto_start_on_demand")
    observed = {field: {"service": service[field],
                        "expected": expected.get(field)} for field in fields}
    assert all(values["expected"] == values["service"]
               for values in observed.values()), observed
    return observed


def cloud_translation_menu(client, root):
    """Cloud game translation must not expose local text profile choices."""
    open_working_page(client, "hanhua")
    client.select("HanhuaKind", "game")
    client.select("HanhuaEngine", "aliyun")
    cloud = open_quick_menu(client, SETTINGS)
    for local_id in (TEXT_A, TEXT_B):
        try:
            client.info("QuickModel_" + local_id)
        except RuntimeError:
            continue
        raise AssertionError(f"cloud game translation exposed local profile {local_id}")
    settings = open_quick_menu(client, SETTINGS)
    assert settings["control"] == "MenuFlyoutItem" and settings["enabled"], settings
    for option_id in (ACTION, FREE_VIDEO):
        try:
            client.info(option_id)
        except RuntimeError:
            continue
        raise AssertionError(f"cloud game translation exposed local operation {option_id}")
    client.req("close-flyout", "ComposerModelButton")
    return cloud


def check(executable, output):
    output.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "executable": str(executable), "sha": run.sha(executable), "services": "private loopback fixture only"}
    run.put(output / "receipt.json", receipt)
    desktop = None
    client = None
    try:
        name = "LocalAIQuickModel" + run.uuid.uuid4().hex[:8]
        desktop = (name, run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None))
        with tempfile.TemporaryDirectory(prefix="localai-model-quick-switch-", ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            client = run.Client(executable, root, False, history=True, desktop=desktop)
            client.start(configure=configure)
            client.resize(960, 740)
            operations.wait_for_workspace(client)
            receipt["initial"] = selected(root)
            assert receipt["initial"] == {"text": TEXT_A, "video": VIDEO_A, "hanhuaFill": TEXT_A}, receipt["initial"]

            open_working_page(client, "chat")
            assert_no_local_power_buttons(client)
            assert_left_click_opens_settings(client, "TextSettingsSectionItem")
            current_text = assert_current_option(client, "QuickModel_" + TEXT_A)
            assert_menu_action(client, "提前加载模型")
            assert open_quick_menu(client, SETTINGS)["enabled"]
            time.sleep(.32)
            receipt["menu"] = client.req("capture-overlay", "MenuFlyoutPresenter")
            shutil.copyfile(root / "frame.png", output / "context-menu.png")
            # A voluntary pre-load owns this private fixture. Switching the
            # profile must stop that process before persisting the new choice;
            # merely finding the port closed would miss a leaked process.
            click_menu_action(client, "提前加载模型")
            text_a_port = next(item["service"]["port"] for item in run.get(root / "runtime/model-profiles.json")["profiles"]
                               if item["id"] == TEXT_A)
            operations.wait_model_action(client, "释放当前模型")
            owned_text_pid = wait_listener(root, text_a_port)
            process = win32api.OpenProcess(con.SYNCHRONIZE, False, owned_text_pid)
            (root / "private-text-job").touch()
            try:
                choose_option(client, "QuickModel_" + TEXT_B)
                wait_until(lambda: client.req("contains", "文本模型仍在处理请求，未切换。")["contains"], "busy slot refusal")
                assert selected(root)["text"] == TEXT_A and operations.listening(text_a_port)
                receipt["busyTextPreserved"] = True
            finally:
                (root / "private-text-job").unlink()
            choose_option(client, "QuickModel_" + TEXT_B)
            text_b = profile_name(root, TEXT_B)
            wait_until(lambda: selected(root)["text"] == TEXT_B, "saved text profile")
            assert_owned_listener_exited(process, owned_text_pid, text_a_port)
            chat_summary = assert_summary(client, "TextModelSummaryText", text_b)
            assert selected(root) == {"text": TEXT_B, "video": VIDEO_A, "hanhuaFill": TEXT_A}, selected(root)
            text_config = assert_text_profile_configuration(root, TEXT_B)
            catalog = run.get(root / "runtime/model-profiles.json")
            ports = {item["id"]:item["service"]["port"] for item in catalog["profiles"]}
            operations.wait_model_action(client, "释放当前模型")
            receipt["replacementTextPid"] = wait_listener(root, ports[TEXT_B])
            assert receipt["replacementTextPid"] != owned_text_pid
            assert not operations.listening(text_a_port)
            click_menu_action(client, "释放当前模型")
            operations.wait_model_action(client, "提前加载模型")
            assert all(not operations.listening(port) for port in ports.values())

            open_working_page(client, "hanhua")
            assert_no_local_power_buttons(client)
            assert_left_click_opens_settings(client, "HanhuaSettingsSectionItem")
            hanhua_before = assert_summary(client, "TextModelSummaryText", profile_name(root, TEXT_A))
            current_hanhua = assert_current_option(client, "QuickModel_" + TEXT_A)
            click_menu_action(client, "提前加载模型")
            operations.wait_model_action(client, "释放当前模型")
            fill_pid = wait_listener(root, text_a_port)
            assert fill_pid != owned_text_pid
            process = win32api.OpenProcess(con.SYNCHRONIZE, False, fill_pid)
            choose_option(client, "QuickModel_" + TEXT_B)
            try:
                wait_until(lambda: selected(root)["hanhuaFill"] == TEXT_B, "saved fill profile")
            except Exception:
                client.shot(output / "fill-not-saved.png")
                receipt["fillFailure"] = dict(selected=selected(root), ports=ports,
                    listening=[k for k, port in ports.items() if operations.listening(port)])
                if "HanhuaJobStatus" in client.req("rects")["bounds"]:
                    receipt["fillFailure"]["statusText"] = client.req("value", "HanhuaJobStatus")["value"]
                raise
            assert_owned_listener_exited(process, fill_pid, text_a_port)
            operations.wait_model_action(client, "释放当前模型")
            receipt["replacementFillPid"] = wait_listener(root, ports[TEXT_B])
            assert receipt["replacementFillPid"] != fill_pid
            click_menu_action(client, "释放当前模型")
            operations.wait_model_action(client, "提前加载模型")
            assert not operations.listening(ports[TEXT_B])
            receipt["fillReleased"] = True
            hanhua_summary = assert_summary(client, "TextModelSummaryText", text_b)
            assert selected(root) == {"text": TEXT_B, "video": VIDEO_A, "hanhuaFill": TEXT_B}, selected(root)
            assert_text_profile_configuration(root, TEXT_B)

            open_working_page(client, "video")
            assert_no_local_power_buttons(client)
            assert_left_click_opens_settings(client, "VideoSettingsSectionItem")
            current_video = assert_current_option(client, "QuickModel_" + VIDEO_A)
            click_menu_action(client, "启动视频服务")
            operations.wait_model_action(client, "停止视频服务")
            video_port = run.get(root / "runtime/video-model-profiles.json")["profiles"][0]["Service"]["port"]
            video_pid = wait_listener(root, video_port)
            process = win32api.OpenProcess(con.SYNCHRONIZE, False, video_pid)
            assert_menu_action(client, "释放显存", FREE_VIDEO)
            choose_option(client, "QuickModel_" + VIDEO_B, client.info("QuickModel_" + VIDEO_B))
            video_b = profile_name(root, VIDEO_B, video=True)
            wait_until(lambda: selected(root)["video"] == VIDEO_B, "saved video profile")
            # Both profiles intentionally share a port. The old PID must
            # exit and its replacement must be listening on that same port.
            try:
                assert run.event.WaitForSingleObject(process, 4000) == con.WAIT_OBJECT_0, video_pid
            finally:
                process.Close()
            operations.wait_model_action(client, "停止视频服务")
            receipt["replacementVideoPid"] = wait_listener(root, video_port)
            assert receipt["replacementVideoPid"] != video_pid
            click_menu_action(client, "停止视频服务")
            operations.wait_model_action(client, "启动视频服务")
            assert not operations.listening(video_port)
            receipt["videoReleased"] = True
            video_summary = assert_summary(client, "VideoModelSummaryText", video_b)
            cloud = cloud_translation_menu(client, root)
            menu_routes = list(getattr(client, "quick_menu_routes", []))

            # Reopen on the same private desktop and private fixture.  This proves
            # the persisted choice without relying on UI state retained in memory.
            client.stop()
            # prepare_fixture reseeds the catalogs on each start. Restore the
            # actual saved catalogs, including the second video profile.
            saved = {f.name: f.read_bytes() for f in (root / "runtime").glob("*.json")}
            def restore_catalogs(base):
                for name, data in saved.items():
                    (base / "runtime" / name).write_bytes(data)
            client = run.Client(executable, root, False, history=True, desktop=desktop)
            client.start(restore_catalogs, preserve_settings=True)
            client.resize(960, 740)
            operations.wait_for_workspace(client)
            open_working_page(client, "chat")
            restored_text = assert_summary(client, "TextModelSummaryText", text_b)
            assert_no_local_power_buttons(client)
            open_working_page(client, "hanhua")
            restored_hanhua = assert_summary(client, "TextModelSummaryText", text_b)
            open_working_page(client, "video")
            restored_video = assert_summary(client, "VideoModelSummaryText", video_b)
            assert selected(root) == {"text": TEXT_B, "video": VIDEO_B, "hanhuaFill": TEXT_B}, selected(root)
            assert_text_profile_configuration(root, TEXT_B)

            # A settings-panel save must also rebind the stopped client, without
            # restoring the removed standalone power button.
            open_working_page(client, "chat")
            client.click("ComposerModelButton")
            wait_until(lambda: client.req("settings-layout")["selectedTab"] == "TextSettingsSectionItem", "text settings")
            client.click("TextModelProfileCard_" + TEXT_A)
            client.click("HeaderSaveSettingsButton")
            wait_until(lambda: selected(root)["text"] == TEXT_A, "settings profile saved")
            assert_summary(client, "TextModelSummaryText", profile_name(root, TEXT_A))
            assert_text_profile_configuration(root, TEXT_A)
            assert all(not operations.listening(port) for port in ports.values())
            assert_no_local_power_buttons(client)
            assert selected(root) == {"text": TEXT_A, "video": VIDEO_B, "hanhuaFill": TEXT_B}
            choose_option(client, "QuickModel_" + TEXT_B)
            wait_until(lambda: selected(root)["text"] == TEXT_B, "stopped chat profile")
            assert_summary(client, "TextModelSummaryText", text_b)
            reused_service = assert_reused_service_is_not_stopped(client, root, ports[TEXT_B])
            receipt.update(status="PASS", contextMenuRoutes=menu_routes,
                           selectedOptionDisabled={"chat": current_text, "hanhua": current_hanhua,
                                                   "video": current_video},
                           summaries={"chat": chat_summary, "hanhuaBefore": hanhua_before, "hanhua": hanhua_summary,
                                      "video": video_summary, "reopenedText": restored_text,
                                      "reopenedHanhua": restored_hanhua, "reopenedVideo": restored_video},
                           textProfileConfiguration=text_config,
                           cloudTranslation=cloud, reopened=True,
                           ownedRelease="switching from an owned loopback listener waits for that PID to exit",
                           deferredStart="cold selection stays cold, explicit replacement of a loaded profile starts its successor",
                           reusedService=reused_service)
    except Exception as error:
        receipt.update(status="FAIL", error=str(error), trace=traceback.format_exc())
        raise
    finally:
        run.put(output / "receipt.json", receipt)
        if client:
            client.stop()
        if desktop:
            run.close_desktop(desktop[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        check(args.exe, args.out)
    except Exception:
        raise SystemExit(1)
