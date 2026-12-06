"""Exercise the nine preferences through an installed Local AI window on a private desktop."""
import argparse
import importlib
from pathlib import Path
import tempfile
import traceback

import run
import toggle_theme
from footer_actions import open_settings, wait_until
from operations import wait_for_workspace


def navigation(client, root):
    layout = root / "local-chat/data/reading-layout.json"
    client.select("SessionPicker", "chat-same-title")
    client.click("PinCurrentWorkspaceItem")
    wait_until(client, lambda: "chat/chat-same-title" in run.get(layout)["Workspaces"]["Pins"])
    open_settings(client, "ReadingSettingsSectionItem", "WorkspaceRecentCount")
    client.set_value("WorkspaceRecentCount", "0")
    client.toggle("VideoCtrlEnterSetting")
    client.click("CloseSettingsButton")
    bounds = client.req("rects")["bounds"]
    assert "RailHistory_Chat_chat-same-title" in bounds and "RailHistory_Chat_chat-history" not in bounds
    client.resize(570, 740)
    client.click("CompactHistoryButton")
    client.click("CompactHistory_Chat_chat-same-title")
    assert client.req("selected", "SessionPicker")["id"] == "chat-same-title"
    client.resize(960, 740)
    open_settings(client, "ReadingSettingsSectionItem", "ShowChatWorkspace")
    client.toggle("ShowChatWorkspace")
    client.toggle("ShowVideoWorkspace")
    client.click("CloseSettingsButton")
    bounds = client.req("rects")["bounds"]
    assert "HanhuaModeItem" in bounds and "ChatModeItem" not in bounds and "VideoModeItem" not in bounds
    assert "HanhuaSessionPicker" in bounds
    open_settings(client, "ReadingSettingsSectionItem", "ShowHanhuaWorkspace")
    client.toggle("ShowHanhuaWorkspace")
    assert not client.info("CloseSettingsButton")["enabled"]
    client.stop()
    client.history = False
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    wait_until(client, lambda: not client.info("CloseSettingsButton")["enabled"])
    assert all(not client.toggle_state(w)["isOn"] for w in ("ShowChatWorkspace", "ShowVideoWorkspace", "ShowHanhuaWorkspace"))
    assert client.toggle_state("VideoCtrlEnterSetting")["isOn"] and not client.toggle_state("ChatCtrlEnterSetting")["isOn"]
    client.toggle("ShowHanhuaWorkspace")
    client.click("CloseSettingsButton")
    assert "HanhuaSessionPicker" in client.req("rects")["bounds"]
    client.stop()
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    assert "HanhuaSessionPicker" in client.req("rects")["bounds"]
    open_settings(client, "ReadingSettingsSectionItem", "ShowChatWorkspace")
    client.toggle("ShowChatWorkspace")
    client.toggle("ShowVideoWorkspace")
    client.click("CloseSettingsButton")
    client.click("ChatModeItem")
    client.click("RailHistory_Chat_chat-same-title")
    client.click("PinCurrentWorkspaceItem")
    assert "chat/chat-same-title" not in run.get(layout)["Workspaces"]["Pins"]
    client.click("ChatInputInfoButton")
    chat_hint = client.req("value", "ChatSendKeyHint")["value"]
    assert chat_hint.startswith("Enter 发送") and "Shift+Enter 换行" in chat_hint
    client.click("VideoModeItem")
    client.click("VideoComposerInfoButton")
    video_hint = client.req("value", "VideoSendKeyHint")["value"]
    assert video_hint.startswith("Ctrl+Enter 生成") and "Enter 换行" in video_hint
    return dict(allHiddenRecovery=True, hiddenStartupFallback=True, pinById=True, compactHistory=True,
                independentKeys={"chat": chat_hint, "video": video_hint})


def failure_context(client, root, section):
    result = {}
    probes = {
        "chat_customization": (("selected", "SessionPicker"), ("value", "ChatInstructionSetting")),
        "media_customization": (("selected", "VideoGenerationPresetPicker"), ("value", "VideoJobWidthSetting"),
                                ("value", "VideoJobHeightSetting")),
    }
    for action, control in probes.get(section, ()):
        try:
            result[control] = client.req(action, control)
        except (RuntimeError, TimeoutError):
            pass
    data = root / "local-chat" / "data"
    if section == "chat_customization" and (data / "sessions.json").exists():
        sessions = run.get(data / "sessions.json")
        result["activeId"] = sessions.get("activeId")
        result["instructions"] = {s["id"]: s.get("systemInstruction") for s in sessions["sessions"]}
    if section == "media_customization" and (data / "video-generation-presets.json").exists():
        result["presets"] = run.get(data / "video-generation-presets.json")
    return result


def main(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"status": "RUNNING", "sha256": run.sha(exe), "checks": {}}
    name = "LocalAICustom" + run.uuid.uuid4().hex[:8]
    desktop = run.svc.CreateDesktop(name, 0, run.con.MAXIMUM_ALLOWED, None)
    try:
        for section in ("navigation", "chat_customization", "media_customization", "glossary_customization", "workspace_copy", "artwork_picker", "toggle_theme"):
            with tempfile.TemporaryDirectory(prefix="localai-options-") as temp:
                root = Path(temp)
                client = run.Client(exe, root, False, history=section != "workspace_copy", desktop=(name, desktop))
                try:
                    client.start(configure=toggle_theme.seed_custom_palette if section == "toggle_theme" else None)
                    wait_for_workspace(client)
                    client.resize(960, 740)
                    fn = navigation if section == "navigation" else importlib.import_module(section).verify
                    receipt["checks"][section] = fn(client, root, out) if section == "toggle_theme" else fn(client, root)
                except Exception:
                    receipt["checks"][section] = {"failure": traceback.format_exc(),
                                                  "context": failure_context(client, root, section)}
                finally:
                    client.stop()
                run.put(out / "receipt.json", receipt)
        receipt["status"] = "FAIL" if any(isinstance(v, dict) and "failure" in v for v in receipt["checks"].values()) else "PASS"
        if receipt["status"] == "FAIL":
            receipt["errors"] = [k + ": " + v["failure"] for k, v in receipt["checks"].items() if isinstance(v, dict) and "failure" in v]
    except Exception:
        receipt.update(status="FAIL", exception=traceback.format_exc())
    finally:
        desktop.CloseDesktop()
        run.put(out / "receipt.json", receipt)
    if receipt["status"] != "PASS":
        raise SystemExit(f"Installed customization failed. See {out / 'receipt.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    main(args.exe, args.out)
