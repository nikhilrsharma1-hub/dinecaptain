"""The worker: read each camera, find people, apply the table rules, report to the API.

Outbound connections only: it fetches its configuration and posts observations. Nothing connects in to it,
so it can sit on a small computer inside the restaurant's network next to the cameras, or in the cloud
for cameras that are reachable there. No video leaves this program; only a still picture when a manager asks.
"""

import base64
import logging
import threading
import time
import uuid
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

import cv2
import httpx

from . import __version__
from .core import FrameHealth, Observation, Pipeline, Zone
from .detectors import Detector, LadderDetector
from .s0 import ChangeWatcher, S0Settings
from .sources import Frame, Source, SourceError

log = logging.getLogger("dcvision")
ANALYSE_FPS = 5.0


class Api:
    def __init__(self, base: str, token: str, transport: httpx.BaseTransport | None = None, headers: dict | None = None):
        self.http = httpx.Client(
            base_url=base.rstrip("/") + "/api/v1",
            headers={"authorization": f"Bearer {token}"} | (headers or {}),
            timeout=10,
            transport=transport,
        )

    def get(self, path: str) -> dict:
        r = self.http.get(path)
        r.raise_for_status()
        return r.json()

    def config(self) -> dict:
        r = self.http.get("/vision/config")
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict) -> dict:
        r = self.http.post(path, json=body)
        r.raise_for_status()
        return r.json()

    def picture(self, path: str) -> tuple[bytes, str] | None:
        """The newest picture of a connector camera (sent over HTTPS by the site connector), or None if none is recent."""
        r = self.http.get(path)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.content, r.headers.get("x-captured-at", "")


class Camera:
    """One camera: a reader thread that keeps only the newest frame, and the table logic for it."""

    def __init__(self, cfg: dict, fixtures: Path | None, picture=None):
        self.id, self.name, self.url = cfg["id"], cfg["name"], cfg["stream_url"]
        self.source = Source(cfg["source_kind"], cfg["stream_url"], cfg["network"], fixtures, picture=picture)
        # Connector pictures come about once a second by design; only well below that is "slow".
        self.health = FrameHealth(min_fps=0.4 if cfg["source_kind"] == "picture" else 2.0)
        self.latest: Frame | None = None
        self.analysed_at = 0.0
        self.size = (None, None)
        self.problem = ""
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.apply(cfg)
        self.thread = threading.Thread(target=self._read, name=f"camera-{self.name}", daemon=True)
        self.thread.start()

    def apply(self, cfg: dict) -> None:
        """Take new settings. A change to the table areas starts the table logic afresh."""
        version = cfg["mapping_version"]
        if getattr(self, "mapping_version", None) != version:
            zones = [Zone(z["table_id"], [tuple(p) for p in z["polygon"]]) for z in cfg["zones"]]
            self.pipeline = Pipeline(zones)
            # S0 in front of the models; tables with people are looked at on every sampled frame (raised hands need it).
            self.s0 = ChangeWatcher([(z.table_id, z.polygon) for z in zones], S0Settings(busy_every=0.0))
            self.stage = {"s0_frames": 0, "s1_runs": 0, "s1_ms": deque(maxlen=200)}
        self.mapping_version, self.modules, self.want_snapshot = version, set(cfg["modules"]), cfg["want_snapshot"]
        self.signature = (cfg["stream_url"], cfg["source_kind"], cfg["network"])

    def _read(self) -> None:
        wait = 1.0
        while not self.stop.is_set():
            try:
                self.source.open()
                self.problem, wait = "", 1.0
                while not self.stop.is_set():
                    f = self.source.read()
                    small = cv2.cvtColor(cv2.resize(f.image, (32, 18)), cv2.COLOR_BGR2GRAY)
                    with self.lock:
                        self.latest = f  # older frames are dropped, never queued
                        self.size = (f.image.shape[1], f.image.shape[0])
                        self.health.update(small, f.t)
            except SourceError as e:
                self.problem = str(e)
            except Exception:  # noqa: BLE001 - a broken camera must never take the worker down
                log.exception("camera %s failed", self.name)
                self.problem = "The camera connection failed unexpectedly."
            finally:
                self.source.close()
            self.stop.wait(wait)
            wait = min(wait * 2, 30.0)  # bounded backoff

    def take(self, now: float) -> Frame | None:
        """The newest frame, if it's time to analyse this camera again and the frame is fresh."""
        with self.lock:
            f = self.latest
            if f is None or now - self.analysed_at < 1 / ANALYSE_FPS or now - f.t > 1.0 or f.t <= self.analysed_at:
                return None
            self.analysed_at = f.t
            return f

    def beat(self, now: float) -> dict:
        with self.lock:
            status, detail = self.health.status(now)
            last = self.health.times[-1] if self.health.times else None
            fps = round(self.health.fps, 1)
        if status == "unreachable" and self.problem:
            detail = self.problem
        return {
            "id": self.id, "health": status, "detail": detail[:200], "fps": fps, "width": self.size[0], "height": self.size[1],
            "last_frame_at": datetime.fromtimestamp(last, UTC).isoformat() if last else None,
            "stages": self.stage_report(),
        }  # fmt: skip

    def stage_report(self) -> dict:
        """How the ladder is working on this camera: frames S0 looked at, how many went to the detector, its speed."""
        ms = sorted(self.stage["s1_ms"])
        return {
            "s0_frames": self.stage["s0_frames"], "s1_runs": self.stage["s1_runs"],
            "s1_p95_ms": round(ms[int(0.95 * (len(ms) - 1))], 1) if ms else None,
        }  # fmt: skip

    def close(self) -> None:
        self.stop.set()


