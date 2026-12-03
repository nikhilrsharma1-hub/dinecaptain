"""Phase 5: camera registry, stream address safety, worker sign-in, and what camera reports are allowed to do."""

import base64
import uuid
from datetime import UTC, datetime, timedelta

from .conftest import admin_sql, signup
from .test_live import restaurant, scan, tikka_order
from .test_setup import join

RTSP = "rtsp://viewer:s3cret-pass@192.168.1.50:554/Streaming/Channels/102?token=abc"
JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 200).decode()
SQUARE = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.5], [0.1, 0.5]]


def key() -> str:
    return uuid.uuid4().hex


def ago(seconds: float = 0) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()


async def add_camera(c, **over) -> dict:
    r = await c.post("/api/v1/cameras", json={"name": "Main hall", "stream_url": RTSP} | over)
    assert r.status_code == 201, r.text
    return r.json()["cameras"][-1]


async def worker(c, new_client):
    """A signed-in vision worker: (client with its token, token)."""
    r = await c.post("/api/v1/vision/workers", json={"name": "Back office PC"})
    assert r.status_code == 201, r.text
    w = new_client()
    w.headers["authorization"] = f"Bearer {r.json()['token']}"
    return w, r.json()["token"]


async def live_camera(c, new_client, r: dict) -> dict:
    """A camera covering both tables, areas confirmed, worker reporting healthy."""
    cam = await add_camera(c)
    w, _ = await worker(c, new_client)
    zones = [{"table_id": r["tables"][0], "polygon": SQUARE}, {"table_id": r["tables"][1], "polygon": [[x + 0.5, y] for x, y in SQUARE]}]
    cam = (await c.put(f"/api/v1/cameras/{cam['id']}/zones", json={"zones": zones})).json()["cameras"][0]
    assert (await w.post(f"/api/v1/vision/cameras/{cam['id']}/snapshot", json={"jpeg_b64": JPEG})).status_code == 200
    assert (await c.post(f"/api/v1/cameras/{cam['id']}/zones/confirm")).status_code == 200
    await beat(w, cam["id"])
    return {"id": cam["id"], "w": w, "v": cam["mapping_version"]}


async def beat(w, camera_id: str, health="ok"):
    r = await w.post(
        "/api/v1/vision/heartbeat", json={"version": "test", "cameras": [{"id": camera_id, "health": health, "last_frame_at": ago()}]}
    )
    assert r.status_code == 200, r.text


async def report(cam: dict, table: str, kind="raised_hand", confidence=0.9, at=0.0, **over) -> str:
    ev = {"idempotency_key": key(), "camera_id": cam["id"], "table_id": table, "kind": kind, "confidence": confidence,
          "observed_at": ago(at), "mapping_version": cam["v"], "model": "test"} | over  # fmt: skip
    r = await cam["w"].post("/api/v1/vision/observations", json={"events": [ev]})
    assert r.status_code == 200, r.text
    return r.json()["results"][0]["outcome"]


