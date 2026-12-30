"""Exercise production hold, drop and persistence on a private desktop.
The probe supplies local coordinates, without using the physical mouse.
"""
import argparse, json, tempfile, time
from pathlib import Path
import run
from operations import wait_for_workspace

DEFAULT = ["GeneralSettingsSectionItem", "TextSettingsSectionItem", "VideoSettingsSectionItem", "HanhuaSettingsSectionItem", "ReadingSettingsSectionItem", "AppearanceSettingsSectionItem", "StarterSettingsSectionItem", "ImageSettingsSectionItem"]
REORDERED = DEFAULT[-1:] + DEFAULT[:-1]
KEYS = ["image", "general", "text", "video", "hanhua", "reading", "appearance", "starter"]

def require(value, expected, label):
    if value != expected: raise AssertionError(f"{label}: {value!r} != {expected!r}")

def press(client, item, phase):
    return client.req("settings-section-press", item, phase)

def wait_for_hold(client):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        state = press(client, "", "read")
        if state["cue"]: return state
        time.sleep(.03)
    raise AssertionError("production hold timer did not expose a drop cue")

def open_settings(client):
    if "CloseSettingsButton" not in client.req("rects")["bounds"]: client.click("SettingsButton")

def main(exe: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    receipt = {"sha":run.sha(exe),"status":"RUNNING", "errors":[]}
    try:
        with tempfile.TemporaryDirectory(prefix="local-ai-settings-order-") as directory:
            root = Path(directory)
            for phase in ("initial", "reopen"):
                client = run.Client(exe, root, False)
                client.preserve_reading = True
                client.extra_env = {"LOCAL_AI_USER_ROOT": str(root / "test-user")}
                client.start()
                try:
                    wait_for_workspace(client)
                    client.resize(1210, 780, allow_offscreen=True)
                    open_settings(client)
                    if phase == "reopen":
                        persisted = press(client, "", "read")
                        require(persisted["order"], REORDERED, "relaunch reads saved order")
                        client.req("context-menu-open", "StarterSettingsSectionItem")
                        client.click("StarterSettingsSectionItemResetOrder")
                        reset = press(client, "", "read")
                        require(reset["order"], DEFAULT, "context-menu restore default order")
                        receipt["reset"] = reset
                        continue
                    client.click("AppearanceSettingsSectionItem")
                    before = press(client, "", "read")
                    require(before["selected"], "AppearanceSettingsSectionItem", "ordinary short click selects the page")
                    press(client, "ImageSettingsSectionItem", "begin")
                    wait_for_hold(client)
                    changed = press(client, "GeneralSettingsSectionItem", "move")
                    time.sleep(.16)
                    client.shot(out / "held.png")
                    boxes = client.req("rects")["bounds"]
                    cue, target = boxes["SettingsSectionDropCue"], boxes["GeneralSettingsSectionItem"]
                    receipt["dropBounds"] = dict(cue=cue, target=target)
                    assert all(abs(cue[k] - target[k]) <= 1 for k in ("x","y","w","h")), receipt["dropBounds"]
                    require(changed["cue"], True, "held drag shows target cue")
                    changed = press(client, "GeneralSettingsSectionItem", "release")
                    receipt["dropped"] = changed
                    require(changed["order"], REORDERED, "wide selector order")
                    require(changed["compactOrder"], REORDERED, "narrow picker order")
                    require(changed["selected"], "AppearanceSettingsSectionItem", "reorder preserves current page")
                    require(changed["persisted"], ",".join(KEYS), "order preference")
                    press(client, "TextSettingsSectionItem", "begin"); wait_for_hold(client)
                    cancelled = press(client, "", "cancel")
                    require(cancelled["selected"], "AppearanceSettingsSectionItem", "cancel keeps current page")
                    require(cancelled["order"], REORDERED, "cancel keeps order")
                    press(client, "TextSettingsSectionItem", "begin"); wait_for_hold(client)
                    outside = press(client, "", "release")
                    require(outside["selected"], "AppearanceSettingsSectionItem", "outside drop keeps current page")
                    require(outside["order"], REORDERED, "outside drop keeps order")
                    press(client, "TextSettingsSectionItem", "begin")
                    tap = press(client, "TextSettingsSectionItem", "release")
                    require(tap["selected"], "TextSettingsSectionItem", "short press selects its page")
                    client.resize(365, 720, allow_offscreen=True)
                    time.sleep(.2)
                    narrow = press(client, "", "read")
                    require(narrow["compactOrder"], REORDERED, "narrow picker retains order")
                    client.resize(1210, 780, allow_offscreen=True)
                    press(client, "ImageSettingsSectionItem", "begin"); wait_for_hold(client)
                    restored = press(client, "ImageSettingsSectionItem", "release")
                    require(restored["order"], REORDERED, "same-item hold does not reorder")
                    receipt["checks"] = ["production-hold", "short-click", "wide-order", "narrow-order", "current-page", "cancel", "outside", "relaunch"]
                finally:
                    client.stop()
        receipt["status"] = "PASS"
    except Exception as error:
        receipt.update(status="FAIL", error=str(error))
    out.joinpath("receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    if receipt["status"] != "PASS": raise SystemExit(receipt["error"])

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(); main(args.exe, args.out)
