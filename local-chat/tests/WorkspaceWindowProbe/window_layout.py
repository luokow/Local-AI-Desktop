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


LANDING_COLUMN_WIDTH = 730
LAYOUT_TOLERANCE = 3
HEADER_INTERFACE_ROLE_SIZE = 14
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


def starter_row(client):
    """A StackPanel can keep its old desired width even when the input has shrunk."""
    result = {}
    for width, height in ((1360, 900), (600, 640), (1040, 740)):
        client.resize(width, height, allow_offscreen=True)
        bounds = client.req("rects")["bounds"]
        composer = bounds["ChatComposerSurface"]
        actions = {key: box for key, box in bounds.items()
                   if key.startswith("StarterModule_") or key == "MoreStarterModules"}
        result[str(width)] = {"composer": composer, "actions": actions}
        if not actions or (width == 1360 and len(actions) != 3):
            raise AssertionError(f"Missing landing actions at {width}: {actions}")
        for key, box in actions.items():
            if box["x"] < composer["x"] - LAYOUT_TOLERANCE or (
                    box["x"] + box["w"] > composer["x"] + composer["w"] + LAYOUT_TOLERANCE):
                raise AssertionError(f"Clipped starter {key} at {width}: {box}, column: {composer}")
    return result


def sample_pages(client, capture=None):
    samples = {}
    stages = {"video": "VideoPreviewSurface", "hanhua": "HanhuaPrimarySurface"}
    headings = {"chat": "ChapterTitle", "video": "StudioCanvasLabel", "hanhua": "ChapterTitle"}
    artwork = {"chat": "ChapterArtwork", "video": "StudioArtwork", "hanhua": "ChapterArtwork"}
    primary_actions = {"chat": "SendButton", "video": "StartVideoButton", "hanhua": "HanhuaComposerStartButton"}
    for name, (selector, _, _, composer, _, _) in run.MODES.items():
        client.click(selector)
        layout = client.req("rects")
        bounds = layout["bounds"]
        samples[name] = {
            "window": [layout["width"], layout["height"]],
            "workspace": bounds["WorkspaceLayoutHost"],
            "composer": bounds[composer],
            "heading": bounds.get(headings[name]),
            "art": bounds.get(artwork[name]),
            "stage": bounds.get(stages.get(name, "ChatEmptyState")),
            "timeline": bounds.get("VideoPreviewTimelineSurface") if name == "video" else None,
            "primary_action": bounds.get(primary_actions[name]),
            "header": client.req("header-baselines"),
        }
        if capture is not None and name == "chat":
            client.shot(capture)
    return samples


def lower_edge(bounds):
    return bounds["y"] + bounds["h"]


def large_interface(root):
    path = root / "local-chat/data/reading-layout.json"
    prefs = run.get(path)
    prefs["UiFontSize"] = LARGE_UI_FONT_SIZE
    run.put(path, prefs)


def compact_actions(client):
    """Measure visible children. A clipped parent may still have a valid rectangle."""
    client.resize(460, 675)
    results = {}
    for page, tools in {
        "chat": ("ExpandChatInputButton", "ChatComposerMoreButton", "ChatInputInfoButton"),
        "video": ("VideoConditioningMode", "VideoJobParametersExpander", "VideoComposerMoreButton"),
        # At 460 DIP the full-width segmented selectors deliberately yield to
        # the persisted native selectors.  Their automation ids are the compact
        # contract, rather than hidden wide-card segment buttons.
        "hanhua": ("HanhuaKind", "HanhuaEngine", "HanhuaComposerMoreButton"),
    }.items():
        selector, _, _, surface, _, submit = run.MODES[page]
        client.click(selector)
        bounds = client.req("rects")["bounds"]
        card = bounds[surface]
        controls = results[page] = {key: bounds[key] for key in (*tools, submit)}
        for key, rect in controls.items():
            if (rect["w"] < 20 or rect["x"] < card["x"] - 1
                    or rect["x"] + rect["w"] > card["x"] + card["w"] + 1
                    or rect["y"] < card["y"] - 1 or lower_edge(rect) > lower_edge(card) + 1):
                raise AssertionError(f"{key} clipped in {surface}: {rect}, {card}")
            for other, prior in controls.items():
                if key == other:
                    break
                dx = min(rect["x"] + rect["w"], prior["x"] + prior["w"]) - max(rect["x"], prior["x"])
                dy = min(lower_edge(rect), lower_edge(prior)) - max(rect["y"], prior["y"])
                if min(dx, dy) > 1:
                    raise AssertionError(f"{key} overlaps {other} by {dx:.1f} x {dy:.1f} DIP")
    return results


