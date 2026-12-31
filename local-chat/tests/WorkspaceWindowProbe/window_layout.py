"""Exercise restored/maximized geometry, real header text, and graceful close/reopen."""
import argparse
from pathlib import Path
import tempfile
import time
import traceback
import uuid

import win32api

import design_parity
import run
from operations import wait_for_workspace


LANDING_COLUMN_WIDTH = 840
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
    frames = {}
    for name, (selector, *_) in run.HEIGHT_BARS.items():
        client.click(selector)
        layout = frames[name] = client.req("rects")
        errors = design_parity.home_errors(layout, name)
        errors.extend(design_parity.model_group_errors(name, layout))
        if errors:
            raise AssertionError(errors)
        bounds = layout["bounds"]
        samples[name] = {
            "window": [layout["width"], layout["height"]],
            "workspace": bounds["WorkspaceLayoutHost"],
            "composer": bounds[design_parity.CARDS[name]],
            "heading": bounds.get("ChapterTitle"),
            "art": bounds.get("ChapterArtwork"),
            "stage": bounds.get({"chat":"ChatEmptyState", "image":"ImageIntroduction"}.get(name,"StudioWelcome")),
            "primary_action": bounds[design_parity.ACTIONS[name]],
            "model_controls": {key: bounds[key] for key in ("ComposerModelButton", "WorkspaceModelMenu")},
            "header": client.req("header-baselines"),
        }
        if capture is not None and name == "chat":
            client.shot(capture)
    errors = design_parity.compare_homes(frames)
    if errors:
        raise AssertionError(errors)
    return samples


def lower_edge(bounds):
    return bounds["y"] + bounds["h"]


