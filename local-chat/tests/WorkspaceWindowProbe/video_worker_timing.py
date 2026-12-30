"""Check timing in memory. For real C# exports use (--caption-overlay | --movie-cuts) TEST_EXE NEW_DIR."""
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch


class BeforeEncode(Exception):
    pass


def load_worker():
    worker = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.Core/VideoStudioWorker.py"
    with patch.dict(sys.modules, av=SimpleNamespace(), numpy=SimpleNamespace(), PIL=SimpleNamespace(
            Image=None, ImageDraw=None, ImageFont=None, ImageOps=None)):
        return runpy.run_path(str(worker))


def check_receipt():
    read = load_worker()["check_result"]
    for fps, cut in [(Fraction(24000, 1001), 36), (Fraction(30000, 1001), 25),
                     (Fraction(251, 10), 25), (Fraction(24), 24)]:
        stream = SimpleNamespace(width=640, height=360, duration=2*cut, time_base=1/fps)
        frames = [SimpleNamespace(pts=i, time_base=1/fps) for i in range(2*cut)]
        container = SimpleNamespace(streams=SimpleNamespace(video=[stream], audio=[]), decode=lambda video: frames)
        read.__globals__["media"] = lambda path: nullcontext(container)
        result = read("memory-only", 640, 360, fps, [cut, 2*cut], False)
        assert result.get("fpsDenominator", 1) == fps.denominator, result
        assert result["fps"] == float(fps) and result["durationSeconds"] == float(2*cut/fps)


def check_segments():
    split = load_worker()["movie_segments"]
    base, target = Fraction(24), Fraction(60)
    clips = [dict(rate=base, length=Fraction(1))]
    assert split(clips, base, target, None) is None
    assert split(clips, base, target, dict(fps=24, boundaries=[1, 3, 24])) == [(1, 2), (2, 6), (21, 52)]
    for fps, ends in [(30, [12, 24]), (24, [1, 1, 24]), (24, [0, 24]), (24, [1, 23]), (24, [1.1, 24])]:
        try:
            split(clips, base, target, dict(fps=fps, boundaries=ends))
        except ValueError as error:
            assert str(error) == "bad-timeline"
        else:
            raise AssertionError((fps, ends))


def check(second_frames, offset=0, expect_error=False, voice=False):
    export = load_worker()["run"]
    worker_globals = export.__globals__
    original = worker_globals["intervals"]
    lengths = (Fraction(1), Fraction(second_frames, 24))
    clips = [dict(path=str(i), length=n, rate=Fraction(24), width=640, height=360, audio=False)
             for i, n in enumerate(lengths)]
    end = float(sum(lengths))
    cues = [dict(start=0, end=.6, text="甲"), dict(start=.6, end=1.2, text="乙"),
            dict(start=1.2, end=end+offset, text="丙")]
    actual = []
    limits = []

    def inspect(items, *args, **kwargs):
        values = list(original(items, *args, **kwargs))
        if items is cues:
            actual.extend((a, b) for a, b, _ in values)
        return values

    def stop(*args, **kwargs):
        raise BeforeEncode()

    worker_globals.update(describe=lambda item: item, intervals=inspect, open=stop,
                          sound_layer=lambda path, limit, **kwargs: limits.append(limit))
    try:
        export("0", "memory-only", dict(finish=dict(frameRate=30), sources=clips, subtitles=cues,
                                        voices=[dict(cues[-1], path="virtual.wav")] if voice else []))
    except ValueError as error:
        if not expect_error or str(error) != "bad-cue":
            raise
        return
    except BeforeEncode:
        assert not expect_error, "an unrelated out-of-range cue was accepted"
    else:
        raise AssertionError("expected to stop before opening the output")
    expected = (30 + round(second_frames * 30 / 24)) / 30
    assert actual == [(0, .6), (.6, 1.2), (1.2, expected)], actual
    assert cues[-1]["end"] == end
    if voice:
        assert limits == [round(expected * 48000) - round(1.2 * 48000)]


