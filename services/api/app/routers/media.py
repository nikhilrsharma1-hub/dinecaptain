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
import secrets
import time
import uuid
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import text

from .. import live, streams
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, client_ip, current_principal
from ..errors import ApiError
from ..events import emit
from ..ratelimit import hit
from ..schemas import ConnectorBeatIn, ConnectorIn, PairIn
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
    from .connectors import connector_view  # the found devices, open requests and downloads

    rows = (
        (
            await conn.execute(
                text(
                    "select id, name, version, platform, created_at, last_seen_at, found, found_at, scanning, pair_expires_at, token_hash is not null paired "
                    "from site_connectors where revoked_at is null order by created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    return [await connector_view(conn, dict(r)) for r in rows]


@router.post("/vision/connectors", status_code=201)
async def add_connector(body: ConnectorIn, p: Principal = Depends(current_principal)):
    """A connector to download. It pairs by itself with the one-time code carried in the download's file name."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        outlet = (await conn.execute(text("select id from outlets where archived_at is null order by created_at limit 1"))).scalar_one()
        cid = (
            await conn.execute(
                text("insert into site_connectors (tenant_id, outlet_id, name, created_by) values (:t, :o, :n, :u) returning id"),
                {"t": tid, "o": outlet, "n": body.name, "u": p.user_id},
            )
        ).scalar_one()
        code = await current_code(conn, cid)
        await audit(conn, tid, p.user_id, "connector.added", str(cid), {"name": body.name})
        await emit(conn, tid, "vision", None)
        return await _cameras_payload(conn, p) | {"id": cid, "code": code, "expires_in": PAIR_MINUTES * 60,
                                                   "publish_ready": bool(get_settings().media_publish_url)}  # fmt: skip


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
    """The connector's cameras (local address to read, where to push with a fresh token) and any requests waiting for it."""
    from .connectors import take_jobs

    s = get_settings()
    async with tx(c.tenant_id) as conn:
        cams = (
            (
                await conn.execute(
                    text(
                        "select id, name, stream_enc, modules from cameras where connector_id = :c and archived_at is null and enabled order by created_at"
                    ),
                    {"c": c.id},
                )
            )
            .mappings()
            .all()
        )
        me = (
            await conn.execute(
                text(
                    "select x.name, t.name restaurant, x.watch_until > now() watched from site_connectors x join tenants t on t.id = x.tenant_id where x.id = :c"
                ),
                {"c": c.id},
            )
        ).first()
        jobs = await take_jobs(conn, c.id)
    out = []
    for cam in cams:
        local = streams.unseal(cam["stream_enc"])
        if local is None:
            continue
        path = path_for(cam["id"])
        # Pictures a second in picture mode: raised hands need a few looks within two seconds; seated guests need one a second.
        fps = 3 if "raised_hand" in (cam["modules"] or []) else 1
        out.append({"id": cam["id"], "name": cam["name"], "local_url": local, "publish_url": f"{s.media_publish_url}/{path}" if s.media_publish_url else None,
                    "publish_user": "connector", "publish_token": sign(path, "publish", PUBLISH_TTL), "fps": fps})  # fmt: skip
    # Every 30 s normally; every 3 s while someone is setting it up in DineCaptain, so a camera list comes back at once.
    return {"cameras": out, "jobs": jobs, "poll_seconds": 3 if (me and me.watched) or jobs else 30,
            "publish_ready": bool(s.media_publish_url), "connector": me.name if me else "", "restaurant": me.restaurant if me else ""}  # fmt: skip


@router.post("/connector/heartbeat")
async def connector_heartbeat(body: ConnectorBeatIn, c: Connector = Depends(current_connector)):
    from .connectors import record_beat

    async with tx(c.tenant_id) as conn:
        if await record_beat(conn, c, body):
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
    if not enabled() or not get_settings().media_publish_url:
        raise ApiError(409, "media_off", "Live video isn't switched on for this installation; the near-live picture view works instead.")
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


# --- Pictures over HTTPS (no open ports) ----------------------------------------------------------------------------

PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
PAIR_MINUTES = 15
FRAME_MAX = 600_000
FRESH_SECONDS = 15


def _code() -> str:
    raw = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def _clean(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch in PAIR_ALPHABET)


async def current_code(conn, connector_id, fresh: bool = False) -> str:
    """The connector's one-time code: the one still valid (so the page and the download agree), or a new one."""
    if not fresh:
        r = (
            await conn.execute(
                text(
                    "select pair_code_enc from site_connectors where id = :c and pair_expires_at > now() + interval '2 minutes' and pair_code_enc is not null"
                ),
                {"c": connector_id},
            )
        ).first()
        code = streams.unseal(r.pair_code_enc) if r else None
        if code:
            return code
    code = _code()
    await conn.execute(
        text(
            "update site_connectors set pair_code_hash = :h, pair_code_enc = :e, pair_expires_at = now() + make_interval(mins => :m), "
            "watch_until = now() + interval '20 minutes' where id = :c and revoked_at is null"
        ),
        {"h": token_hash(_clean(code)), "e": streams.seal(code), "m": PAIR_MINUTES, "c": connector_id},
    )
    return code


@router.post("/vision/connectors/{connector_id}/pair-code")
async def pair_code(connector_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """A short code (valid 15 minutes) to type into the connector on site, when it isn't in the download's file name."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        if not (
            await conn.execute(text("select 1 from site_connectors where id = :c and revoked_at is null"), {"c": connector_id})
        ).first():
            raise ApiError(404, "not_found", "Connector not found.")
        code = await current_code(conn, connector_id)
        await audit(conn, tid, p.user_id, "connector.pair_code", str(connector_id))
    return {"code": code, "expires_in": PAIR_MINUTES * 60}


@router.post("/connector/pair")
async def pair(body: PairIn, request: Request):
    """The connector exchanges the typed code for its own token (shown to it once). The code works once."""
    hit("connector_pair", client_ip(request), 10, 900)
    async with tx() as conn:
        c = (
            await conn.execute(text("select id, tenant_id from app.connector_by_pair_code(:h)"), {"h": token_hash(_clean(body.code))})
        ).first()
    if c is None:
        raise ApiError(404, "invalid_code", "That code is wrong or has expired. Make a new one in DineCaptain (Cameras, Site connectors).")
    token = "dcc_" + new_token()
    async with tx(c.tenant_id) as conn:
        await conn.execute(
            text(
                "update site_connectors set token_hash = :t, pair_code_hash = null, pair_code_enc = null, pair_expires_at = null, "
                "last_seen_at = now(), watch_until = now() + interval '20 minutes' where id = :c"
            ),
            {"t": token_hash(token), "c": c.id},
        )
        me = (
            await conn.execute(
                text("select x.name, t.name restaurant from site_connectors x join tenants t on t.id = x.tenant_id where x.id = :c"),
                {"c": c.id},
            )
        ).first()
        await audit(conn, c.tenant_id, None, "connector.paired", str(c.id))
        await emit(conn, c.tenant_id, "vision", None)
    return {"token": token, "connector": me.name, "restaurant": me.restaurant}


@router.post("/connector/frames/{camera_id}", status_code=204)
async def put_frame(camera_id: uuid.UUID, request: Request, c: Connector = Depends(current_connector)):
    """The latest picture of one of this connector's cameras (JPEG body). Only the newest is kept."""
    body = await request.body()
    if not body.startswith(b"\xff\xd8") or len(body) > FRAME_MAX:
        raise ApiError(422, "validation_error", "Send one JPEG picture under 600 KB.")
    w = h = None
    try:  # JPEG size from its first SOF marker, without decoding the picture
        i = 2
        while i < len(body) - 9:
            if body[i] != 0xFF:
                break
            marker, size = body[i + 1], int.from_bytes(body[i + 2 : i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = int.from_bytes(body[i + 5 : i + 7], "big"), int.from_bytes(body[i + 7 : i + 9], "big")
                break
            i += 2 + size
    except (IndexError, ValueError):
        pass
    async with tx(c.tenant_id) as conn:
        ok = (
            await conn.execute(
                text("select 1 from cameras where id = :id and connector_id = :c and archived_at is null"), {"id": camera_id, "c": c.id}
            )
        ).first()
        if ok is None:
            raise ApiError(404, "not_found", "This camera doesn't belong to this connector.")
        await conn.execute(
            text(
                "insert into camera_frames (camera_id, tenant_id, jpeg, width, height, captured_at) values (:id, :t, :j, :w, :h, now()) "
                "on conflict (camera_id) do update set jpeg = excluded.jpeg, width = excluded.width, height = excluded.height, "
                "captured_at = excluded.captured_at, updated_at = now()"
            ),
            {"id": camera_id, "t": c.tenant_id, "j": body, "w": w, "h": h},
        )
    return Response(status_code=204)


async def latest_frame(conn, camera_id: uuid.UUID):
    return (
        await conn.execute(
            text("select jpeg, captured_at from camera_frames where camera_id = :id and captured_at > now() - make_interval(secs => :s)"),
            {"id": camera_id, "s": FRESH_SECONDS},
        )
    ).first()


@router.get("/cameras/{camera_id}/frame")
async def camera_frame(camera_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """The newest picture from a connector camera, for the near-live view and the camera wall (leads only)."""
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        f = await latest_frame(conn, camera_id)
    if f is None:
        raise ApiError(404, "no_picture", "No recent picture from this camera. Check the site connector.")
    return Response(
        bytes(f.jpeg), media_type="image/jpeg", headers={"x-captured-at": f.captured_at.isoformat(), "cache-control": "no-store"}
    )


def frame_path(camera_id) -> str:
    """Where the cloud worker reads a connector camera's pictures (with its own worker token)."""
    return f"/vision/frames/{camera_id}"
