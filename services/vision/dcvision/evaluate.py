"""Measure the decision logic on scripted scenes with a known truth. Run: `python -m dcvision evaluate`.

What this measures: given pose data of the quality simulated here, how reliably do the rules in `core`
tell a request for service from stretching, drinking, phone calls, short waves and people walking by,
and how well do they follow who is sitting where.

What it does not measure: how well a pose model sees real guests through a real camera. That needs
recorded footage from the restaurant, labelled by a person.
"""

import random
from dataclasses import dataclass

from .core import Pipeline, Settings
from .synth import TABLES, Scene, frame, random_scene, truth_hands, truth_occupied


@dataclass
class Result:
    scenes: int = 0
    hands: int = 0
    found: int = 0
    false: int = 0
    latencies: list = None
    occ_samples: int = 0
    occ_right: int = 0
    count_err: float = 0.0
    count_n: int = 0
    false_occupied: int = 0  # samples where an empty table was called occupied

    @property
    def precision(self) -> float:
        return self.found / (self.found + self.false) if self.found + self.false else 1.0

    @property
    def recall(self) -> float:
        return self.found / self.hands if self.hands else 1.0


def run_scene(scene: Scene, r: Result, fps: float, noise: float, miss: float, seed: int, settings: Settings | None = None) -> None:
    s = settings or Settings()
    pipe = Pipeline(scene.zones, s)
    rng = random.Random(seed)
    truth = truth_hands(scene)
    matched, state, events = set(), {}, []
    # How long the rules need before a change may be judged: seating dwell, or the empty-table wait.
    settle = max(s.seat_after, s.vacate_after) + 3
    for n in range(int(scene.length * fps)):
        t = n / fps
        for ob in pipe.update(frame(scene, t, rng, noise, miss), t):
            if ob.kind == "raised_hand":
                events.append(ob)
            else:
                state[ob.table_id] = (ob.state, ob.guest_count)
        if n % int(fps) == 0 and t > settle:
            for table in TABLES:
                now = truth_occupied(scene, table, t)
                before = truth_occupied(scene, table, t - settle)
                if (now > 0) != (before > 0) or table not in state:
                    continue  # in transition: the rules are allowed their dwell time
                r.occ_samples += 1
                said, count = state[table]
                r.occ_right += (said == "occupied") == (now > 0)
                r.false_occupied += said == "occupied" and now == 0
                if now > 0 and said == "occupied" and now == before:
                    r.count_err += abs(count - now)
                    r.count_n += 1
    for ev in events:
        hit = next((i for i, (tb, a, b) in enumerate(truth) if tb == ev.table_id and a <= ev.at <= b + 2.0 and i not in matched), None)
        if hit is None:
            r.false += 1
        else:
            matched.add(hit)
            r.latencies.append(ev.at - truth[hit][1])
    r.scenes += 1
    r.hands += len(truth)
    r.found += len(matched)


def evaluate(scenes: int = 60, fps: float = 5.0, noise: float = 0.004, miss: float = 0.05, settings: Settings | None = None) -> Result:
    r = Result(latencies=[])
    for seed in range(scenes):
        run_scene(random_scene(seed), r, fps, noise, miss, seed + 1000, settings)
    return r


def pct(xs: list, q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")


def report() -> str:
    rows = []
    for label, kw in [
        ("Baseline: 5 pictures a second, light jitter, 5% missed detections", {}),
        ("Slow feed: 3 pictures a second", {"fps": 3.0}),
        ("Shaky poses: three times the jitter", {"noise": 0.012}),
        ("Patchy detector: 20% missed detections", {"miss": 0.2}),
        ("Baseline, but counting any hand above the shoulder line by 0.6 torso", {"settings": Settings(hand_above=0.6)}),
    ]:
        r = evaluate(**kw)
        rows.append(
            f"| {label} | {r.hands} | {r.precision:.1%} | {r.recall:.1%} | {pct(r.latencies, 0.5):.1f} s | {pct(r.latencies, 0.95):.1f} s | "
            f"{r.occ_right / max(r.occ_samples, 1):.1%} | {r.false_occupied / max(r.occ_samples, 1):.2%} | {r.count_err / max(r.count_n, 1):.2f} |"
        )
    head = (
        "| Conditions | Raised hands in the script | Precision | Recall | Median delay | 95th percentile delay | "
        "Occupancy right | Empty called occupied | Guest count error (mean) |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
    )
    return head + "\n".join(rows)