def check_overlay(exe, output):
    import av
    import json
    import numpy as np
    import subprocess

    # Start this check with the video runtime's .venv/Scripts/python.exe.
    runtime = Path(sys.executable).parents[2]
    output.mkdir(parents=True)
    for rate, cut, interval in [(Fraction(24), "1", "00:00:01,000 --> 00:00:02,000"),
                                (Fraction(24000, 1001), "1.001", "00:00:01,001 --> 00:00:02,002")]:
        folder = output / str(rate.numerator)
        folder.mkdir()
        source = folder / "source.mp4"
        with av.open(str(source), "w", options={"movie_timescale": "48000"}) as movie:
            video = movie.add_stream("libx264", rate=rate)
            video.width, video.height, video.pix_fmt = 320, 180, "yuv420p"
            video.codec_context.time_base = 1 / rate
            for i in range(48):
                pixels = np.empty((180, 320, 3), dtype=np.uint8)
                pixels[:] = (120, 32, 32) if i < 24 else (32, 32, 120)
                # Six binary markers distinguish repeated and dropped frames even within a shot.
                for bit in range(6):
                    pixels[8:40, 32*bit:32*bit+32] = 240 if i & (1 << bit) else 16
                frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
                frame.pts, frame.time_base = i, 1 / rate
                movie.mux(video.encode(frame))
            movie.mux(video.encode())

        original = source.read_bytes()
        receipt = json.loads(subprocess.check_output(
            [exe, "--caption-overlay-helper", runtime, folder, cut], timeout=60))
        assert source.read_bytes() == original, "overlay changed the source file"
        for path in (source, folder / "overlay.mp4"):
            with av.open(str(path)) as movie:
                video = movie.streams.video[0]
                observed = []
                for frame in movie.decode(video=0):
                    pixels = frame.to_ndarray(format="rgb24")
                    number = sum(1 << bit for bit in range(6) if pixels[24, 32*bit+16, 0] > 128)
                    second = pixels[72, 160, 2] > pixels[72, 160, 0]
                    caption = pixels[100:].max() > 200
                    observed.append((number, frame.pts * frame.time_base, second, caption))
                expected = [(i, i / rate, i >= 24, path != source and i >= 24) for i in range(48)]
                assert observed == expected, (path, video.average_rate, observed[:2], observed[23:26], observed[-1:])
                assert video.average_rate == rate and video.duration * video.time_base == 48 / rate
                assert not movie.streams.audio
        assert receipt["Fps"] == float(rate) and receipt.get("FpsDenominator", 1) == rate.denominator, receipt
        assert receipt["Frames"] == 48 and receipt["DurationSeconds"] == float(48 / rate), receipt
        assert (folder / "overlay.srt").read_text(encoding="utf8") == f"1\n{interval}\nCUT\n"
        print(f"{rate}: 48 distinct frames, cut and caption at frame 24, original and SRT checked.")


def check_movie_cuts(exe, output):
    import av
    import json
    import numpy as np
    import subprocess

    runtime = Path(sys.executable).parents[2]
    output.mkdir(parents=True)
    originals = {}
    for index, (count, rate) in enumerate([(24, 24), (51, 50), (24, 24)]):
        path = output / f"{index}.mp4"
        with av.open(str(path), "w", options={"movie_timescale": "48000"}) as movie:
            video = movie.add_stream("libx264", rate=rate)
            video.width, video.height, video.pix_fmt = 320, 180, "yuv420p"
            video.codec_context.time_base = Fraction(1, rate)
            pixels = np.empty((180, 320, 3), dtype=np.uint8)
            pixels[:] = (22, 49, 128) if index == 1 else (110, 24, 36)
            for i in range(count):
                frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
                frame.pts, frame.time_base = i, Fraction(1, rate)
                movie.mux(video.encode(frame))
            movie.mux(video.encode())
        originals[path] = path.read_bytes()
    receipt = json.loads(subprocess.check_output([exe, "--movie-cuts-helper", runtime, output], timeout=90))
    assert all(path.read_bytes() == data for path, data in originals.items())
    for name, rate in [("joined", 24), ("converted", 60)]:
        with av.open(str(output / f"{name}.mp4")) as movie:
            assert not movie.streams.audio and movie.streams.video[0].average_rate == rate
            observed = []
            for frame in movie.decode(video=0):
                pixels = frame.to_ndarray(format="rgb24")
                blue = pixels[25, 25, 2] > pixels[25, 25, 0]
                text = (pixels[90:].min(axis=2) > 180).sum() >= 8
                observed.append((frame.pts * frame.time_base, blue, text))
            expected = [(Fraction(i, rate), rate <= i < 2*rate, name == "converted" and i >= 2*rate)
                        for i in range(3*rate)]
            assert observed == expected, (name, len(observed), observed[rate-2:rate+2], observed[2*rate-2:2*rate+2])
    assert receipt["Fps"] == 60 and receipt["Boundaries"] == [60, 120, 180], receipt
    print("24/50/24 mixed join at 24 fps, reopened and interpolated at 60 fps: cuts, caption and all 252 PTS checked.")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        checks = {"--caption-overlay": check_overlay, "--movie-cuts": check_movie_cuts}
        if len(sys.argv) != 4 or sys.argv[1] not in checks:
            raise SystemExit(__doc__)
        checks[sys.argv[1]](Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
        raise SystemExit()
    check_receipt()
    check_segments()
    check(24)
    check(25, .002, True)
    check(25, -.002, True)
    check(25)
    check(25, voice=True)
    print("Fractional and integer receipts, 24+24, 24+25 at 30 fps, voice budget and two invalid ends checked without encoding.")
