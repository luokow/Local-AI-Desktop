"""Build and inspect a short, local sign/occlusion fixture with two separate signal markers."""
import argparse
import hashlib
import json
import math
import wave
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image


def create(folder):
    rate = 48000
    Image.new("RGBA", (90, 36), (15, 223, 48, 255)).save(folder / "marker.png")
    with wave.open(str(folder / "voice.wav"), "wb") as track:
        track.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        sample = .12 * np.sin(2 * np.pi * 1123 * np.arange(rate // 2) / rate)
        track.writeframes((sample * 32767).astype("<i2").tobytes())
    with av.open(str(folder / "clip.mp4"), "w") as container:
        video = container.add_stream("libx264", rate=24, options={"crf": "10", "preset": "ultrafast", "threads": "1"})
        video.width, video.height, video.pix_fmt = 320, 192, "yuv420p"
        sound = container.add_stream("aac", rate=rate)
        sound.layout = "mono"
        for n in range(72):
            plane = np.full((192, 320, 3), (90, 105, 130), dtype=np.uint8)
            x = 40 + min(n, 48) * 2
            plane[52:88, x:x+90] = (16, 38, 177)
            plane[30:162, 112:136] = (199, 26, 36)
            plane[144:160, 30+n:46+n] = (214, 190, 68)
            frame = av.VideoFrame.from_ndarray(plane, format="rgb24")
            frame.pts, frame.time_base = n, Fraction(1, 24)
            container.mux(video.encode(frame))
        container.mux(video.encode())
        t = np.arange(rate * 3) / rate
        pcm = np.sin(2 * math.pi * 257 * t) * (.03 + .28 * ((t > .7) & (t < .76)))
        audio = av.AudioFrame.from_ndarray(pcm[None, :].astype("float32"), format="fltp", layout="mono")
        audio.pts, audio.sample_rate, audio.time_base = 0, rate, Fraction(1, rate)
        container.mux(sound.encode(audio))
        container.mux(sound.encode())


def digest(path):
    with av.open(str(path)) as reader:
        return hashlib.sha256(b"".join(bytes(p) for p in reader.demux(reader.streams.audio[0]) if p.size)).hexdigest()


def frames(path):
    with av.open(str(path)) as reader:
        return [f.to_ndarray(format="rgb24") for f in reader.decode(video=0)]


def power(path):
    with av.open(str(path)) as reader:
        samples = np.concatenate([f.to_ndarray()[0] for f in reader.decode(audio=0)])
        rate = reader.streams.audio[0].rate
    # The two marker tones belong to separate files. Audio encoding moves samples near block boundaries.
    return [float(max(2 * np.abs(np.fft.rfft(x))[hz // 4 - 1:hz // 4 + 3].max() / len(x)
                      for x in np.array_split(samples[:rate*3], 12))) for hz in (257, 1123)]


def check(original, sign, mixed):
    assert digest(original) == digest(sign)
    before, after, last = [frames(p) for p in (original, sign, mixed)]
    assert len(before) == len(after) == len(last) == 72
    for i in (0, 12, 24, 36, 48, 58):
        x = 40 + min(48, i) * 2
        pick = x + 12 if not 108 <= x + 12 < 140 else x + 62
        for f in (after[i], last[i]):
            assert int(f[70, pick, 1]) > 170, (i, pick, f[70, pick])
            assert int(f[70, 125, 0]) > 150 and int(f[70, 125, 1]) < 70, (i, f[70, 125])
            assert abs(f[115:, :].astype(float) - before[i][115:, :]).mean() < 4
    assert int(after[68][70, 166, 2]) > 140 and int(after[68][70, 166, 1]) < 80
    a, b = power(original), power(mixed)
    assert a[1] < .01 and b[1] > .025 and min(a[0], b[0]) > .02, (a,b)
    print(json.dumps(dict(input_peaks=a, output_peaks=b, frames=72, sign_audio_equal=True, inspected=[0,12,24,36,48,58,68])))


def moved(original, mixed, revised):
    assert digest(mixed) == digest(revised), "editing a sign must preserve the mixed audio packets"
    before, previous, after = [frames(p) for p in (original, mixed, revised)]
    assert len(before) == len(previous) == len(after) == 72
    inspected = [0, 12, 24, 36, 48, 58, 68]
    for i in inspected:
        past = 40 + min(48, i) * 2
        old = past + 12 if not 108 <= past + 12 < 140 else past + 56
        new = round(174 + min(48, i) * .75) + 60
        f = after[i]
        assert int(f[70, 125, 0]) > 150 and int(f[70, 125, 1]) < 70, (i, f[70, 125])
        if i < 60:
            assert int(previous[i][70, old, 1]) > 170, (i, old, previous[i][70, old])
            assert int(f[70, old, 2]) > 140 and int(f[70, old, 1]) < 80, (i, old, f[70, old])
            assert int(f[70, new, 1]) > 170, (i, new, f[70, new])
        else:
            assert abs(f.astype(float) - before[i]).mean() < 4, (i, f[70, new])
        assert abs(f[115:].astype(float) - before[i][115:]).mean() < 4
    a, b = power(mixed), power(revised)
    assert min(b[0], b[1]) > .02 and np.allclose(a, b, atol=.003), (a, b)
    print(json.dumps(dict(mixed_peaks=a, revised_peaks=b, frames=72, audio_packets_equal=True,
                          removed_prior_logo=True, inspected=inspected)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--verify", type=Path, nargs=2)
    parser.add_argument("--moved", type=Path, nargs=2)
    args = parser.parse_args()
    if args.moved:
        moved(args.folder / "clip.mp4", *args.moved)
    elif args.verify:
        check(args.folder / "clip.mp4", *args.verify)
    else:
        create(args.folder)
