"""Cameras in the cloud: site connectors relay private cameras outbound; every publish and view goes through a
short-lived signed token checked by the API; the cloud worker reads relayed streams; managers watch live."""

from app.config import get_settings
from app.routers import media

from .test_cameras import add_camera, worker
from .test_live import restaurant
from .test_setup import join


def test_tokens_are_bound_to_path_action_and_time():
    a, b = "c/11111111-2222-3333-4444-555555555555", "c/11111111-2222-3333-4444-555555555556"
    t = media.sign(a, "read", 60)
    assert len(t) <= 64  # ffmpeg truncates RTSP user:password beyond 127 characters
    assert media.verify(t, a, "read")
    assert not media.verify(t, b, "read") and not media.verify(t, a, "publish")
    assert not media.verify(t[:-2] + ("AA" if t[-2:] != "AA" else "BB"), a, "read")
    assert not media.verify("nonsense", a, "read") and not media.verify(t, "c/not-a-uuid", "read") and not media.verify("", a, "read")
    assert not media.verify(media.sign(a, "read", -1), a, "read")


async def test_media_server_asks_the_api_for_every_publish_and_read(client):
    path = "c/11111111-2222-3333-4444-555555555555"
    pub = media.sign(path, "publish", 60)
    ask = lambda body: client.post("/api/internal/media-auth", json=body)  # noqa: E731
    assert (await ask({"action": "publish", "path": path, "user": "connector", "password": pub})).status_code == 200
    assert (await ask({"action": "read", "path": path, "password": pub})).status_code == 401  # a publish token can't watch
    read = media.sign(path, "read", 60)
    assert (await ask({"action": "read", "path": "/" + path, "query": f"token={read}"})).status_code == 200  # HLS passes it in the query
    assert (await ask({"action": "playback", "path": path, "password": read})).status_code == 401
    assert (await ask({"action": "read", "path": path})).status_code == 401


async def test_connector_relays_only_its_cameras_and_the_worker_reads_them_from_the_cloud(client, new_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "media_rtsp_internal", "rtsp://dinecaptain-media:8554")
    monkeypatch.setattr(get_settings(), "media_publish_url", "rtsp://media.example.com:8322")
    await restaurant(client)
    manager, _ = await join(client, new_client, "manager")
    captain, _ = await join(client, new_client, "captain")
    assert (await captain.post("/api/v1/vision/connectors", json={"name": "Back office"})).status_code == 403
    made = (await manager.post("/api/v1/vision/connectors", json={"name": "Back office"})).json()
    assert "token" not in made and len(made["code"]) == 9 and made["publish_ready"] is True  # it pairs by itself with the code
    conn_id = made["id"]
    paired = (await new_client().post("/api/v1/connector/pair", json={"code": made["code"]})).json()
    assert paired["token"].startswith("dcc_") and paired["connector"] == "Back office" and paired["restaurant"]
    # A relayed camera may use a private address (it is read inside the restaurant), and needs a live connector.
    bad = await client.post(
        "/api/v1/cameras", json={"name": "Patio", "source_kind": "connector", "stream_url": "rtsp://192.168.1.64:554/s1"}
    )
    assert bad.status_code == 422 and "connector_id" in bad.json()["error"]["fields"]
    cam = await add_camera(
        client, name="Patio", source_kind="connector", connector_id=conn_id, stream_url="rtsp://admin:pw@192.168.1.64:554/s1"
    )
    await add_camera(client, name="Hall", stream_url="rtsp://192.168.1.70:554/live")
    assert cam["stream_label"] == "rtsp://192.168.1.64:554/s1"  # the password never comes back

    connector = new_client()
    connector.headers["authorization"] = f"Bearer {paired['token']}"
    cfg = (await connector.get("/api/v1/connector/config")).json()
    assert [c["name"] for c in cfg["cameras"]] == ["Patio"]  # only its own cameras
    c0 = cfg["cameras"][0]
    assert c0["local_url"] == "rtsp://admin:pw@192.168.1.64:554/s1" and c0["publish_url"] == f"rtsp://media.example.com:8322/c/{cam['id']}"
    assert media.verify(c0["publish_token"], f"c/{cam['id']}", "publish")
    assert (
        await connector.post("/api/v1/connector/heartbeat", json={"version": "0.1.0", "cameras": [{"id": cam["id"], "status": "relaying"}]})
    ).status_code == 200
    listed = (await client.get("/api/v1/cameras")).json()
    assert next(c for c in listed["cameras"] if c["id"] == cam["id"])["relay_status"] == "Relaying to the cloud"
    assert listed["connectors"][0]["online"] is True and listed["media"] == {"live": True, "publish_ready": True}

    # The cloud worker reads the relayed camera from the media server with a read token; never the local address.
    w, _ = await worker(client, new_client)
    wcfg = (await w.get("/api/v1/vision/config")).json()
    relayed = next(c for c in wcfg["cameras"] if c["id"] == cam["id"])
    assert relayed["source_kind"] == "rtsp" and relayed["network"] == "onsite"
    assert relayed["stream_url"].startswith("rtsp://worker:") and relayed["stream_url"].endswith(f"@dinecaptain-media:8554/c/{cam['id']}")
    read_token = relayed["stream_url"].split("worker:", 1)[1].split("@", 1)[0]
    assert media.verify(read_token, f"c/{cam['id']}", "read") and "192.168.1.64" not in relayed["stream_url"]

    # The worker's ladder figures are kept per camera.
    beat = {
        "version": "0.2.0",
        "cameras": [{"id": cam["id"], "health": "ok", "stages": {"s0_frames": 400, "s1_runs": 12, "s1_p95_ms": 91.5}}],
    }
    assert (await w.post("/api/v1/vision/heartbeat", json=beat)).status_code == 200
    stages = next(c for c in (await client.get("/api/v1/cameras")).json()["cameras"] if c["id"] == cam["id"])["stages"]
    assert stages == {"s0_frames": 400, "s1_runs": 12, "s1_p95_ms": 91.5}

    # Revoked: the connector is refused at once.
    assert (await manager.delete(f"/api/v1/vision/connectors/{conn_id}")).status_code == 200
    assert (await connector.get("/api/v1/connector/config")).status_code == 401


