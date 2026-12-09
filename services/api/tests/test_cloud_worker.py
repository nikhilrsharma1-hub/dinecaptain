"""DineCaptain's own cloud AI worker: one platform key, every restaurant's relayed cameras, no restaurant tokens."""

from app.config import get_settings

from .test_cameras import add_camera, worker
from .test_connectors import paired_connector
from .test_live import restaurant

KEY = "dcp_test-platform-key"
PIC = b"\xff\xd8" + b"\xff\xc0\x00\x11\x08\x01\x68\x02\x80\x03" + b"\x00" * 9 + b"\xff\xd9"


async def test_cloud_worker_serves_every_restaurant_with_relayed_cameras(client, new_client, monkeypatch):
    cloud = new_client()
    cloud.headers["authorization"] = f"Bearer {KEY}"
    # Switched off until the server has a key: nothing answers, even to the right-looking key.
    assert (await cloud.get("/api/v1/vision/cloud/outlets")).status_code == 401
    monkeypatch.setattr(get_settings(), "cloud_worker_token", KEY)
    assert (await new_client().get("/api/v1/vision/cloud/outlets", headers={"authorization": "Bearer dcp_wrong"})).status_code == 401

    # Two restaurants; each has a camera through a site connector, and the first also one only reachable on site.
    await restaurant(client)
    made, conn = await paired_connector(client, new_client)
    cam = await add_camera(client, name="Patio", source_kind="connector", connector_id=made["id"], stream_url="rtsp://a:b@192.168.1.64/s1")
    await add_camera(client, name="Back door", stream_url="rtsp://192.168.1.70:554/live")
    other = new_client()
    await restaurant(other)
    made2, _ = await paired_connector(other, new_client)
    cam2 = await add_camera(other, name="Hall", source_kind="connector", connector_id=made2["id"], stream_url="rtsp://192.168.1.9/s1")
    assert (await client.get("/api/v1/cameras")).json()["cloud_ai"] is True

    outlets = (await cloud.get("/api/v1/vision/cloud/outlets")).json()["outlets"]
    assert len(outlets) == 2
    mine = {"x-dc-tenant": outlets[0]["tenant_id"], "x-dc-outlet": outlets[0]["outlet_id"]}
    theirs = {"x-dc-tenant": outlets[1]["tenant_id"], "x-dc-outlet": outlets[1]["outlet_id"]}
    cfgs = [(await cloud.get("/api/v1/vision/config", headers=h)).json()["cameras"] for h in (mine, theirs)]
    # Only cameras the cloud can read (not the one on the restaurant's own network), and each restaurant's own.
    assert sorted(c["name"] for cfg in cfgs for c in cfg) == ["Hall", "Patio"] and all(
        c["source_kind"] == "picture" for cfg in cfgs for c in cfg
    )
    patio = mine if cfgs[0][0]["name"] == "Patio" else theirs
    hall = theirs if patio is mine else mine

    # It reads a restaurant's pictures only while working for that restaurant.
    await conn.post(f"/api/v1/connector/frames/{cam['id']}", content=PIC, headers={"content-type": "image/jpeg"})
    assert (await cloud.get(f"/api/v1/vision/frames/{cam['id']}", headers=patio)).status_code == 200
    assert (await cloud.get(f"/api/v1/vision/frames/{cam['id']}", headers=hall)).status_code == 404
    assert (
        await cloud.get("/api/v1/vision/config", headers={"x-dc-tenant": patio["x-dc-tenant"], "x-dc-outlet": hall["x-dc-outlet"]})
    ).status_code == 404
    assert (await cloud.get("/api/v1/vision/config")).status_code == 400  # must say who it is working for

    # Its heartbeat shows on that restaurant's page as DineCaptain's cloud worker, which a manager can't revoke.
    beat = {"version": "0.2.0", "cameras": [{"id": cam["id"], "health": "ok"}]}
    assert (await cloud.post("/api/v1/vision/heartbeat", json=beat, headers=patio)).status_code == 200
    page = (await client.get("/api/v1/cameras")).json()
    w = page["workers"]
    assert [(x["name"], x["cloud"], x["online"]) for x in w] == [("DineCaptain cloud", True, True)]
    assert next(c for c in page["cameras"] if c["id"] == cam["id"])["status"] == "ok"
    assert (await client.delete(f"/api/v1/vision/workers/{w[0]['id']}")).status_code == 404
    assert (await other.get("/api/v1/cameras")).json()["workers"] == [] or all(
        x["id"] != w[0]["id"] for x in (await other.get("/api/v1/cameras")).json()["workers"]
    )
    assert cam2["id"] not in [c["id"] for c in page["cameras"]]

    # A restaurant running a worker of its own is left to it.
    own, _ = await worker(client, new_client)
    await own.post("/api/v1/vision/heartbeat", json={"version": "0.2.0", "cameras": []})
    left = (await cloud.get("/api/v1/vision/cloud/outlets")).json()["outlets"]
    assert [o["outlet_id"] for o in left] == [hall["x-dc-outlet"]]
