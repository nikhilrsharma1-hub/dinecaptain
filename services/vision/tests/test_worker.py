"""The worker end to end against a stand-in API: a drawn test clip in, structured reports out."""

import base64
import json
import time

import httpx
import pytest

from dcvision.detectors import ReplayDetector
from dcvision.sources import SourceError, check_address
from dcvision.synth import demo_scene, render
from dcvision.worker import Api, Worker


class FakeApi:
    """Records what the worker sends. Can be switched off to imitate an outage."""

    def __init__(self, zones: dict):
        self.down = False
        self.beats, self.events, self.snapshots = [], [], []
        self.camera = {
            "id": "cam-1", "name": "Main hall", "source_kind": "fixture", "network": "onsite", "stream_url": "fixture:demo",
            "modules": ["occupancy", "raised_hand"], "mapping_version": 3, "want_snapshot": True,
            "zones": [{"table_id": t, "label": t, "polygon": p} for t, p in zones.items()],
        }  # fmt: skip

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer dcv_test"
        if self.down:
            raise httpx.ConnectError("down")
        path = request.url.path.removeprefix("/api/v1")
        if path == "/vision/config":
            return httpx.Response(200, json={"cameras": [self.camera], "poll_seconds": 2, "heartbeat_seconds": 1})
        body = json.loads(request.content)
        if path == "/vision/heartbeat":
            self.beats.append(body)
        elif path == "/vision/observations":
            self.events += body["events"]
        elif path == "/vision/cameras/cam-1/snapshot":
            self.snapshots.append(base64.b64decode(body["jpeg_b64"]))
            self.camera["want_snapshot"] = False
        else:
            return httpx.Response(404)
        return httpx.Response(200, json={"ok": True, "results": []})


def run_for(worker: Worker, seconds: float, until=None) -> None:
    end = time.time() + seconds
    while time.time() < end and not (until and until()):
        if not worker.step():
            time.sleep(0.02)


def test_clip_to_reports(tmp_path):
    render(demo_scene(), tmp_path, "demo")
    zones = json.loads((tmp_path / "demo.zones.json").read_text())
    api = FakeApi(zones)
    worker = Worker(Api("http://api.test", "dcv_test", httpx.MockTransport(api)), ReplayDetector(tmp_path), tmp_path)
    try:
        run_for(worker, 25, until=lambda: any(e["kind"] == "raised_hand" for e in api.events))
        hands = [e for e in api.events if e["kind"] == "raised_hand"]
        assert len(hands) == 1 and hands[0]["table_id"] == "T01" and hands[0]["confidence"] >= 0.6
        assert hands[0]["mapping_version"] == 3 and hands[0]["model"] == "replay" and len(hands[0]["idempotency_key"]) == 32
        # People settle one after another, so the count climbs to its final value over a few seconds.
        run_for(
            worker, 10, until=lambda: any(e["kind"] == "occupancy" and e["table_id"] == "T01" and e["guest_count"] == 3 for e in api.events)
        )
        occ = {e["table_id"]: e for e in api.events if e["kind"] == "occupancy"}
        assert occ["T01"]["state"] == "occupied" and occ["T01"]["guest_count"] == 3
        assert occ["T05"]["state"] == "occupied" and occ["T05"]["guest_count"] == 2
        assert "T02" not in occ  # empty tables are only called vacant after 20 s of watching
        assert not any(e["state"] == "occupied" for t, e in occ.items() if t not in ("T01", "T05"))  # the passer-by seated nobody

        beat = api.beats[-1]["cameras"][0]
        assert beat["health"] == "ok" and beat["width"] == 960 and beat["height"] == 540 and 8 <= beat["fps"] <= 12
        assert len(api.snapshots) == 1 and api.snapshots[0].startswith(b"\xff\xd8\xff") and len(api.snapshots[0]) < 400_000

        # The API goes away: reports wait and are delivered when it returns, each exactly once.
        sent = len(api.events)
        api.down = True
        run_for(worker, 12, until=lambda: len(worker.outbox) > 0)
        assert len(worker.outbox) > 0 and len(api.events) == sent
        api.down = False
        run_for(worker, 2, until=lambda: not worker.outbox)
        assert not worker.outbox and len(api.events) > sent
        keys = [e["idempotency_key"] for e in api.events]
        assert len(keys) == len(set(keys))

        # A manager switches the raised-hand module off and moves the areas: the worker follows.
        api.camera |= {"modules": ["occupancy"], "mapping_version": 4}
        run_for(worker, 4, until=lambda: worker.cameras["cam-1"].mapping_version == 4)
        assert worker.cameras["cam-1"].mapping_version == 4 and worker.cameras["cam-1"].modules == {"occupancy"}
    finally:
        for cam in worker.cameras.values():
            cam.close()


def test_missing_clip_is_reported_not_fatal(tmp_path):
    api = FakeApi({})
    api.camera["want_snapshot"] = False
    worker = Worker(Api("http://api.test", "dcv_test", httpx.MockTransport(api)), ReplayDetector(tmp_path), tmp_path)
    try:
        run_for(worker, 3, until=lambda: len(api.beats) >= 2)
        beat = api.beats[-1]["cameras"][0]
        assert beat["health"] == "unreachable" and "No test clip called demo.avi" in beat["detail"]
        assert api.events == []  # no picture never means "empty"
    finally:
        for cam in worker.cameras.values():
            cam.close()


@pytest.mark.parametrize(
    ("url", "network"),
    [
        ("http://example.com/video", "internet"),
        ("rtsp://127.0.0.1/stream", "onsite"),
        ("rtsp://localhost/stream", "onsite"),
        ("rtsp://169.254.169.254/x", "onsite"),
        ("rtsp://192.168.1.20/stream", "internet"),
        ("rtsp://10.1.2.3/stream", "internet"),
    ],
)
def test_addresses_are_checked_again_before_connecting(url, network):
    with pytest.raises(SourceError):
        check_address(url, network)


def test_private_addresses_are_fine_on_site():
    check_address("rtsp://192.168.1.20:554/stream", "onsite")


def test_cloud_worker_takes_turns_between_branches_and_drops_ones_that_leave():
    """One program, one platform key: it works for each listed branch with that branch's ids on every request."""
    from dcvision.worker import CloudWorker

    seen, listed = [], [{"tenant_id": "t1", "outlet_id": "o1"}, {"tenant_id": "t2", "outlet_id": "o2"}]

    def api(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer dcp_test"
        path = request.url.path.removeprefix("/api/v1")
        if path == "/vision/cloud/outlets":
            assert "x-dc-tenant" not in request.headers
            return httpx.Response(200, json={"outlets": listed, "poll_seconds": 0})
        seen.append((request.headers["x-dc-tenant"], request.headers["x-dc-outlet"], path))
        if path == "/vision/config":
            return httpx.Response(200, json={"cameras": [], "poll_seconds": 0, "heartbeat_seconds": 0})
        return httpx.Response(200, json={"ok": True})

    cloud = CloudWorker("http://api", "dcp_test", ReplayDetector(None), transport=httpx.MockTransport(api))
    cloud.step()
    assert {
        ("t1", "o1", "/vision/config"),
        ("t2", "o2", "/vision/config"),
        ("t1", "o1", "/vision/heartbeat"),
        ("t2", "o2", "/vision/heartbeat"),
    } <= set(seen)
    listed.pop()  # the second restaurant removed its cameras
    seen.clear()
    cloud.step()
    assert set(cloud.workers) == {("t1", "o1")} and all(s[0] == "t1" for s in seen)
