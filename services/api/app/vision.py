"""What the system does with what a camera reports. Rules, in one place.

The principles, from the product blueprint:
- A camera's view is an estimate. It can raise a task for a person to check; it never opens, closes or pays a table.
- Nothing takes effect until a manager has drawn the table areas and confirmed them on a real picture.
- A camera that stops reporting means "unknown", never "empty".
- A repeated or late report must not create a second task.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from . import live
from .events import emit

# Below this, a raised hand is recorded but nobody is disturbed.
RAISED_HAND_MIN = 0.6
OCCUPANCY_MIN = 0.5
# Guests sitting this long at a table nobody has opened get a "greet" task.
GREET_AFTER = timedelta(seconds=45)
GREET_COOLDOWN = timedelta(minutes=15)
# After a waiter deals with a call, ignore raised hands at that table briefly (they are probably still talking).
CALL_COOLDOWN = timedelta(seconds=60)
# A report older than this on arrival is kept for the record but changes nothing.
MAX_AGE = timedelta(seconds=120)
MAX_FUTURE = timedelta(seconds=30)
# A camera is "live" while its worker has checked in this recently.
HEARTBEAT_GRACE = timedelta(seconds=45)
OBSERVATION_GRACE = timedelta(seconds=90)
# A paid table the camera has seen empty this long is suggested for closing (a person still decides).
LOOKS_EMPTY_AFTER = timedelta(minutes=3)

MODULES = ("occupancy", "raised_hand")


def camera_status(c, now: datetime) -> str:
    """One word for a camera's condition: off, waiting, offline, or what the worker last reported."""
    if not c["enabled"]:
        return "off"
    if c["last_heartbeat_at"] is None:
        return "waiting"
    if now - c["last_heartbeat_at"] > HEARTBEAT_GRACE:
        return "offline"
    return c["health"]


def is_live(c, now: datetime) -> bool:
    return camera_status(c, now) in ("ok", "degraded") and c["mapping_checked_at"] is not None


async def table_views(conn) -> dict[uuid.UUID, dict]:
    """For each table a camera covers: what it currently sees, or 'unknown' with the reason."""
    now = datetime.now(UTC)
    rows = (
        (
            await conn.execute(
                text(
                    "select z.table_id, c.name camera, c.enabled, c.health, c.last_heartbeat_at, c.mapping_checked_at, "
                    "o.state, o.guest_count, o.since, o.observed_at from camera_zones z join cameras c on c.id = z.camera_id "
                    "left join table_observations o on o.table_id = z.table_id and o.camera_id = c.id where c.archived_at is null"
                )
            )
        )
        .mappings()
        .all()
    )
    out = {}
    for r in rows:
        status = camera_status(r, now)
        if r["mapping_checked_at"] is None:
            view = {"state": "unknown", "reason": "Table areas not confirmed yet"}
        elif status not in ("ok", "degraded"):
            view = {
                "state": "unknown",
                "reason": {"off": "Camera switched off", "waiting": "Camera not connected yet"}.get(status, "Camera offline"),
            }
        elif r["state"] is None or now - r["observed_at"] > OBSERVATION_GRACE:
            view = {"state": "unknown", "reason": "No recent reading"}
        else:
            view = {"state": r["state"], "guest_count": r["guest_count"], "since": r["since"], "reason": ""}
        out[r["table_id"]] = {"camera": r["camera"], "guest_count": 0, "since": None} | view
    return out


