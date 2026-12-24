"""CPU-only, conservative local repairs for isolated video defects.

The caller supplies already-reviewed frame and region coordinates.  This module never
detects defects and never alters the input file.  It produces a separate MP4 only when
at least one bounded repair can be made safely.
"""
from __future__ import annotations

import os
import tempfile
from fractions import Fraction
from pathlib import Path

import av
import numpy as np


MAX_PIXELS = 1920 * 1080
MAX_REGION_SHARE = .16
MAX_SHIFT = 8


def _inside(box, width, height):
    try:
        left, top, right, bottom = [int(round(float(v))) for v in box]
    except (TypeError, ValueError):
        return None
    left, top = max(0, left), max(0, top)
    right, bottom = min(width, right), min(height, bottom)
    if right - left < 8 or bottom - top < 8:
        return None
    if (right - left) * (bottom - top) > width * height * MAX_REGION_SHARE:
        return None
    return left, top, right, bottom


def _shift(image, dx, dy):
    result = np.zeros_like(image)
    height, width = image.shape[:2]
    sx0, sx1 = max(0, -dx), min(width, width - dx)
    sy0, sy1 = max(0, -dy), min(height, height - dy)
    if sx1 > sx0 and sy1 > sy0:
        result[sy0 + dy:sy1 + dy, sx0 + dx:sx1 + dx] = image[sy0:sy1, sx0:sx1]
    return result


