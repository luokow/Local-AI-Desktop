"""Regression for the red/orange paper boat against blue water. Not a general image-quality score.

Run in the local ComfyUI Python environment. The two clips must be real H3 outputs with
the same first picture, prompt, seed, model, frame grid and duration. An original take is
never overwritten. Area tests use a common 256-pixel scale and the same unmodified source.
"""
import argparse
import hashlib
import json
from pathlib import Path
import av
import numpy as np
from PIL import Image


def sha(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def normalized(image):
    return np.asarray(image.convert("RGB").resize((256, 256), Image.Resampling.LANCZOS), dtype=np.float32)


def observe(path, source, inputs):
    src = normalized(Image.open(source))
    band = np.zeros((256, 256), dtype=bool)
    band[:68] = True
    band[180:] = True
    rates, centers, boundaries, timeline = [], [], [], []
    with path.open("rb") as stream, av.open(stream, format="mov",
            options={"protocol_whitelist":"file","enable_drefs":"0"}) as container:
        graph = json.loads(container.metadata["prompt"])
        shot, sampler = graph["5"]["inputs"], graph["7"]["inputs"]
        image = graph[shot["first_frame"][0]]
        uploaded = (inputs / image["inputs"]["image"]).resolve()
        if not (image["class_type"] == "LoadImage" and uploaded.is_relative_to(inputs) and sha(uploaded) == sha(source)):
            raise ValueError("Input changed or unavailable")
        video = container.streams.video[0]
        if not container.streams.audio or float(video.average_rate) != 24 or video.width != video.height:
            raise ValueError("This comparison requires square H3 shots with sound at 24 fps")
        for index, frame in enumerate(container.decode(video=0)):
            pixels = normalized(frame.to_image())
            r, g, b = pixels.transpose(2, 0, 1)
            _, x = np.where((r > 90) & (r > g * 1.17) & (r > b * 1.13))
            if x.size < 400:
                raise ValueError(f"Boat lost at frame {index}")
            centers.append(round(float(x.mean()), 3))
            if x.min() <= 0 or x.max() >= 255:
                boundaries.append(index)
            residual = pixels[band] - src[band]
            residual -= np.median(residual, axis=0, keepdims=True)
            light = residual[:,0] * .2126 + residual[:,1] * .7152 + residual[:,2] * .0722
            abnormal = (light < -20) | (np.ptp(residual, axis=1) > 35)
            rates.append(float(abnormal.mean() * 100))
            timeline.append(frame.time)
        if len(rates) != 124 or not np.allclose(np.diff(timeline), 1/24, atol=.0004):
            raise ValueError("Unexpected frame count or timing")
        result = dict(file=path.name, sha256=sha(path), width=video.width, steps=sampler["steps"],
                      frames=len(rates), seed=sampler["seed"], affectedFrames=sum(x >= .25 for x in rates),
                      touchedEdgeFrames=len(boundaries), peakFrame=int(np.argmax(rates)), peakPercent=round(max(rates), 5),
                      xStart=centers[0], xEnd=centers[-1], motion=round(centers[-1]-centers[0],3))
        identity = (shot["prompt"],shot["length"],sampler["seed"],[graph[str(k)] for k in (1,2,3,4)])
    return result, identity


def compare(args):
    inputs = (args.comfy / "input").resolve()
    before, a = observe(args.before, args.source, inputs)
    after, b = observe(args.after, args.source, inputs)
    checks = dict(sameShot=a == b, visibleReferenceDefect=before["affectedFrames"] > 0,
                  cleanWater=after["affectedFrames"] == 0, fullBoat=after["touchedEdgeFrames"] == 0,
                  rightDrift=after["motion"] > 5)
    result = dict(status="PASS" if all(checks.values()) else "FAIL", sourceSha=sha(args.source),
                  checks=checks, before=before, after=after)
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(result["status"], checks)
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    for key in ("before","after","source","comfy","report"):
        parser.add_argument("--"+key, type=Path, required=True)
    compare(parser.parse_args())
