"""Exercise restored/maximized geometry, real header text, and graceful close/reopen."""
import argparse
from pathlib import Path
import tempfile
import time
import traceback
import uuid

import win32api

import run
from operations import wait_for_workspace


def work_area(hwnd):
    monitor = win32api.MonitorFromWindow(hwnd, run.con.MONITOR_DEFAULTTONEAREST)
    return win32api.GetMonitorInfo(monitor)["Work"]


def normal_close(client):
    run.gui.PostMessage(client.hwnd, run.con.WM_CLOSE, 0, 0)
    deadline = time.monotonic() + 5
    while "CloseKeepModelButton" not in client.req("rects")["bounds"]:
        if time.monotonic() > deadline:
            raise AssertionError("The normal close confirmation did not open")
        time.sleep(.08)
    client.req("click", "CloseKeepModelButton")
    if run.event.WaitForSingleObject(client.process, 12000) != 0:
        raise AssertionError("The normal close action did not exit")
    if run.proc.GetExitCodeProcess(client.process) != 0:
        raise AssertionError("The app exited with an error")
    client.stop()


def sample_pages(client, capture=None):
    samples = {}
    for name, (selector, _, _, composer, _, _) in run.MODES.items():
        client.click(selector)
        layout = client.req("rects")
        bounds = layout["bounds"]
        samples[name] = {
            "window": [layout["width"], layout["height"]],
            "workspace": bounds["WorkspaceLayoutHost"],
            "composer": bounds[composer],
            "heading": bounds["ChapterTitle"],
            "art": bounds.get("ChapterArtwork"),
            "header": client.req("header-baselines"),
        }
        if capture is not None and name == "chat":
            client.shot(capture)
    return samples


def large_interface(root):
    path = root / "local-chat/data/reading-layout.json"
    prefs = run.get(path)
    prefs["UiFontSize"] = 22
    run.put(path, prefs)


def measure(exe, out):
    errors = []
    report = {"executable": str(exe), "status": "RUNNING", "checks": {}}
    checks = report["checks"]
    def check(condition, message):
        if not condition:
            errors.append(message)

    def check_header(label, header, dpi):
        baselines = [header[k] for k in ("title", "separator", "selection")]
        difference = (max(baselines) - min(baselines)) * dpi / 96
        check(difference <= 1.01, f"{label} header baselines differ by {difference:.2f} pixels")

    with tempfile.TemporaryDirectory(prefix="localai-placement-") as temp:
        desktop_name = "LocalAIGeometry" + uuid.uuid4().hex[:8]
        desktop = run.svc.CreateDesktop(desktop_name, 0, run.con.MAXIMUM_ALLOWED, None)
        client = run.Client(exe, Path(temp), False, desktop=(desktop_name, desktop))
        try:
            client.start()
            wait_for_workspace(client)
            work = work_area(client.hwnd)
            initial = run.gui.GetWindowRect(client.hwnd)
            checks.update(workArea=work, initial=initial, dpi=client.dpi)
            check(max(abs(initial[i] + initial[i+2] - work[i] - work[i+2]) for i in (0, 1)) <= 8,
                  "On first launch the window was not centered in its work area")
            client.resize(960, 740)
            checks["normal"] = sample_pages(client)
            client.resize(1706, 970)
            checks["wide"] = sample_pages(client)
            client.resize("maximize", None)
            checks["maximized"] = sample_pages(client, out / "maximized-chat.png")
            for size in ("normal", "wide", "maximized"):
                for name, sample in checks[size].items():
                    check_header(f"{size}/{name}", sample["header"], client.dpi)
                    card = sample["composer"]
                    width = sample["workspace"]["w"]
                    if width >= 1150:
                        check(card["w"] >= min(width * .70, 1080),
                              f"{size}/{name} uses only {card['w']:.0f} of {width:.0f} DIP")
                        host = sample["workspace"]
                        if host["h"] >= 800:
                            check(card["y"] <= host["y"] + host["h"] / 2,
                                  f"{size}/{name} still pushes the input below the workspace midpoint")
                            check(sample["art"] is not None and sample["art"]["h"] >= 155,
                                  f"{size}/{name} still uses the small-window illustration")
            client.resize("restore", None)
            # Move and resize away from both the old default and the center.
            w = min(round(790 * client.dpi / 96), work[2] - work[0] - 40)
            h = min(round(580 * client.dpi / 96), work[3] - work[1] - 40)
            x = work[2] - w - 24
            y = work[3] - h - 18
            run.gui.SetWindowPos(client.hwnd, 0, x, y, w, h, run.con.SWP_NOACTIVATE | run.con.SWP_NOZORDER)
            time.sleep(.35)
            normal = run.gui.GetWindowRect(client.hwnd)
            checks["moved"] = normal
            normal_close(client)
            client.start(configure=large_interface, preserve_settings=True)
            wait_for_workspace(client)
            reopened = run.gui.GetWindowRect(client.hwnd)
            checks["reopened"] = reopened
            check(max(abs(a-b) for a,b in zip(reopened, normal)) <= 3,
                  f"Restored bounds changed from {normal} to {reopened}")
            client.resize("maximize", None)
            checks["largeFontHeaders"] = {}
            for page, (selector, *_) in run.MODES.items():
                client.click(selector)
                header = client.req("header-baselines")
                checks["largeFontHeaders"][page] = header
                check_header(f"large font/{page}", header, client.dpi)
            normal_close(client)
            client.start(preserve_settings=True)
            wait_for_workspace(client)
            maximized = run.gui.GetWindowPlacement(client.hwnd)[1] == run.con.SW_SHOWMAXIMIZED
            checks["reopenedMaximized"] = maximized
            check(maximized, "The maximized state was lost on reopen")
            client.resize("restore", None)
            restored = run.gui.GetWindowRect(client.hwnd)
            checks["unmaximized"] = restored
            check(max(abs(a-b) for a,b in zip(restored, normal)) <= 3,
                  "Restoring a maximized window lost the user's last normal bounds")
        except Exception:
            errors.append(traceback.format_exc())
        finally:
            client.stop()
            desktop.CloseDesktop()
    report.update(status="FAIL" if errors else "PASS", errors=errors)
    run.put(out / "receipt.json", report)
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    measure(args.exe.resolve(), args.out.resolve())
