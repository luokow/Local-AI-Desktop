"""Exercise the embedded video worker on isolated, hand-checkable panel markers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import av
from PIL import Image

worker = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.Core/VideoStudioWorker.py"


def call(payload, failure=None):
    run = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(worker)],
                         input=json.dumps(payload).encode(), capture_output=True, timeout=60)
    if failure:
        assert run.returncode and failure in run.stderr.decode("utf8"), (run.returncode, run.stderr)
        return
    assert run.returncode == 0, run.stderr.decode("utf8")
    return json.loads(run.stdout)


def verify(path, count, channel):
    with av.open(str(path)) as movie:
        assert not movie.streams.audio
        frames = 0
        for frame in movie.decode(video=0):
            assert frame.width % 2 == frame.height % 2 == 0
            assert abs(float(frame.pts * frame.time_base) - frames / 24) < .0001
            sample = frame.to_image().getpixel((frame.width // 2, frame.height // 2))
            expected = [0, 0, 0]
            expected[channel] = 255
            assert max(abs(a-b) for a,b in zip(sample, expected)) < 8, (frames, sample)
            frames += 1
        assert frames == count, (frames, count)


def test(folder):
    sources = []
    targets = []
    for number, color, size in [(1, "red", (321, 201)), (2, "blue", (164, 240))]:
        path = folder / f"画面 {number}.png"
        Image.new("RGB", size, color).save(path)
        sources.append({"path": str(path), "seconds": number})
        targets.append(str(folder / f"镜头 {number}.mp4"))
    request = dict(operation="boards", sources=sources, destinations=targets, fps=24)
    results = call(request)
    assert [s["frames"] for s in results] == [24, 48]
    verify(targets[0], 24, 0)
    verify(targets[1], 48, 2)
    print("Two shots, decoded 24 red then 48 blue at 24 fps.")
    fixed = str(folder / "保留原画幅.mp4")
    opening = Path(targets[0]).read_bytes()
    call(dict(request, sources=[dict(sources[1], seconds=1)], destinations=[fixed],
              framing={"path": targets[0]}))
    verify(fixed, 24, 2)
    with av.open(fixed) as movie:
        for frame in movie.decode(video=0):
            assert (frame.width, frame.height) == (322, 202), (frame.width, frame.height)
            assert max(frame.to_image().getpixel((10, 101))) < 8
    assert Path(targets[0]).read_bytes() == opening
    print("Portrait replacement retained all 24 frames on the original landscape canvas.")
    existing = Path(targets[1]).read_bytes()
    partial = folder / "never-appears.mp4"
    collision = dict(request, destinations=[str(partial), targets[1]])
    call(collision, "FileExistsError")
    assert Path(targets[1]).read_bytes() == existing
    assert not partial.exists(), "A failed batch leaked the first clip"
    missing = dict(sources[1], path=str(folder / "missing.png"))
    call(dict(request, sources=[sources[0], missing],
              destinations=[str(partial), str(folder / "absent.mp4")]), "missing.png")
    assert not partial.exists()
    print("Refused overwrite and missing input without exposing a partial batch.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="local-ai-board-", dir=Path.cwd()) as root:
        test(Path(root))
