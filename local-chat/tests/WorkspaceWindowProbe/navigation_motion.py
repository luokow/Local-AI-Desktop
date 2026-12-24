"""Native motion regression for the workspace selector and activity drawer.

Use ``--receipt`` to inspect an existing capture without opening the client, or
``--exe ... --out ...`` to make an isolated private-desktop capture.
"""
from pathlib import Path
import argparse
import json
import tempfile
import threading
import time
import traceback

from PIL import ImageChops, ImageStat
import win32gui as gui

import operations
import run
from theme_caption import native_frame


# A whole surface must differ materially from both endpoints.  This is the
# same native PrintWindow measurement used by the .44 investigation, with the
# stricter 18% threshold chosen from its .44 (jump) and .45 (slide) receipts.
MIN_ENDPOINT_FRACTION = .18
MAX_ENDPOINT_FRACTION = 1.10
MIN_SURFACE_DIFFERENCE = 2.0
MIN_FRAMES = 10
MIN_CAPTURE_MS = 500
MAX_SAMPLE_GAP_MS = 90


def _frames(state):
    """Return validated samples and frame candidates independent of capture code."""
    try:
        delta = float(state["difference"])
        samples = [(int(ms), float(start), float(end)) for ms, start, end in state["frames"]]
    except (KeyError, TypeError, ValueError) as error:
        raise AssertionError(f"malformed motion state: {error}") from error
    if delta < MIN_SURFACE_DIFFERENCE:
        raise AssertionError(f"surface change {delta:.3f} is too small to distinguish a whole-card motion")
    if not samples:
        raise AssertionError("empty motion capture")
    if len(samples) < MIN_FRAMES or samples[-1][0] - samples[0][0] < MIN_CAPTURE_MS:
        raise AssertionError(f"capture is too short or sparse ({len(samples)} frames, {samples[-1][0] - samples[0][0]}ms)")
    gaps = [later[0] - earlier[0] for earlier, later in zip(samples, samples[1:])]
    if max(gaps, default=MAX_SAMPLE_GAP_MS + 1) > MAX_SAMPLE_GAP_MS:
        raise AssertionError(f"sampling gap {max(gaps)}ms can skip the motion")
    return delta, [sample for sample in samples if
                   sample[1] > MIN_ENDPOINT_FRACTION * delta and
                   sample[2] > MIN_ENDPOINT_FRACTION * delta and
                   max(sample[1], sample[2]) < MAX_ENDPOINT_FRACTION * delta]


def assess_receipt(receipt):
    """Return observable failures; suitable for offline receipt regression checks."""
    failures = []
    if receipt.get("status") != "CAPTURED":
        return [f"capture status is {receipt.get('status')!r}"]
    states = receipt.get("states")
    if not isinstance(states, dict):
        return ["receipt has no states map"]
    for surface in ("navigation", "drawer"):
        for enabled in (True, False):
            name = f"{surface}-{enabled}"
            state = states.get(name)
            if not isinstance(state, dict):
                failures.append(f"missing {name}")
                continue
            try:
                _, middle = _frames(state)
            except AssertionError as error:
                failures.append(f"{name}: {error}")
                continue
            if enabled and not middle:
                failures.append(f"{name}: no whole-surface intermediate frame")
            if not enabled and middle:
                failures.append(f"{name}: motion remained when disabled")
    return failures


def assert_receipt(receipt):
    failures = assess_receipt(receipt)
    if failures:
        raise AssertionError("; ".join(failures))


def _difference(left, right):
    return round(sum(ImageStat.Stat(ImageChops.difference(left, right)).mean) / 3, 3)


