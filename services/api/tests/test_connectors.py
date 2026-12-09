"""One-click site connector: download with the code in its name, it reports what it found, the owner reads a recorder
with one login and adds cameras; the login ends up only inside the cameras' sealed addresses."""

import io
import json
import zipfile

from app.config import get_settings
from app.routers import connectors

from .test_live import restaurant
from .test_setup import join

FOUND = {
    "networks": ["192.168.1.0/24"],
    "checked_every_address": False,
    "at": 1700000000.0,
    "devices": [
        {"host": "192.168.1.64", "vendor": "hikvision", "model": "DS-7616NI-Q1", "http_port": 80, "recorder": True, "found_by": "hikvision",
         "rtsp_open": True, "something_new": "ignored"},
        {"host": "192.168.1.221", "vendor": "dahua", "model": "DH-IPC-HDW1230T1", "recorder": False, "onvif_path": "/onvif/device_service"},
    ],
}  # fmt: skip
READ = {
    "model": "DS-7616NI-Q1",
    "name": "Head office",
    "rtsp_open": True,
    "cameras": [
        {"number": 1, "name": "Entrance", "online": True, "stream": "rtsp://192.168.1.64:554/Streaming/Channels/102"},
        {"number": 2, "name": "Hall", "online": False, "stream": "rtsp://192.168.1.64:554/Streaming/Channels/202"},
        {"number": 3, "name": "Sneaky", "stream": "rtsp://10.0.0.9:554/elsewhere"},  # not the device asked: dropped
        {"number": 4, "name": "Has login", "stream": "rtsp://a:b@192.168.1.64:554/x"},  # carries a login: dropped
    ],
}


async def paired_connector(client, new_client, name="Back office"):
    made = (await client.post("/api/v1/vision/connectors", json={"name": name})).json()
    anon = new_client()
    r = (await anon.post("/api/v1/connector/pair", json={"code": made["code"]})).json()
    anon.headers["authorization"] = f"Bearer {r['token']}"
    return made, anon


def view(listed, cid):
    return next(x for x in listed["connectors"] if x["id"] == cid)