async def test_live_view_links(client, new_client, monkeypatch):
    await restaurant(client)
    made = (await client.post("/api/v1/vision/connectors", json={"name": "Office"})).json()
    cam = await add_camera(client, name="Patio", source_kind="connector", connector_id=made["id"], stream_url="rtsp://192.168.1.64/s1")
    direct = await add_camera(client, name="Hall", stream_url="rtsp://192.168.1.70:554/live")
    assert (await client.get(f"/api/v1/cameras/{cam['id']}/live")).json()["error"]["code"] == "media_off"
    monkeypatch.setattr(get_settings(), "media_rtsp_internal", "rtsp://dinecaptain-media:8554")
    assert (await client.get(f"/api/v1/cameras/{cam['id']}/live")).json()["error"]["code"] == "media_off"  # connectors can't publish yet
    monkeypatch.setattr(get_settings(), "media_publish_url", "rtsp://media.example.com:8322")
    live = (await client.get(f"/api/v1/cameras/{cam['id']}/live")).json()
    assert live["hls_path"].startswith(f"/media/c/{cam['id']}/index.m3u8?token=") and live["expires_in"] == 600
    assert media.verify(live["hls_path"].split("token=")[1], f"c/{cam['id']}", "read")
    assert (await client.get(f"/api/v1/cameras/{direct['id']}/live")).json()["error"]["code"] == "not_relayed"
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get(f"/api/v1/cameras/{cam['id']}/live")).status_code == 403
    # Another restaurant can't get a link to this camera.
    other = new_client()
    await restaurant(other)
    assert (await other.get(f"/api/v1/cameras/{cam['id']}/live")).status_code == 404


async def test_pair_by_code_and_send_pictures(client, new_client):
    await restaurant(client)
    made = (await client.post("/api/v1/vision/connectors", json={"name": "Counter PC"})).json()
    code = (await client.post(f"/api/v1/vision/connectors/{made['id']}/pair-code")).json()["code"]
    assert len(code) == 9 and code[4] == "-"
    anon = new_client()
    assert (await anon.post("/api/v1/connector/pair", json={"code": "ZZZZ-ZZZZ"})).status_code == 404
    token = (await anon.post("/api/v1/connector/pair", json={"code": code.lower().replace("-", " ")})).json()["token"]
    assert token.startswith("dcc_")
    assert (await anon.post("/api/v1/connector/pair", json={"code": code})).status_code == 404  # works once
    cam = await add_camera(client, name="Patio", source_kind="connector", connector_id=made["id"], stream_url="rtsp://192.168.1.64/s1")

    conn = new_client()
    conn.headers["authorization"] = f"Bearer {token}"
    # A minimal JPEG: start marker, a frame header saying 640x360, end marker (the API reads the size, it doesn't decode).
    pic = b"\xff\xd8" + b"\xff\xc0\x00\x11\x08\x01\x68\x02\x80\x03" + b"\x00" * 9 + b"\xff\xd9"
    assert (
        await conn.post(f"/api/v1/connector/frames/{cam['id']}", content=b"not a jpeg", headers={"content-type": "image/jpeg"})
    ).status_code == 422
    assert (
        await conn.post(f"/api/v1/connector/frames/{cam['id']}", content=pic, headers={"content-type": "text/plain"})
    ).status_code == 415
    assert (
        await conn.post(f"/api/v1/connector/frames/{cam['id']}", content=pic, headers={"content-type": "image/jpeg"})
    ).status_code == 204

    # Without the media server, the cloud worker reads the pictures; a lead sees the near-live picture.
    w, _ = await worker(client, new_client)
    cfg = next(c for c in (await w.get("/api/v1/vision/config")).json()["cameras"] if c["id"] == cam["id"])
    assert cfg["source_kind"] == "picture" and cfg["stream_url"] == f"/vision/frames/{cam['id']}"
    got = await w.get("/api/v1" + cfg["stream_url"])  # the worker adds its /api/v1 base
    assert got.status_code == 200 and got.content == pic and got.headers["x-captured-at"]
    assert (await client.get(f"/api/v1/cameras/{cam['id']}/frame")).content == pic
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get(f"/api/v1/cameras/{cam['id']}/frame")).status_code == 403
    # Another connector can't post pictures for this camera.
    other = (await client.post("/api/v1/vision/connectors", json={"name": "Other"})).json()
    o = new_client()
    o.headers["authorization"] = (
        f"Bearer {(await new_client().post('/api/v1/connector/pair', json={'code': other['code']})).json()['token']}"
    )
    assert (await o.post(f"/api/v1/connector/frames/{cam['id']}", content=pic, headers={"content-type": "image/jpeg"})).status_code == 404
