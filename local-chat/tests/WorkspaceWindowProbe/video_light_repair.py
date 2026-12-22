"""Controlled regression for light local video repairs."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from fractions import Fraction
from pathlib import Path

import av
import numpy as np


def write_source(path: Path, damaged: bool, with_audio: bool = True, static: bool = False) -> tuple[np.ndarray, int]:
    """A moving square has a known true location. Frame 12 can be displaced."""
    expected = []
    with av.open(str(path), "w") as container:
        video = container.add_stream("libx264", rate=24, options={"crf": "15", "preset": "veryfast", "threads": "1"})
        video.width, video.height, video.pix_fmt = 160, 96, "yuv420p"
        audio = container.add_stream("aac", rate=48000) if with_audio else None
        if audio:
            audio.layout = "mono"
        for index in range(32):
            image = np.full((96, 160, 3), (35, 68, 80), dtype=np.uint8)
            left = 24 if static else 24 + index * 2
            expected.append(left)
            actual = left + (18 if damaged and index == 12 else 0)
            image[56:76, actual:actual + 18] = (238, 218, 192)
            frame = av.VideoFrame.from_ndarray(image, format="rgb24")
            frame.pts, frame.time_base = index, Fraction(1, 24)
            for packet in video.encode(frame):
                container.mux(packet)
        for packet in video.encode():
            container.mux(packet)
        samples = 48000 * 32 // 24
        if audio:
            tone = (np.sin(np.arange(samples) * 2 * np.pi * 440 / 48000) * 1800).astype(np.int16)
            for begin in range(0, samples, 1024):
                frame = av.AudioFrame.from_ndarray(tone[begin:begin + 1024].reshape(1, -1), format="s16", layout="mono")
                frame.sample_rate = 48000
                for packet in audio.encode(frame):
                    container.mux(packet)
            for packet in audio.encode():
                container.mux(packet)
    return np.asarray(expected), samples


def video_positions(path: Path) -> list[int]:
    with av.open(str(path)) as container:
        frames = [frame.to_ndarray(format="rgb24") for frame in container.decode(video=0)]
    return [int(np.where(frame[60, :, 0] > 200)[0].min()) for frame in frames]


def audio_payload_hash(path: Path) -> str:
    with av.open(str(path)) as container:
        packets = [bytes(packet) for packet in container.demux() if packet.stream.type == "audio" and packet.size]
    return hashlib.sha256(b"".join(packets)).hexdigest()


def main(args: argparse.Namespace) -> None:
    spec = importlib.util.spec_from_file_location("repair", args.repair)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    args.out.mkdir(parents=True, exist_ok=False)
    bad = args.out / "bad.mp4"
    normal = args.out / "normal.mp4"
    output = args.out / "repaired.mp4"
    expected, _ = write_source(bad, True)
    write_source(normal, False)
    baseline = audio_payload_hash(bad)
    result = module.light_repair(str(bad), str(output), [
        {"kind": "limb-break", "frame": 12, "box": [34, 52, 86, 82], "dx": 0, "dy": 0}
    ])
    actual = video_positions(output)
    assert result["changed"] == 1 and result["frames"] == 32, result
    assert actual[12] == expected[12], (actual[12], expected[12])
    assert actual[11] == expected[11] and actual[13] == expected[13]
    assert audio_payload_hash(output) == baseline, "audio packets must be copied unchanged"
    skipped = args.out / "skipped.mp4"
    no_change = module.light_repair(str(normal), str(skipped), [
        {"kind": "foot-slide", "frame": 12, "box": [50, 52, 90, 82], "dx": 19, "dy": 0}
    ])
    assert no_change["changed"] == 0 and not skipped.exists(), no_change
    mute_bad = args.out / "mute-bad.mp4"
    mute_repaired = args.out / "mute-repaired.mp4"
    write_source(mute_bad, True, with_audio=False)
    mute_result = module.light_repair(str(mute_bad), str(mute_repaired), [
        {"kind": "limb-break", "frame": 12, "box": [34, 52, 86, 82], "dx": 0, "dy": 0}
    ])
    assert mute_result["changed"] == 1 and video_positions(mute_repaired)[12] == expected[12], mute_result
    with av.open(str(mute_repaired)) as mute_container:
        assert not mute_container.streams.audio, "silent source must stay silent"
    still_bad = args.out / "still-bad.mp4"
    still_repaired = args.out / "still-repaired.mp4"
    still_expected, _ = write_source(still_bad, True, static=True)
    still_result = module.light_repair(str(still_bad), str(still_repaired), [
        {"kind": "limb-break", "frame": 12, "box": [16, 52, 68, 82], "dx": 0, "dy": 0}
    ])
    assert still_result["changed"] == 1 and video_positions(still_repaired)[12] == still_expected[12], still_result
    (args.out / "receipt.json").write_text(json.dumps(dict(status="PASS", result=result,
        sourceAudio=baseline, repairedAudio=audio_payload_hash(output), positions=actual,
        silentResult=mute_result, stillResult=still_result), indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repair", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    main(parser.parse_args())
