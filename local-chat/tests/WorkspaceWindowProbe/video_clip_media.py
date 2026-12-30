"""Run with the configured ComfyUI Python. Exercise the embedded worker on real local streams."""
import argparse
import hashlib
import io
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image

HERE = Path(__file__).parent
WORKER = HERE.parents[1] / "src/QwenLocalChat.Core/VideoClipWorker.py"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def call(source, target, options, *, reject=False, exists=False):
    job = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-", str(source), str(target),
                          json.dumps(options)], input=WORKER.read_bytes() if WORKER.is_file() else b"",
                         timeout=60, capture_output=True)
    if reject:
        assert job.returncode and target.exists() == exists, job
        return
    assert job.returncode == 0, job.stderr.decode()
    assert target.is_file() and target.stat().st_size, f"No output for {options}"
    return json.loads(job.stdout)


def timeline(path):
    with av.open(path) as f:
        return [(str(v.pts * v.time_base), hashlib.sha256(v.to_ndarray(format="yuv420p").tobytes()).hexdigest())
                for v in f.decode(video=0)]


def repeat_copy(target):
    """Keep the 48 original frames and put the first Windows sample at zero."""
    source = HERE / "fixtures/media/neutral-preview.mp4"
    # Windows starts this clip two frames late when its initial offset lives in
    # the MP4 edit list. Represent the same times using signed composition offsets.
    options = {"movflags": "+negative_cts_offsets", "use_editlist": "0", "video_track_timescale": "12288"}
    data = io.BytesIO()
    with av.open(source) as src, av.open(data, "w", format="mp4", options=options) as dst:
        assert len(src.streams) == 1
        stream = dst.add_stream_from_template(src.streams.video[0])
        for packet in src.demux(video=0):
            if packet.size:
                packet.stream = stream
                dst.mux(packet)
    with target.open("xb") as file:
        file.write(data.getvalue())
    original = timeline(source)
    assert len(original) == 48 and timeline(target) == original
    assert original[0][0] == "0"
    with av.open(source) as src:
        pixels = next(src.decode(video=0)).to_image().tobytes()
    return dict(source=digest(source), copy=digest(target), firstRgb=hashlib.sha256(pixels).hexdigest(),
                times=[float(Fraction(pts)) for pts, _ in original])


def frame_clock_reference(target):
    """Decode independent RGB expectations from the unmodified, silent original."""
    fixture = repeat_copy(target)
    with av.open(HERE / "fixtures/media/neutral-preview.mp4") as source:
        assert not source.streams.audio and source.streams.video[0].average_rate == 24
        rgb = {str(i): hashlib.sha256(frame.to_image().convert("RGB").tobytes()).hexdigest()
               for i, frame in enumerate(source.decode(video=0))}
    assert fixture["times"][30] == 1.25 and fixture["firstRgb"] == rgb["0"]
    assert len(rgb) == len(fixture["times"]) and len({rgb[str(i)] for i in (0, 2, 30)}) == 3
    assert fixture["source"] != fixture["copy"]
    return dict(fixture, referenceRgb=rgb)


def cut_edges(boat, directory):
    # Hand-counted against the real 24 fps paper boat: keep presentation times in [start,end).
    with av.open(boat) as media:
        frames = [f.to_ndarray(format="rgb24") for f in media.decode(video=0)]
    for i, (start, end, edge, index) in enumerate([
            (3, 4, "last", 95), (3, 4, "first", 72), (3.01, 4.01, "first", 73),
            (3.01, 4.01, "last", 96), (0, 5.166666666666667, "last", 123)]):
        target = directory / f"edge-{i}.png"
        meta = call(boat, target, dict(startSeconds=start, endSeconds=end, previewEdge=edge))
        assert meta.get("frameIndex") == index and abs(meta["frameSeconds"] - index / 24) < 1e-6, meta
        with Image.open(target) as image:
            assert np.array_equal(frames[index], np.array(image))
    call(boat, directory / "empty.png", dict(startSeconds=3.01, endSeconds=3.02, previewEdge="last"), reject=True)
    print("PASS exact first and last retained frames, fractional cuts, empty interval", flush=True)


