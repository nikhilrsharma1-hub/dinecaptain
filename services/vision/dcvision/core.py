"""From detected people to table observations. Pure logic: no camera, no network, no clock of its own.

Every function takes the time as an argument, so the same code runs live and in fast replay for evaluation.
All coordinates are fractions of the picture (0 to 1), so camera resolution does not matter.

The thresholds below are engineering starting points. They are measured against scripted scenes in
`dcvision.evaluate`; they still have to be checked against real footage from each restaurant.
"""

from collections import deque
from dataclasses import dataclass, field
from statistics import median

# COCO keypoint order, as produced by common pose models.
L_SHOULDER, R_SHOULDER, L_ELBOW, R_ELBOW, L_WRIST, R_WRIST, L_HIP, R_HIP = 5, 6, 7, 8, 9, 10, 11, 12
KP_MIN = 0.3

Point = tuple[float, float]


@dataclass
class Person:
    """One detected person in one frame."""

    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2
    score: float
    keypoints: list[tuple[float, float, float]] | None = None  # 17 of (x, y, confidence)


@dataclass
class Zone:
    table_id: str
    polygon: list[Point]


@dataclass
class Observation:
    table_id: str
    kind: str  # "occupancy" | "raised_hand"
    confidence: float
    at: float
    state: str | None = None
    guest_count: int = 0


@dataclass
class Settings:
    iou_match: float = 0.25
    track_confirm_hits: int = 3
    track_max_lost: float = 1.5  # seconds a track survives without a detection
    still_speed: float = 0.05  # picture-widths per second, measured over `speed_window`; faster is someone walking
    speed_window: float = 2.0
    seat_after: float = 8.0  # seconds still inside a table area before counting as seated
    unseat_after: float = 4.0  # seconds outside the area (or lost) before a seat is given up
    vacate_after: float = 20.0  # seconds with nobody seated before a table is reported vacant
    report_every: float = 10.0  # repeat the current state this often, so the server knows it is fresh
    hand_window: float = 2.0  # a raised hand must hold for most of this long
    hand_fraction: float = 0.7
    hand_min_samples: int = 5
    hand_hold: float = 1.0  # or: up in every look for this long, over at least hand_hold_looks looks
    hand_hold_looks: int = 3
    hand_above: float = 0.8  # wrist this many torso-lengths above the shoulder: roughly above the top of the head
    elbow_slack: float = 0.15  # elbow may be at most this many torso-lengths below the shoulder
    hand_cooldown: float = 30.0  # per table
    hand_sure: float = 0.6


