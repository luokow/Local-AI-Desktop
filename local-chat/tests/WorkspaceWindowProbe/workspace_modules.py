"""Exercise the sortable workspace rail and the active workspace after switching and returning."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import traceback
from PIL import Image
import win32event
import operations
import run
from footer_actions import wait_until
from theme_caption import native_frame

ITEMS = ["ChatModeItem", "VideoModeItem", "HanhuaModeItem", "ImageDockButton"]
LABELS = ["对话", "视频", "汉化", "生图"]


def visible_slots(frame, regions):
    with Image.open(frame) as image:
        return [max(hi - lo for lo, hi in image.crop(region).convert("RGB").getextrema()) for region in regions]


def verify(client, root, out, report, phase):
    def modes():
        # Bind labels to stable identities. layout() separately asserts visual order.
        rows = client.req("rail-guidance")["modes"]
        assert len(rows) == len(ITEMS), rows
        return sorted(rows, key=lambda row: ITEMS.index(row["id"]))

    def choose(key, command):
        client.req("context-menu-open", key)
        item = key + command
        wait_until(client, lambda: client.info(item)["enabled"])
        client.click(item)

    def rename(key, label, confirm=True):
        choose(key, "Rename")
        wait_until(client, lambda: client.info("WorkspaceAlias")["enabled"])
        client.set_value("WorkspaceAlias", label)
        if not (out / "rename.png").exists():
            time.sleep(.25)
            native_frame(client.hwnd).save(out / "rename.png")
        client.req("dialog-choice", "primary" if confirm else "cancel")
        time.sleep(.35)

    def check_labels(expected):
        found = modes()
        assert [m["accessibleName"] for m in found] == expected, found
        for i, m in enumerate(found):
            assert m["id"] == ITEMS[i] and m["acceleratorKey"] == f"Ctrl+{i+1}"
            assert " ".join(m["tooltip"].split()) == f"{expected[i]} Ctrl+{i+1}"
            assert expected[i] in m["captions"], m
        report["labels"].append(found)

    def press(k, step):
        return client.req("workspace-press", ITEMS[k] if k is not None else "", step)

    def layout(indexes, selected, axis="x"):
        state = press(None, "read")
        rows = state["bounds"]
        assert [r["id"] for r in rows] == [ITEMS[i] for i in indexes], state
        assert state["selected"] == ITEMS[selected] and [r["id"] for r in rows if r["selected"]] == [ITEMS[selected]], state
        assert all(r["wired"] for r in rows), state
        assert all(a[axis] < b[axis] for a,b in zip(rows, rows[1:])), state
        for r in rows:
            assert r["shortcut"] == "Ctrl+" + str(ITEMS.index(r["id"])+1), r
        report.setdefault("states", []).append(state)

    def hold(index):
        assert not press(index, "begin")["cue"]
        wait_until(client, lambda: press(None, "read")["cue"])

    def tap(index, slip=False):
        assert index < len(ITEMS)
        press(index, "begin")
        if slip:
            press(index, "slip")
        result = press(index, "release")
        assert result["selected"] == ITEMS[index] and not result["cue"], result
        wait_until(client, lambda: ["MessageInput","StudioHomePrompt","BeginHanhuaStudio","ImagePrompt"][index] in client.req("rects")["bounds"])

    def open_image_and_return(selected, axis="x"):
        client.click("ImageDockButton")
        wait_until(client, lambda: "ImageBack" in client.req("rects")["bounds"])
        state = press(None, "read")
        assert state["selected"] == "ImageDockButton", state
        layout([ITEMS.index(row["id"]) for row in state["bounds"]], 3, axis)
        client.click("ImageBack")
        wait_until(client, lambda: ["MessageInput", "StudioHomePrompt", "BeginHanhuaStudio"][selected]
                   in client.req("rects")["bounds"])
        layout([ITEMS.index(row["id"]) for row in state["bounds"]], selected, axis)

    client.resize(1210, 780, allow_offscreen=True)
    if phase == "initial":
        check_labels(LABELS)
        client.shot(out / "before.png")
        rename(ITEMS[1], "片场")
        rename(ITEMS[3], "画室")
        check_labels(["对话", "片场", "汉化", "画室"])
        rename(ITEMS[0], "不应保存", False)
        rename(ITEMS[3], "不应保存", False)
        check_labels(["对话", "片场", "汉化", "画室"])
        client.shot(out / "renamed.png")
        def drag(src, dest):
            assert not press(src, "begin")["cue"]
            wait_until(client, lambda: press(src, "read")["cue"])
            assert press(dest, "move")["cue"]
            client.shot(out / f"drag-{src}-{dest}.png")
            result = press(dest, "release")
            assert result["selected"] == ITEMS[0] and not result["cue"], result
            return result["order"]
        bounds = client.req("rects")
        scale = bounds["scale"]
        regions = []
        for key in ITEMS:
            box = bounds["bounds"][key]
            regions.append([round(scale * (box[v] + box[d] * fraction))
                            for v,d,fraction in [("x","w",.09), ("y","h",.17), ("x","w",.91), ("y","h",.83)]])
        # Moving a workspace must not select it. A short tap must select it.
        assert drag(3, 0) == [ITEMS[3], ITEMS[0], ITEMS[1], ITEMS[2]]
        start = time.monotonic()
        record = []
        for i in range(7):
            file = out / f"move{i}.png"
            client.shot(file)
            record.append((round((time.monotonic()-start)*1000), visible_slots(file, regions)))
        report.update(frames=record, regions=regions, after=press(0, "read"))
        assert all(min(r[1]) > 56 for r in record), record
        layout([3,0,1,2],0)
        client.shot(out / "moved.png")
        tap(1, slip=True)
        layout([3,0,1,2],1)
        tap(0)
        hold(2)
        assert not press(None,"move")["cue"]
        press(None,"release")
        layout([3,0,1,2],0)
        hold(3)
        press(2,"move")
        press(None,"cancel")
        layout([3,0,1,2],0)
        for k in range(len(ITEMS)):
            owners = client.req("workspace-shortcut-owners")
            assert all(t["targetHit"] for t in owners["tips"])
            assert owners["imageShortcuts"] == ["ImageDockButton"], owners
            assert "Ctrl+4" in client.info("ImageDockButton")["tooltip"]
            assert {s["owner"]:s["key"] for s in owners["shortcuts"] if s["modifiers"] == "Control"} == {
                key: f"Number{i+1}" for i,key in enumerate(ITEMS)}, owners
            tap(k)
            layout([3,0,1,2],k)
            bounds = client.req("rects")["bounds"]
            for key in [*ITEMS, "SearchDockButton", "TasksDockButton", "SettingsButton"]:
                rect = bounds[key]
                point = "{:.3f},{:.3f}".format(rect["x"]+rect["w"]/2, rect["y"]+rect["h"]/2)
                assert client.req("hit-test-point", key, point)["ownsFirst"], (ITEMS[k], key)
            report.setdefault("activeModules", []).append(ITEMS[k])
        tap(2)
        # Back returns to the previous workspace without changing its draft.
        open_image_and_return(2)
        choose(ITEMS[3], "Later")
        layout([0,3,1,2],2)
        choose(ITEMS[3], "Earlier")
        layout([3,0,1,2],2)
        rename(ITEMS[0],"书桌")
        rename(ITEMS[2],"游戏工坊")
        check_labels(["书桌","片场","游戏工坊", "画室"])
        client.resize(536,740,allow_offscreen=True)
        layout([3,0,1,2],2)
        client.shot(out / "compact.png")
        report["compact"] = modes()
        for m in report["compact"]:
            assert m["accessibleName"] not in m["captions"] and m["accessibleName"] in m["tooltip"], m
    elif phase == "reopen":
        check_labels(["书桌","片场","游戏工坊", "画室"])
        layout([3,0,1,2],0)
        client.shot(out / "reopen.png")
        choose(ITEMS[0],"ResetName")
        check_labels(["对话","片场","游戏工坊", "画室"])
        layout([3,0,1,2],0)
        choose(ITEMS[1],"ResetOrder")
        layout([0,1,2,3],0)
        check_labels(["对话","片场","游戏工坊", "画室"])
        rename(ITEMS[2],"一段比较长的名称用于核对导航截断")
        client.shot(out / "long.png")
        assert modes()[2]["accessibleName"] == "一段比较长的名称用于核对导航截断"
        choose(ITEMS[2],"ResetName")
        choose(ITEMS[1],"ResetName")
        choose(ITEMS[3],"ResetName")
        check_labels(LABELS)
    elif phase == "legacy-name":
        check_labels(["视频", "视频工作区", "汉化", "生图"])
        choose(ITEMS[0], "ResetName")
        check_labels(LABELS)
    elif phase == "side":
        layout([0,2,3],0,"y")
        hold(3)
        assert press(0, "move")["cue"]
        client.shot(out / "side-cue.png")
        press(0, "release")
        layout([3,0,2],0,"y")
        client.shot(out / "side.png")
        verify_image_inset(client, report)
        open_image_and_return(0, "y")
        tap(2)
        layout([3,0,2],2,"y")
        choose(ITEMS[0], "Earlier")
        layout([0,3,2],2,"y")
        hold(2)
        press(0,"move")
        press(0,"release")
        layout([2,0,3],2,"y")
        rename(ITEMS[2],"译制")
        saved = run.get(root / "local-chat/data/reading-layout.json")["Workspaces"]
        assert saved["Navigation"]["Hanhua"] == "译制" and not saved["VideoVisible"]
        assert saved["RecentCount"] == 3 and saved["Pins"] == ["chat/untouched"]
    elif phase == "side-reopen":
        layout([2,0,3],0,"y")
        assert press(None,"read")["bounds"][0]["name"]=="译制"
        client.shot(out / "side-reopen.png")


def verify_image_inset(client, report):
    bounds = client.req("rects")["bounds"]
    # Verify the actual text origin. Matching outer widths can hide different template insets.
    left = {key: bounds[key]["x"] for key in ("HanhuaRailLabel", "ChatRailLabel", "ImageDockLabel")}
    report["sidebarLabelX"] = left
    assert max(left.values()) - min(left.values()) <= 1, left


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--suite-owns-desktop", action="store_true",
                        help="Run as a child of the installed release suite, which already holds the desktop mutex.")
    args = parser.parse_args()
    exe, out = args.exe.resolve(strict=True), args.out.resolve()
    mutex = None
    if not args.suite_owns_desktop:
        assert exe.parent != Path(os.environ["LOCALAPPDATA"]) / "Programs/Local AI"
        mutex = win32event.CreateMutex(None, False, r"Local\LocalAI-InstalledRelease-Probes")
        if win32event.WaitForSingleObject(mutex, 0) not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
            mutex.Close()
            raise RuntimeError("Another window probe is active")
    out.mkdir(exist_ok=False)
    report = dict(executable=str(exe), sha=run.sha(exe), status="FAIL", labels=[], foreground=False, samples=0)
    try:
        with tempfile.TemporaryDirectory(prefix="module-nav-") as folder:
            root = Path(folder)
            for phase in ["initial", "reopen", "legacy-name", "side", "side-reopen"]:
                if phase == "legacy-name":
                    run.put(root / "local-chat/data/reading-layout.json", dict(Workspaces=dict(Navigation=dict(Chat="视频"))))
                if phase == "side":
                    data = root / "local-chat/data"
                    run.put(data / "reading-layout.json", dict(NavigationDock="left", InterfaceMotion=False,
                        UiFontSize=18, Workspaces=dict(VideoVisible=False,RecentCount=3,Pins=["chat/untouched"])))
                    run.put(data / "appearance.json", dict(PaletteId="folio", ArtworkId="folio"))
                client = run.Client(exe, root, False)
                client.preserve_reading = True
                client.extra_env = {"LOCAL_AI_USER_ROOT": str(root / "test-user")}
                done = threading.Event()

                def sample():
                    while not done.wait(.06):
                        fg = run.gui.GetForegroundWindow()
                        if fg and client.process and run.proc.GetWindowThreadProcessId(fg)[1] == run.proc.GetProcessId(client.process):
                            report["foreground"] = True
                        report["samples"] += 1

                watch = threading.Thread(target=sample, daemon=True)
                watch.start()
                try:
                    client.start()
                    operations.wait_for_workspace(client)
                    report["dpi"] = client.dpi
                    verify(client, root, out, report, phase)
                finally:
                    done.set()
                    watch.join()
                    client.stop()
                    report["released"] = client.process is None
        assert report["samples"] and report["released"] and not report["foreground"]
        assert run.sha(exe) == report["sha"]
        report["status"] = "PASS"
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        if mutex is not None:
            win32event.ReleaseMutex(mutex)
            mutex.Close()
        (out / "receipt.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(report["status"], out)


if __name__ == "__main__":
    main()