async def test_stream_addresses_are_checked_and_never_shown(client, new_client):
    await signup(client)
    for url, net in [
        ("http://192.168.1.50/video", "onsite"),  # not a stream protocol
        ("file:///etc/passwd", "onsite"),
        ("rtsp://127.0.0.1/stream", "onsite"),  # loopback
        ("rtsp://[::1]/stream", "onsite"),
        ("rtsp://169.254.169.254/latest/meta-data", "onsite"),  # cloud metadata
        ("rtsp://0.0.0.0/stream", "onsite"),
        ("rtsp://192.168.1.50/stream", "internet"),  # private address claimed to be public
        ("rtsp://10.0.0.8/stream", "internet"),
        ("rtsp://100.64.0.1/stream", "internet"),
        ("rtsp://[::ffff:127.0.0.1]/stream", "onsite"),  # loopback in disguise
        ("rtsp:///stream", "onsite"),
        ("fixture:../../etc/passwd", "onsite"),
    ]:
        r = await client.post("/api/v1/cameras", json={"name": "X", "stream_url": url, "network": net})
        assert r.status_code == 422 and "stream_url" in r.json()["error"]["fields"], (url, r.text)

    cam = await add_camera(client)
    assert cam["stream_label"] == "rtsp://192.168.1.50:554/Streaming/Channels/102" and cam["status"] == "waiting"
    listing = (await client.get("/api/v1/cameras")).text
    assert "s3cret-pass" not in listing and "viewer" not in listing and "token=abc" not in listing
    stored = admin_sql("select stream_enc from cameras")[0][0]
    assert "s3cret" not in stored and "192.168" not in stored  # encrypted at rest
    assert "s3cret" not in str(admin_sql("select meta from audit_log where action = 'camera.added'"))

    # Only the worker gets the full address back.
    w, _ = await worker(client, new_client)
    assert (await w.get("/api/v1/vision/config")).json()["cameras"][0]["stream_url"] == RTSP
    # Changing where a camera is reached needs the address again, so a private address can't be relabelled as public.
    r = await client.patch(f"/api/v1/cameras/{cam['id']}", json={"network": "internet"})
    assert r.status_code == 422
    # Recorded clips are for testing only.
    assert (
        await client.post("/api/v1/cameras", json={"name": "Clip", "source_kind": "fixture", "stream_url": "fixture:dinner"})
    ).status_code == 201
    assert (await client.get("/api/v1/onboarding")).json()["steps"][3]["status"] == "done"


async def test_who_may_see_and_change_cameras(client, new_client):
    r = await restaurant(client)
    cam = await add_camera(client)
    waiter, _ = await join(client, new_client, "waiter")
    captain, _ = await join(client, new_client, "captain")
    assert (await waiter.get("/api/v1/cameras")).status_code == 403
    view = await captain.get("/api/v1/cameras")
    assert view.status_code == 200 and view.json()["can_manage"] is False
    assert (await captain.post("/api/v1/cameras", json={"name": "X", "stream_url": RTSP})).status_code == 403
    assert (await captain.put(f"/api/v1/cameras/{cam['id']}/zones", json={"zones": []})).status_code == 403
    assert (await captain.post("/api/v1/vision/workers", json={"name": "X"})).status_code == 403
    assert (await waiter.get(f"/api/v1/cameras/{cam['id']}/snapshot")).status_code == 403
    assert r["tables"]


async def test_worker_tokens(client, new_client):
    await restaurant(client)
    cam = await add_camera(client)
    w, token = await worker(client, new_client)
    assert token.startswith("dcv_") and token not in (await client.get("/api/v1/cameras")).text  # shown once
    assert token not in str(admin_sql("select token_hash from vision_workers"))
    anon = new_client()
    assert (await anon.get("/api/v1/vision/config")).status_code == 401
    anon.headers["authorization"] = "Bearer dcv_not-a-real-token"
    assert (await anon.post("/api/v1/vision/heartbeat", json={})).status_code == 401
    # A staff session is not a worker, and a worker is not staff.
    assert (await client.get("/api/v1/vision/config")).status_code == 401
    assert (await w.get("/api/v1/cameras")).status_code == 401

    await beat(w, cam["id"], "degraded")
    listing = (await client.get("/api/v1/cameras")).json()
    assert listing["cameras"][0]["status"] == "degraded" and listing["workers"][0]["online"] is True
    # Pictures: only JPEG, only when asked, only for leads.
    assert (await w.get("/api/v1/vision/config")).json()["cameras"][0]["want_snapshot"] is False
    await client.post(f"/api/v1/cameras/{cam['id']}/snapshot/request")
    assert (await w.get("/api/v1/vision/config")).json()["cameras"][0]["want_snapshot"] is True
    bad = base64.b64encode(b"<svg onload=alert(1)>" + b" " * 100).decode()
    assert (await w.post(f"/api/v1/vision/cameras/{cam['id']}/snapshot", json={"jpeg_b64": bad})).status_code == 422
    assert (await w.post(f"/api/v1/vision/cameras/{cam['id']}/snapshot", json={"jpeg_b64": JPEG})).status_code == 200
    assert (await w.get("/api/v1/vision/config")).json()["cameras"][0]["want_snapshot"] is False
    pic = await client.get(f"/api/v1/cameras/{cam['id']}/snapshot")
    assert pic.headers["content-type"] == "image/jpeg" and pic.content.startswith(b"\xff\xd8\xff")

    wid = listing["workers"][0]["id"]
    assert (await client.delete(f"/api/v1/vision/workers/{wid}")).status_code == 200
    assert (await w.get("/api/v1/vision/config")).status_code == 401  # revoked at once


