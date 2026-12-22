"""Offline regression for localized one-frame motion breaks in video review."""
import argparse
from fractions import Fraction
from pathlib import Path
import json
import runpy
import time

import av
import numpy as np


def make(path, kind, fps=24, seconds=4):
    """Create controls plus an isolated local temporal outlier; no model is used."""
    rng = np.random.default_rng(9017)
    height, width = 192, 352
    y, x = np.mgrid[:height, :width]
    backdrop = 88 + 22*np.cos(x/17) + 17*np.sin(y/11) + rng.normal(0, 2, (height, width))
    patch = 135 + 32*np.sin(np.mgrid[:48, :56][0]/3) + rng.normal(0, 5, (48, 56))
    with av.open(str(path), "w") as output:
        stream = output.add_stream("libx264", rate=fps, options={"crf": "13", "preset": "veryfast"})
        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
        for i in range(seconds*fps):
            t = i/fps
            shift = round(1.4*i) if kind == "pan" else 0
            image = np.roll(backdrop, shift, axis=1).copy()
            if kind == "cut" and t >= 2:
                image = np.roll(backdrop, 79, axis=0).copy()
            # The subject moves smoothly, then can pause without becoming a defect.
            travel = min(t, 1.6) if kind == "stop" else t
            left = min(width-57, int(58 + 46*travel))
            top = 62
            if kind == "break" and i == round(2*fps):
                # A single-frame local misregistration: its neighbors remain continuous.
                left += 48
                top -= 19
            if kind == "break-second" and i == round(3*fps):
                left += 48
                top -= 19
            if kind == "odd-break" and i == 49:
                # Frame 49 is deliberately outside a 12 Hz 24-fps sample phase.
                left += 48
                top -= 19
            image[top:top+48, left:left+56] = patch
            frame = av.VideoFrame.from_ndarray(np.clip(image, 0, 255).astype(np.uint8), format="gray")
            frame.pts, frame.time_base = i, Fraction(1, fps)
            output.mux(stream.encode(frame))
        output.mux(stream.encode())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--problem", type=Path, nargs="*", default=[])
    parser.add_argument("--control", type=Path, nargs="*", default=[])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    review = runpy.run_path(str(args.worker))["review"]
    checks, failures = {}, []

    def check(name, path, expected, request=None):
        started = time.monotonic()
        result = review(str(path.resolve()), dict(expectMotion=True, **(request or {})))
        elapsed = time.monotonic()-started
        points = [point for point in result["issues"] if point["code"] == "motion-break"]
        checks[name] = dict(file=str(path), seconds=elapsed, points=points, review=result)
        print(name, "at", [point["seconds"] for point in points], "cpu", round(elapsed, 3), flush=True)
        if expected is None:
            if points:
                failures.append((name, "unexpected", points))
        elif len(points) != 1 or not (expected[0] <= points[0]["seconds"] <= expected[1]):
            failures.append((name, "expected one point", expected, points))
        return elapsed

    paths = {}
    for kind in ("normal", "pan", "stop", "cut", "break", "break-second", "odd-break"):
        paths[kind] = args.out/(kind+".mp4")
        make(paths[kind], kind)
    check("synthetic-break", paths["break"], (1.85, 2.15))
    check("synthetic-odd-frame", paths["odd-break"], (1.95, 2.14))
    non24 = args.out/"break-30fps.mp4"
    make(non24, "break", fps=30)
    check("synthetic-non24", non24, (1.9, 2.1))
    check("synthetic-break-skipped", paths["break"], None, {"skipMotionBreak": True})
    check("synthetic-second-shot", paths["break-second"], (2.85, 3.15), {"cuts": [2]})
    check("synthetic-second-shot-skipped", paths["break-second"], None,
          {"cuts": [2], "skipMotionShots": [1]})
    for kind in ("normal", "pan", "stop", "cut"):
        check("synthetic-"+kind, paths[kind], None, {"cuts": [2]} if kind == "cut" else None)
    for index, path in enumerate(args.problem):
        # Existing reported footage is evidence only: it may be a detail failure rather than this narrow signal.
        check("reported-%d" % index, path, None)
    for index, path in enumerate(args.control):
        check("unchanged-%d" % index, path, None)
    long_path = args.out/"long-normal.mp4"
    make(long_path, "normal", seconds=24)
    baseline = check("long-normal-baseline", long_path, None, {"skipMotionBreak": True})
    elapsed = check("long-normal", long_path, None)
    if elapsed > baseline*1.55+.5:
        failures.append(("long-normal", "motion review overhead", baseline, elapsed))
    (args.out/"receipt.json").write_text(json.dumps(
        dict(status="fail" if failures else "pass", problems=failures, checks=checks), ensure_ascii=False, indent=2),
        encoding="utf-8")
    assert not failures, failures


if __name__ == "__main__":
    main()
