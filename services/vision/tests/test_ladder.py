"""The camera ladder: S0 change watcher -> S1 detectors (YOLOX persons, pose only when it matters) -> S2 table rules."""

import math

import numpy as np
import pytest

from dcvision.core import Person, Zone
from dcvision.detectors import LadderDetector, YoloxDetector, nms, yolox_decode
from dcvision.s0 import ChangeWatcher, S0Settings, polygon_mask
from dcvision.sources import Frame

TABLE = [(0.1, 0.1), (0.4, 0.1), (0.4, 0.5), (0.1, 0.5)]


def scene(person_at: tuple[float, float] | None = None, light: int = 100) -> np.ndarray:
    """A plain grey room 640x360; optionally a dark block (a person) centred at a normalised point."""
    img = np.full((360, 640, 3), light, np.uint8)
    if person_at:
        x, y = int(person_at[0] * 640), int(person_at[1] * 360)
        img[max(0, y - 40) : y + 40, max(0, x - 20) : x + 20] = 20
    return img


def test_polygon_mask_covers_the_table_area():
    m = polygon_mask(TABLE)
    assert m.shape == (90, 160)
    share = m.mean()
    assert abs(share - 0.3 * 0.4) < 0.02  # the area's share of the picture
    assert m[27, 40] and not m[80, 150]


def test_s0_runs_on_change_and_sentinel_and_rests_otherwise():
    w = ChangeWatcher([("t1", TABLE)], S0Settings(sentinel_seconds=20, busy_every=1.0))
    assert w.decide(scene(), 0.0).reason == "first"
    assert not w.decide(scene(), 1.0).run  # nothing changed: the model rests
    assert not w.decide(scene(), 2.0).run
    d = w.decide(scene((0.25, 0.3)), 3.0)  # someone appears at the table
    assert d.run and d.reason == "change" and d.scores["t1"] > 0.06
    # Someone who just sat down still differs from the slowly adapting background, so they keep being looked at.
    assert w.decide(scene((0.25, 0.3)), 3.5, {"t1"}).run
    # Once the background has taken them in, a seated table is still looked at every second.
    for i in range(200):
        w.decide(scene((0.25, 0.3)), 4.0 + i * 0.01)
    w.last_run = 10.0
    assert w.decide(scene((0.25, 0.3)), 10.5, {"t1"}).run is False
    assert w.decide(scene((0.25, 0.3)), 11.1, {"t1"}).reason == "occupied"
    # An empty quiet room is still confirmed on the sentinel timer.
    w2 = ChangeWatcher([("t1", TABLE)], S0Settings(sentinel_seconds=20))
    w2.decide(scene(), 0.0)
    assert not w2.decide(scene(), 19.0).run and w2.decide(scene(), 21.0).reason == "sentinel"
    assert w2.stats["runs"] == 2 and w2.stats["frames"] == 3


def test_s0_treats_lights_as_lighting_not_every_table_at_once():
    w = ChangeWatcher([("t1", TABLE), ("t2", [(0.6, 0.6), (0.9, 0.6), (0.9, 0.9), (0.6, 0.9)])])
    w.decide(scene(light=100), 0.0)
    d = w.decide(scene(light=200), 1.0)  # lights on
    assert d.reason == "lighting" and w.stats["lighting"] == 1
    assert not w.decide(scene(light=200), 2.0).run  # the new light is the new normal


def test_s0_saves_most_model_runs_on_a_quiet_camera():
    w = ChangeWatcher([("t1", TABLE)])
    runs = sum(w.decide(scene(), t * 0.25).run for t in range(400))  # 100 seconds at 4 frames a second, nobody there
    assert runs <= 6  # first look + a sentinel every 20 s


