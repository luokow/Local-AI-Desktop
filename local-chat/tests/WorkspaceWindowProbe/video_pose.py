"""Public-seam smoke test for the lightweight CPU pose helper.

Run directly after placing the official model below ``<detector-root>/pose``:
    python video_pose.py <VideoPose.py> <detector-root> <video.mp4> [person|cat|dog]
"""
import importlib.util
import sys
from pathlib import Path

import av


def load(path):
    spec = importlib.util.spec_from_file_location("video_pose_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(worker_path, detector_root, video_path, subject="person"):
    module = load(worker_path)
    assert hasattr(module, "PoseEstimator"), "PoseEstimator public helper is missing"
    worker = Path(worker_path).with_name("VideoStudioWorker.py")
    studio = load(worker)
    probe = studio.SubjectProbe(detector_root, subject)
    with av.open(video_path, options={"protocol_whitelist": "file"}) as source:
        frame = next(source.decode(video=0))
    image = frame.to_image().convert("RGB")
    boxes = probe.boxes(image)
    assert boxes, "fixture needs a detected person"
    x0, y0, x1, y1 = boxes[0][1]
    points = module.PoseEstimator(detector_root, subject).estimate(image, boxes[0][1])
    expected = ({"left_shoulder", "right_shoulder", "left_hip", "right_hip",
                 "right_ankle", "right_toe"} if subject == "person" else
                {"left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
                 "left_wrist", "right_wrist", "left_hip", "right_hip",
                 "left_knee", "right_knee", "left_ankle", "right_ankle"})
    assert expected <= set(points), f"missing required human points: {expected-set(points)}"
    for name, (x, y, confidence) in points.items():
        assert x0 - 80 <= x <= x1 + 80 and y0 - 80 <= y <= y1 + 80, name
        assert 0 < confidence <= 1, name


if __name__ == "__main__":
    main(*sys.argv[1:])
