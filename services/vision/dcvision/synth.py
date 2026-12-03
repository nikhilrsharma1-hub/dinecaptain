"""Scripted restaurant scenes: people as skeletons doing known things at known times.

Used for two jobs: measuring the decision logic against a known truth (`evaluate`), and making a small
demonstration clip so the whole chain can be run without a real camera. These are drawings, not footage:
they say nothing about how well a pose model sees real people.
"""

import json
import random
from dataclasses import dataclass, field
from pathlib import Path

from .core import Person, Zone

TORSO, HALF = 0.09, 0.032  # seated torso length and half shoulder width, as fractions of the picture


@dataclass
class Guest:
    table: str
    x: float
    y: float  # shoulder line
    arrive: float
    leave: float
    actions: list[tuple[float, float, str]] = field(default_factory=list)  # (from, to, what)


@dataclass
class Walker:
    """Someone crossing the room, or a waiter pausing at a table."""

    path: list[tuple[float, float, float]]  # (t, x, y) waypoints


@dataclass
class Scene:
    zones: list[Zone]
    guests: list[Guest]
    walkers: list[Walker]
    length: float


def _person(points: dict[int, tuple[float, float]], rng: random.Random, noise: float, standing: bool) -> Person:
    kps = [(0.0, 0.0, 0.0)] * 17
    for i, (x, y) in points.items():
        kps[i] = (x + rng.gauss(0, noise), y + rng.gauss(0, noise), rng.uniform(0.55, 0.95))
    xs, ys = [p[0] for p in points.values()], [p[1] for p in points.values()]
    pad = 0.02
    box = (min(xs) - pad, min(ys) - 0.07, max(xs) + pad, max(ys) + (0.16 if standing else 0.03))
    return Person(tuple(max(0.0, min(1.0, v)) for v in box), rng.uniform(0.6, 0.95), kps)


def _pose(x: float, y: float, what: str, t: float, torso: float = TORSO) -> dict[int, tuple[float, float]]:
    """Joint positions for a person whose shoulder line is at (x, y)."""
    p = {0: (x, y - 0.5 * torso), 5: (x - HALF, y), 6: (x + HALF, y), 11: (x - HALF * 0.8, y + torso), 12: (x + HALF * 0.8, y + torso)}
    rest_l = ((x - HALF - 0.008, y + 0.55 * torso), (x - HALF + 0.01, y + 0.95 * torso))
    rest_r = ((x + HALF + 0.008, y + 0.55 * torso), (x + HALF - 0.01, y + 0.95 * torso))
    what, _, lift = what.partition(":")
    lift = float(lift or 1.0)  # how high the wrist goes, in torso-lengths above the shoulder
    up_l = ((x - HALF - 0.012, y - 0.15 * torso), (x - HALF - 0.015, y - lift * torso))
    up_r = ((x + HALF + 0.012, y - 0.15 * torso), (x + HALF + 0.015, y - lift * torso))
    left, right = rest_l, rest_r
    if what in ("raise", "wave_short", "hair"):
        right = up_r
    elif what == "raise_left":
        left = up_l
    elif what == "stretch":
        left, right = up_l, up_r
    elif what == "drink":  # hand to mouth, elbow stays low
        right = ((x + HALF + 0.015, y + 0.45 * torso), (x + 0.008, y - 0.4 * torso))
    elif what == "phone":  # hand to ear, elbow stays low
        right = ((x + HALF + 0.012, y + 0.4 * torso), (x + HALF + 0.004, y - 0.6 * torso))
    elif what == "talk":  # hands moving at chest height
        import math

        s = 0.25 * torso * math.sin(t * 5)
        left = ((x - HALF - 0.01, y + 0.5 * torso), (x - HALF + 0.015, y + 0.35 * torso + s))
        right = ((x + HALF + 0.01, y + 0.5 * torso), (x + HALF - 0.015, y + 0.35 * torso - s))
    p[7], p[9], p[8], p[10] = left[0], left[1], right[0], right[1]
    return p


def frame(scene: Scene, t: float, rng: random.Random, noise: float = 0.004, miss: float = 0.05) -> list[Person]:
    """What a pose model would report for this instant, with jitter and the occasional missed person."""
    out = []
    for g in scene.guests:
        if not g.arrive <= t < g.leave or rng.random() < miss:
            continue
        what = next((w for a, b, w in g.actions if a <= t < b), "rest")
        out.append(_person(_pose(g.x, g.y, what, t), rng, noise, standing=False))
    for w in scene.walkers:
        if not w.path[0][0] <= t < w.path[-1][0] or rng.random() < miss:
            continue
        for (t0, x0, y0), (t1, x1, y1) in zip(w.path, w.path[1:], strict=False):
            if t0 <= t < t1:
                k = (t - t0) / (t1 - t0)
                out.append(_person(_pose(x0 + k * (x1 - x0), y0 + k * (y1 - y0), "rest", t, torso=0.11), rng, noise, standing=True))
                break
    return out


