"""Focused product acceptance for the home shortcut row on a private desktop."""

import argparse
from pathlib import Path
import tempfile
import time
import traceback

import run
from operations import wait_for_workspace
from window_layout import normal_close


def _wait(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.08)
    raise AssertionError("home shortcut layout did not settle")


def _direct(bounds):
    return [key for key in bounds if key.startswith("StarterModule_")]


def _starter_settings(client):
    client.click("SettingsButton")
    client.click("StarterSettingsSectionItem")


def _save_custom(client, name, prompt):
    client.click("NewStarterModuleButton")
    client.set_value("StarterModuleNameSetting", name)
    client.set_value("StarterModulePromptSetting", prompt)
    client.click("SaveStarterModuleButton")


def _frame(client):
    """Use interactive bounds only: hidden overflow entries are not direct UI."""
    return client.req("interactive-rects")["bounds"]


def _capture(client, out, name):
    if out is not None:
        client.shot(out / name)


def _open_shortcut_home(client, root):
    # The history fixture opens a real draft. Clearing its editor leaves the
    # user on the details page, where the home shortcuts do not belong.
    client.click("ChatModeItem")
    draft = client.req("selected", "SessionPicker")["id"]
    text = client.req("value", "MessageInput")["value"]
    assert draft == "chat-draft" and text == "保留的对话草稿"
    before = client.req("rects")["bounds"]
    assert "ChatDraftHeading" in before and not _direct(before)
    client.click("NewSessionButton")
    _wait(lambda: "NewHomeShortcut" in _frame(client))
    current = client.req("selected", "SessionPicker")["id"]
    assert current and current != draft and not client.req("value", "MessageInput")["value"]
    sessions = run.get(root / "local-chat/data/sessions.json")
    assert sessions["activeId"] == current
    assert next(s for s in sessions["sessions"] if s["id"] == draft)["draftInput"] == text
    return {"originalDraftPreserved": True, "newSession": current}


def verify(client, root, out=None):
    """Prove compact home rows retain one direct shortcut and a recent chat.

    Expectations are deliberately literal rather than calculated from the UI:
    1100x800 and 960x740 were the two accepted regression windows that hid all
    shortcut cards.  The history fixture makes ``ResumeRecentChat`` the normal
    continuation entry point in both windows.
    """
    root = Path(root)
    opened = _open_shortcut_home(client, root)
    client.resize(1700, 900, allow_offscreen=True)
    initial = _frame(client)
    _capture(client, out, "1700x900-initial.png")
    assert client.info("StarterModule_organize")["accessibleName"] == "续写小说"
    assert client.info("StarterModule_polish")["accessibleName"] == "润色文稿"
    assert client.info("StarterModule_compare")["accessibleName"] == "写视频提示词"

    _starter_settings(client)
    custom_name, custom_prompt = "我的小说续写", "沿用这一章的视角，续写一个场景。"
    _save_custom(client, custom_name, custom_prompt)
    store = root / "local-chat/data/starter-modules.json"
    _wait(lambda: any(item["Name"] == custom_name for item in run.get(store)["Custom"]))
    custom_id = next(item["Id"] for item in run.get(store)["Custom"] if item["Name"] == custom_name)
    client.toggle("StarterPinnedSetting")
    _wait(lambda: next(item["Pinned"] for item in run.get(store)["Custom"] if item["Id"] == custom_id))
    client.click("CloseSettingsButton")
    client.click("ChatModeItem")
    client.set_value("MessageInput", "")

    frames = {}
    custom_button = "StarterModule_" + custom_id
    for width, height in ((1100, 800), (960, 740)):
        client.resize(width, height, allow_offscreen=True)
        bounds = _frame(client)
        _capture(client, out, f"{width}x{height}.png")
        direct = _direct(bounds)
        assert "ResumeRecentChat" in bounds, f"recent chat disappeared at {width}x{height}"
        assert direct, f"no shortcut is directly available at {width}x{height}: {bounds.keys()}"
        assert custom_button in direct, f"pinned custom shortcut was hidden at {width}x{height}"
        assert bounds[custom_button]["x"] == min(bounds[key]["x"] for key in direct), (
            f"pinned custom shortcut did not lead direct shortcuts at {width}x{height}")
        client.click(custom_button)
        _wait(lambda: client.req("value", "MessageInput")["value"].strip() == custom_prompt)
        client.set_value("MessageInput", "")
        frames[f"{width}x{height}"] = {key: bounds[key] for key in (*direct, "ResumeRecentChat")}

    # Restart through the normal client route.  The stored custom key/value,
    # pin and short-window direct placement must all survive it.
    normal_close(client)
    client.history = True
    client.preserve_reading = True
    client.start(preserve_settings=True)
    wait_for_workspace(client)
    reopened = _open_shortcut_home(client, root)
    client.resize(960, 740, allow_offscreen=True)
    restarted = _frame(client)
    _capture(client, out, "960x740-reopened.png")
    assert custom_button in _direct(restarted) and "ResumeRecentChat" in restarted
    saved = run.get(store)
    custom = next(item for item in saved["Custom"] if item["Id"] == custom_id)
    assert custom == {"Id": custom_id, "Name": custom_name, "Prompt": custom_prompt, "Pinned": True}
    return {"defaults": ["续写小说", "润色文稿", "写视频提示词"], "frames": frames,
            "customId": custom_id, "restartPreserved": True, "initialDirect": _direct(initial),
            "opened": opened, "reopened": reopened}