def minimum_chat_art_height(stage):
    # The wide default title uses 77 DIP. As the canvas grows from 207
    # to 235, half the extra height goes to clearance, up to 14 DIP.
    height = stage["h"]
    inset = min(14, max(0, (height - 207) / 2)) if stage["w"] >= 700 else 0
    return min(151, max(40, height - 77 - inset))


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
        "chat": ("ExpandChatInputButton", "MoreActionsButton", "ChatInputInfoButton"),
        "video": ("ImportFirstFrame", "StudioHomeMore"),
        "image": ("ImageBack", "ImageParameters", "ExpandImagePrompt", "ImageHomeMore"),
        "hanhua": ("HomeGameKind", "HomeImageKind", "StudioHomeMore"),
    }.items():
        selector = run.HEIGHT_BARS[page][0]
        surface, submit = design_parity.CARDS[page], design_parity.ACTIONS[page]
        client.click(selector)
        frame = client.req("rects")
        if errors := design_parity.model_group_errors(page, frame):
            raise AssertionError(errors)
        bounds = frame["bounds"]
        card = bounds[surface]
        controls = results[page] = {key: bounds[key] for key in (*tools, submit)}
        for key, rect in controls.items():
            if (rect["w"] < 20 or rect["h"] < 20 or rect["x"] < card["x"] - 1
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


SECTIONS = ("responsive", "restore", "landing", "related")


def _finish_section(report, out, section, errors):
    report["status"] = "FAIL" if errors else ("SECTION_PASS" if section else "PASS")
    if section:
        report["section"] = section
    report["errors"] = errors
    run.put(out / "receipt.json", report)
    if errors:
        raise SystemExit("\n".join(errors))


def _add_independent_check(report, section, exe, out, desktop_info):
    """Add one self-contained check to a shared or fresh private desktop run."""
    if section == "landing":
        import landing_continuity
        import operations
        result = landing_continuity.check(run, operations, exe, out / section, desktop_info)
        report["checks"][section] = result
        return result["errors"]
    import related_controls
    result = related_controls.check(run, exe, out / section, desktop_info)
    report["checks"][section] = result
    return related_controls.evidence_errors(result)


def _independent_section(exe, out, section):
    """Run a self-contained window check without starting the geometry chain."""
    errors = []
    report = {"executable": str(exe), "status": "RUNNING", "checks": {}}
    desktop_name = "LocalAIGeometry" + uuid.uuid4().hex[:8]
    desktop = run.svc.CreateDesktop(desktop_name, 0, run.con.MAXIMUM_ALLOWED, None)
    try:
        errors.extend(_add_independent_check(report, section, exe, out, (desktop_name, desktop)))
    except Exception:
        errors.append(traceback.format_exc())
    finally:
        desktop.CloseDesktop()
    _finish_section(report, out, section, errors)


def measure(exe, out, section=None):
    if section not in (None, *SECTIONS):
        raise ValueError(f"Unknown window-layout section {section!r}. Choose from {', '.join(SECTIONS)}")
    if section in ("landing", "related"):
        return _independent_section(exe, out, section)
    errors = []
    report = {"executable": str(exe), "status": "RUNNING", "checks": {}}
    checks = report["checks"]

    def check(condition, message):
        if not condition:
            errors.append(message)

    def check_header(label, name, header, dpi, ui_font_size):
        rail = header.get("rail", {})
        roles = [rail.get(key) for key in ("chat", "video", "hanhua", "image")]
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
        # All four fresh homes hide the working-session picker. The new
        # action belongs to the rail, whose compact mode can hide its text.
        check(selector is None, f"{label} fresh home exposes a working-session selector")
        if action is not None:
            check(action["w"] > 0 and action["h"] > 0, f"{label} invisible new-task action")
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
        target = min(host["w"], LANDING_COLUMN_WIDTH, max(720, host["w"] - 2 * 96))
        check(abs(composer["w"] - target) <= LAYOUT_TOLERANCE,
              f"{label} card width {composer['w']:.1f} differs from {target:.1f} (840-DIP cap)")
        host_center = host["x"] + host["w"] / 2
        composer_center = composer["x"] + composer["w"] / 2
        check(abs(composer_center - host_center) <= LAYOUT_TOLERANCE,
              f"{label} card is not centered in its workspace")
        stage = sample.get("stage")
        check(stage is not None, f"{label} is missing the landing canvas")
        if stage is not None:
            # StudioWelcome spans the workspace. The other introductions use
            # the composer column. A shared empty command row shifts all four
            # by the same amount, so comparing their centers alone misses it.
            expected_width = host["w"] if name in ("video", "hanhua") else composer["w"]
            check(abs(stage["w"] - expected_width) <= LAYOUT_TOLERANCE
                  and abs((stage["x"] + stage["w"] / 2) - composer_center) <= LAYOUT_TOLERANCE,
                  f"{label} landing canvas is not aligned with the input column")
            inset = stage["y"] - host["y"]
            gap = composer["y"] - lower_edge(stage)
            check(-LAYOUT_TOLERANCE <= inset <= 32 and gap >= 6,
                  f"{label} lost its upper canvas or input gap (top {inset:.1f}, gap {gap:.1f} DIP)")

    def check_visible_landing_content(label, sample):
        for key in ("heading", "art"):
            rect = sample.get(key)
            check(rect is not None, f"{label} is missing the default {key}")
            if rect is not None:
                check(lower_edge(rect) <= sample["composer"]["y"] + LAYOUT_TOLERANCE,
                      f"{label} {key} overlaps the composer")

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
            if section != "restore":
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
                            check_visible_landing_content(label, sample)
                        if name == "chat" and host["w"] >= 900 and host["h"] >= 560:
                            # The selected landing keeps the art/copy canvas in the upper
                            # portion, not the retired 56% lower-start composition.
                            ratio = (sample["composer"]["y"] - host["y"]) / host["h"]
                            check(.20 <= ratio < .55,
                                  f"{label} chat composer does not retain the approved upper landing balance ({ratio:.3f})")
                            expected_art = minimum_chat_art_height(sample["stage"])
                            check(sample["art"] is not None and sample["art"]["h"] + LAYOUT_TOLERANCE >= expected_art,
                                  f"{label} uses the compact illustration on the wide landing page "
                                  f"(canvas {sample['stage']['h']:.1f}, expected {expected_art:.1f}, art {sample['art']})")
            else:
                client.resize("maximize", None)
            if section == "responsive":
                _finish_section(report, out, section, errors)
                return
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
            client.preserve_reading = True
            client.start(configure=large_interface, preserve_settings=True)
            wait_for_workspace(client)
            reopened = run.gui.GetWindowRect(client.hwnd)
            checks["reopened"] = reopened
            check(max(abs(a-b) for a,b in zip(reopened, normal)) <= 3,
                  f"Restored bounds changed from {normal} to {reopened}")
            client.resize("maximize", None)
            checks["largeFontHeaders"] = {}
            for page, (selector, *_) in run.HEIGHT_BARS.items():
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
            if section == "restore":
                _finish_section(report, out, section, errors)
                return
            # Reuse the same private desktop but a fresh session directory.
            client.stop()
            errors.extend(_add_independent_check(report, "landing", exe, out, (desktop_name, desktop)))
            # The regular installed window group must exercise the same independent
            # inventory as the targeted probe, even without a change ledger.
            errors.extend(_add_independent_check(report, "related", exe, out, (desktop_name, desktop)))
        except Exception:
            errors.append(traceback.format_exc())
        finally:
            client.stop()
            desktop.CloseDesktop()
    _finish_section(report, out, section, errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--section", choices=SECTIONS)
    parser.add_argument("--change-ledger", type=Path)
    args = parser.parse_args()
    if args.change_ledger:
        if args.section not in (None, "related"):
            parser.error("--change-ledger requires the full group or --section related")
        import related_controls
        related_controls.require_scope(run.get(args.change_ledger))
    args.out.mkdir(parents=True, exist_ok=True)
    measure(args.exe.resolve(), args.out.resolve(), args.section)
