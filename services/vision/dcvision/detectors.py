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
        # Exported models (e.g. OpenMMLab's RTMO) name their sizes instead of fixing them, so check the rank here and the
        # real sizes on a first run.
        if len(outs) != 2 or len(shapes[0]) != 3 or len(shapes[1]) != 4:
            raise RuntimeError(f"This model's outputs {shapes} aren't the decoded boxes + 17 keypoints this adapter understands.")
        import numpy as np

        boxes, kps = self.session.run(None, {self.input: np.full((1, 3, size, size), 114, np.float32)})
        if boxes.shape[-1] != 5 or kps.shape[-2:] != (17, 3):
            raise RuntimeError(f"This model gives {boxes.shape} and {kps.shape}; expected boxes (..., 5) and keypoints (..., 17, 3).")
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


def letterbox(img, size: int):
    """Fit the frame into size x size, top-left aligned, padded with grey 114 (YOLOX's own preprocessing)."""
    import cv2
    import numpy as np

    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nh, nw = int(h * r), int(w * r)
    canvas = np.full((size, size, 3), 114, np.uint8)
    canvas[:nh, :nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    return canvas, r


def yolox_decode(raw, size: int, strides=(8, 16, 32)):
    """Grid-decode YOLOX's raw head output (1, N, 5 + classes): boxes come out as centre offsets and log sizes per
    grid cell; objectness and class scores are already sigmoid in the official export. Returns (N, 5 + classes)
    with x_c, y_c, w, h in input pixels."""
    import numpy as np

    grids, mults = [], []
    for s in strides:
        g = size // s
        ys, xs = np.meshgrid(np.arange(g), np.arange(g), indexing="ij")
        grids.append(np.stack((xs, ys), 2).reshape(-1, 2))
        mults.append(np.full((g * g, 1), s))
    grid, mult = np.concatenate(grids), np.concatenate(mults)
    out = raw[0].astype(np.float32).copy()
    if out.shape[0] != grid.shape[0]:
        raise RuntimeError(f"This YOLOX model has {out.shape[0]} predictions; {grid.shape[0]} were expected for a {size} px input.")
    out[:, :2] = (out[:, :2] + grid) * mult
    out[:, 2:4] = np.exp(np.clip(out[:, 2:4], -10, 10)) * mult
    return out


def nms(boxes, scores, iou_thr: float):
    """Greedy non-maximum suppression on x1, y1, x2, y2 boxes. Returns kept indices, best first."""
    import numpy as np

    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(boxes[i, 0], boxes[order[1:], 0])
        yy1 = np.maximum(boxes[i, 1], boxes[order[1:], 1])
        xx2 = np.minimum(boxes[i, 2], boxes[order[1:], 2])
        yy2 = np.minimum(boxes[i, 3], boxes[order[1:], 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        area = lambda b: (b[..., 2] - b[..., 0]) * (b[..., 3] - b[..., 1])  # noqa: E731
        ious = inter / (area(boxes[i]) + area(boxes[order[1:]]) - inter + 1e-9)
        order = order[1:][ious < iou_thr]
    return keep


class YoloxDetector:
    """S1 person detector: YOLOX (Apache-2.0) exported to ONNX, nano (416 px) or s (640 px), as SAI uses.

    Person is COCO class 0; its score is objectness x class score. Boxes only, no joints: enough for who is at which
    table. The pose model is run on top only when a raised hand matters (see LadderDetector).
    """

    name = "yolox"

    def __init__(self, model_path: Path, size: int | None = None, min_score: float = 0.35, iou: float = 0.45, threads: int = 2):
        try:
            import onnxruntime as ort
        except ImportError as e:
            raise RuntimeError("Install the 'onnx' extra to use YOLOX: uv sync --extra onnx") from e
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])
        inp = self.session.get_inputs()[0]
        self.input = inp.name
        shape = inp.shape
        fixed = shape[-1] if isinstance(shape[-1], int) else None
        self.size = size or fixed or 640
        out = self.session.get_outputs()
        if len(out) != 1 or len(out[0].shape) != 3:
            raise RuntimeError(f"Expected one YOLOX output (1, N, 85); this model has {[o.shape for o in out]}.")
        self.min_score, self.iou = min_score, iou
        self.name = f"yolox:{model_path.stem[:40]}"

    def detect(self, camera_url: str, frame: Frame) -> list[Person]:
        import numpy as np

        img = frame.image
        h, w = img.shape[:2]
        canvas, r = letterbox(img, self.size)
        blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)  # BGR, 0-255, no mean/std: YOLOX's convention
        (raw,) = self.session.run(None, {self.input: blob})
        pred = yolox_decode(raw, self.size)
        score = pred[:, 4] * pred[:, 5]
        mask = score >= self.min_score
        if not mask.any():
            return []
        p, sc = pred[mask], score[mask]
        boxes = np.stack([p[:, 0] - p[:, 2] / 2, p[:, 1] - p[:, 3] / 2, p[:, 0] + p[:, 2] / 2, p[:, 1] + p[:, 3] / 2], 1) / r
        out = []
        for i in nms(boxes, sc, self.iou):
            x1, y1, x2, y2 = boxes[i]
            out.append(Person((max(0.0, x1 / w), max(0.0, y1 / h), min(1.0, x2 / w), min(1.0, y2 / h)), float(sc[i]), None))
        return out


class LadderDetector:
    """S1 router. People come from the person detector; joints (for a raised hand) come from the pose model, run
    only when someone is at a table and the camera watches for raised hands. Pose people are matched to detector
    boxes by overlap.

    The small person detector misses seated people from a ceiling camera on some pictures (found on a real office
    camera: it saw 1 to 4 of 6 people, a different set each picture, while the pose model saw them all). A person who
    flickers is never tracked as seated, so their raised hand was ignored. So while a table has had someone at it in
    the last few seconds, the pose model keeps running and the people it finds at tables are added when the person
    detector missed them.
    """

    KEEP_SECONDS = 10.0  # keep looking with the pose model this long after it last saw someone at a table

    def __init__(self, person: Detector, pose: Detector | None = None):
        self.person, self.pose = person, pose
        self.name = person.name + (f"+{pose.name}" if pose else "")
        self.stats = {"person_runs": 0, "pose_runs": 0}
        self.at_table: dict[str, float] = {}  # camera -> when the pose model last saw someone at a table

    def detect(self, camera_url: str, frame: Frame, zones=None, want_hands: bool = False) -> list[Person]:
        from .core import anchor, inside, iou

        def seated(p: Person) -> bool:
            return any(inside(anchor(p), z.polygon) for z in zones)

        self.stats["person_runs"] += 1
        people = self.person.detect(camera_url, frame)
        if not (self.pose and want_hands and zones):
            return people
        recent = frame.t - self.at_table.get(camera_url, float("-inf")) <= self.KEEP_SECONDS
        if not (recent or any(seated(p) for p in people)):
            return people
        self.stats["pose_runs"] += 1
        posed = self.pose.detect(camera_url, frame)
        for p in people:
            best = max(posed, key=lambda q: iou(p.bbox, q.bbox), default=None)
            if best is not None and iou(p.bbox, best.bbox) >= 0.3:
                p.keypoints = best.keypoints
        missed = [q for q in posed if seated(q) and all(iou(q.bbox, p.bbox) < 0.3 for p in people)]
        if any(seated(q) for q in posed):
            self.at_table[camera_url] = frame.t
        return people + missed