def inspect(exe, out):
    """Run one isolated profile with a same-desktop normal close and reopen."""
    with tempfile.TemporaryDirectory(prefix="local-ai-product-starters-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        desktop_name = "LocalAIProductStarters" + run.uuid.uuid4().hex[:8]
        desktop = (desktop_name, run.svc.CreateDesktop(desktop_name, 0, run.con.MAXIMUM_ALLOWED, None))
        client = run.Client(exe, root, False, history=True, desktop=desktop)
        try:
            client.start()
            wait_for_workspace(client)
            return verify(client, root, out)
        except Exception:
            try:
                client.shot(out / "failure.png")
            except Exception:
                # Preserve the original acceptance failure if the application
                # itself has already exited or was unable to paint a frame.
                pass
            raise
        finally:
            client.stop()
            desktop[1].CloseDesktop()


def inspect_legacy(exe, out):
    # A pre-upgrade library can already have the new template's name. Old
    # built-ins also stored partial edits relative to the previous text.
    with tempfile.TemporaryDirectory(prefix="local-ai-old-shortcuts-") as folder:
        root = Path(folder)
        store = root / "local-chat/data/starter-modules.json"
        custom = "custom-00112233445566778899aabbccddeeff"
        old = dict(Version=1, BuiltIns={"organize": dict(Name="我整理的笔记", Removed=False)},
                   Custom=[dict(Id=custom, Name="续写小说", Prompt="接着我的旧稿续写。", Pinned=True)],
                   Order=[custom, "organize", "polish", "compare"])
        client = run.Client(exe, root, False)
        try:
            client.start(configure=lambda _: run.put(store, old))
            wait_for_workspace(client)
            client.resize(1700, 900, allow_offscreen=True)
            assert run.get(store) == old, "opening the old library must be read-only"
            key = "StarterModule_" + custom
            assert client.info(key)["accessibleName"] == "续写小说"
            assert client.info("StarterModule_compare")["accessibleName"] == "比较方案"
            assert client.info("StarterModule_organize")["accessibleName"] == "我整理的笔记"
            _capture(client, out, "older-library.png")
            client.click(key)
            _wait(lambda: client.req("value", "MessageInput")["value"].strip() == "接着我的旧稿续写。")
            client.set_value("MessageInput", "")
            client.click("StarterModule_organize")
            _wait(lambda: "只按原文整理" in client.req("value", "MessageInput")["value"])
            client.set_value("MessageInput", "")
            normal_close(client)
            assert run.get(store) == old
            return dict(customSameName=True, partialEdit=True, noRewrite=True)
        finally:
            client.stop()


def main(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    checksum = run.sha(exe)
    receipt = {"status": "RUNNING", "executable": str(exe), "sha256": checksum, "run.sha": checksum}
    run.put(out / "receipt.json", receipt)
    try:
        receipt["result"] = inspect(exe, out)
        receipt["legacy"] = inspect_legacy(exe, out)
        if checksum != run.sha(exe):
            raise AssertionError("package changed during home shortcut acceptance")
        receipt["status"] = "PASS"
    except Exception:
        receipt.update(status="FAIL", error=traceback.format_exc())
        # Retain an evidence frame even when the failing assertion occurred
        # before a particular target size could take its normal screenshot.
        # A client may already be closed here, so capture is intentionally best-effort.
        raise
    finally:
        run.put(out / "receipt.json", receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    arguments = parser.parse_args()
    try:
        main(arguments.exe.resolve(), arguments.out.resolve())
    except Exception:
        # `main` has already persisted the receipt; raising makes this a real
        # failing acceptance command for CI and the parent release runner.
        raise
