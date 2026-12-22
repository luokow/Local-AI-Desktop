"""Small, CPU-only pose helper for sampled video review frames.

It intentionally owns no detector: ``box`` comes from ``SubjectProbe`` in the
same worker process.  The human model is the official RTMPose-s Halpe26 ONNX
export, installed beneath the already verified video-tools root.
"""
import hashlib
import os
from pathlib import Path

import numpy as np
from PIL import Image


class PoseEstimator:
    """Top-down keypoints in original-image pixels; unavailable points are omitted."""

    _human_model = "rtmpose-s-halpe26.onnx"
    _human_sha256 = "85c5d669aa0b0c7969799ea9e0620d3b8c1d3c2b6878243e98a1ef8351457986"
    _animal_model = "rtmpose-m-ap10k.onnx"
    _animal_sha256 = "1cfd1c86e0d9e5d5f95178bcd95ee9a4e8386a624cd3c57519f27ff58cac7f28"
    _halpe26 = {
        5: "left_shoulder", 6: "right_shoulder", 7: "left_elbow", 8: "right_elbow",
        9: "left_wrist", 10: "right_wrist", 11: "left_hip", 12: "right_hip",
        13: "left_knee", 14: "right_knee", 15: "left_ankle", 16: "right_ankle",
        20: "left_toe", 21: "right_toe", 24: "left_heel", 25: "right_heel",
    }
    _ap10k = {
        5: "left_shoulder", 6: "left_elbow", 7: "left_wrist",
        8: "right_shoulder", 9: "right_elbow", 10: "right_wrist",
        11: "left_hip", 12: "left_knee", 13: "left_ankle",
        14: "right_hip", 15: "right_knee", 16: "right_ankle",
    }

    def __init__(self, detector_root, subject):
        if subject not in ("person", "cat", "dog"):
            raise ValueError("unsupported-subject")
        self.root = Path(detector_root)
        if not self.root.is_absolute():
            raise ValueError("detector-root-must-be-absolute")
        self.subject = subject
        self.session = None
        self.input_name = None
        if subject == "person":
            self._load(self._human_model, self._human_sha256, (192, 256), self._halpe26)
        else:
            self._load(self._animal_model, self._animal_sha256, (256, 256), self._ap10k)

    def _load(self, filename, expected_hash, input_size, names):
        model = self.root / "pose" / filename
        if not model.is_file():
            raise ValueError("missing-pose-model")
        digest = hashlib.sha256(model.read_bytes()).hexdigest()
        if digest != expected_hash:
            raise ValueError("invalid-pose-model")
        # SubjectProbe has already checked every CPU runtime file and loaded it.
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), options,
                                            providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.input_size = input_size
        self.names = names

    @staticmethod
    def _crop(image, box, input_size):
        """Match RTMPose top-down aspect/padding without adding an OpenCV dependency."""
        x0, y0, x1, y1 = (float(value) for value in box)
        if x1 <= x0 or y1 <= y0:
            raise ValueError("invalid-box")
        width, height = x1 - x0, y1 - y0
        input_width, input_height = input_size
        aspect = input_width / input_height
        if width > height * aspect:
            height = width / aspect
        else:
            width = height * aspect
        width *= 1.25
        height *= 1.25
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        left, top = cx - width / 2, cy - height / 2
        crop = image.crop((round(left), round(top), round(left + width), round(top + height)))
        crop = crop.resize(input_size, Image.Resampling.BILINEAR)
        tensor = np.asarray(crop, dtype=np.float32)
        mean = np.array((123.675, 116.28, 103.53), dtype=np.float32)
        std = np.array((58.395, 57.12, 57.375), dtype=np.float32)
        tensor = (tensor - mean) / std
        return tensor.transpose(2, 0, 1)[None], left, top, width, height

    def estimate(self, pil_rgb, box):
        if not isinstance(pil_rgb, Image.Image):
            raise TypeError("pil_rgb-must-be-PIL-image")
        tensor, left, top, width, height = self._crop(pil_rgb.convert("RGB"), box, self.input_size)
        outputs = self.session.run(None, {self.input_name: tensor})
        if len(outputs) != 2 or outputs[0].ndim != 3 or outputs[1].ndim != 3:
            raise ValueError("unexpected-pose-output")
        xx, yy = outputs
        x_index = np.argmax(xx[0], axis=1)
        y_index = np.argmax(yy[0], axis=1)
        confidence = (np.max(xx[0], axis=1) + np.max(yy[0], axis=1)) / 2
        result = {}
        input_width, input_height = self.input_size
        for index, name in self.names.items():
            if index >= len(confidence) or confidence[index] <= .15:
                continue
            x = left + (float(x_index[index]) / 2 / input_width) * width
            y = top + (float(y_index[index]) / 2 / input_height) * height
            # SimCC peak values are not calibrated probabilities; publish a
            # bounded confidence while retaining the raw .15 visibility gate.
            result[name] = (x, y, min(1.0, float(confidence[index])))
        return result