def test(boat, directory):
    original = digest(boat)
    expected = timeline(boat)
    assert len(expected) == 124 and expected[60][0] == "5/2"
    cut_edges(boat, directory)
    muted = directory / "静音 copy.mp4"
    info = call(boat, muted, dict(mute=True))
    with av.open(muted) as output:
        assert not output.streams.audio and not info["hasAudio"] and info["width"] == 256
    assert timeline(muted) == expected and digest(boat) == original
    print("PASS muted copy has no sound, all 124 decoded images and timestamps intact", flush=True)
    call(muted, directory / "duplicate.mp4", dict(mute=True), reject=True)
    with av.open(boat) as media:
        images = [x.to_ndarray(format="rgb24") for x in media.decode(video=0)]
    for moment, index in [(0, 0), (2.523, 60), (5.13, 123), (5.167, 123)]:
        frame = directory / f"frame-{moment}.png"
        meta = call(boat, frame, dict(positionSeconds=moment))
        assert meta["frameIndex"] == index and abs(meta["frameSeconds"] - index / 24) < 1e-6, meta
        with Image.open(frame) as picture:
            assert np.array_equal(images[index], np.array(picture))
    print("PASS paused frame, start and final frame (including time after 5s)", flush=True)
    cut = directory / "片段.mp4"
    opts = dict(startSeconds=1.25, endSeconds=3.25, left=24, right=8, top=16, bottom=48)
    export = call(boat, cut, opts)
    assert export["hasAudio"] and (export["width"], export["height"]) == (224, 192)
    with av.open(cut) as media:
        frames = list(media.decode(video=0))
        assert len(frames) == 48 and frames[0].time == 0 and abs(frames[-1].time - 47/24) < 1e-5
        for k in (0, 15, 47):
            pixels = frames[k].to_ndarray(format="rgb24")
            assert abs(pixels.astype(float) - images[30+k][16:208, 24:248]).mean() < 4
    with av.open(cut) as media:
        samples = list(media.decode(audio=0))
        assert abs(samples[0].time) < .001 and 1.95 <= samples[-1].time <= 2.01
    print("PASS selected 48 frames and 2s audio, asymmetric 224x192 crop", flush=True)
    for index, bad in enumerate((dict(startSeconds=3, endSeconds=2), dict(right=256), dict(left=-1),
                                 dict(endSeconds=90), {}, dict(startSeconds=1.01, endSeconds=1.02))):
        call(boat, directory / f"invalid-{index}.mp4", bad, reject=True)
    before = digest(cut)
    call(boat, cut, dict(mute=True), reject=True, exists=True)
    assert digest(cut) == before and digest(boat) == original
    print("PASS original and prior copies safe, bad ranges rejected", flush=True)


    template = HERE / "fixtures/media/neutral-preview.mp4"
    original_control = digest(template)
    with av.open(template) as v:
        assert not v.streams.audio
        source_frames = [x.to_ndarray(format="rgb24") for x in v.decode(video=0)]
    control = directory / "silent-wide.mp4"
    info = call(template, control, dict(startSeconds=.5, endSeconds=1.5))
    assert not info["hasAudio"] and info["width"] == 640 and info["height"] == 360
    with av.open(control) as v:
        segment = list(v.decode(video=0))
        assert len(segment) == 24 and not v.streams.audio
        assert abs(segment[0].to_ndarray(format="rgb24").astype(float) - source_frames[12]).mean() < 4
    shot = directory / "wide.png"
    call(template, shot, dict(positionSeconds=1.26))
    with Image.open(shot) as image:
        assert np.array_equal(np.array(image), source_frames[30])
    call(template, directory / "same.mp4", dict(mute=True), reject=True)
    assert digest(template) == original_control

    combined = directory / "cropped-silent.mp4"
    stats = call(boat, combined, dict(mute=True, startSeconds=2.5, endSeconds=4, top=8, bottom=8))
    assert not stats["hasAudio"] and stats["height"] == 240 and len(timeline(combined)) == 36
    only_crop = directory / "cropped.mp4"
    stats = call(boat, only_crop, dict(top=16, bottom=16))
    assert stats["hasAudio"] and stats["height"] == 224 and len(timeline(only_crop)) == 124
    print("PASS silent 640x360 control, cropped-only, muted trim and crop together", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--boat", type=Path)
    mode.add_argument("--repeat-copy", type=Path)
    mode.add_argument("--frame-clock", type=Path)
    opt = parser.parse_args()
    if opt.frame_clock:
        print(json.dumps(frame_clock_reference(opt.frame_clock)))
    elif opt.repeat_copy:
        print(json.dumps(repeat_copy(opt.repeat_copy)))
    else:
        with tempfile.TemporaryDirectory(prefix="clip-media-") as root:
            test(opt.boat, Path(root))