def _sample(client, control, name, out, states):
    """Capture one user-visible control transition using the .44 native ROI method."""
    rects = client.req("rects")
    bounds, scale = rects["bounds"], rects["scale"]
    width, height = gui.GetClientRect(client.hwnd)[2:]
    if control == "VideoModeItem":
        first, last = bounds["ChatModeItem"], bounds["HanhuaModeItem"]
        roi = (first["x"] * scale, first["y"] * scale,
               (last["x"] + last["w"]) * scale, (first["y"] + first["h"]) * scale)
    else:
        # This deliberately covers the panel, not its label, so focus/text repaint
        # alone cannot be interpreted as the drawer moving.
        roi = (width * .70, height * .21, width * .94, height * .91)
    origin, window = gui.ClientToScreen(client.hwnd, (0, 0)), gui.GetWindowRect(client.hwnd)
    box = tuple(round(value + origin[index % 2] - window[index % 2]) for index, value in enumerate(roi))
    capture = lambda: native_frame(client.hwnd).crop(box)
    time.sleep(.34)
    before, errors = capture(), []

    def click():
        try:
            client.req("click", control)
        except BaseException:
            errors.append(traceback.format_exc())

    action = threading.Thread(target=click)
    started = time.perf_counter()
    action.start()
    images = []
    while time.perf_counter() - started < .88 or action.is_alive():
        image = capture()
        images.append((round(1000 * (time.perf_counter() - started)), image))
        time.sleep(.007)
    action.join()
    if errors:
        raise AssertionError(errors)
    after = capture()
    delta = _difference(before, after)
    states[name] = {"difference": delta,
                    "frames": [(ms, _difference(image, before), _difference(image, after)) for ms, image in images]}
    before.save(out / f"{name}-start.png")
    after.save(out / f"{name}-end.png")
    if delta > 0:
        chosen = max(range(len(images)), key=lambda i: min(states[name]["frames"][i][1:]))
        for i in range(max(0, chosen - 1), min(len(images), chosen + 2)):
            ms, image = images[i]
            image.save(out / f"{name}-{ms}ms.png")


def capture(exe, out):
    out.mkdir(parents=True, exist_ok=False)
    states = {}
    receipt = {"status": "RUNNING", "method": "Native WinUI PrintWindow, private test desktop",
               "sha": run.sha(exe), "states": states}
    with tempfile.TemporaryDirectory(prefix="navigation-motion-", ignore_cleanup_errors=True) as folder:
        client = run.Client(exe, Path(folder), False, history=True)
        try:
            def seed(root):
                run.put(root / "local-chat/data/appearance.json",
                        {"PaletteId": "folio", "IconId": "folio", "ArtworkId": "folio", "Placement": "header"})
            client.start(configure=seed)
            operations.wait_for_workspace(client)
            client.resize(960, 720, allow_offscreen=True)
            for enabled in (True, False):
                client.click("ChatModeItem")
                client.click("SettingsButton")
                client.click("AppearanceSettingsSectionItem")
                if client.toggle_state("AppearanceMotionToggle")["isOn"] != enabled:
                    client.toggle("AppearanceMotionToggle")
                if client.toggle_state("AppearanceMotionToggle")["isOn"] != enabled:
                    raise AssertionError("AppearanceMotionToggle did not retain requested state")
                client.click("ReturnToWorkspace")
                client.select("SessionPicker", "chat-history")
                client.click("VideoModeItem")
                client.click("ChatModeItem")
                _sample(client, "VideoModeItem", f"navigation-{enabled}", out, states)
                client.click("ChatModeItem")
                if "ClipReplyButton" not in client.req("rects")["bounds"]:
                    raise AssertionError("ClipReplyButton is unavailable")
                _sample(client, "ClipReplyButton", f"drawer-{enabled}", out, states)
                if "ActivityDrawerRestoreClip" not in client.req("rects")["bounds"]:
                    raise AssertionError("activity drawer did not open")
                client.click("OpenClipsButton")
                if "ActivityDrawerRestoreClip" in client.req("rects")["bounds"]:
                    raise AssertionError("activity drawer did not close")
            receipt["status"] = "CAPTURED"
            assert_receipt(receipt)
        except Exception:
            receipt["status"] = "FAIL"
            receipt["error"] = traceback.format_exc()
            raise
        finally:
            client.stop()
            run.put(out / "receipt.json", receipt)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--receipt", type=Path, help="offline: assess an existing receipt")
    args = parser.parse_args()
    if args.receipt:
        if args.exe or args.out:
            parser.error("--receipt is offline-only; do not combine it with --exe/--out")
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        assert_receipt(receipt)
        print("PASS", args.receipt)
        return
    if not args.exe or not args.out:
        parser.error("--exe and --out are required for a native capture")
    capture(args.exe, args.out)
    print("PASS", args.out / "receipt.json")


if __name__ == "__main__":
    main()
