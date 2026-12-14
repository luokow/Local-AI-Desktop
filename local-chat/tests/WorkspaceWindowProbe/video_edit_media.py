"""Offline regression for local video edits. Uses only the supplied MP4, a generated WAV, and the embedded worker."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import subprocess
import sys
import wave

import av
import numpy as np


def worker(worker_file, source, target, change):
    if target.exists():
        raise AssertionError(f"Refusing to replace {target}")
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-", str(source), str(target), json.dumps(change)],
        input=worker_file.read_text(encoding="utf-8"), text=True, capture_output=True, check=False)
    if completed.returncode:
        raise AssertionError(completed.stderr.strip())
    return json.loads(completed.stdout)


def make_tone(path, seconds=8, rate=48000, frequency=440):
    samples = (np.sin(2 * math.pi * frequency * np.arange(round(seconds * rate)) / rate) * 0.45 * 32767).astype("<i2")
    stereo = np.column_stack((samples, samples)).ravel()
    with wave.open(str(path), "wb") as result:
        result.setnchannels(2)
        result.setsampwidth(2)
        result.setframerate(rate)
        result.writeframes(stereo.tobytes())


def media(path):
    with av.open(path) as container:
        video = container.streams.video[0]
        audio = container.streams.audio[0] if container.streams.audio else None
        frames = []
        for frame in container.decode(video=0):
            frames.append(hashlib.sha256(frame.to_ndarray(format="rgb24").tobytes()).hexdigest())
        return dict(video=float(video.duration * video.time_base), audio=None if audio is None else float(audio.duration * audio.time_base), frames=frames)


def pitch(path):
    with av.open(path) as container:
        stream = container.streams.audio[0]
        signal = []
        rate = stream.rate
        for frame in container.decode(audio=0):
            signal.append(frame.to_ndarray()[0].astype(np.float64))
            if sum(part.size for part in signal) >= rate * 2:
                break
    values = np.concatenate(signal)[:rate * 2]
    values *= np.hanning(values.size)
    spectrum = np.abs(np.fft.rfft(values))
    index = np.argmax(spectrum[1:]) + 1
    return index * rate / values.size


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    worker_file, source = args.worker.resolve(), args.source.resolve()
    before = media(source)
    tone = args.out / "440hz.wav"
    make_tone(tone)
    replaced = args.out / "replaced.mp4"
    worker(worker_file, source, replaced, {"replacementAudioPath": str(tone)})
    replaced_media = media(replaced)
    assert replaced_media["frames"] == before["frames"], "replacement changed decoded video frames"
    assert replaced_media["audio"] is not None and abs(replaced_media["audio"] - replaced_media["video"]) < 0.06
    assert abs(pitch(replaced) - 440) < 5, "replacement tone pitch changed"
    fast = args.out / "fast.mp4"
    worker(worker_file, replaced, fast, {"speed": 1.25})
    fast_media = media(fast)
    assert len(fast_media["frames"]) == len(before["frames"])
    assert abs(fast_media["video"] - before["video"] / 1.25) < 0.06
    assert fast_media["audio"] is not None and abs(fast_media["audio"] - fast_media["video"]) < 0.06
    assert abs(pitch(fast) - 440) < 5, "atempo did not preserve pitch"
    silent = args.out / "silent-cut.mp4"
    worker(worker_file, replaced, silent, {"mute": True, "startSeconds": 1, "endSeconds": 3})
    silent_media = media(silent)
    assert silent_media["audio"] is None and abs(silent_media["video"] - 2) < 0.06
    bad = args.out / "not-audio.txt"
    bad.write_text("not media", encoding="utf-8")
    failed = args.out / "failed.mp4"
    completed = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-", str(source), str(failed), json.dumps({"replacementAudioPath": str(bad)})],
        input=worker_file.read_text(encoding="utf-8"), text=True, capture_output=True, check=False)
    assert completed.returncode != 0 and not failed.exists(), "invalid replacement must not leave an output"
    def summary(value):
        return {"video": value["video"], "audio": value["audio"], "frames": len(value["frames"]),
                "frame_digest": hashlib.sha256("".join(value["frames"]).encode()).hexdigest()}
    print(json.dumps({"source": summary(before), "replaced": summary(replaced_media), "fast": summary(fast_media),
                      "tone_hz": {"normal": pitch(replaced), "fast": pitch(fast)}, "silent": summary(silent_media)}))


if __name__ == "__main__":
    main()
