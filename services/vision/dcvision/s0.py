"""S0: the cheap watcher in front of the models (the same ladder as SAI: S0 -> S1 -> S2 -> S3).

For each camera it keeps a small grey picture (160 x 90) and a slowly adapting background, and scores how much each
table area has changed. The detector (S1) runs only when an area changes enough, when a table already has people at
it (so their raised hands and departures are seen), or on a sentinel timer so a quiet table is still confirmed now
and then. A sudden change over most of the picture (lights on or off, a camera auto-exposure jump) re-baselines the
background instead of triggering every table at once.

Pure numpy on purpose: it costs well under a millisecond per frame, so it can look at every sampled frame of every
camera while the models look at a few.
"""

from dataclasses import dataclass, field

import numpy as np

Point = tuple[float, float]
W, H = 160, 90


@dataclass
class S0Settings:
    change_threshold: float = 0.06  # share of an area's pixels that changed clearly
    pixel_delta: int = 18  # grey levels that count as a clear change for one pixel
    adapt: float = 0.05  # how fast the background follows slow changes
    lighting_share: float = 0.6  # this much of the whole picture changing at once is lighting, not people
    sentinel_seconds: float = 20.0  # look with the model at least this often, change or not
    busy_every: float = 1.0  # tables with people: look at least every second


@dataclass
class ZoneMask:
    table_id: str
    mask: np.ndarray  # bool (H, W)
    pixels: int


def polygon_mask(poly: list[Point]) -> np.ndarray:
    """A boolean mask of a normalised polygon on the small grid (point-in-polygon at each cell centre)."""
    ys, xs = np.mgrid[0:H, 0:W]
    px, py = (xs + 0.5) / W, (ys + 0.5) / H
    inside = np.zeros((H, W), bool)
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        cross = ((yi > py) != (yj > py)) & (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-9) + xi)
        inside ^= cross
        j = i
    return inside


@dataclass
class Decision:
    run: bool
    reason: str  # "change", "occupied", "sentinel", "lighting", "first", "idle"
    scores: dict[str, float] = field(default_factory=dict)


class ChangeWatcher:
    """One camera's S0."""

    def __init__(self, zones: list[tuple[str, list[Point]]], settings: S0Settings | None = None):
        self.s = settings or S0Settings()
        self.zones = [ZoneMask(t, m, int(m.sum())) for t, m in ((t, polygon_mask(p)) for t, p in zones)]
        self.background: np.ndarray | None = None
        self.last_run = -1e9
        self.stats = {"frames": 0, "runs": 0, "lighting": 0}

    @staticmethod
    def small_grey(image: np.ndarray) -> np.ndarray:
        """BGR (or grey) frame -> 160 x 90 float grey, by block averaging (no OpenCV needed)."""
        g = image.mean(axis=2) if image.ndim == 3 else image.astype(np.float32)
        h, w = g.shape
        ys = (np.arange(H + 1) * h // H).astype(int)
        xs = (np.arange(W + 1) * w // W).astype(int)
        # Mean of each block via summed-area table.
        s = np.pad(g.astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        area = np.outer(np.diff(ys), np.diff(xs)).clip(min=1)
        tot = s[ys[1:]][:, xs[1:]] - s[ys[:-1]][:, xs[1:]] - s[ys[1:]][:, xs[:-1]] + s[ys[:-1]][:, xs[:-1]]
        return (tot / area).astype(np.float32)

    def decide(self, image: np.ndarray, t: float, occupied: set[str] | frozenset = frozenset()) -> Decision:
        self.stats["frames"] += 1
        small = self.small_grey(image)
        if self.background is None:
            self.background = small
            return self._ran(t, Decision(True, "first"))
        diff = np.abs(small - self.background) > self.s.pixel_delta
        whole = float(diff.mean())
        if whole >= self.s.lighting_share:
            # Lights changed: start again from this picture, and have one look to be sure nothing else happened.
            self.background = small
            self.stats["lighting"] += 1
            return self._ran(t, Decision(True, "lighting"))
        scores = {z.table_id: float(diff[z.mask].sum() / z.pixels) if z.pixels else 0.0 for z in self.zones}
        # Follow slow changes (daylight, a moved chair) but not people, who move faster than this.
        self.background = (1 - self.s.adapt) * self.background + self.s.adapt * small
        if any(v >= self.s.change_threshold for v in scores.values()):
            return self._ran(t, Decision(True, "change", scores))
        if occupied and t - self.last_run >= self.s.busy_every:
            return self._ran(t, Decision(True, "occupied", scores))
        if t - self.last_run >= self.s.sentinel_seconds:
            return self._ran(t, Decision(True, "sentinel", scores))
        return Decision(False, "idle", scores)

    def _ran(self, t: float, d: Decision) -> Decision:
        self.last_run = t
        self.stats["runs"] += 1
        return d
