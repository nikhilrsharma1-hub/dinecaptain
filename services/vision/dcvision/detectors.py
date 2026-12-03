"""Finding people in a picture. The rest of the worker only sees `Person` objects, so models can be swapped.

Two adapters:
- `ReplayDetector` reads pre-computed poses for a test clip. Used for demonstrations and tests.
- `OnnxPoseDetector` runs a one-stage pose model exported to ONNX. EXPERIMENTAL: it is written for models
  whose export gives boxes and COCO keypoints already decoded (for example RTMO exported with post-processing).
  It has not been run against a real model in this repository's tests, because no model file ships with it.
  It checks the model's shape when it loads and refuses to run if the shape isn't what it expects.
  You supply the model file and are responsible for its licence.
"""

import json
from pathlib import Path
from typing import Protocol

from .core import Person
from .sources import Frame


class Detector(Protocol):
    name: str

    def detect(self, camera_url: str, frame: Frame) -> list[Person]: ...


class ReplayDetector:
    name = "replay"

    def __init__(self, fixtures: Path):
        self.fixtures, self.cache = fixtures, {}

    def detect(self, camera_url: str, frame: Frame) -> list[Person]:
        if not camera_url.startswith("fixture:") or frame.index < 0:
            return []  # a real camera has no recorded poses: this adapter sees nobody there
        clip = camera_url.removeprefix("fixture:")
        if clip not in self.cache:
            path = self.fixtures / f"{clip}.jsonl"
            self.cache[clip] = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
        rows = self.cache[clip]
        if not rows:
            return []
        return [Person(tuple(p["bbox"]), p["score"], [tuple(k) for k in p["keypoints"]]) for p in rows[frame.index % len(rows)]]


class OnnxPoseDetector:
    name = "onnx-pose"

    def __init__(self, model_path: Path, size: int = 640, min_score: float = 0.4, threads: int = 2):
        try:
            import onnxruntime as ort
        except ImportError as e:
            raise RuntimeError("Install the 'onnx' extra to use a pose model: uv sync --extra onnx") from e
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads  # a fixed budget, so one camera can't starve the machine
        self.session = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])
        self.size, self.min_score = size, min_score
        self.input = self.session.get_inputs()[0].name
        outs = self.session.get_outputs()
        shapes = [o.shape for o in outs]
        # Expected: boxes (1, N, 5) as x1, y1, x2, y2, score and keypoints (1, N, 17, 3) as x, y, score, in input pixels.
        if len(outs) != 2 or len(shapes[0]) != 3 or shapes[0][-1] != 5 or len(shapes[1]) != 4 or list(shapes[1][-2:]) != [17, 3]:
            raise RuntimeError(f"This model's outputs {shapes} aren't the decoded boxes + 17 keypoints this adapter understands.")
        self.name = f"onnx-pose:{model_path.stem[:40]}"

    def detect(self, camera_url: str, frame: Frame) -> list[Person]:
        import cv2
        import numpy as np

        img = frame.image
        h, w = img.shape[:2]
        scale = self.size / max(h, w)
        nh, nw = round(h * scale), round(w * scale)
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(img, (nw, nh))
        blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)
        boxes, kps = self.session.run(None, {self.input: blob})
        out = []
        for box, kp in zip(boxes[0], kps[0], strict=False):
            if box[4] < self.min_score:
                continue
            x1, y1, x2, y2 = (float(v) / scale for v in box[:4])
            out.append(
                Person(
                    (max(0.0, x1 / w), max(0.0, y1 / h), min(1.0, x2 / w), min(1.0, y2 / h)),
                    float(box[4]),
                    [(float(x) / scale / w, float(y) / scale / h, float(c)) for x, y, c in kp],
                )
            )
        return out
