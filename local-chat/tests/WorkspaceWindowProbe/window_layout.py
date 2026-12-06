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


LANDING_COLUMN_PREFERRED_WIDTH = 720
LANDING_COLUMN_MAXIMUM_WIDTH = 1040
LANDING_WIDE_INSET = 96
LAYOUT_TOLERANCE = 3
HEADER_INTERFACE_ROLE_SIZE = 16
DEFAULT_UI_FONT_SIZE = 14
LARGE_UI_FONT_SIZE = 22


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


def landing_column_width(available_width):
    """Keep the probe's contract identical to WorkspaceLayoutMetrics."""
    if available_width <= LANDING_COLUMN_PREFERRED_WIDTH:
        return available_width
    expanded = max(LANDING_COLUMN_PREFERRED_WIDTH,
                   available_width - 2 * LANDING_WIDE_INSET)
    return min(LANDING_COLUMN_MAXIMUM_WIDTH, expanded)


def lower_edge(bounds):
    return bounds["y"] + bounds["h"]


def large_interface(root):
    path = root / "local-chat/data/reading-layout.json"
    prefs = run.get(path)
    prefs["UiFontSize"] = LARGE_UI_FONT_SIZE
    run.put(path, prefs)


def measure(exe, out):
    errors = []
    report = {"executable": str(exe), "status": "RUNNING", "checks": {}}
    checks = report["checks"]
    def check(condition, message):
        if not condition:
            errors.append(message)

    def check_header(label, header, dpi, ui_font_size):
        baselines = [header[k] for k in ("title", "separator", "selection")]
        difference = (max(baselines) - min(baselines)) * dpi / 96
        check(difference <= 1.01, f"{label} header baselines differ by {difference:.2f} pixels")
        typography = header.get("typography")
        check(typography is not None, f"{label} did not report rendered header typography")
        if typography is None:
            return
        roles = [typography[role] for role in ("title", "separator", "selection")]
        families = [role.get("family") for role in roles]
        sizes = [role.get("size") for role in roles]
        check(all(isinstance(family, str) and family.strip() for family in families),
              f"{label} has no resolved header font family: {families}")
        check(len({family.casefold() for family in families if isinstance(family, str)}) == 1,
              f"{label} header font families differ: {families}")
        expected_size = HEADER_INTERFACE_ROLE_SIZE * ui_font_size / DEFAULT_UI_FONT_SIZE
        check(all(isinstance(size, (int, float)) and abs(size - expected_size) <= .01 for size in sizes),
              f"{label} header font sizes {sizes} differ from the {ui_font_size}-point UI setting")
        title, selection = typography["title"], typography["selection"]
        title_weight, selection_weight = title.get("weight"), selection.get("weight")
        check(isinstance(title_weight, int) and isinstance(selection_weight, int),
              f"{label} did not report resolved title and selection font weights")
        if isinstance(title_weight, int) and isinstance(selection_weight, int):
            check(selection_weight == title_weight,
                  f"{label} closed session selection weight {selection_weight} differs from title weight {title_weight}")
        title_foreground, selection_foreground = title.get("foreground"), selection.get("foreground")
        check(isinstance(title_foreground, str) and isinstance(selection_foreground, str),
              f"{label} did not report resolved title and selection foregrounds")
        if isinstance(title_foreground, str) and isinstance(selection_foreground, str):
            check(selection_foreground.casefold() == title_foreground.casefold(),
                  f"{label} closed session selection foreground {selection_foreground} differs from title foreground {title_foreground}")

    def check_landing_width(label, sample):
        host = sample["workspace"]
        composer = sample["composer"]
        expected = landing_column_width(host["w"])
        check(abs(composer["w"] - expected) <= LAYOUT_TOLERANCE,
              f"{label} composer width {composer['w']:.1f} differs from landing width {expected:.1f}")
        host_center = host["x"] + host["w"] / 2
        composer_center = composer["x"] + composer["w"] / 2
        check(abs(composer_center - host_center) <= LAYOUT_TOLERANCE,
              f"{label} composer is not centered in its workspace")

    def check_visible_landing_content(label, sample):
        # This probe runs in a fresh profile whose default artwork is header artwork.
        # Check the content that is actually rendered, without assuming the artwork
        # must reserve a fixed vertical share of a short workspace.
        composer = sample["composer"]
        heading = sample["heading"]
        art = sample["art"]
        check(heading is not None, f"{label} is missing the landing heading")
        check(art is not None, f"{label} is missing default header artwork")
        if heading is not None:
            check(lower_edge(heading) <= composer["y"] + LAYOUT_TOLERANCE,
                  f"{label} landing heading overlaps the composer")
        if art is not None:
            check(lower_edge(art) <= composer["y"] + LAYOUT_TOLERANCE,
                  f"{label} landing artwork overlaps the composer")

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
            # This size reaches the 912--1232 DIP response segment after the rail
            # and outer chrome have consumed their actual width.
            client.resize(1480, 860, allow_offscreen=True)
            checks["transition"] = sample_pages(client)
            client.resize(1706, 970, allow_offscreen=True)
            checks["wide"] = sample_pages(client)
            # Deliberately stay wide while exercising a workspace below the old
            # 800-DIP shortcut.  Assertions use rendered bounds, not a guessed art
            # height or a particular monitor work area.
            client.resize(1706, 740, allow_offscreen=True)
            checks["wideShort"] = sample_pages(client)
            client.resize("maximize", None)
            checks["maximized"] = sample_pages(client, out / "maximized-chat.png")
            for size in ("normal", "transition", "wide", "wideShort", "maximized"):
                for name, sample in checks[size].items():
                    label = f"{size}/{name}"
                    host = sample["workspace"]
                    check_header(label, sample["header"], client.dpi, DEFAULT_UI_FONT_SIZE)
                    check_landing_width(label, sample)
                    if size == "transition":
                        check(912 < host["w"] < 1232,
                              f"{label} did not exercise the expanding column at {host['w']:.1f} DIP")
                    if size == "wideShort":
                        check_visible_landing_content(label, sample)
                    if host["w"] >= 1150 and host["h"] >= 800:
                        check(sample["composer"]["y"] <= host["y"] + host["h"] / 2,
                              f"{label} pushes the input below the workspace midpoint")
                        check(sample["art"] is not None and sample["art"]["h"] >= 155,
                              f"{label} uses the small-window illustration on the wide landing page")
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
                check_header(f"large font/{page}", header, client.dpi, LARGE_UI_FONT_SIZE)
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