async def test_found_devices_read_and_add_cameras(client, new_client):
    await restaurant(client)
    made, conn = await paired_connector(client, new_client)
    cid = made["id"]
    # Being set up: the connector checks in every few seconds; it has no requests yet.
    cfg = (await conn.get("/api/v1/connector/config")).json()
    assert cfg["poll_seconds"] == 3 and cfg["jobs"] == [] and cfg["connector"] == "Back office" and cfg["restaurant"]
    # Reading before anything is found is refused.
    r = await client.post(f"/api/v1/vision/connectors/{cid}/read", json={"host": "192.168.1.64", "username": "admin", "password": "pw"})
    assert r.status_code == 422 and "host" in r.json()["error"]["fields"]

    # It reports what it found on its network; a public address is refused.
    bad = FOUND | {"devices": [{"host": "8.8.8.8", "vendor": "generic"}]}
    assert (await conn.post("/api/v1/connector/heartbeat", json={"version": "0.3.0", "found": bad})).status_code == 422
    assert (
        await conn.post("/api/v1/connector/heartbeat", json={"version": "0.3.0", "platform": "Windows AMD64", "found": FOUND})
    ).status_code == 200
    listed = (await client.get("/api/v1/cameras")).json()
    x = view(listed, cid)
    assert x["paired"] and x["online"] and x["platform"] == "Windows AMD64"
    assert [d["host"] for d in x["found"]["devices"]] == ["192.168.1.64", "192.168.1.221"]
    assert "something_new" not in x["found"]["devices"][0]

    # A waiter can't ask; the manager types the recorder's login once.
    waiter, _ = await join(client, new_client, "waiter")
    assert (
        await waiter.post(f"/api/v1/vision/connectors/{cid}/read", json={"host": "192.168.1.64", "username": "a", "password": "b"})
    ).status_code == 403
    r = (
        await client.post(
            f"/api/v1/vision/connectors/{cid}/read", json={"host": "192.168.1.64", "username": "viewer", "password": "s3cret!"}
        )
    ).json()
    job = r["job_id"]
    assert "s3cret" not in json.dumps(r, default=str)  # the login never comes back to the page
    cfg = (await conn.get("/api/v1/connector/config")).json()
    assert cfg["jobs"] == [{"id": job, "type": "read", "host": "192.168.1.64", "login": {"username": "viewer", "password": "s3cret!"}}]
    assert (await conn.get("/api/v1/connector/config")).json()["jobs"] == []  # sent once

    # The connector answers with the camera list; only streams on that device and without a login are kept.
    await conn.post("/api/v1/connector/heartbeat", json={"version": "0.3.0", "results": [{"id": job, "ok": True, "result": READ}]})
    x = view((await client.get("/api/v1/cameras")).json(), cid)
    read = x["reads"][0]
    assert read["status"] == "done" and read["can_add"] and [c["number"] for c in read["result"]["cameras"]] == [1, 2]
    assert "stream" not in read["result"]["cameras"][0] and read["result"]["cameras"][1]["online"] is False

    # Add both; the login goes into each camera's sealed address, which only the connector gets back.
    added = (await client.post(f"/api/v1/vision/connectors/{cid}/add", json={"job_id": job, "cameras": [
        {"number": 1, "name": "Entrance"}, {"number": 2, "name": "Hall"}]})).json()  # fmt: skip
    assert added["added"] == 2
    cams = [c for c in added["cameras"] if c["connector_id"] == cid]
    assert [c["stream_label"] for c in cams] == [
        "rtsp://192.168.1.64:554/Streaming/Channels/102",
        "rtsp://192.168.1.64:554/Streaming/Channels/202",
    ]
    local = {c["name"]: c["local_url"] for c in (await conn.get("/api/v1/connector/config")).json()["cameras"]}
    assert local["Entrance"] == "rtsp://viewer:s3cret%21@192.168.1.64:554/Streaming/Channels/102"
    # The copy kept for the request is wiped: adding again needs the login again.
    again = await client.post(f"/api/v1/vision/connectors/{cid}/add", json={"job_id": job, "cameras": [{"number": 1, "name": "x"}]})
    assert again.status_code == 409 and again.json()["error"]["code"] == "login_needed"


async def test_cameras_added_on_the_connectors_own_page(client, new_client):
    await restaurant(client)
    made, conn = await paired_connector(client, new_client)
    body = {"host": "192.168.1.64", "username": "viewer", "password": "pw!", "cameras": [
        {"number": 1, "name": "Gate", "stream": "rtsp://192.168.1.64:554/Streaming/Channels/102"}]}  # fmt: skip
    # Only for a device it reported, and only streams on that device without a login in them.
    assert (await conn.post("/api/v1/connector/cameras", json=body)).status_code == 422
    await conn.post("/api/v1/connector/heartbeat", json={"found": FOUND})
    bad = body | {"cameras": [{"number": 1, "name": "x", "stream": "rtsp://10.0.0.9:554/x"}]}
    assert (await conn.post("/api/v1/connector/cameras", json=bad)).status_code == 422
    assert (await conn.post("/api/v1/connector/cameras", json=body)).json() == {"added": 1}
    assert (await conn.post("/api/v1/connector/cameras", json=body)).json() == {"added": 0}  # already there
    cfg = (await conn.get("/api/v1/connector/config")).json()
    assert cfg["cameras"][0]["local_url"] == "rtsp://viewer:pw%21@192.168.1.64:554/Streaming/Channels/102"
    listed = (await client.get("/api/v1/cameras")).json()
    assert [c["name"] for c in listed["cameras"] if c["connector_id"] == made["id"]] == ["Gate"]
    assert (await new_client().post("/api/v1/connector/cameras", json=body)).status_code == 401