TABLES = {  # table id -> (centre x, centre y); areas are boxes around them
    "T01": (0.2, 0.36), "T02": (0.5, 0.36), "T03": (0.8, 0.36),
    "T04": (0.2, 0.74), "T05": (0.5, 0.74), "T06": (0.8, 0.74),
}  # fmt: skip
SEATS = [(-0.07, -0.03), (0.07, -0.03), (-0.07, 0.07), (0.07, 0.07)]  # shoulder positions relative to the centre


def zone_for(table: str) -> Zone:
    cx, cy = TABLES[table]
    return Zone(table, [(cx - 0.135, cy - 0.12), (cx + 0.135, cy - 0.12), (cx + 0.135, cy + 0.2), (cx - 0.135, cy + 0.2)])


def truth_hands(scene: Scene, min_hold: float = 2.5) -> list[tuple[str, float, float]]:
    """(table, from, to) for every raised hand held long enough that a person would call it a request."""
    return sorted(
        (
            (g.table, a, b)
            for g in scene.guests
            for a, b, w in g.actions
            if w.split(":")[0] in ("raise", "raise_left") and b - a >= min_hold
        ),
        key=lambda x: x[1],
    )


def truth_occupied(scene: Scene, table: str, t: float) -> int:
    return sum(1 for g in scene.guests if g.table == table and g.arrive <= t < g.leave)


def random_scene(seed: int, length: float = 240.0) -> Scene:
    """A busy few minutes: parties arrive and leave, people gesture, staff and passers-by cross the room."""
    rng = random.Random(seed)
    guests, walkers = [], []
    for table, (cx, cy) in TABLES.items():
        if rng.random() < 0.2:
            continue  # stays empty
        arrive = rng.choice([-30.0, -30.0, rng.uniform(10, 80)])
        leave = rng.choice([length + 30, length + 30, rng.uniform(arrive + 70, length - 30) if arrive < length - 110 else length + 30])
        party = rng.sample(SEATS, rng.randint(1, 4))
        for dx, dy in party:
            g = Guest(table, cx + dx, cy + dy, arrive + rng.uniform(0, 3), leave + rng.uniform(0, 3))
            t = max(g.arrive, 0) + rng.uniform(12, 30)
            while t < min(g.leave, length) - 8:
                what = rng.choices(
                    ["raise", "raise_left", "wave_short", "stretch", "drink", "phone", "talk", "rest", "hair"], [3, 1, 2, 2, 5, 2, 6, 6, 2]
                )[0]
                dur = {"raise": rng.uniform(3, 7), "raise_left": rng.uniform(3, 6), "wave_short": rng.uniform(0.4, 1.0),
                       "stretch": rng.uniform(1.5, 4), "drink": rng.uniform(1.5, 4), "phone": rng.uniform(5, 20),
                       "talk": rng.uniform(4, 15), "rest": rng.uniform(5, 20), "hair": rng.uniform(1.5, 5)}[what]  # fmt: skip
                if what in ("raise", "raise_left"):
                    # People don't all raise a hand the same way: from a lazy hand at head height to a full stretch.
                    what += f":{rng.uniform(0.65, 1.25):.2f}"
                elif what == "hair":  # touching hair or head: hand up, elbow up, but not above the head
                    what += f":{rng.uniform(0.45, 0.72):.2f}"
                if what != "rest":
                    g.actions.append((t, t + dur, what))
                t += dur + rng.uniform(4, 25)
            guests.append(g)
    # Requests from the same table less than 35 s apart count as one for a human too: keep the first.
    by_table: dict[str, float] = {}
    for g in sorted(guests, key=lambda g: g.arrive):
        kept = []
        for a, b, w in g.actions:
            if w.split(":")[0] in ("raise", "raise_left"):
                if a - by_table.get(g.table, -1e9) < 45:
                    continue
                by_table[g.table] = b
            kept.append((a, b, w))
        g.actions = kept
    for _ in range(rng.randint(6, 12)):  # people walking the aisle between the two rows
        t0, y = rng.uniform(0, length - 15), rng.uniform(0.5, 0.56)
        a, b = (0.02, 0.98) if rng.random() < 0.5 else (0.98, 0.02)
        walkers.append(Walker([(t0, a, y), (t0 + rng.uniform(6, 11), b, y)]))
    for _ in range(rng.randint(3, 6)):  # a waiter walks to a table edge, stands a few seconds, leaves
        table = rng.choice(list(TABLES))
        cx, cy = TABLES[table]
        t0, stay = rng.uniform(0, length - 25), rng.uniform(3, 7)
        walkers.append(Walker([(t0, 0.02, 0.53), (t0 + 5, cx, cy + 0.17), (t0 + 5 + stay, cx, cy + 0.17), (t0 + 10 + stay, 0.98, 0.53)]))
    return Scene([zone_for(t) for t in TABLES], guests, walkers, length)