async def ingest(conn, tid: uuid.UUID, outlet_id: uuid.UUID, ev) -> str:
    """Record one observation and apply the rules. Returns the outcome word stored with it."""
    now = datetime.now(UTC)
    cam = (
        (
            await conn.execute(
                text(
                    "select c.id, c.enabled, c.modules, c.mapping_version, c.mapping_checked_at, "
                    "exists (select 1 from camera_zones z where z.camera_id = c.id and z.table_id = :t) zoned "
                    "from cameras c where c.id = :c and c.outlet_id = :o and c.archived_at is null for share"
                ),
                {"c": ev.camera_id, "o": outlet_id, "t": ev.table_id},
            )
        )
        .mappings()
        .first()
    )
    if cam is None or not cam["zoned"]:
        return "unknown_table"
    prior = (await conn.execute(text("select outcome from vision_events where idempotency_key = :k"), {"k": ev.idempotency_key})).scalar()
    if prior is not None:
        return prior

    task_id = None
    if not cam["enabled"] or ev.kind not in cam["modules"]:
        outcome = "module_off"
    elif ev.mapping_version != cam["mapping_version"] or now - ev.observed_at > MAX_AGE or ev.observed_at - now > MAX_FUTURE:
        outcome = "stale"
    elif cam["mapping_checked_at"] is None:
        outcome = "unchecked_mapping"
    elif ev.kind == "occupancy":
        outcome, task_id = await _occupancy(conn, tid, outlet_id, ev, now)
    else:
        outcome, task_id = await _raised_hand(conn, tid, outlet_id, ev, now)

    payload = {"state": ev.state, "guest_count": ev.guest_count} if ev.kind == "occupancy" else {}
    await conn.execute(
        text(
            "insert into vision_events (tenant_id, camera_id, table_id, kind, confidence, payload, observed_at, mapping_version, model, "
            "idempotency_key, outcome, task_id) values (:t, :c, :tb, :k, :conf, cast(:p as jsonb), :at, :mv, :m, :key, :o, :task)"
        ),
        {
            "t": tid, "c": ev.camera_id, "tb": ev.table_id, "k": ev.kind, "conf": ev.confidence, "p": json.dumps(payload),
            "at": ev.observed_at, "mv": ev.mapping_version, "m": ev.model, "key": ev.idempotency_key, "o": outcome, "task": task_id,
        },
    )  # fmt: skip
    return outcome


async def _open_session(conn, table_id: uuid.UUID) -> uuid.UUID | None:
    return (await conn.execute(text("select id from dining_sessions where table_id = :t and status = 'open'"), {"t": table_id})).scalar()


async def _occupancy(conn, tid, outlet_id, ev, now) -> tuple[str, uuid.UUID | None]:
    if ev.confidence < OCCUPANCY_MIN:
        return "low_confidence", None
    # `since` only moves when the state changes, and an out-of-order report never overwrites a newer one.
    row = (
        await conn.execute(
            text(
                "insert into table_observations as o (table_id, tenant_id, camera_id, state, guest_count, confidence, since, observed_at) "
                "values (:tb, :t, :c, :s, :n, :conf, :at, :at) on conflict (table_id) do update set camera_id = excluded.camera_id, "
                "since = case when o.state = excluded.state and o.camera_id = excluded.camera_id then o.since else excluded.since end, "
                "state = excluded.state, guest_count = excluded.guest_count, confidence = excluded.confidence, observed_at = excluded.observed_at "
                "where o.observed_at < excluded.observed_at returning state, since, (xmax = 0) inserted"
            ),
            {"tb": ev.table_id, "t": tid, "c": ev.camera_id, "s": ev.state, "n": ev.guest_count if ev.state == "occupied" else 0,
             "conf": ev.confidence, "at": ev.observed_at},
        )
    ).first()  # fmt: skip
    if row is None:
        return "stale", None
    await emit(conn, tid, "vision", None)
    if ev.state != "occupied" or ev.observed_at - row.since < GREET_AFTER or await _open_session(conn, ev.table_id):
        return "recorded", None
    recent = (
        await conn.execute(
            text(
                "select 1 from tasks where table_id = :t and kind = 'greet' and (status in ('open', 'acked') or created_at > :cut) limit 1"
            ),
            {"t": ev.table_id, "cut": now - GREET_COOLDOWN},
        )
    ).first()
    if recent:
        return "recorded", None
    task_id, _ = await live.create_task(conn, tid, outlet_id, ev.table_id, "greet", "camera", confidence=ev.confidence)
    return "task_created", task_id


async def _raised_hand(conn, tid, outlet_id, ev, now) -> tuple[str, uuid.UUID | None]:
    if ev.confidence < RAISED_HAND_MIN:
        return "low_confidence", None
    busy = (
        await conn.execute(
            text(
                "select 1 from tasks where table_id = :t and kind = 'call_waiter' and "
                "(status in ('open', 'acked') or (status = 'done' and done_at > :cut)) limit 1"
            ),
            {"t": ev.table_id, "cut": now - CALL_COOLDOWN},
        )
    ).first()
    if busy:
        return "duplicate_request", None
    session_id = await _open_session(conn, ev.table_id)
    task_id, _ = await live.create_task(
        conn, tid, outlet_id, ev.table_id, "call_waiter", "camera", session_id=session_id, confidence=ev.confidence
    )
    return "task_created", task_id
