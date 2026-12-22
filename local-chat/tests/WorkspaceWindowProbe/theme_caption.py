"""Compare native caption pixels to the XAML surface DURING a preset change."""
import argparse
import pathlib
import sys
import tempfile
import threading
import time
import traceback

import run
from footer_actions import reveal_preset
from close_prompt import caption_metrics, patch_mean, wait_for_workspace

sys.path.insert(0, str(run.HERE.parent / "StartupWindowProbe"))
from shortcut_frames import frame as native_frame


def observe(client, out, preset):
    identifier = "AppearancePreset" + preset.capitalize()
    reveal_preset(client, identifier)
    client.req("scroll-into-view", identifier, "center")
    frame = client.req("rects")
    before = native_frame(client.hwnd)
    buttons, adjacent, y = caption_metrics(client.hwnd, before, frame)
    points = [(l + (r - l) // 4, y) for l, _, r, _ in buttons.values()]
    rows = []
    click_errors = []
    begin = time.perf_counter()

    def invoke():
        try:
            client.req("click", identifier)
        except Exception:
            click_errors.append(traceback.format_exc())

    def sample(image):
        base = patch_mean(image, *adjacent)
        colors = [patch_mean(image, *point) for point in points]
        delta = max(abs(a - b) for color in colors for a, b in zip(base, color))
        if not rows or delta > max(r["delta"] for r in rows):
            if delta > 7:
                image.save(out / f"{preset}-mismatch.png")
        rows.append(dict(ms=round(1000 * (time.perf_counter() - begin)), bar=base,
                         buttons=colors, delta=delta))

    sample(before)
    thread = threading.Thread(target=invoke)
    thread.start()
    try:
        while thread.is_alive() or time.perf_counter() - begin < .65:
            sample(native_frame(client.hwnd))
    finally:
        thread.join()
    if click_errors:
        raise RuntimeError(click_errors[0])
    after = client.req("rects")
    sample(native_frame(client.hwnd))
    current = run.get(client.dir / "local-chat/data/appearance.json")
    if current["PaletteId"] != preset or rows[0]["bar"] == rows[-1]["bar"]:
        raise AssertionError(f"Did not observe a canvas switch to {preset}")
    return dict(target=preset, before=frame["titleBarColors"], after=after["titleBarColors"],
                samples=rows, largestDifference=max(row["delta"] for row in rows))


def verify(client, out, presets):
    wait_for_workspace(client)
    client.resize(960, 740)
    client.click("SettingsButton")
    client.click("AppearanceSettingsSectionItem")
    results = []
    for preset in presets:
        result = observe(client, out, preset)
        print(preset, "frames", len(result["samples"]), "peak", result["largestDifference"], flush=True)
        results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--presets", nargs="+", default=["lemon", "gilt", "cinema", "coast", "folio", "orbit", "monotype",
                                                        "localai", "ripple"])
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    receipt = dict(status="FAIL", sha256=run.sha(args.exe), method="private desktop, PrintWindow")
    with tempfile.TemporaryDirectory(prefix="local-ai-caption-theme-") as folder:
        client = run.Client(args.exe, pathlib.Path(folder), False)
        try:
            client.start()
            receipt["changes"] = verify(client, args.out, args.presets)
            if all(change["largestDifference"] <= 7 for change in receipt["changes"]):
                receipt["status"] = "PASS"
        except Exception:
            receipt["error"] = traceback.format_exc()
            print(receipt["error"])
        finally:
            client.stop()
            run.put(args.out / "receipt.json", receipt)
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