def demo_scene() -> Scene:
    """A 40 second loop for demonstrations: a party at T01 with one clear raised hand, a couple at T05, one passer-by."""
    cx, cy = TABLES["T01"]
    party = [Guest("T01", cx + dx, cy + dy, -1, 99) for dx, dy in SEATS[:3]]
    party[1].actions = [(11.0, 18.0, "raise"), (26.0, 32.0, "talk")]
    party[0].actions = [(4.0, 7.0, "drink"), (20.0, 24.0, "talk")]
    c5 = TABLES["T05"]
    couple = [Guest("T05", c5[0] + dx, c5[1] + dy, -1, 99, [(8.0, 16.0, "talk")]) for dx, dy in SEATS[:2]]
    return Scene([zone_for(t) for t in TABLES], party + couple, [Walker([(3.0, 0.02, 0.53), (12.0, 0.98, 0.53)])], 40.0)


BONES = [(5, 6), (5, 7), (7, 9), (6, 8), (8, 10), (5, 11), (6, 12), (11, 12)]


def render(scene: Scene, out_dir: Path, name: str, fps: int = 10, size: tuple[int, int] = (960, 540), seed: int = 7) -> None:
    """Write `<name>.avi` (a drawing of the scene) and `<name>.jsonl` (what a pose model would report per frame)."""
    import cv2
    import numpy as np

    out_dir.mkdir(parents=True, exist_ok=True)
    w, h = size
    video = cv2.VideoWriter(str(out_dir / f"{name}.avi"), cv2.VideoWriter_fourcc(*"MJPG"), fps, size)
    rng = random.Random(seed)
    floor = np.full((h, w, 3), (196, 214, 226), np.uint8)
    for y in range(0, h, 54):
        cv2.line(floor, (0, y), (w, y), (184, 204, 218), 1)
    for label, (cx, cy) in TABLES.items():
        cv2.rectangle(
            floor, (int((cx - 0.085) * w), int((cy - 0.01) * h)), (int((cx + 0.085) * w), int((cy + 0.13) * h)), (96, 126, 160), -1
        )
        cv2.putText(
            floor, label, (int((cx - 0.03) * w), int((cy + 0.08) * h)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (235, 240, 245), 2, cv2.LINE_AA
        )
    cv2.putText(
        floor, "DEMO CLIP - drawn figures, not real footage", (14, h - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (70, 80, 90), 1, cv2.LINE_AA
    )
    with (out_dir / f"{name}.jsonl").open("w") as f:
        for n in range(int(scene.length * fps)):
            people = frame(scene, n / fps, rng)
            img = floor.copy()
            # A little moving grain, as a real sensor has, so the picture never reads as frozen.
            grain = np.random.default_rng(n).integers(-3, 4, (h // 4, w // 4, 1), dtype=np.int16)
            img = np.clip(img.astype(np.int16) + cv2.resize(grain.astype(np.float32), (w, h))[..., None].astype(np.int16), 0, 255).astype(
                np.uint8
            )
            for p in people:
                k = p.keypoints
                pt = lambda i, k=k: (int(k[i][0] * w), int(k[i][1] * h))  # noqa: E731
                for a, b in BONES:
                    cv2.line(img, pt(a), pt(b), (60, 52, 44), 5, cv2.LINE_AA)
                cv2.circle(img, pt(0), 13, (60, 52, 44), -1, cv2.LINE_AA)
            video.write(img)
            f.write(json.dumps([{"bbox": [round(v, 4) for v in p.bbox], "score": round(p.score, 3),
                                 "keypoints": [[round(x, 4), round(y, 4), round(c, 2)] for x, y, c in p.keypoints]} for p in people]) + "\n")  # fmt: skip
    video.release()
    (out_dir / f"{name}.zones.json").write_text(json.dumps({z.table_id: z.polygon for z in scene.zones}, indent=1))
