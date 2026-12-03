"""Cloud media: site connectors that relay private CCTV outbound, the media server's access check, and live view.

Every publish and every view of a camera stream is decided here. The media server (MediaMTX) asks
/api/internal/media-auth for each one; the answer is yes only for a valid, unexpired token signed for that exact
stream path and action. Tokens are short-lived and stateless:
- a connector gets a publish token for each of its cameras (in its config, renewed on every poll);
- the cloud worker gets a read token for each relayed camera (in /vision/config);
- a manager watching live gets a 10-minute read token for one camera.
Stream paths are c/<camera id>; camera ids are unguessable and the token is checked against the path anyway.
Tokens are kept under 64 characters because RTSP clients (ffmpeg) truncate long passwords.
"""

import base64
import hashlib
import hmac
import time
import uuid
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import text

from .. import live, streams
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError
from ..events import emit
from ..schemas import ConnectorBeatIn, ConnectorIn
from ..security import new_token, token_hash

router = APIRouter(prefix="/api/v1", tags=["media"])
internal = APIRouter(prefix="/api/internal", tags=["internal"], include_in_schema=False)

PUBLISH_TTL = 15 * 60
READ_TTL = 10 * 60


def _key() -> bytes:
    return hashlib.sha256(("media:" + get_settings().camera_secret_key).encode()).digest()


_ACTIONS = {"publish": 1, "read": 2}
_SIG_BYTES = 16  # 128-bit HMAC: plenty for a token that lives minutes


def sign(path: str, action: str, ttl: int) -> str:
    """A compact token for one stream path (c/<camera id>), one action and an expiry.

    It must stay short: ffmpeg cuts the user:password part of an RTSP address at 127 characters, and connectors and
    the worker pass the token there. Layout: camera id (16 bytes), action (1), expiry (4), HMAC (16) -> 50 chars.
    """
    cam = uuid.UUID(path.removeprefix("c/"))
    body = cam.bytes + bytes([_ACTIONS[action]]) + max(0, int(time.time()) + ttl).to_bytes(4, "big")
    mac = hmac.new(_key(), body, hashlib.sha256).digest()[:_SIG_BYTES]
    return base64.urlsafe_b64encode(body + mac).decode().rstrip("=")


def verify(token: str, path: str, action: str) -> bool:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        want = uuid.UUID(path.removeprefix("c/"))
    except (ValueError, TypeError):
        return False
    if len(raw) != 21 + _SIG_BYTES or action not in _ACTIONS:
        return False
    body, mac = raw[:21], raw[21:]
    if not hmac.compare_digest(hmac.new(_key(), body, hashlib.sha256).digest()[:_SIG_BYTES], mac):
        return False
    return body[:16] == want.bytes and body[16] == _ACTIONS[action] and int.from_bytes(body[17:21], "big") > time.time()


def path_for(camera_id) -> str:
    return f"c/{camera_id}"


def enabled() -> bool:
    return bool(get_settings().media_rtsp_internal)


@internal.post("/media-auth")
async def media_auth(request: Request):
    """Asked by the media server for every publish and read. 200 = allow, anything else = refuse."""
    try:
        req = await request.json()
    except ValueError:
        return Response(status_code=400)
    action, path = str(req.get("action", "")), str(req.get("path", "")).strip("/")
    token = str(req.get("password") or "") or (parse_qs(str(req.get("query") or "")).get("token") or [""])[0]
    if action in ("publish", "read") and token and verify(token, path, action):
        return Response(status_code=200)
    return Response(status_code=401)


# --- Site connectors -------------------------------------------------------------------------------------------