async def test_rejected_login_and_rescan(client, new_client):
    await restaurant(client)
    made, conn = await paired_connector(client, new_client)
    cid = made["id"]
    await conn.post("/api/v1/connector/heartbeat", json={"found": FOUND})
    job = (
        await client.post(f"/api/v1/vision/connectors/{cid}/read", json={"host": "192.168.1.64", "username": "a", "password": "wrong"})
    ).json()["job_id"]
    await conn.get("/api/v1/connector/config")
    err = "The device refused that username or password. It wasn't tried again, so it won't lock."
    await conn.post("/api/v1/connector/heartbeat", json={"results": [{"id": job, "ok": False, "error": err}]})
    read = view((await client.get("/api/v1/cameras")).json(), cid)["reads"][0]
    assert read["status"] == "failed" and read["error"] == err and not read["can_add"]
    # Search again: one request at a time.
    await client.post(f"/api/v1/vision/connectors/{cid}/scan")
    x = view((await client.post(f"/api/v1/vision/connectors/{cid}/scan")).json(), cid)
    assert x["scanning"] is True
    assert [j["type"] for j in (await conn.get("/api/v1/connector/config")).json()["jobs"]] == ["scan"]
    # Another restaurant can't see or ask this connector.
    other = new_client()
    await restaurant(other)
    assert (await other.post(f"/api/v1/vision/connectors/{cid}/scan")).status_code == 404
    # Too many tries in ten minutes is refused, so a recorder's lockout isn't triggered from here.
    for _ in range(connectors.READS_PER_10_MIN - 1):
        await client.post(f"/api/v1/vision/connectors/{cid}/read", json={"host": "192.168.1.64", "username": "a", "password": "b"})
    r = await client.post(f"/api/v1/vision/connectors/{cid}/read", json={"host": "192.168.1.64", "username": "a", "password": "b"})
    assert r.status_code == 429


async def test_download_carries_the_pairing_code(client, new_client, tmp_path, monkeypatch):
    await restaurant(client)
    made = (await client.post("/api/v1/vision/connectors", json={"name": "Counter PC"})).json()
    cid = made["id"]
    monkeypatch.setattr(get_settings(), "connector_downloads_dir", str(tmp_path))
    assert view((await client.get("/api/v1/cameras")).json(), cid)["downloads"] == {"version": None, "platforms": []}
    assert (await client.get(f"/api/v1/vision/connectors/{cid}/download/windows")).json()["error"]["code"] == "not_published"

    (tmp_path / "DineCaptainConnector-windows-x64.exe").write_bytes(b"MZ windows program")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("DineCaptain Connector.app/Contents/MacOS/DineCaptainConnector", b"mach-o")
        z.writestr("DineCaptain Connector.app/Contents/Info.plist", b"<plist/>")
    (tmp_path / "DineCaptainConnector-mac-arm64.zip").write_bytes(buf.getvalue())
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "0.3.0", "files": {
        "windows": {"file": "DineCaptainConnector-windows-x64.exe", "size": 18},
        "mac-arm64": {"file": "DineCaptainConnector-mac-arm64.zip", "size": len(buf.getvalue())}}}))  # fmt: skip
    d = view((await client.get("/api/v1/cameras")).json(), cid)["downloads"]
    assert d["version"] == "0.3.0" and [(p["id"], p["label"]) for p in d["platforms"]] == [
        ("windows", "Windows"),
        ("mac-arm64", "Mac (Apple chip)"),
    ]

    r = await client.get(f"/api/v1/vision/connectors/{cid}/download/windows")
    assert r.status_code == 200 and r.content == b"MZ windows program"
    assert r.headers["content-disposition"] == f'attachment; filename="DineCaptain-Connector-{made["code"]}.exe"'  # same code as shown
    r = await client.get(f"/api/v1/vision/connectors/{cid}/download/mac-arm64")
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names == [
        f"DineCaptain Connector {made['code']}.app/Contents/MacOS/DineCaptainConnector",
        f"DineCaptain Connector {made['code']}.app/Contents/Info.plist",
    ]
    assert (await client.get(f"/api/v1/vision/connectors/{cid}/download/plan9")).status_code == 404
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get(f"/api/v1/vision/connectors/{cid}/download/windows")).status_code == 403
    # The code from the download pairs it; then it's used up.
    anon = new_client()
    assert (await anon.post("/api/v1/connector/pair", json={"code": made["code"]})).status_code == 200
    assert (await anon.post("/api/v1/connector/pair", json={"code": made["code"]})).status_code == 404