def jpeg_for_upload(image, limit: int = 380_000) -> bytes | None:
    """A still picture small enough to send: at most 960 wide, quality stepped down until it fits."""
    h, w = image.shape[:2]
    if w > 960:
        image = cv2.resize(image, (960, round(h * 960 / w)))
    for quality in (75, 60, 45, 30):
        ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok and len(buf) <= limit:
            return buf.tobytes()
    return None


class Worker:
    def __init__(self, api: Api, detector: Detector, fixtures: Path | None = None):
        self.api, self.detector, self.fixtures = api, detector, fixtures
        self.cameras: dict[str, Camera] = {}
        self.outbox: deque = deque(maxlen=500)  # reports wait here if the API is briefly unreachable
        self.poll_every, self.beat_every = 15.0, 10.0
        self.polled = self.beaten = 0.0

    def sync(self) -> None:
        cfg = self.api.config()
        self.poll_every, self.beat_every = cfg.get("poll_seconds", 15), cfg.get("heartbeat_seconds", 10)
        wanted = {c["id"]: c for c in cfg["cameras"]}
        for cid in list(self.cameras):
            cam = self.cameras[cid]
            new = wanted.get(cid)
            if new is None or (new["stream_url"], new["source_kind"], new["network"]) != cam.signature:
                cam.close()
                del self.cameras[cid]
        for cid, c in wanted.items():
            if cid in self.cameras:
                self.cameras[cid].apply(c)
            else:
                self.cameras[cid] = Camera(c, self.fixtures, picture=self.api.picture)

    def queue(self, cam: Camera, ob: Observation) -> None:
        if ob.kind not in cam.modules:
            return
        ev = {
            "idempotency_key": uuid.uuid4().hex, "camera_id": cam.id, "table_id": ob.table_id, "kind": ob.kind,
            "confidence": ob.confidence, "observed_at": datetime.fromtimestamp(ob.at, UTC).isoformat(),
            "mapping_version": cam.mapping_version, "model": self.detector.name[:60],
        }  # fmt: skip
        if ob.kind == "occupancy":
            ev |= {"state": ob.state, "guest_count": ob.guest_count}
        self.outbox.append(ev)

    def flush(self) -> None:
        while self.outbox:
            batch = [self.outbox[i] for i in range(min(50, len(self.outbox)))]
            self.api.post("/vision/observations", {"events": batch})  # safe to repeat: each report carries its own key
            for _ in batch:
                self.outbox.popleft()

    def step(self) -> bool:
        """One pass over all cameras. Returns whether anything was analysed (so the caller can rest when idle)."""
        now, worked = time.time(), False
        if now - self.polled >= self.poll_every:
            self.polled = now
            try:
                self.sync()
            except httpx.HTTPError as e:
                log.warning("couldn't fetch settings: %s", e)
        # Round robin, newest frame only: a slow model makes every camera a little slower, never one camera late.
        for cam in list(self.cameras.values()):
            f = cam.take(now)
            if f is None:
                continue
            worked = True
            cam.stage["s0_frames"] += 1
            occupied = {
                t
                for t, st in cam.pipeline.tables.items()
                if st.state == "occupied" or any(tr.zone == t for tr in cam.pipeline.tracker.tracks)
            }
            if not cam.s0.decide(f.image, f.t, occupied).run:
                continue  # S0: nothing at the tables changed and nobody is there; the model can rest
            started = time.perf_counter()
            if isinstance(self.detector, LadderDetector):
                people = self.detector.detect(cam.url, f, zones=cam.pipeline.zones, want_hands="raised_hand" in cam.modules)
            else:
                people = self.detector.detect(cam.url, f)
            cam.stage["s1_runs"] += 1
            cam.stage["s1_ms"].append((time.perf_counter() - started) * 1000)
            for ob in cam.pipeline.update(people, f.t):  # S2: the table rules
                self.queue(cam, ob)
            if cam.want_snapshot:
                data = jpeg_for_upload(f.image)
                if data:
                    try:
                        self.api.post(f"/vision/cameras/{cam.id}/snapshot", {"jpeg_b64": base64.b64encode(data).decode()})
                        cam.want_snapshot = False
                    except httpx.HTTPError as e:
                        log.warning("couldn't send picture: %s", e)
        try:
            if now - self.beaten >= self.beat_every:
                self.beaten = now
                self.api.post("/vision/heartbeat", {"version": __version__, "cameras": [c.beat(now) for c in self.cameras.values()]})
            self.flush()
        except httpx.HTTPError as e:
            log.warning("couldn't report: %s (will retry; %d waiting)", e, len(self.outbox))
        return worked

    def run(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        log.info("worker %s started with detector %s", __version__, self.detector.name)
        try:
            while not stop.is_set():
                if not self.step():
                    stop.wait(0.05)
        finally:
            for cam in self.cameras.values():
                cam.close()


class CloudWorker:
    """DineCaptain's own cloud worker: one program, one platform key, every restaurant's cloud-readable cameras.

    It asks the API which branches have such cameras and keeps an ordinary Worker for each (signed in with the platform
    key plus that branch's ids), all sharing one set of models. Branches take turns, newest picture only, so a busy
    restaurant makes everyone a little slower and nobody late.
    """

    def __init__(self, base: str, token: str, detector: Detector, transport: httpx.BaseTransport | None = None):
        self.base, self.token, self.detector, self.transport = base, token, detector, transport
        self.api = Api(base, token, transport)
        self.workers: dict[tuple[str, str], Worker] = {}
        self.poll_every, self.polled = 30.0, 0.0

    def sync(self) -> None:
        r = self.api.get("/vision/cloud/outlets")
        self.poll_every = r.get("poll_seconds", 30)
        wanted = {(o["tenant_id"], o["outlet_id"]) for o in r["outlets"]}
        for key in list(self.workers):
            if key not in wanted:
                for cam in self.workers.pop(key).cameras.values():
                    cam.close()
        for key in wanted - set(self.workers):
            api = Api(self.base, self.token, self.transport, headers={"x-dc-tenant": key[0], "x-dc-outlet": key[1]})
            self.workers[key] = Worker(api, self.detector)
        log.info("cloud worker: serving %d branches", len(self.workers))

    def step(self) -> bool:
        now = time.time()
        if now - self.polled >= self.poll_every:
            self.polled = now
            try:
                self.sync()
            except httpx.HTTPError as e:
                log.warning("couldn't fetch the list of branches: %s", e)
        worked = False
        for w in list(self.workers.values()):
            worked = w.step() or worked
        return worked

    def run(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        log.info("cloud worker %s started with detector %s", __version__, self.detector.name)
        try:
            while not stop.is_set():
                if not self.step():
                    stop.wait(0.05)
        finally:
            for w in self.workers.values():
                for cam in w.cameras.values():
                    cam.close()