def _interpolate(previous, current, following, box):
    left, top, right, bottom = box
    # An isolated failure has good neighbouring frames.  Blend only the supplied
    # region.  Motion is estimated from high-change pixels, so static scenery does
    # not suppress movement of a limb.
    margin = min(24, left, top, previous.shape[1] - right, previous.shape[0] - bottom)
    x0, y0, x1, y1 = left - margin, top - margin, right + margin, bottom + margin
    a, b = previous[y0:y1, x0:x1], following[y0:y1, x0:x1]
    difference = np.abs(a.astype(np.int16) - b.astype(np.int16)).mean(axis=2)
    # A broken limb can occur while the actor has stopped.  In that special case
    # the two good neighbours are themselves the best reconstruction; do not
    # reject merely because motion estimation has no signal.
    if float(difference.mean()) < .75:
        result = current.copy()
        result[top:bottom, left:right] = previous[top:bottom, left:right]
        return result
    active = difference > 14
    if active.mean() < .012:
        return None
    best = None
    for dy in range(-12, 13):
        for dx in range(-12, 13):
            moved = _shift(a, dx, dy)
            valid = _shift(active.astype(np.uint8), dx, dy).astype(bool) | active
            if valid.sum() < 40:
                continue
            score = np.abs(moved.astype(np.int16) - b.astype(np.int16)).mean(axis=2)[valid].mean()
            if best is None or score < best[0]:
                best = score, dx, dy
    if best is None or abs(best[1]) > 12 or abs(best[2]) > 12:
        return None
    dx, dy = best[1], best[2]
    midpoint_a = _shift(previous, int(round(dx / 2)), int(round(dy / 2)))
    midpoint_b = _shift(following, -int(round(dx / 2)), -int(round(dy / 2)))
    # The planted shoe and background often stay still while the shin moves.
    # Prefer the unshifted neighbours wherever they already agree.
    region = np.s_[top:bottom,left:right]
    a0,b0 = previous[region].astype(np.int16),following[region].astype(np.int16)
    a1,b1 = midpoint_a[region].astype(np.int16),midpoint_b[region].astype(np.int16)
    static = (np.abs(a0-b0).mean(axis=2) < 9)[...,None]
    repair = (np.where(static,a0+b0,a1+b1)//2).astype(np.uint8)
    result = current.copy()
    result[region] = repair
    return result


def _slide(previous, current, following, box, dx, dy):
    if abs(dx) > MAX_SHIFT or abs(dy) > MAX_SHIFT:
        return None
    left, top, right, bottom = box
    result = current.copy()
    # Fill the former small foot area from temporal neighbours before placing the
    # translated region.  This is deliberately limited to a small correction.
    fill = ((previous.astype(np.uint16) + following.astype(np.uint16)) // 2).astype(np.uint8)
    result[top:bottom, left:right] = fill[top:bottom, left:right]
    patch = current[top:bottom, left:right]
    target_left, target_top = left + dx, top + dy
    target_right, target_bottom = right + dx, bottom + dy
    if target_left < 0 or target_top < 0 or target_right > current.shape[1] or target_bottom > current.shape[0]:
        return None
    # Feather avoids a hard rectangular seam.  The correction remains local.
    alpha = np.ones(patch.shape[:2], np.float32)
    feather = min(4, patch.shape[0] // 4, patch.shape[1] // 4)
    if feather:
        ramp = np.linspace(0, 1, feather + 2, dtype=np.float32)[1:-1]
        for index, value in enumerate(ramp):
            alpha[index, :] *= value
            alpha[-index - 1, :] *= value
            alpha[:, index] *= value
            alpha[:, -index - 1] *= value
    destination = result[target_top:target_bottom, target_left:target_right]
    result[target_top:target_bottom, target_left:target_right] = (
        destination * (1 - alpha[..., None]) + patch * alpha[..., None]).astype(np.uint8)
    return result


def _safe_fixes(fixes, width, height, frames):
    accepted = {}
    for raw in fixes if isinstance(fixes, list) else []:
        if not isinstance(raw, dict) or raw.get("kind") not in {"limb-break", "foot-slide"}:
            continue
        try:
            frame = int(raw["frame"])
        except (KeyError, TypeError, ValueError):
            continue
        if frame <= 0 or frame >= frames - 1 or frame in accepted:
            continue
        box = _inside(raw.get("box"), width, height)
        if box is None:
            continue
        try:
            dx, dy = int(round(float(raw.get("dx", 0)))), int(round(float(raw.get("dy", 0))))
        except (TypeError, ValueError):
            continue
        if raw["kind"] == "foot-slide" and (not dx and not dy or abs(dx) > MAX_SHIFT or abs(dy) > MAX_SHIFT):
            continue
        accepted[frame] = raw["kind"], box, dx, dy
    return accepted


def _probe_cfr(path):
    with av.open(path) as source:
        stream = source.streams.video[0]
        fps = stream.average_rate
        if not fps or stream.width * stream.height > MAX_PIXELS:
            return None
        interval = 1 / float(fps)
        previous_time = None
        count = 0
        for frame in source.decode(stream):
            if frame.time is None or (previous_time is not None and abs((frame.time - previous_time) - interval) > interval * .08):
                return None
            previous_time = frame.time
            count += 1
        if count < 3:
            return None
        return stream.width, stream.height, fps, count


def _write_video(path, width, height, rate, fixes, source_path):
    with av.open(source_path) as pixels, av.open(source_path) as audio_source, av.open(path, "w", format="mp4") as output:
        video = output.add_stream("libx264", rate=rate, options={"crf": "15", "preset": "veryfast", "threads": "1"})
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        copied_audio = {}
        for audio in audio_source.streams.audio:
            copied = output.add_stream(audio.codec_context.name, rate=audio.rate)
            copied.layout = audio.layout
            copied.codec_context.extradata = audio.codec_context.extradata
            copied_audio[audio.index] = copied
        changed = 0
        decoded = pixels.decode(pixels.streams.video[0])
        previous = next(decoded).to_ndarray(format="rgb24")
        current = next(decoded).to_ndarray(format="rgb24")
        first = av.VideoFrame.from_ndarray(previous, format="rgb24")
        first.pts, first.time_base = 0, Fraction(1, rate)
        for packet in video.encode(first):
            output.mux(packet)
        for index, following_frame in enumerate(decoded, start=1):
            following = following_frame.to_ndarray(format="rgb24")
            image = current
            spec = fixes.get(index)
            if spec:
                kind, box, dx, dy = spec
                updated = _interpolate(previous, image, following, box) if kind == "limb-break" else _slide(previous, image, following, box, dx, dy)
                if updated is not None:
                    image, changed = updated, changed + 1
            frame = av.VideoFrame.from_ndarray(image, format="rgb24")
            frame.pts, frame.time_base = index, Fraction(1, rate)
            for packet in video.encode(frame):
                output.mux(packet)
            previous, current = current, following
        last = av.VideoFrame.from_ndarray(current, format="rgb24")
        last.pts, last.time_base = index + 1, Fraction(1, rate)
        for packet in video.encode(last):
            output.mux(packet)
        for packet in video.encode():
            output.mux(packet)
        if copied_audio:
            for packet in audio_source.demux(audio_source.streams.audio):
                if packet.size:
                    packet.stream = copied_audio[packet.stream.index]
                    output.mux(packet)
    return changed


def light_repair(path, destination, fixes):
    """Write a repaired copy or return unchanged without creating one."""
    if not all(isinstance(value, str) and os.path.isabs(value) for value in (path, destination)):
        raise ValueError("absolute-path-required")
    if not os.path.isfile(path) or os.path.exists(destination):
        raise ValueError("invalid-destination")
    Path(destination).parent.mkdir(parents=True, exist_ok=True)
    prepared = _probe_cfr(path)
    if prepared is None:
        return {"changed": 0, "frames": 0}
    width, height, rate, frames = prepared
    fixes = _safe_fixes(fixes, width, height, frames)
    if not fixes:
        return {"changed": 0, "frames": frames}
    temporary_video = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4", dir=Path(destination).parent, delete=False) as file:
            temporary_video = file.name
        changed = _write_video(temporary_video, width, height, rate, fixes, path)
        if not changed:
            return {"changed": 0, "frames": frames}
        os.replace(temporary_video, destination)
        temporary_video = None
        return {"changed": changed, "frames": frames}
    finally:
        for temporary in (temporary_video,):
            if temporary and os.path.exists(temporary):
                os.remove(temporary)