async def connectors_payload(conn) -> list[dict]:
    rows = (
        (
            await conn.execute(
                text("select id, name, version, created_at, last_seen_at from site_connectors where revoked_at is null order by created_at")
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


@router.post("/vision/connectors", status_code=201)
async def add_connector(body: ConnectorIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    token = "dcc_" + new_token()
    async with tx(tid, p.user_id) as conn:
        outlet = (await conn.execute(text("select id from outlets where archived_at is null order by created_at limit 1"))).scalar_one()
        cid = (
            await conn.execute(
                text(
                    "insert into site_connectors (tenant_id, outlet_id, name, token_hash, created_by) values (:t, :o, :n, :h, :u) returning id"
                ),
                {"t": tid, "o": outlet, "n": body.name, "h": token_hash(token), "u": p.user_id},
            )
        ).scalar_one()
        await audit(conn, tid, p.user_id, "connector.added", str(cid), {"name": body.name})
        await emit(conn, tid, "vision", None)
        # The token is shown once; only its hash is kept.
        return await _cameras_payload(conn, p) | {"token": token, "id": cid, "publish_ready": bool(get_settings().media_publish_url)}


@router.delete("/vision/connectors/{connector_id}")
async def revoke_connector(connector_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        r = (
            await conn.execute(
                text("update site_connectors set revoked_at = now() where id = :c and revoked_at is null returning id"), {"c": connector_id}
            )
        ).first()
        if r is None:
            raise ApiError(404, "not_found", "Connector not found.")
        await audit(conn, tid, p.user_id, "connector.revoked", str(connector_id))
        await emit(conn, tid, "vision", None)
        return await _cameras_payload(conn, p)


async def _cameras_payload(conn, p: Principal) -> dict:
    from .cameras import cameras_payload  # cameras imports this module

    return await cameras_payload(conn, p)


class Connector:
    def __init__(self, id: uuid.UUID, tenant_id: uuid.UUID, outlet_id: uuid.UUID):
        self.id, self.tenant_id, self.outlet_id = id, tenant_id, outlet_id


async def current_connector(authorization: str = Header(default="")) -> Connector:
    token = authorization.removeprefix("Bearer ").strip()
    if not token.startswith("dcc_"):
        raise ApiError(401, "unauthorized", "This connector isn't signed in.")
    async with tx() as conn:
        r = (await conn.execute(text("select id, tenant_id, outlet_id from app.connector_by_token(:h)"), {"h": token_hash(token)})).first()
    if r is None:
        raise ApiError(401, "unauthorized", "This connector's token was revoked or is wrong.")
    return Connector(r.id, r.tenant_id, r.outlet_id)


@router.get("/connector/config")
async def connector_config(c: Connector = Depends(current_connector)):
    """The connector's cameras: the local address to read, and where (with a fresh token) to push each one."""
    s = get_settings()
    async with tx(c.tenant_id) as conn:
        cams = (
            (
                await conn.execute(
                    text(
                        "select id, name, stream_enc from cameras where connector_id = :c and archived_at is null and enabled order by created_at"
                    ),
                    {"c": c.id},
                )
            )
            .mappings()
            .all()
        )
    out = []
    for cam in cams:
        local = streams.unseal(cam["stream_enc"])
        if local is None:
            continue
        path = path_for(cam["id"])
        out.append({"id": cam["id"], "name": cam["name"], "local_url": local, "publish_url": f"{s.media_publish_url}/{path}" if s.media_publish_url else None,
                    "publish_user": "connector", "publish_token": sign(path, "publish", PUBLISH_TTL)})  # fmt: skip
    return {"cameras": out, "poll_seconds": 60, "publish_ready": bool(s.media_publish_url)}


@router.post("/connector/heartbeat")
async def connector_heartbeat(body: ConnectorBeatIn, c: Connector = Depends(current_connector)):
    async with tx(c.tenant_id) as conn:
        await conn.execute(
            text("update site_connectors set last_seen_at = now(), version = :v where id = :c"), {"v": body.version, "c": c.id}
        )
        for cam in body.cameras:
            detail = {"relaying": "Relaying to the cloud", "connecting": "Connecting", "failed": "Relay failed"}[cam.status]
            await conn.execute(
                text("update cameras set relay_status = :s where id = :id and connector_id = :c"),
                {"s": (f"{detail}: {cam.detail}" if cam.detail else detail)[:200], "id": cam.id, "c": c.id},
            )
        await emit(conn, c.tenant_id, "vision", None)
    return {"ok": True}


# --- For the worker and for people ------------------------------------------------------------------------------


def worker_stream(camera_id) -> str:
    """Where the cloud worker reads a relayed camera, with a read token as the password."""
    path = path_for(camera_id)
    base = get_settings().media_rtsp_internal.rstrip("/")
    scheme, _, rest = base.partition("://")
    return f"{scheme}://worker:{sign(path, 'read', READ_TTL)}@{rest}/{path}"


@router.get("/cameras/{camera_id}/live")
async def live_view(camera_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """A 10-minute link to watch one camera live (HLS through this site's own address, so nothing else is exposed)."""
    tid = p.require_role(*live.LEADS)
    if not enabled():
        raise ApiError(409, "media_off", "Live view isn't switched on for this installation yet.")
    async with tx(tid, p.user_id) as conn:
        cam = (
            await conn.execute(
                text("select id, source_kind, relay_status from cameras where id = :c and archived_at is null"), {"c": camera_id}
            )
        ).first()
        if cam is None:
            raise ApiError(404, "not_found", "Camera not found.")
        if cam.source_kind != "connector":
            raise ApiError(409, "not_relayed", "Live view works for cameras that come through the site connector.")
        await audit(conn, tid, p.user_id, "camera.viewed_live", str(camera_id))
    path = path_for(camera_id)
    return {
        "hls_path": f"/media/{path}/index.m3u8?token={sign(path, 'read', READ_TTL)}",
        "expires_in": READ_TTL,
        "relay_status": cam.relay_status,
    }
