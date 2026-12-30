"""Check the embedded mixer's level decisions without media files or playback."""
from fractions import Fraction
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np


def verify():
    path = Path(__file__).resolve().parents[2] / "src/QwenLocalChat.Core/VideoStudioWorker.py"
    with patch.dict(sys.modules, av=SimpleNamespace(), PIL=SimpleNamespace(
            Image=None, ImageDraw=None, ImageFont=None, ImageOps=None)):
        mix = runpy.run_path(str(path))["mix_audio"]
    mix.__globals__["decode_audio"] = lambda path, origin, n: np.full((2, n), .25, np.float32)
    voice = np.full((2, 9600), .1, np.float32)
    clip = dict(audio=True, path="memory", origin=0)

    def check(finish, first, middle):
        offset, pcm = mix(clip, 0, 6, Fraction(30), finish, None, [(0, voice)])
        assert offset == 0 and pcm.shape == voice.shape
        np.testing.assert_allclose(pcm[:, [0, 4800, -1]], [[first, middle, first]] * 2, atol=1e-6)

    check(dict(sourceGain=1, voiceGain=1), .35, .18)
    check(dict(sourceGain=1, keepLevel=True), .35, .35)
    check(dict(sourceGain=.5, voiceGain=1), .225, .225)
    check(dict(sourceGain=1, voiceGain=0), .25, .25)
    check(dict(voiceGain=0), .25, .25)


if __name__ == "__main__":
    verify()
    print("Verified explicit and automatic original levels, including a muted voice.")