async def test_table_areas_must_be_confirmed_before_a_camera_can_act(client, new_client):
    r = await restaurant(client)
    cam = await add_camera(client)
    other = await add_camera(client, name="Terrace")
    w, _ = await worker(client, new_client)
    await beat(w, cam["id"])
    zone = {"table_id": r["tables"][0], "polygon": SQUARE}
    for bad in ([[0.1, 0.1], [0.2, 0.1]], [[0.1, 0.1], [1.4, 0.1], [0.4, 0.5]], [[0.1, 0.1], [0.11, 0.1], [0.1, 0.11]]):
        assert (await client.put(f"/api/v1/cameras/{cam['id']}/zones", json={"zones": [zone | {"polygon": bad}]})).status_code == 422
    body = (await client.put(f"/api/v1/cameras/{cam['id']}/zones", json={"zones": [zone]})).json()
    v = body["cameras"][0]["mapping_version"]
    assert v == 2 and body["cameras"][0]["mapping_checked_at"] is None
    # One camera per table, so guests are never counted twice.
    taken = await client.put(f"/api/v1/cameras/{other['id']}/zones", json={"zones": [zone]})
    assert taken.status_code == 409 and "already covered by Main hall" in taken.json()["error"]["message"]
    # No picture yet: nothing to check the areas against.
    assert (await client.post(f"/api/v1/cameras/{cam['id']}/zones/confirm")).status_code == 409

    c = {"id": cam["id"], "w": w, "v": v}
    assert await report(c, r["tables"][0]) == "unchecked_mapping"
    assert await report(c, r["tables"][1]) == "unknown_table"  # no area drawn for that table
    assert (await client.get("/api/v1/ops/board")).json()["tasks"] == []
    board = (await client.get("/api/v1/ops/board")).json()
    assert board["tables"][0]["vision"]["state"] == "unknown" and board["tables"][1]["vision"] is None

    await w.post(f"/api/v1/vision/cameras/{cam['id']}/snapshot", json={"jpeg_b64": JPEG})
    assert (await client.post(f"/api/v1/cameras/{cam['id']}/zones/confirm")).status_code == 200
    assert await report(c, r["tables"][0]) == "task_created"
    # Moving the areas pauses the camera again, and reports made against the old areas are ignored.
    await client.put(f"/api/v1/cameras/{cam['id']}/zones", json={"zones": [zone | {"polygon": [[x, y + 0.2] for x, y in SQUARE]}]})
    assert await report(c, r["tables"][0]) == "stale"
    assert await report(c | {"v": v + 1}, r["tables"][0]) == "unchecked_mapping"


