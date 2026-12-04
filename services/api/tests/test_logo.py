"""Restaurant logo: managers upload a small PNG/JPEG/WebP; it is served publicly with its exact type and shown to guests,
on QR cards and on bills."""

import base64

from .test_live import restaurant, scan
from .test_setup import join

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


async def test_logo_upload_serve_and_remove(client, new_client):
    r = await restaurant(client)
    t = (await client.get("/api/v1/tenant")).json()
    assert t["branding"]["logo_url"] is None
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.put("/api/v1/tenant/branding/logo", json={"type": "image/png", "data": b64(PNG)})).status_code == 403

    # A file that isn't what it claims, or too big, is refused.
    bad = await client.put("/api/v1/tenant/branding/logo", json={"type": "image/png", "data": b64(b"<svg onload=alert(1)>" * 4)})
    assert bad.status_code == 422 and "logo" in bad.json()["error"]["fields"]
    big = await client.put("/api/v1/tenant/branding/logo", json={"type": "image/png", "data": b64(PNG + b"\x00" * 300_000)})
    assert big.status_code == 422

    t = (await client.put("/api/v1/tenant/branding/logo", json={"type": "image/png", "data": b64(PNG)})).json()
    url = t["branding"]["logo_url"]
    assert url.startswith(f"/api/v1/public/logo/{t['id']}?v=")
    anon = new_client()
    got = await anon.get(url)
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff" and "immutable" in got.headers["cache-control"]

    # Guests, the QR kit and bills see it.
    g = await scan(new_client, r["qr"][0])
    assert (await g.get("/api/v1/guest/state")).json()["restaurant"]["logo_url"] == url
    assert (await client.get("/api/v1/qr-kit")).json()["restaurant"]["logo_url"] == url

    assert (await client.delete("/api/v1/tenant/branding/logo")).json()["branding"]["logo_url"] is None
    assert (await anon.get(url)).status_code == 404
