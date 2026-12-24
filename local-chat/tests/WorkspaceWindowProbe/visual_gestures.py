"""Real pointer tests for visual reordering. Requires a dedicated Windows test session."""
import argparse
from pathlib import Path
import time

import win32api
import win32con as con
import win32gui as gui

import chat_pointer_actions as pointer
from footer_actions import wait_until
import run


def gesture(guard, origin, destination=None, *, right=False):
    """Move only inside the verified app window. Always release our button."""
    def check(point, stage):
        if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (
                con.VK_SHIFT, con.VK_CONTROL, con.VK_MENU, con.VK_LWIN, con.VK_RWIN, con.VK_ESCAPE)):
            guard.intervened = True
            raise pointer.PointerSafetyStop("Keyboard in use")
        guard.check(stage, point)

    def move(point):
        check(point, "before move")
        pointer.send_absolute_pointer_move(point)
        guard.expected_cursor = point
        time.sleep(.042)
        check(point, "after move")

    move(origin)
    time.sleep(.12)
    check(origin, "press")
    if any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (con.VK_LBUTTON, con.VK_RBUTTON)):
        raise pointer.PointerSafetyStop("Mouse in use")
    down, up = ((con.MOUSEEVENTF_RIGHTDOWN, con.MOUSEEVENTF_RIGHTUP) if right
                else (con.MOUSEEVENTF_LEFTDOWN, con.MOUSEEVENTF_LEFTUP))
    win32api.mouse_event(down, 0, 0, 0, 0)
    try:
        time.sleep(.09)
        if destination:
            for i in range(1, 17):
                move(tuple(round(a + (b - a) * i / 16) for a, b in zip(origin, destination)))
            time.sleep(.21)
        check(destination or origin, "release")
    finally:
        win32api.mouse_event(up, 0, 0, 0, 0)


def position(client, key):
    frame = client.req("rects")
    r = frame["bounds"][key]
    # Keep clear of the right-hand menu button.
    return gui.ClientToScreen(client.hwnd, tuple(round(axis * frame["scale"]) for axis in
                              (r["x"] + .36 * r["w"], r["y"] + .5 * r["h"])))


def shortcut_order(client):
    bounds = client.req("rects")["bounds"]
    return [key.removeprefix("StarterModule_") for key, rect in sorted(bounds.items(), key=lambda pair: pair[1]["x"])
            if key.startswith("StarterModule_")]


def shortcut_scenario(client, guard, report, output):
    client.resize(960, 740)
    before = ["organize", "polish", "compare"]
    expected = ["polish", "organize", "compare"]
    source, target = "StarterModule_organize", "StarterModule_polish"
    report["before"] = shortcut_order(client)
    assert report["before"] == before
    gesture(guard, position(client, source), position(client, target))
    wait_until(client, lambda: shortcut_order(client) == expected, seconds=3)
    report["afterDrag"] = shortcut_order(client)
    assert not client.req("value", "MessageInput")["value"], "Drag clicked a shortcut"
    edit = "HomeShortcutEdit_organize"
    assert edit not in client.req("interactive-rects")["bounds"]
    gesture(guard, position(client, source), right=True)
    wait_until(client, lambda: client.info(edit)["enabled"])
    report["rightClickOpenedMenu"] = True
    client.click(edit)
    wait_until(client, lambda: "HomeShortcutName" in client.req("interactive-rects")["bounds"])
    assert client.req("value", "HomeShortcutName")["value"] == "续写小说"
    client.set_value("HomeShortcutName", "整理实验记录")
    client.set_value("HomeShortcutPrompt", "请按时间整理本次笔记。")
    client.req("dialog-choice", "primary")
    store = client.dir / "local-chat/data/starter-modules.json"
    wait_until(client, lambda: run.get(store)["BuiltIns"].get("organize", {}).get("Name") == "整理实验记录")
    saved = run.get(store)
    assert saved["Order"] == expected and saved["BuiltIns"]["organize"]["Prompt"] == "请按时间整理本次笔记。"
    report["savedOrder"] = saved["Order"]
    report["savedName"] = saved["BuiltIns"]["organize"]["Name"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--physical-input-experiment", action="store_true")
    parser.add_argument("--dedicated-test-workstation", action="store_true")
    options = parser.parse_args()
    if not (options.physical_input_experiment and options.dedicated_test_workstation):
        parser.error("Use a dedicated test session with both explicit pointer flags.")
    pointer.run_physical_experiment(options.exe, options.out, dedicated_test_workstation=True,
                                    configure=None, scenario=shortcut_scenario)