async def test_raised_hand_becomes_one_task_for_the_right_waiter(client, new_client):
    r = await restaurant(client)
    cam = await live_camera(client, new_client, r)
    g = await scan(new_client, r["qr"][0])
    await tikka_order(g)
    t1, t2 = r["tables"]

    assert await report(cam, t1, confidence=0.4) == "low_confidence"
    assert await report(cam, t1, at=600) == "stale"  # arrived ten minutes late
    assert await report(cam, t1, at=-300) == "stale"  # clock far in the future
    assert (await client.get("/api/v1/ops/board")).json()["tasks"] == []

    ev = {"idempotency_key": key(), "camera_id": cam["id"], "table_id": t1, "kind": "raised_hand", "confidence": 0.82,
          "observed_at": ago(), "mapping_version": cam["v"]}  # fmt: skip
    first = (await cam["w"].post("/api/v1/vision/observations", json={"events": [ev]})).json()["results"][0]["outcome"]
    again = (await cam["w"].post("/api/v1/vision/observations", json={"events": [ev]})).json()["results"][0]["outcome"]
    assert (first, again) == ("task_created", "task_created")  # a retry gets the same answer and no second task
    assert await report(cam, t1) == "duplicate_request"  # still waving: the open task already covers it
    tasks = (await client.get("/api/v1/ops/board")).json()["tasks"]
    assert len(tasks) == 1
    assert tasks[0]["kind"] == "call_waiter" and tasks[0]["source"] == "camera" and round(tasks[0]["confidence"], 2) == 0.82
    assert tasks[0]["session_id"] is not None  # tied to the party at the table
    # The guest's own call for the same thing doesn't stack a second task on the camera's one... and vice versa.
    await g.post("/api/v1/guest/requests", json={"kind": "call_waiter"})
    assert await report(cam, t1) == "duplicate_request"

    # A hand at a table nobody has opened still gets a person sent over.
    assert await report(cam, t2) == "task_created"
    # Dealt with: for the next minute the same table is left alone, then it can ask again.
    for t in (await client.get("/api/v1/ops/board")).json()["tasks"]:
        await client.post(f"/api/v1/ops/tasks/{t['id']}/ack")
        await client.post(f"/api/v1/ops/tasks/{t['id']}/done")
    assert await report(cam, t2) == "duplicate_request"
    admin_sql("update tasks set done_at = now() - interval '2 minutes'")
    assert await report(cam, t2) == "task_created"

    # Switching the module off stops tasks without touching anything else.
    await client.patch(f"/api/v1/cameras/{cam['id']}", json={"modules": ["occupancy"]})
    assert await report(cam, t1) == "module_off"
    b = (await client.get("/api/v1/operator/briefing")).json()
    assert any("The camera saw what looks like a raised hand at table T02" in x["text"] and x["source"] == "Camera" for x in b["lines"])
    assert any("1 camera of 1 live, covering 2 of 2 tables" in x["text"] for x in b["lines"])


async def test_occupancy_suggests_but_never_changes_a_table(client, new_client):
    r = await restaurant(client)
    cam = await live_camera(client, new_client, r)
    t1, t2 = r["tables"]
    occ = {"kind": "occupancy", "state": "occupied", "guest_count": 3, "confidence": 0.8}

    assert await report(cam, t1, at=50, **occ) == "recorded"  # just sat down
    board = (await client.get("/api/v1/ops/board")).json()
    assert board["tables"][0]["vision"] | {"since": None} == {
        "camera": "Main hall", "state": "occupied", "guest_count": 3, "since": None, "reason": "", "looks_empty": False,
    }  # fmt: skip
    assert board["tables"][0]["session"] is None and board["tables"][0]["state"] == "free"  # the camera did not open the table
    assert await report(cam, t1, at=70, **occ) == "stale"  # an older report arriving late changes nothing
    assert await report(cam, t1, at=0, **occ) == "task_created"  # still there 50 s on, and nobody has opened the table
    assert await report(cam, t1, at=0, **occ) == "recorded"  # one greeting task, not one per report
    board = (await client.get("/api/v1/ops/board")).json()
    assert [(t["kind"], t["source"]) for t in board["tasks"]] == [("greet", "camera")]
    assert board["tables"][0]["session"] is None

    # A table staff already opened needs no greeting task.
    await client.post(f"/api/v1/ops/tables/{t2}/seat")
    assert await report(cam, t2, at=50, **occ) == "recorded"
    assert await report(cam, t2, at=0, **occ) == "recorded"

    # Empty is only a suggestion, and only once the bill is paid.
    assert await report(cam, t2, at=0, kind="occupancy", state="vacant", confidence=0.9) == "recorded"
    admin_sql("update table_observations set since = now() - interval '5 minutes' where state = 'vacant'")
    board = (await client.get("/api/v1/ops/board")).json()
    assert board["tables"][1]["vision"]["looks_empty"] is False and board["tables"][1]["session"] is not None

    # The worker goes quiet: its tables become unknown, never empty, and E-Operator says so.
    admin_sql("update cameras set last_heartbeat_at = now() - interval '4 minutes'")
    board = (await client.get("/api/v1/ops/board")).json()
    assert [t["vision"]["state"] for t in board["tables"]] == ["unknown", "unknown"]
    assert board["tables"][0]["vision"]["reason"] == "Camera offline"
    assert (await client.get("/api/v1/cameras")).json()["cameras"][0]["status"] == "offline"
    b = (await client.get("/api/v1/operator/briefing")).json()
    line = next(x for x in b["lines"] if x["source"] == "Camera health" and x["level"] == "attention")
    assert "Camera Main hall stopped reporting 4 minutes ago. Its tables (T01, T02) show as unknown, not empty." in line["text"]
    assert any("0 cameras of 1 live, covering 0 of 2 tables" in x["text"] for x in b["lines"])


