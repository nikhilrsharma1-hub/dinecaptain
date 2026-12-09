"""Cameras: the registry managers see, and the narrow door a vision worker reports through."""

import base64
import binascii
import hmac
import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .. import live, streams, vision
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError, not_found
from ..events import emit
from ..schemas import CameraIn, CameraPatch, HeartbeatIn, ObservationsIn, SnapshotIn, WorkerIn, ZonesIn
from ..security import new_token, token_hash
from . import media  # noqa: E402
from .floor import current_outlet

router = APIRouter(prefix="/api/v1", tags=["cameras"])

MAX_CAMERAS = 32
TOKEN_PREFIX = "dcv_"  # noqa: S105 - a label that makes leaked tokens recognisable, not a secret
CAM_COLS = (
    "id, name, section_id, source_kind, network, stream_label, enabled, modules, health, health_detail, last_heartbeat_at, last_frame_at, "
    "fps, width, height, snapshot_at, snapshot_requested_at, mapping_version, mapping_checked_at, (snapshot is not null) has_snapshot, "
    "connector_id, relay_status, stages"
)


async def cameras_payload(conn, p: Principal) -> dict:
    now = datetime.now(UTC)
    cams = (
        (await conn.execute(text(f"select {CAM_COLS} from cameras where archived_at is null order by created_at"))).mappings().all()  # noqa: S608
    )
    zones = (await conn.execute(text("select camera_id, table_id, polygon from camera_zones"))).mappings().all()
    # The latest thing each camera said about each table, whatever came of it: this is what a manager checks the areas against.
    seen = (
        (
            await conn.execute(
                text(
                    "select distinct on (camera_id, table_id) camera_id, table_id, payload->>'state' state, "
                    "coalesce((payload->>'guest_count')::int, 0) guest_count, confidence, observed_at from vision_events "
                    "where kind = 'occupancy' and received_at > now() - interval '2 minutes' order by camera_id, table_id, observed_at desc"
                )
            )
        )
        .mappings()
        .all()
    )
    recent = (
        (
            await conn.execute(
                text(
                    "select e.id, e.kind, e.confidence, e.outcome, e.observed_at, e.payload->>'state' state, t.label table_label, c.name camera "
                    "from vision_events e join cameras c on c.id = e.camera_id left join dining_tables t on t.id = e.table_id "
                    "where e.kind = 'raised_hand' or e.outcome = 'task_created' order by e.received_at desc limit 20"
                )
            )
        )
        .mappings()
        .all()
    )
    workers = (
        (
            await conn.execute(
                text(
                    "select id, name, version, created_at, last_seen_at, cloud from vision_workers where revoked_at is null order by created_at"
                )
            )
        )
        .mappings()
        .all()
    )
    tables = (
        (
            await conn.execute(
                text("select id, label, section_id, seats from dining_tables where archived_at is null and active order by label")
            )
        )
        .mappings()
        .all()
    )
    sections = (
        (await conn.execute(text("select id, name from sections where archived_at is null order by sort, created_at"))).mappings().all()
    )
    return {
        "cameras": [
            dict(c)
            | {
                "status": vision.camera_status(c, now),
                "zones": [{"table_id": z["table_id"], "polygon": z["polygon"]} for z in zones if z["camera_id"] == c["id"]],
                "seen": [{k: v for k, v in s.items() if k != "camera_id"} for s in seen if s["camera_id"] == c["id"]],
            }
            for c in cams
        ],
        "tables": [dict(t) for t in tables],
        "sections": [dict(s) for s in sections],
        "workers": [
            dict(w) | {"online": w["last_seen_at"] is not None and now - w["last_seen_at"] <= vision.HEARTBEAT_GRACE} for w in workers
        ],
        "recent": [dict(r) for r in recent],
        "connectors": [
            dict(x) | {"online": x["last_seen_at"] is not None and now - x["last_seen_at"] <= vision.HEARTBEAT_GRACE * 3}
            for x in await media.connectors_payload(conn)
        ],
        "media": {"live": media.enabled(), "publish_ready": bool(get_settings().media_publish_url)},
        "can_manage": p.role in MANAGERS,
        "fixtures_allowed": not get_settings().is_prod,
        "cloud_ai": bool(get_settings().cloud_worker_token),
        "thresholds": {"raised_hand": vision.RAISED_HAND_MIN, "occupancy": vision.OCCUPANCY_MIN},
        "now": now,
    }