def _raw_for(cells: list[tuple[int, int, int, float, float, float]], size: int = 416) -> np.ndarray:
    """A YOLOX head output with chosen predictions: (stride, gx, gy, box px, objectness, person score)."""
    strides = (8, 16, 32)
    n = sum((size // s) ** 2 for s in strides)
    raw = np.zeros((1, n, 85), np.float32)
    raw[0, :, 2:4] = math.log(1e-3)  # tiny boxes elsewhere
    offset = {}
    o = 0
    for s in strides:
        offset[s] = o
        o += (size // s) ** 2
    for stride, gx, gy, box, obj, cls in cells:
        i = offset[stride] + gy * (size // stride) + gx
        raw[0, i, :4] = [0.5, 0.5, math.log(box / stride), math.log(box / stride)]
        raw[0, i, 4], raw[0, i, 5] = obj, cls
    return raw


def test_yolox_decode_and_nms():
    raw = _raw_for([(8, 10, 20, 40, 0.9, 0.9), (16, 5, 10, 48, 0.8, 0.8)])
    pred = yolox_decode(raw, 416)
    best = pred[(pred[:, 4] * pred[:, 5]).argmax()]
    assert best[0] == pytest.approx(84) and best[1] == pytest.approx(164) and best[2] == pytest.approx(40)
    boxes = np.array([[0, 0, 10, 10], [1, 1, 10, 10], [50, 50, 60, 60]], np.float32)
    assert nms(boxes, np.array([0.9, 0.8, 0.7]), 0.45) == [0, 2]
    with pytest.raises(RuntimeError):
        yolox_decode(raw, 640)  # wrong input size for this output


def test_yolox_detector_on_a_synthetic_onnx_model(tmp_path):
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper, numpy_helper

    # Two overlapping detections of one person, and one weak one that must be dropped.
    raw = _raw_for([(8, 10, 20, 40, 0.95, 0.95), (8, 11, 20, 40, 0.9, 0.9), (32, 2, 2, 64, 0.2, 0.3)])
    out = helper.make_tensor_value_info("output", TensorProto.FLOAT, list(raw.shape))
    inp = helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 416, 416])
    const = helper.make_node("Constant", [], ["output"], value=numpy_helper.from_array(raw))
    model = helper.make_model(helper.make_graph([const], "fake_yolox", [inp], [out]), opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    path = tmp_path / "yolox_nano_fake.onnx"
    onnx.save(model, path)
    det = YoloxDetector(path)
    assert det.size == 416 and det.name == "yolox:yolox_nano_fake"
    people = det.detect("rtsp://x", Frame(np.full((416, 416, 3), 100, np.uint8), 0.0, 0))
    assert len(people) == 1
    x1, y1, x2, y2 = people[0].bbox
    assert (x1 + x2) / 2 == pytest.approx(84 / 416, abs=1e-3) and people[0].score == pytest.approx(0.9025, abs=1e-3)
    # A wide frame is letterboxed: coordinates still come back as shares of the original frame.
    wide = det.detect("rtsp://x", Frame(np.full((416, 832, 3), 100, np.uint8), 0.0, 0))
    assert (wide[0].bbox[0] + wide[0].bbox[2]) / 2 == pytest.approx(84 * 2 / 832, abs=1e-3)


class FakePerson:
    name = "fake-person"

    def __init__(self, people):
        self.people = people

    def detect(self, url, frame):
        return [Person(p.bbox, p.score, None) for p in self.people]


class FakePose:
    name = "fake-pose"

    def __init__(self):
        self.calls = 0

    def detect(self, url, frame):
        self.calls += 1
        return [Person((0.2, 0.15, 0.3, 0.45), 0.8, [(0.25, 0.2, 0.9)] * 17)]


def test_ladder_runs_pose_only_for_people_at_tables_when_hands_matter():
    at_table = Person((0.2, 0.15, 0.3, 0.45), 0.9)
    aisle = Person((0.7, 0.5, 0.8, 0.95), 0.9)
    zones = [Zone("t1", TABLE)]
    frame = Frame(np.zeros((10, 10, 3), np.uint8), 0.0, 0)
    pose = FakePose()
    ladder = LadderDetector(FakePerson([aisle]), pose)
    assert ladder.detect("u", frame, zones=zones, want_hands=True)[0].keypoints is None and pose.calls == 0  # nobody at a table
    ladder = LadderDetector(FakePerson([at_table]), pose)
    assert ladder.detect("u", frame, zones=zones, want_hands=False)[0].keypoints is None and pose.calls == 0  # hands not watched
    got = ladder.detect("u", frame, zones=zones, want_hands=True)
    assert pose.calls == 1 and got[0].keypoints and got[0].score == 0.9  # joints added; the person detector stays the authority
    assert ladder.name == "fake-person+fake-pose" and ladder.stats == {"person_runs": 2, "pose_runs": 1}


def test_ladder_keeps_a_seated_person_the_small_detector_missed():
    """A real ceiling camera: the person detector saw the seated guest on one picture and not the next."""
    at_table = Person((0.2, 0.15, 0.3, 0.45), 0.9)
    zones = [Zone("t1", TABLE)]
    person, pose = FakePerson([at_table]), FakePose()
    ladder = LadderDetector(person, pose)
    assert len(ladder.detect("u", Frame(np.zeros((10, 10, 3), np.uint8), 0.0, 0), zones=zones, want_hands=True)) == 1
    person.people = []  # missed on the next picture
    got = ladder.detect("u", Frame(np.zeros((10, 10, 3), np.uint8), 0.5, 1), zones=zones, want_hands=True)
    assert len(got) == 1 and got[0].keypoints and pose.calls == 2  # the pose model's person stands in, joints and all
    # Long after anyone was at a table, an empty picture no longer costs a pose run.
    assert ladder.detect("u", Frame(np.zeros((10, 10, 3), np.uint8), 60.0, 2), zones=zones, want_hands=True) == [] and pose.calls == 2