async def test_paid_and_empty_is_suggested_for_closing(client, new_client):
    r = await restaurant(client)
    cam = await live_camera(client, new_client, r)
    g = await scan(new_client, r["qr"][0])
    order = await tikka_order(g, qty=1)
    for to in ("preparing", "ready"):
        await client.post(f"/api/v1/kds/tickets/{order['orders'][0]['id']}", json={"to": to})
    session = (await client.get("/api/v1/ops/board")).json()["tables"][0]["session"]["id"]
    bill = (await client.post(f"/api/v1/sessions/{session}/bill")).json()["tables"][0]["bill"]
    await client.post(
        f"/api/v1/bills/{bill['id']}/payments", json={"method": "cash", "amount_paise": bill["total_paise"], "idempotency_key": key()}
    )
    assert await report(cam, r["tables"][0], kind="occupancy", state="vacant", confidence=0.9) == "recorded"
    assert (await client.get("/api/v1/ops/board")).json()["tables"][0]["vision"]["looks_empty"] is False  # only just left
    admin_sql("update table_observations set since = now() - interval '4 minutes'")
    board = (await client.get("/api/v1/ops/board")).json()
    assert board["tables"][0]["vision"]["looks_empty"] is True
    assert board["tables"][0]["session"] is not None  # still open: a person closes it
    b = (await client.get("/api/v1/operator/briefing")).json()
    assert any(
        "Table T01 has paid and the camera has seen it empty for 4 minutes. Close it once someone has checked." in x["text"]
        for x in b["lines"]
    )


async def test_cameras_are_isolated_between_restaurants(client, new_client):
    r = await restaurant(client)
    cam = await live_camera(client, new_client, r)
    b = new_client()
    r2 = await restaurant(b)
    assert (await b.get("/api/v1/cameras")).json()["cameras"] == []
    assert (await b.get(f"/api/v1/cameras/{cam['id']}/snapshot")).status_code == 404
    assert (await b.patch(f"/api/v1/cameras/{cam['id']}", json={"enabled": False})).status_code == 404
    assert (await b.put(f"/api/v1/cameras/{cam['id']}/zones", json={"zones": []})).status_code == 404
    # A worker from the other restaurant can't report on this camera or these tables, or see its stream.
    w2, _ = await worker(b, new_client)
    assert (await w2.get("/api/v1/vision/config")).json()["cameras"] == []
    assert await report(cam | {"w": w2}, r["tables"][0]) == "unknown_table"
    await beat(w2, cam["id"], "dark")
    assert (await client.get("/api/v1/cameras")).json()["cameras"][0]["status"] == "ok"
    assert (await w2.post(f"/api/v1/vision/cameras/{cam['id']}/snapshot", json={"jpeg_b64": JPEG})).status_code == 404
    # Nor can this restaurant's worker point at the other restaurant's table.
    assert await report(cam, r2["tables"][0]) == "unknown_table"
    assert admin_sql("select count(*) from tasks where source = 'camera' and tenant_id in (%s, %s)", r["tenant"], r2["tenant"])[0][0] == 0