@router.get("/cameras")
async def list_cameras(p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        return await cameras_payload(conn, p)


async def _section_ok(conn, section_id: uuid.UUID | None) -> None:
    if (
        section_id
        and not (await conn.execute(text("select 1 from sections where id = :s and archived_at is null"), {"s": section_id})).first()
    ):
        raise ApiError(422, "validation_error", "Some fields need attention.", {"section_id": "Choose a section from the list."})


@router.post("/cameras", status_code=201)
async def add_camera(body: CameraIn, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    relayed = body.source_kind == "connector"
    # A relayed camera's address is on the restaurant's own network: private addresses are expected.
    label = await streams.validate("rtsp" if relayed else body.source_kind, "onsite" if relayed else body.network, body.stream_url)
    async with tx(tid, p.user_id) as conn:
        outlet = await current_outlet(conn)
        await _section_ok(conn, body.section_id)
        if relayed and not (
            body.connector_id
            and (
                await conn.execute(text("select 1 from site_connectors where id = :c and revoked_at is null"), {"c": body.connector_id})
            ).first()
        ):
            raise ApiError(
                422,
                "validation_error",
                "Some fields need attention.",
                {"connector_id": "Choose the site connector that reaches this camera."},
            )
        n = (
            await conn.execute(text("select count(*) from cameras where outlet_id = :o and archived_at is null"), {"o": outlet})
        ).scalar_one()
        if n >= MAX_CAMERAS:
            raise ApiError(409, "too_many", f"An outlet can have up to {MAX_CAMERAS} cameras.")
        cid = (
            await conn.execute(
                text(
                    "insert into cameras (tenant_id, outlet_id, section_id, name, source_kind, network, stream_enc, stream_label, modules, connector_id) "
                    "values (:t, :o, :s, :n, :k, :net, :enc, :label, :m, :conn) returning id"
                ),
                {
                    "t": tid, "o": outlet, "s": body.section_id, "n": body.name, "k": body.source_kind, "net": body.network,
                    "enc": streams.seal(body.stream_url), "label": label, "m": sorted(set(body.modules)), "conn": body.connector_id if relayed else None,
                },
            )
        ).scalar_one()  # fmt: skip
        await audit(conn, tid, p.user_id, "camera.added", str(cid), {"name": body.name, "source": label})
        await conn.execute(
            text("update onboarding_steps set status = 'done', updated_at = now() where step = 'cameras' and status <> 'done'")
        )
        return await cameras_payload(conn, p)


async def _camera(conn, camera_id: uuid.UUID):
    c = (
        (
            await conn.execute(
                text("select id, source_kind, network, mapping_version from cameras where id = :c and archived_at is null for update"),
                {"c": camera_id},
            )
        )
        .mappings()
        .first()
    )
    if c is None:
        raise not_found("Camera not found.")
    return c


@router.patch("/cameras/{camera_id}")
async def edit_camera(camera_id: uuid.UUID, body: CameraPatch, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    sent = body.model_fields_set
    async with tx(tid, p.user_id) as conn:
        c = await _camera(conn, camera_id)
    label = None
    if "stream_url" in sent and body.stream_url:
        label = await streams.validate(c["source_kind"], body.network or c["network"], body.stream_url)
    elif body.network == "internet" and c["network"] != "internet":
        raise ApiError(
            422,
            "validation_error",
            "Some fields need attention.",
            {"stream_url": "Enter the stream address again to change where the camera is reached."},
        )
    async with tx(tid, p.user_id) as conn:
        await _camera(conn, camera_id)
        if "section_id" in sent:
            await _section_ok(conn, body.section_id)
            await conn.execute(text("update cameras set section_id = :s where id = :c"), {"s": body.section_id, "c": camera_id})
        if body.name is not None:
            await conn.execute(text("update cameras set name = :n where id = :c"), {"n": body.name, "c": camera_id})
        if body.network is not None:
            await conn.execute(text("update cameras set network = :n where id = :c"), {"n": body.network, "c": camera_id})
        if label is not None:
            await conn.execute(
                text("update cameras set stream_enc = :e, stream_label = :l, health = 'never', last_heartbeat_at = null where id = :c"),
                {"e": streams.seal(body.stream_url), "l": label, "c": camera_id},
            )
        if body.enabled is not None:
            await conn.execute(text("update cameras set enabled = :e where id = :c"), {"e": body.enabled, "c": camera_id})
        if body.modules is not None:
            await conn.execute(text("update cameras set modules = :m where id = :c"), {"m": sorted(set(body.modules)), "c": camera_id})
        await audit(
            conn,
            tid,
            p.user_id,
            "camera.changed",
            str(camera_id),
            {"fields": sorted(sent - {"stream_url"}) + (["stream"] if label else [])},
        )
        await emit(conn, tid, "vision", None)
        return await cameras_payload(conn, p)


@router.delete("/cameras/{camera_id}")
async def remove_camera(camera_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Take a camera out of use. Its table areas, picture and readings are deleted; the event history stays for the audit trail."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await _camera(conn, camera_id)
        await conn.execute(text("delete from camera_zones where camera_id = :c"), {"c": camera_id})
        await conn.execute(text("delete from table_observations where camera_id = :c"), {"c": camera_id})
        await conn.execute(
            text("update cameras set archived_at = now(), enabled = false, snapshot = null, stream_enc = '' where id = :c"),
            {"c": camera_id},
        )
        await audit(conn, tid, p.user_id, "camera.removed", str(camera_id))
        await emit(conn, tid, "vision", None)
        return await cameras_payload(conn, p)


@router.put("/cameras/{camera_id}/zones")
async def set_zones(camera_id: uuid.UUID, body: ZonesIn, p: Principal = Depends(current_principal)):
    """Replace this camera's table areas. Anything the camera does is paused until a manager confirms the new areas."""
    tid = p.require_role(*MANAGERS)
    ids = [z.table_id for z in body.zones]
    if len(set(ids)) != len(ids):
        raise ApiError(422, "validation_error", "Each table can have one area per camera.")
    async with tx(tid, p.user_id) as conn:
        await _camera(conn, camera_id)
        known = set(
            (await conn.execute(text("select id from dining_tables where archived_at is null and id = any(:ids)"), {"ids": ids})).scalars()
        )
        if known != set(ids):
            raise ApiError(422, "validation_error", "One of these tables no longer exists. Reload and try again.")
        taken = (
            await conn.execute(
                text(
                    "select t.label, c.name from camera_zones z join cameras c on c.id = z.camera_id join dining_tables t on t.id = z.table_id "
                    "where z.table_id = any(:ids) and z.camera_id <> :c limit 1"
                ),
                {"ids": ids, "c": camera_id},
            )
        ).first()
        if taken:
            raise ApiError(
                409,
                "table_taken",
                f"Table {taken.label} is already covered by {taken.name}. One camera per table avoids counting guests twice.",
            )
        await conn.execute(text("delete from camera_zones where camera_id = :c"), {"c": camera_id})
        await conn.execute(text("delete from table_observations where camera_id = :c"), {"c": camera_id})
        for z in body.zones:
            await conn.execute(
                text("insert into camera_zones (tenant_id, camera_id, table_id, polygon) values (:t, :c, :tb, cast(:p as jsonb))"),
                {"t": tid, "c": camera_id, "tb": z.table_id, "p": json.dumps(z.polygon)},
            )
        await conn.execute(
            text(
                "update cameras set mapping_version = mapping_version + 1, mapping_checked_at = null, mapping_checked_by = null where id = :c"
            ),
            {"c": camera_id},
        )
        await audit(conn, tid, p.user_id, "camera.areas_changed", str(camera_id), {"tables": len(ids)})
        await emit(conn, tid, "vision", None)
        return await cameras_payload(conn, p)


@router.post("/cameras/{camera_id}/zones/confirm")
async def confirm_zones(camera_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """A manager has looked at the areas on a real picture and says they are right. Only now may the camera raise tasks."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await _camera(conn, camera_id)
        ok = (
            await conn.execute(
                text(
                    "update cameras c set mapping_checked_at = now(), mapping_checked_by = :u where id = :c and snapshot is not null "
                    "and exists (select 1 from camera_zones z where z.camera_id = c.id) returning 1"
                ),
                {"u": p.user_id, "c": camera_id},
            )
        ).first()
        if not ok:
            raise ApiError(409, "nothing_to_confirm", "Draw at least one table area on a picture from the camera first.")
        await audit(conn, tid, p.user_id, "camera.areas_confirmed", str(camera_id))
        await conn.execute(
            text("update onboarding_steps set status = 'done', updated_at = now() where step = 'mapping' and status <> 'done'")
        )
        await emit(conn, tid, "vision", None)
        return await cameras_payload(conn, p)


@router.post("/cameras/{camera_id}/snapshot/request")
async def request_snapshot(camera_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Ask the worker for one fresh still picture. Pictures are only taken when asked for."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await _camera(conn, camera_id)
        await conn.execute(text("update cameras set snapshot_requested_at = now() where id = :c"), {"c": camera_id})
        return await cameras_payload(conn, p)


@router.get("/cameras/{camera_id}/snapshot")
async def snapshot(camera_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*live.LEADS)
    async with tx(tid, p.user_id) as conn:
        data = (await conn.execute(text("select snapshot from cameras where id = :c and archived_at is null"), {"c": camera_id})).scalar()
    if data is None:
        raise not_found("No picture from this camera yet.")
    return Response(bytes(data), media_type="image/jpeg", headers={"cache-control": "private, no-store"})


# ---------- workers ----------


@router.post("/vision/workers", status_code=201)
async def add_worker(body: WorkerIn, p: Principal = Depends(current_principal)):
    """Create a sign-in token for a vision worker. It is shown once and stored only as a hash."""
    tid = p.require_role(*MANAGERS)
    token = TOKEN_PREFIX + new_token(32)
    async with tx(tid, p.user_id) as conn:
        wid = (
            await conn.execute(
                text(
                    "insert into vision_workers (tenant_id, outlet_id, name, token_hash, created_by) values (:t, :o, :n, :h, :u) returning id"
                ),
                {"t": tid, "o": await current_outlet(conn), "n": body.name, "h": token_hash(token), "u": p.user_id},
            )
        ).scalar_one()
        await audit(conn, tid, p.user_id, "vision.worker_added", str(wid), {"name": body.name})
        return await cameras_payload(conn, p) | {"token": token}


@router.delete("/vision/workers/{worker_id}")
async def revoke_worker(worker_id: uuid.UUID, p: Principal = Depends(current_principal)):
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        done = (
            await conn.execute(
                text("update vision_workers set revoked_at = now() where id = :w and revoked_at is null and not cloud returning 1"),
                {"w": worker_id},
            )
        ).first()
        if not done:
            raise not_found("Worker not found.")
        await audit(conn, tid, p.user_id, "vision.worker_revoked", str(worker_id))
        return await cameras_payload(conn, p)


class Worker:
    def __init__(self, id: uuid.UUID, tenant_id: uuid.UUID, outlet_id: uuid.UUID, cloud: bool = False):
        self.id, self.tenant_id, self.outlet_id, self.cloud = id, tenant_id, outlet_id, cloud


CLOUD_PREFIX = "dcp_"  # noqa: S105 - DineCaptain's own cloud worker key (from the server's settings), not a restaurant's


def cloud_key_ok(authorization: str) -> bool:
    """Is this DineCaptain's cloud worker? One platform key, compared in constant time; empty switches it off."""
    scheme, _, token = authorization.partition(" ")
    key = get_settings().cloud_worker_token
    return bool(key) and scheme.lower() == "bearer" and token.startswith(CLOUD_PREFIX) and hmac.compare_digest(token.encode(), key.encode())


async def current_worker(
    authorization: str = Header(default=""), x_dc_tenant: str = Header(default=""), x_dc_outlet: str = Header(default="")
) -> Worker:
    scheme, _, token = authorization.partition(" ")
    if cloud_key_ok(authorization):
        # The cloud worker says which branch it is working for; it acts through that branch's own cloud worker row.
        try:
            tenant, outlet = uuid.UUID(x_dc_tenant), uuid.UUID(x_dc_outlet)
        except ValueError:
            raise ApiError(400, "bad_request", "Say which restaurant and branch this is for.") from None
        async with tx() as conn:
            wid = (await conn.execute(text("select app.cloud_worker(:t, :o)"), {"t": tenant, "o": outlet})).scalar_one()
        if wid is None:
            raise ApiError(404, "not_found", "No such branch.")
        return Worker(wid, tenant, outlet, cloud=True)
    if scheme.lower() == "bearer" and token.startswith(TOKEN_PREFIX):
        async with tx() as conn:
            w = (await conn.execute(text("select * from app.vision_worker(:h)"), {"h": token_hash(token)})).first()
        if w:
            return Worker(w.id, w.tenant_id, w.outlet_id)
    raise ApiError(401, "unauthorized", "This worker token isn't valid. It may have been revoked.")


@router.get("/vision/frames/{camera_id}")
async def worker_frame(camera_id: uuid.UUID, w: Worker = Depends(current_worker)):
    """The newest picture of a connector camera for the cloud worker."""
    async with tx(w.tenant_id) as conn:
        f = await media.latest_frame(conn, camera_id)
    if f is None:
        raise ApiError(404, "no_picture", "No recent picture from this camera.")
    return Response(
        bytes(f.jpeg), media_type="image/jpeg", headers={"x-captured-at": f.captured_at.isoformat(), "cache-control": "no-store"}
    )


@router.get("/vision/cloud/outlets")
async def cloud_outlets(authorization: str = Header(default="")):
    """For DineCaptain's cloud worker: the branches that have cameras it can read and no worker of their own running."""
    if not cloud_key_ok(authorization):
        raise ApiError(401, "unauthorized", "This isn't DineCaptain's cloud worker.")
    async with tx() as conn:
        rows = (await conn.execute(text("select tenant_id, outlet_id from app.cloud_outlets()"))).all()
    return {"outlets": [{"tenant_id": r.tenant_id, "outlet_id": r.outlet_id} for r in rows], "poll_seconds": 30}


@router.get("/vision/config")
async def worker_config(w: Worker = Depends(current_worker)):
    """Everything the worker needs: which streams to read and where each table sits in the picture."""
    async with tx(w.tenant_id) as conn:
        cams = (
            (
                await conn.execute(
                    text(
                        "select id, name, source_kind, network, stream_enc, modules, mapping_version, "
                        "(snapshot_requested_at is not null and (snapshot_at is null or snapshot_at < snapshot_requested_at)) want_snapshot "
                        "from cameras where outlet_id = :o and archived_at is null and enabled "
                        # The cloud can't reach cameras on a restaurant's own network: only relayed ones and internet streams.
                        "and (not :cloud or source_kind = 'connector' or (source_kind = 'rtsp' and network = 'internet')) order by created_at"
                    ),
                    {"o": w.outlet_id, "cloud": w.cloud},
                )
            )
            .mappings()
            .all()
        )
        zones = (
            (
                await conn.execute(
                    text("select z.camera_id, z.table_id, t.label, z.polygon from camera_zones z join dining_tables t on t.id = z.table_id")
                )
            )
            .mappings()
            .all()
        )
    out = []
    for c in cams:
        if c["source_kind"] == "connector":
            if media.enabled() and get_settings().media_publish_url:  # connectors relay video only when they can publish it
                url, kind, network = media.worker_stream(c["id"]), "rtsp", "onsite"  # video relayed through the cloud media server
            else:
                url, kind, network = media.frame_path(c["id"]), "picture", "onsite"  # pictures sent over HTTPS by the connector
        else:
            url, kind, network = streams.unseal(c["stream_enc"]), c["source_kind"], c["network"]
        if url is None:
            continue  # the encryption key changed; a manager has to enter the address again
        out.append(
            {k: c[k] for k in ("id", "name", "modules", "mapping_version", "want_snapshot")}
            | {
                "source_kind": kind,
                "network": network,
                "stream_url": url,
                "zones": [
                    {"table_id": z["table_id"], "label": z["label"], "polygon": z["polygon"]} for z in zones if z["camera_id"] == c["id"]
                ],
            }
        )
    return {"cameras": out, "poll_seconds": 15, "heartbeat_seconds": 10, "now": datetime.now(UTC)}


@router.post("/vision/heartbeat")
async def heartbeat(body: HeartbeatIn, w: Worker = Depends(current_worker)):
    async with tx(w.tenant_id) as conn:
        await conn.execute(
            text("update vision_workers set last_seen_at = now(), version = :v where id = :w"), {"v": body.version, "w": w.id}
        )
        changed = False
        for c in body.cameras:
            was = (
                await conn.execute(
                    text(
                        "update cameras c set health = :h, health_detail = :d, last_heartbeat_at = now(), last_frame_at = coalesce(:f, last_frame_at), "
                        "fps = :fps, width = coalesce(:w, width), height = coalesce(:ht, height), stages = coalesce(cast(:st as jsonb), stages) from (select id, health, last_heartbeat_at "
                        "from cameras where id = :c and outlet_id = :o and archived_at is null for update) old where c.id = old.id "
                        "returning old.health, old.last_heartbeat_at"
                    ),
                    {
                        "h": c.health,
                        "d": c.detail,
                        "f": c.last_frame_at,
                        "fps": c.fps,
                        "w": c.width,
                        "ht": c.height,
                        "st": c.stages.model_dump_json() if c.stages else None,
                        "c": c.id,
                        "o": w.outlet_id,
                    },
                )
            ).first()
            if was and (
                was.health != c.health
                or was.last_heartbeat_at is None
                or datetime.now(UTC) - was.last_heartbeat_at > vision.HEARTBEAT_GRACE
            ):
                changed = True
        if changed:
            await emit(conn, w.tenant_id, "vision", None)
    return {"ok": True}


@router.post("/vision/cameras/{camera_id}/snapshot")
async def put_snapshot(camera_id: uuid.UUID, body: SnapshotIn, w: Worker = Depends(current_worker)):
    try:
        data = base64.b64decode(body.jpeg_b64, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(422, "validation_error", "The picture isn't valid base64.") from None
    if not data.startswith(b"\xff\xd8\xff") or len(data) > 400_000:
        raise ApiError(422, "validation_error", "Send a JPEG of at most 400 KB.")
    async with tx(w.tenant_id) as conn:
        done = (
            await conn.execute(
                text(
                    "update cameras set snapshot = :d, snapshot_at = now() where id = :c and outlet_id = :o and archived_at is null returning 1"
                ),
                {"d": data, "c": camera_id, "o": w.outlet_id},
            )
        ).first()
        if not done:
            raise not_found("Camera not found.")
        await emit(conn, w.tenant_id, "vision", None)
    return {"ok": True}


@router.post("/vision/observations")
async def observations(body: ObservationsIn, w: Worker = Depends(current_worker)):
    """Reports from the worker. Each is applied on its own, so one bad report can't hold back the rest."""
    results = []
    for ev in body.events:
        try:
            async with tx(w.tenant_id) as conn:
                outcome = await vision.ingest(conn, w.tenant_id, w.outlet_id, ev)
        except IntegrityError:
            # The same report arrived twice at once; the other copy won.
            async with tx(w.tenant_id) as conn:
                outcome = (
                    await conn.execute(text("select outcome from vision_events where idempotency_key = :k"), {"k": ev.idempotency_key})
                ).scalar() or "stale"
        results.append({"idempotency_key": ev.idempotency_key, "outcome": outcome})
    return {"results": results}
