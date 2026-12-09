import random

import numpy as np

from dcvision.core import FrameHealth, Person, Pipeline, Settings, hand_raised, inside
from dcvision.evaluate import evaluate
from dcvision.synth import Guest, Scene, Walker, _person, _pose, frame, zone_for

RNG = random.Random(1)


def person(what: str) -> Person:
    return _person(_pose(0.5, 0.5, what, 0.0), RNG, 0.0, standing=False)


def play(scene: Scene, seconds: float, fps: float = 5.0, miss: float = 0.0):
    pipe, rng, out = Pipeline(scene.zones), random.Random(3), []
    for n in range(int(seconds * fps)):
        out += pipe.update(frame(scene, n / fps, rng, 0.003, miss), n / fps)
    return out


def test_point_in_polygon():
    square = [(0.1, 0.1), (0.4, 0.1), (0.4, 0.5), (0.1, 0.5)]
    assert inside((0.2, 0.3), square) and not inside((0.5, 0.3), square) and not inside((0.2, 0.6), square)


def test_only_a_single_clearly_raised_hand_counts():
    s = Settings()
    assert hand_raised(person("raise"), s)[0] and hand_raised(person("raise_left"), s)[0]
    for other in ("rest", "talk", "drink", "phone", "stretch"):
        assert not hand_raised(person(other), s)[0], other
    blind = person("raise")
    blind.keypoints[10] = (blind.keypoints[10][0], blind.keypoints[10][1], 0.1)  # the model isn't sure where the wrist is
    assert not hand_raised(blind, s)[0]
    assert not hand_raised(Person((0.4, 0.4, 0.6, 0.8), 0.9, None), s)[0]  # no pose, no gesture


def test_seated_party_is_counted_and_a_held_hand_is_reported_once():
    g = [Guest("T01", 0.13, 0.33, -1, 99), Guest("T01", 0.27, 0.33, -1, 99, [(15.0, 21.0, "raise")])]
    obs = play(Scene([zone_for("T01"), zone_for("T02")], g, [], 40.0), 40)
    occ = [o for o in obs if o.kind == "occupancy" and o.table_id == "T01"]
    assert occ[0].state == "occupied" and 8 <= occ[0].at <= 10  # after the seating dwell, not at once
    assert occ[-1].guest_count == 2
    hands = [o for o in obs if o.kind == "raised_hand"]
    assert len(hands) == 1 and hands[0].table_id == "T01" and 16 <= hands[0].at <= 18 and hands[0].confidence >= 0.6
    # The empty table is called vacant only after it has been watched for a while.
    t2 = [o for o in obs if o.table_id == "T02"]
    assert t2[0].state == "vacant" and 19.5 <= t2[0].at <= 21 and all(o.state == "vacant" for o in t2)


def test_things_that_are_not_requests():
    acts = [(10.0, 10.8, "wave_short"), (14.0, 18.0, "stretch"), (22.0, 27.0, "drink"), (30.0, 45.0, "phone"), (48.0, 58.0, "talk")]
    scene = Scene([zone_for("T01")], [Guest("T01", 0.2, 0.33, -1, 99, acts)], [], 60.0)
    assert [o for o in play(scene, 60) if o.kind == "raised_hand"] == []


def test_people_passing_or_pausing_do_not_occupy_a_table():
    walk = Walker([(1.0, 0.02, 0.42), (9.0, 0.98, 0.42)])  # straight through two table areas
    pause = Walker([(12.0, 0.02, 0.53), (16.0, 0.2, 0.5), (21.0, 0.2, 0.5), (25.0, 0.98, 0.53)])  # a waiter stands 5 s at T01
    obs = play(Scene([zone_for("T01"), zone_for("T02")], [], [walk, pause], 50.0), 50)
    assert {o.state for o in obs if o.kind == "occupancy"} == {"vacant"}


def test_a_guest_hidden_for_a_moment_keeps_the_table():
    scene = Scene([zone_for("T01")], [Guest("T01", 0.2, 0.33, -1, 12), Guest("T01", 0.2, 0.33, 15, 99)], [], 60.0)  # vanishes for 3 s
    states = [o.state for o in play(scene, 40) if o.kind == "occupancy"]
    assert states and set(states) == {"occupied"}
    # And when they really leave, the table is reported vacant after the wait, not before.
    gone = [o for o in play(Scene([zone_for("T01")], [Guest("T01", 0.2, 0.33, -1, 20)], [], 60.0), 60) if o.kind == "occupancy"]
    first_vacant = next(o for o in gone if o.state == "vacant")
    assert 20 + 20 <= first_vacant.at <= 20 + 26


def test_missed_detections_do_not_flicker_the_table():
    scene = Scene([zone_for("T01")], [Guest("T01", 0.2, 0.33, -1, 99)], [], 60.0)
    assert {o.state for o in play(scene, 60, miss=0.3) if o.kind == "occupancy"} == {"occupied"}


def test_frame_health():
    h, rng = FrameHealth(), np.random.default_rng(0)
    assert h.status(0.0)[0] == "unreachable"
    for n in range(50):
        h.update(rng.integers(60, 200, (18, 32), dtype=np.uint8), n / 5)
    assert h.status(10.0)[0] == "ok" and 4.5 < h.fps < 5.5
    for n in range(50, 100):
        h.update(np.zeros((18, 32), np.uint8), n / 5)
    assert h.status(20.0)[0] == "dark"
    still = rng.integers(60, 200, (18, 32), dtype=np.uint8)
    for n in range(100, 450):
        h.update(still, n / 5)
    assert h.status(90.0)[0] == "frozen"
    assert h.status(120.0)[0] == "unreachable"  # nothing has arrived for a while


def test_scripted_scenes_meet_the_bar():
    """The numbers in docs/VISION_EVAL.md come from the same code; this keeps them from quietly getting worse."""
    r = evaluate(scenes=12)
    assert r.hands >= 20
    assert r.precision >= 0.95 and r.recall >= 0.65, (r.precision, r.recall, r.false, r.hands)
    assert r.occ_right / r.occ_samples >= 0.97


def test_raised_hand_at_connector_picture_rates():
    """Connector cameras send three pictures a second when watching for hands (one otherwise); the rule adapts."""

    def hands(fps, acts, seconds=40):
        scene = Scene([zone_for("T01")], [Guest("T01", 0.2, 0.33, -1, 99, acts)], [], seconds)
        return [o for o in play(scene, seconds, fps=fps) if o.kind == "raised_hand"]

    assert len(hands(3, [(15.0, 17.5, "raise")])) == 1  # a 2.5 s raise is caught at three pictures a second
    assert len(hands(1, [(15.0, 21.0, "raise")])) == 1  # a held raise is still caught at one a second
    assert hands(3, [(15.0, 15.6, "raise")]) == []  # a flick of the hand is not a call
    # A 2-second raise is always enough at the two looks a second a real connector camera gave, whenever it starts.
    for fps in (1.8, 2, 3):
        for start in (15.0, 15.1, 15.2, 15.3, 15.4, 15.5):
            assert len(hands(fps, [(start, start + 2.0, "raise")])) == 1, (fps, start)
    assert hands(2, [(15.0, 15.9, "raise")]) == []  # under a second is still not a call
    assert hands(3, [(10.0, 10.8, "wave_short"), (14.0, 18.0, "stretch"), (22.0, 27.0, "drink"), (30.0, 38.0, "phone")]) == []
