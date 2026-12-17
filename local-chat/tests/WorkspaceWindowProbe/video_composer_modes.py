"""Exercise native selections and width changes without submitting a job.

Run next to run.py with an isolated executable and a new receipt directory.
Use --widths for the three-page width sweep. The default selects real popup
items and verifies the label drawn by WinUI, not just the accessibility name.
"""
import argparse
import hashlib
from pathlib import Path
import tempfile
import traceback

import run
import video_composer


WIDTHS = (
    306, 320, 350, 380, 400, 420, 430, 440, 450, 460, 481, 500, 521,
    540, 570, 651, 709, 719, 720, 721, 737, 748, 780, 811, 850, 861,
    870, 899, 901, 911, 960,
)
SELECTIONS = (
    ("video", "VideoConditioningMode", "Text", "FirstFrame"),
    ("hanhua", "HanhuaKind", "game", "image"),
)
OPTION_CONTROLS = {
    "FirstFrame": ("PickFirstFrameButton", "ClearFirstFrameButton"),
    "image": ("HanhuaPickFolderSurface", "HanhuaAlternateImageSource"),
}


def check_widths(client, out, report):
    for width in WIDTHS:
        client.resize(width, 700)
        window = client.req("rects")
        result = video_composer.snapshot(
            client, out, str(width), [], english=report["english"]
        )
        result["area"] = [window["width"], window["height"]]
        report["cases"][str(width)] = result
        if result["errors"]:
            report["errors"].append([width, result["errors"]])
        if result["errors"] or width in (306, 440, 460, 960):
            for mode, controls in run.MODES.items():
                client.click(controls[0])
                client.shot(out / f"{width}-{mode}.png")
        run.put(out / "receipt.json", report)


def caption_errors(record):
    expected = record["expected"]
    actual = record["displayed"]
    errors = []
    if (not record["accessible"] or not actual.get("accessibleName")
            or record["selection"] != expected or actual["selected"] != expected):
        errors.append("missing accessible option or changed selection")
    # WinUI temporarily moves a selected item's content into a presenter.
    # Inspect rendered text blocks even when ComboBoxItem.Content is null.
    labels = actual["labels"]
    if not labels or any(not label["text"].strip() or label["trimmed"] for label in labels):
        errors.append("missing or clipped caption")
    if (record["width"] > 900 and expected in ("Text", "game", "image")
            and actual.get("accessibleName") not in [label["text"] for label in labels]):
        errors.append("full label did not return")
    return errors


def check_option(client, out, report, mode, key, expected, width):
    client.resize(width, 700)
    frame = client.req("rects")
    bounds = frame["bounds"]
    record = {
        "element": key, "expected": expected, "width": frame["width"],
        "selection": client.req("selected", key)["id"],
        "accessible": bool(client.info(key).get("accessibleName")),
        "displayed": client.req("selected-caption", key),
    }
    index = len(report["cases"])
    report["cases"].append(record)
    client.shot(out / f"{index:02d}-{mode}-{width}.png")
    errors = caption_errors(record)
    card = bounds[run.MODES[mode][3]]
    if key not in bounds or not run.geometry.contains(card, bounds[key]):
        errors.append("selector outside composer")
    if expected in OPTION_CONTROLS:
        controls = {item: bounds[item] for item in OPTION_CONTROLS[expected]}
        record["controls"] = controls
        if not all(run.geometry.contains(card, rect) for rect in controls.values()):
            errors.append("option control outside composer")
        if run.geometry.intersects(*controls.values()):
            errors.append("option controls overlap")
    if errors:
        report["errors"].append([index, key, expected, width, errors])
    run.put(out / "receipt.json", report)


def check_selections(client, out, report):
    for mode, key, default, other in SELECTIONS:
        client.resize(306, 700)
        client.click(run.MODES[mode][0])
        for width in (306, 460, 960, 460):
            check_option(client, out, report, mode, key, default, width)
        client.popup_select(key, other)
        for width in (460, 960, 306, 460):
            check_option(client, out, report, mode, key, other, width)
        client.popup_select(key, default)
        check_option(client, out, report, mode, key, default, 960)
    if client.req("selected", "HanhuaEngine")["id"] != "local":
        report["errors"].append("draft engine changed")
    if len(report["cases"]) != 18:
        report["errors"].append("incomplete selection run")


def check_manual(client, out, report):
    # Navigate away before resizing so a cached size on the hidden chat page
    # cannot dictate the lower bound on the two other workspaces.
    for index, (mode, width) in enumerate((
        ("chat", 960), ("hanhua", 460), ("video", 440), ("chat", 460),
        ("video", 306), ("hanhua", 460), ("chat", 440), ("video", 960),
    )):
        client.click(run.MODES[mode][0])
        client.resize(width, 740 if width == 960 else 675)
        frames = {}
        for name, (tab, _, _, surface, footer, action) in run.MODES.items():
            client.click(tab)
            bounds = client.req("rects")["bounds"]
            card = bounds[surface]
            frames[name] = {"card": card, "primary": bounds[action]}
            if (not run.geometry.contains(card, bounds[action])
                    or run.geometry.bottom(card) > bounds[footer]["y"] + 1):
                report["errors"].append([index, name, "action clipped or footer covered"])
        report["cases"].append({"origin": mode, "width": width, "pages": frames})
        for key in ("y", "h"):
            values = [frame["card"][key] for frame in frames.values()]
            if max(values) - min(values) > 2:
                report["errors"].append([index, mode, width, key, values])
        run.put(out / "receipt.json", report)


def verify(exe, out, *, english=False, widths=False, manual=False):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {
        "sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "english": english, "status": "FAIL", "errors": [],
        "cases": {} if widths else [],
    }

    def setup(root):
        if english:
            (root / "local-chat/data/ui-language.txt").write_text("en-US", encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="composer-modes-", ignore_cleanup_errors=True) as tmp:
        client = run.Client(exe.resolve(), Path(tmp), False)
        try:
            if manual:
                client.ratios = dict(ManualInputRatio=.21156, VideoInputRatio=.15,
                                     HanhuaInputRatio=.26021)
            client.start(setup)
            if manual:
                check_manual(client, out, report)
            elif widths:
                check_widths(client, out, report)
            else:
                check_selections(client, out, report)
            if not report["errors"]:
                report["status"] = "PASS"
        except Exception:
            report["traceback"] = traceback.format_exc()
            raise
        finally:
            client.stop()
            run.put(out / "receipt.json", report)
    print(report["status"], len(report["cases"]), report["errors"][:4])
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--english", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--widths", action="store_true")
    mode.add_argument("--manual", action="store_true")
    raise SystemExit(verify(**vars(parser.parse_args())))