def measure(exe, out):
    errors = []
    report = {"executable": str(exe), "status": "RUNNING", "checks": {}}
    checks = report["checks"]
    def check(condition, message):
        if not condition:
            errors.append(message)

    def check_header(label, name, header, dpi, ui_font_size):
        rail = header.get("rail", {})
        roles = [rail.get(key) for key in ("chat", "video", "hanhua")]
        check(all(role is not None for role in roles), f"{label} is missing a visible common navigation label")
        if not all(role is not None for role in roles):
            return
        baselines = [role["baseline"] for role in roles]
        difference = (max(baselines) - min(baselines)) * dpi / 96
        check(difference <= 1.01, f"{label} common navigation baselines differ by {difference:.2f} pixels")
        typography = [role.get("typography", {}) for role in roles]
        families = [role.get("family") for role in typography]
        sizes = [role.get("size") for role in typography]
        check(all(isinstance(family, str) and family.strip() for family in families),
              f"{label} has no resolved navigation font family: {families}")
        check(len({family.casefold() for family in families if isinstance(family, str)}) == 1,
              f"{label} navigation font families differ: {families}")
        expected_size = HEADER_INTERFACE_ROLE_SIZE * ui_font_size / DEFAULT_UI_FONT_SIZE
        check(all(isinstance(size, (int, float)) and abs(size - expected_size) <= .01 for size in sizes),
              f"{label} navigation font sizes {sizes} differ from the {ui_font_size}-point UI setting")
        action, selector = header.get("action"), header.get("selector")
        if name == "chat":
            # A fresh chat intentionally removes the document toolbar.  Do not
            # reintroduce its retired breadcrumb merely to satisfy this probe.
            check(action is None and selector is None,
                  f"{label} fresh chat unexpectedly exposes the retired session toolbar")
            return
        check(action is not None and action["w"] > 0 and action["h"] > 0,
              f"{label} is missing the visible new-task action")
        check(selector is not None and selector["w"] > 0 and selector["h"] > 0,
              f"{label} is missing the visible workspace selector")
        if action is not None:
            action_type = action.get("typography", {})
            check(action_type.get("size") == expected_size,
                  f"{label} new-task action size differs from navigation role")

    def check_landing_width(label, name, sample):
        host = sample["workspace"]
        composer = sample["composer"]
        check(composer["x"] >= host["x"] - LAYOUT_TOLERANCE
              and lower_edge(composer) <= lower_edge(host) + LAYOUT_TOLERANCE
              and composer["x"] + composer["w"] <= host["x"] + host["w"] + LAYOUT_TOLERANCE,
              f"{label} composer leaves its workspace")
        action = sample.get("primary_action")
        check(action is not None, f"{label} is missing its primary operation")
        if action is not None:
            check(action["x"] >= composer["x"] - LAYOUT_TOLERANCE
                  and action["x"] + action["w"] <= composer["x"] + composer["w"] + LAYOUT_TOLERANCE
                  and action["y"] >= composer["y"] - LAYOUT_TOLERANCE
                  and lower_edge(action) <= lower_edge(composer) + LAYOUT_TOLERANCE,
                  f"{label} primary operation is clipped or detached from its settings/input card")
        if name == "chat":
            target = min(host["w"], LANDING_COLUMN_WIDTH, max(720, host["w"] - 2 * 96))
            check(abs(composer["w"] - target) <= LAYOUT_TOLERANCE,
                  f"{label} chat composer width {composer['w']:.1f} differs from {target:.1f} (730-DIP cap)")
            host_center = host["x"] + host["w"] / 2
            composer_center = composer["x"] + composer["w"] / 2
            check(abs(composer_center - host_center) <= LAYOUT_TOLERANCE,
                  f"{label} chat composer is not centered in its workspace")
            stage = sample.get("stage")
            check(stage is not None, f"{label} is missing the chat landing canvas")
            if stage is not None:
                check(abs(stage["w"] - composer["w"]) <= LAYOUT_TOLERANCE
                      and abs((stage["x"] + stage["w"] / 2) - composer_center) <= LAYOUT_TOLERANCE,
                      f"{label} chat landing canvas is not aligned with the input column")
                check(stage["y"] <= host["y"] + 32
                      and lower_edge(stage) + 6 <= composer["y"],
                      f"{label} chat landing no longer keeps its intended upper canvas and input gap")
            return
        stage = sample.get("stage")
        check(stage is not None, f"{label} is missing its left work canvas")
        if stage is None:
            return
        check(stage["x"] >= host["x"] - LAYOUT_TOLERANCE
              and stage["x"] + stage["w"] <= host["x"] + host["w"] + LAYOUT_TOLERANCE
              and stage["y"] >= host["y"] - LAYOUT_TOLERANCE
              and lower_edge(stage) <= lower_edge(host) + LAYOUT_TOLERANCE,
              f"{label} work canvas leaves its workspace")
        if host["w"] >= 860:
            overlap = min(lower_edge(stage), lower_edge(composer)) - max(stage["y"], composer["y"])
            check(stage["x"] + stage["w"] <= composer["x"] + LAYOUT_TOLERANCE and overlap >= 48,
                  f"{label} wide workbench is not left canvas / right settings")
        else:
            check(lower_edge(stage) <= composer["y"] + LAYOUT_TOLERANCE,
                  f"{label} stacked workbench covers its input controls")
        if name == "video" and host["w"] >= 860:
            heading, art, timeline = sample.get("heading"), sample.get("art"), sample.get("timeline")
            check(heading is not None and art is not None and timeline is not None,
                  f"{label} video workbench is missing its studio label, artwork, or timeline")
            for role, rect in (("studio label", heading), ("studio artwork", art), ("preview timeline", timeline)):
                if rect is not None:
                    check(rect["x"] >= stage["x"] - LAYOUT_TOLERANCE
                          and rect["x"] + rect["w"] <= stage["x"] + stage["w"] + LAYOUT_TOLERANCE
                          and rect["y"] >= stage["y"] - LAYOUT_TOLERANCE
                          and lower_edge(rect) <= lower_edge(stage) + LAYOUT_TOLERANCE,
                          f"{label} {role} leaves the left preview card")
            if art is not None and timeline is not None:
                check(lower_edge(art) <= timeline["y"] + LAYOUT_TOLERANCE,
                      f"{label} video timeline is not below the preview artwork")

    def check_visible_landing_content(label, name, sample):
        # This probe runs in a fresh profile whose default artwork is header artwork.
        # Check the content that is actually rendered, without assuming the artwork
        # must reserve a fixed vertical share of a short workspace.
        composer = sample["composer"]
        heading = sample["heading"]
        art = sample["art"]
        check(heading is not None, f"{label} is missing the landing heading")
        check(art is not None, f"{label} is missing default header artwork")
        if name == "chat" and heading is not None:
            check(lower_edge(heading) <= composer["y"] + LAYOUT_TOLERANCE,
                  f"{label} landing heading overlaps the composer")
        if name == "chat" and art is not None:
            check(lower_edge(art) <= composer["y"] + LAYOUT_TOLERANCE,
                  f"{label} landing artwork overlaps the composer")
        if name in ("video", "hanhua") and sample.get("stage") is not None:
            stage = sample["stage"]
            if heading is not None:
                check(stage["x"] - LAYOUT_TOLERANCE <= heading["x"]
                      and lower_edge(heading) <= lower_edge(stage) + LAYOUT_TOLERANCE,
                      f"{label} landing heading leaves its work canvas")
            if art is not None:
                check(stage["x"] - LAYOUT_TOLERANCE <= art["x"]
                      and lower_edge(art) <= lower_edge(stage) + LAYOUT_TOLERANCE,
                      f"{label} landing artwork leaves its work canvas")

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
            checks["starterResize"] = starter_row(client)
            client.resize(960, 740)
            checks["normal"] = sample_pages(client)
            # This size reaches the 912--972 DIP response segment after the rail
            # and outer chrome have consumed their actual width.
            client.resize(1020, 860, allow_offscreen=True)
            checks["transition"] = sample_pages(client)
            client.resize(1706, 970, allow_offscreen=True)
            checks["wide"] = sample_pages(client)
            # Deliberately stay wide while exercising a short workspace. Assertions
            # use rendered bounds rather than a guessed art height or monitor area.
            client.resize(1706, 740, allow_offscreen=True)
            checks["wideShort"] = sample_pages(client)
            client.resize("maximize", None)
            checks["maximized"] = sample_pages(client, out / "maximized-chat.png")
            for size in ("normal", "transition", "wide", "wideShort", "maximized"):
                for name, sample in checks[size].items():
                    label = f"{size}/{name}"
                    host = sample["workspace"]
                    check_header(label, name, sample["header"], client.dpi, DEFAULT_UI_FONT_SIZE)
                    check_landing_width(label, name, sample)
                    if size == "transition":
                        check(912 < host["w"] < 972,
                              f"{label} did not exercise the expanding column at {host['w']:.1f} DIP")
                    if size == "wideShort":
                        check_visible_landing_content(label, name, sample)
                    if name == "chat" and host["w"] >= 900 and host["h"] >= 560:
                        # The selected landing keeps the art/copy canvas in the upper
                        # portion, not the retired 56% lower-start composition.
                        ratio = (sample["composer"]["y"] - host["y"]) / host["h"]
                        check(.20 <= ratio < .55,
                              f"{label} chat composer does not retain the approved upper landing balance ({ratio:.3f})")
                        expected_art = min(151, max(40, sample["stage"]["h"] - 77))
                        check(sample["art"] is not None and sample["art"]["h"] + LAYOUT_TOLERANCE >= expected_art,
                              f"{label} uses the compact illustration on the wide landing page")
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
                check_header(f"large font/{page}", page, header, client.dpi, LARGE_UI_FONT_SIZE)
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
            checks["largeFontCompactActions"] = compact_actions(client)
            # Reuse the same private desktop but a fresh session directory.
            import landing_continuity, operations
            client.stop()
            checks["landing"] = landing_continuity.check(run, operations, exe, out/"landing", (desktop_name, desktop))
            errors.extend(checks["landing"]["errors"])
            # The regular installed window group must exercise the same independent
            # inventory as the targeted probe, even without a change ledger.
            import related_controls
            checks["related"] = related_controls.check(run, exe, out/"related", (desktop_name, desktop))
            errors.extend(related_controls.evidence_errors(checks["related"]))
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