def inside(p: Point, poly: list[Point]) -> bool:
    """Ray casting point-in-polygon."""
    x, y = p
    hit = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def iou(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def _kp(p: Person, i: int) -> Point | None:
    if p.keypoints and len(p.keypoints) > i and p.keypoints[i][2] >= KP_MIN:
        return p.keypoints[i][0], p.keypoints[i][1]
    return None


def _mid(a: Point | None, b: Point | None) -> Point | None:
    if a and b:
        return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    return a or b


def anchor(p: Person) -> Point:
    """Where the person 'is' for table purposes: the hips when visible (a seat), otherwise low in the box."""
    hips = _mid(_kp(p, L_HIP), _kp(p, R_HIP))
    if hips:
        return hips
    x1, y1, x2, y2 = p.bbox
    return (x1 + x2) / 2, y2 - 0.3 * (y2 - y1)


def hand_raised(p: Person, s: Settings) -> tuple[bool, float]:
    """(is one hand clearly raised, confidence of the joints used). Both hands up reads as a stretch, not a call."""
    sh_l, sh_r = _kp(p, L_SHOULDER), _kp(p, R_SHOULDER)
    shoulders, hips = _mid(sh_l, sh_r), _mid(_kp(p, L_HIP), _kp(p, R_HIP))
    if not shoulders or not p.keypoints:
        return False, 0.0
    torso = abs(hips[1] - shoulders[1]) if hips else 0.3 * (p.bbox[3] - p.bbox[1])
    if torso < 0.01:
        return False, 0.0
    up = []
    for sh, el_i, wr_i, sh_i in ((sh_l, L_ELBOW, L_WRIST, L_SHOULDER), (sh_r, R_ELBOW, R_WRIST, R_SHOULDER)):
        wrist, elbow = _kp(p, wr_i), _kp(p, el_i)
        if not sh or not wrist:
            continue
        wrist_high = sh[1] - wrist[1] >= s.hand_above * torso  # y grows downward
        # A hand at the ear or mouth (phone, glass) keeps the elbow well below the shoulder; a call for service lifts it.
        elbow_high = elbow is None or elbow[1] <= sh[1] + s.elbow_slack * torso
        if wrist_high and elbow_high:
            up.append(min(p.keypoints[wr_i][2], p.keypoints[sh_i][2]))
    if len(up) != 1:
        return False, 0.0
    return True, up[0]


@dataclass
class Track:
    id: int
    person: Person
    first: float
    seen: float
    hits: int = 1
    pos: Point = (0.0, 0.0)
    speed: float = 1.0  # over the last couple of seconds; starts 'moving' until proven still
    path: deque = field(default_factory=deque)  # (t, smoothed position)
    zone: str | None = None  # table area the anchor is in
    still_since: float | None = None  # when it settled in `zone`
    seated_at: str | None = None
    left_at: float | None = None  # when it stopped being in its seat's area
    hands: deque = field(default_factory=deque)  # (t, raised, joint confidence)


class Tracker:
    """Greedy overlap tracker: enough to follow seated people and tell them from people walking past.

    Anonymous and short-lived: an id means "the same shape as a moment ago", nothing about who it is.
    """

    def __init__(self, s: Settings):
        self.s, self.tracks, self._next = s, [], 1

    def update(self, people: list[Person], t: float) -> list[Track]:
        pairs = sorted(
            ((iou(tr.person.bbox, p.bbox), ti, pi) for ti, tr in enumerate(self.tracks) for pi, p in enumerate(people)), reverse=True
        )
        used_t, used_p = set(), set()
        for score, ti, pi in pairs:
            if score < self.s.iou_match:
                break
            if ti in used_t or pi in used_p:
                continue
            used_t.add(ti)
            used_p.add(pi)
            tr, p = self.tracks[ti], people[pi]
            raw = anchor(p)
            # Pose joints jitter from frame to frame, so smooth the position and judge movement over a couple of seconds.
            new = (0.6 * tr.pos[0] + 0.4 * raw[0], 0.6 * tr.pos[1] + 0.4 * raw[1])
            tr.path.append((t, new))
            while t - tr.path[0][0] > self.s.speed_window:
                tr.path.popleft()
            t0, (x0, y0) = tr.path[0]
            if t - t0 >= self.s.speed_window * 0.6:
                tr.speed = ((new[0] - x0) ** 2 + (new[1] - y0) ** 2) ** 0.5 / (t - t0)
            tr.person, tr.pos, tr.seen, tr.hits = p, new, t, tr.hits + 1
        for pi, p in enumerate(people):
            if pi not in used_p:
                self.tracks.append(Track(self._next, p, t, t, pos=anchor(p)))
                self._next += 1
        self.tracks = [tr for tr in self.tracks if t - tr.seen <= max(self.s.track_max_lost, self.s.unseat_after if tr.seated_at else 0)]
        return [tr for tr in self.tracks if tr.hits >= self.s.track_confirm_hits]


class TableState:
    def __init__(self):
        self.state: str | None = None  # last reported
        self.count = 0
        self.empty_since: float | None = None
        self.reported_at = -1e9
        self.counts: deque = deque()  # (t, seated count)
        self.hand_at = -1e9


class Pipeline:
    """One camera's running picture of its tables."""

    def __init__(self, zones: list[Zone], settings: Settings | None = None):
        self.s = settings or Settings()
        self.zones = zones
        self.tracker = Tracker(self.s)
        self.tables = {z.table_id: TableState() for z in zones}
        self.started: float | None = None

    def update(self, people: list[Person], t: float) -> list[Observation]:
        s, out = self.s, []
        if self.started is None:
            self.started = t
        tracks = self.tracker.update(people, t)
        visible = {tr.id for tr in tracks if tr.seen == t}

        for tr in self.tracker.tracks:
            seen_now = tr.id in visible
            zone = next((z.table_id for z in self.zones if inside(tr.pos, z.polygon)), None) if seen_now else tr.zone
            still = tr.speed <= s.still_speed
            if zone != tr.zone or not still:
                tr.zone, tr.still_since = zone, (t if zone and still else None)
            elif zone and tr.still_since is None:
                tr.still_since = t
            if tr.seated_at is None and seen_now and tr.zone and tr.still_since is not None and t - tr.still_since >= s.seat_after:
                tr.seated_at, tr.left_at = tr.zone, None
            if tr.seated_at:
                # In the seat means: seen this frame, and still inside that table's area (moving a little is fine).
                if seen_now and zone == tr.seated_at:
                    tr.left_at = None
                else:
                    tr.left_at = tr.left_at if tr.left_at is not None else t
                    if t - tr.left_at >= s.unseat_after:
                        tr.seated_at, tr.left_at, tr.hands = None, None, deque()
            if tr.seated_at and seen_now:
                raised, conf = hand_raised(tr.person, s)
                tr.hands.append((t, raised, conf))
                while tr.hands and t - tr.hands[0][0] > s.hand_window:
                    tr.hands.popleft()

        for table_id, ts in self.tables.items():
            seated = [tr for tr in self.tracker.tracks if tr.seated_at == table_id]
            ts.counts.append((t, len(seated)))
            while ts.counts and t - ts.counts[0][0] > 5.0:
                ts.counts.popleft()
            if seated:
                ts.empty_since = None
                state = "occupied"
            else:
                ts.empty_since = ts.empty_since if ts.empty_since is not None else t
                # Stay with the last word until the table has been empty long enough (or, at start-up, watched long enough).
                waited = t - max(ts.empty_since, self.started) >= s.vacate_after
                state = "vacant" if waited else ts.state
            count = max(int(median(c for _, c in ts.counts)), 1) if state == "occupied" else 0
            # Say so when the state or the (smoothed) head count changes, and otherwise now and then to show the reading is fresh.
            if state and (state != ts.state or count != ts.count or t - ts.reported_at >= s.report_every):
                conf = sum(tr.person.score for tr in seated) / len(seated) if seated else 0.9
                out.append(Observation(table_id, "occupancy", round(min(conf, 1.0), 3), t, state, count))
                ts.state, ts.count, ts.reported_at = state, count, t

            if t - ts.hand_at < s.hand_cooldown:
                continue
            for tr in seated:
                n = len(tr.hands)
                if n < 2:
                    continue
                span = tr.hands[-1][0] - tr.hands[0][0]
                # Need about `hand_window` seconds of looks: five at video rates, fewer when pictures come slower
                # (a connector sending three a second gives about seven; one a second, three).
                rate = (n - 1) / span if span > 0 else 0.0
                need = max(3, min(s.hand_min_samples, round(s.hand_window * rate) + 1))
                # A hand up in every look for a second or more (at least three looks) is a call too: at the two looks a
                # second a connector camera gives, the share-of-window rule alone needed anywhere from 1.7 to 2.2 s
                # depending on timing, so a 2-second raise was sometimes missed (measured on a real camera).
                streak = []
                for when, r, c in reversed(tr.hands):
                    if not r:
                        break
                    streak.append((when, c))
                held = len(streak) >= s.hand_hold_looks and streak[0][0] - streak[-1][0] >= s.hand_hold
                if not held and (n < need or span < s.hand_window * 0.8):
                    continue
                ups = [c for _, r, c in tr.hands if r]
                frac = 1.0 if held else len(ups) / n
                if frac >= s.hand_fraction:
                    # How much of the window the hand was up, marked down only when the joints were poorly seen.
                    conf = round(frac * min(1.0, (sum(ups) / len(ups)) / 0.5), 3)
                    out.append(Observation(table_id, "raised_hand", conf, t))
                    # An unsure sighting may be followed by a surer one soon; a sure one is not repeated for a while.
                    ts.hand_at = t if conf >= s.hand_sure else t - s.hand_cooldown + 5.0
                    tr.hands = deque()
                    break
        return out


class FrameHealth:
    """Is the picture alive? Dark and frozen feeds look 'connected' to a naive check."""

    def __init__(self, dark_after: float = 5.0, frozen_after: float = 60.0, min_fps: float = 2.0):
        self.dark_after, self.frozen_after, self.min_fps = dark_after, frozen_after, min_fps
        self.last = None
        self.dark_since: float | None = None
        self.same_since: float | None = None
        self.times: deque = deque()

    def update(self, small_gray, t: float) -> None:
        """`small_gray`: the frame shrunk to a few hundred pixels, as a numpy array."""
        self.times.append(t)
        while self.times and t - self.times[0] > 5.0:
            self.times.popleft()
        self.dark_since = (self.dark_since if self.dark_since is not None else t) if float(small_gray.mean()) < 12 else None
        if self.last is not None and float(abs(small_gray.astype("int16") - self.last.astype("int16")).mean()) < 0.2:
            self.same_since = self.same_since if self.same_since is not None else t
        else:
            self.same_since = None
        self.last = small_gray

    @property
    def fps(self) -> float:
        if len(self.times) < 2:
            return 0.0
        return (len(self.times) - 1) / max(self.times[-1] - self.times[0], 1e-3)

    def status(self, t: float) -> tuple[str, str]:
        if not self.times or t - self.times[-1] > 10:
            return "unreachable", "No picture is arriving from the camera."
        if self.dark_since is not None and t - self.dark_since >= self.dark_after:
            return "dark", "The picture is black. The lens may be covered or the lights are off."
        if self.same_since is not None and t - self.same_since >= self.frozen_after:
            return "frozen", "The picture hasn't changed at all. The camera or recorder may be stuck."
        if self.fps < self.min_fps:
            return "degraded", f"Only {self.fps:.1f} pictures a second are arriving."
        return "ok", ""
