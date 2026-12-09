"""One-click site connectors (SAI Connector style): download, it finds the cameras itself, add them with one login.

The owner downloads the connector from the Cameras page; the file name carries a one-time pairing code, so opening it
on a computer at the restaurant pairs it with no typing. The connector searches its own network and reports what it
found. The owner picks a recorder or camera, types its login once, and the connector reads its camera list (one
attempt, so a recorder never locks). Ticking cameras adds them; the login goes into each camera's sealed address and
the copy kept for the request is wiped. A connector only acts on devices it found itself on its own private network.
"""

import io
import json
import os
import tempfile
import uuid
import zipfile
from urllib.parse import quote, urlsplit

import anyio
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from .. import streams
from ..audit import audit
from ..config import get_settings
from ..db import tx
from ..deps import MANAGERS, Principal, current_principal
from ..errors import ApiError
from ..events import emit
from ..schemas import AddFoundIn, ConnectorAddIn, ConnectorBeatIn, ReadDeviceIn
from . import media

router = APIRouter(prefix="/api/v1", tags=["connectors"])

LOGIN_MINUTES = 30
JOB_TIMEOUT_MINUTES = 5
READS_PER_10_MIN = 6
PLATFORMS = {  # what the download page offers, in this order
    "windows": ("Windows", ".exe"),
    "mac-arm64": ("Mac (Apple chip)", ".zip"),
    "mac-x64": ("Mac (Intel chip)", ".zip"),
    "linux-x64": ("Linux", ""),
}
MAC_APP = "DineCaptain Connector.app"
_manifest: dict = {"mtime": None, "data": {}}


# --- What the Cameras page shows ---------------------------------------------------------------------------------------


def downloads() -> dict:
    """The published connector builds (manifest.json beside them), re-read when it changes."""
    path = os.path.join(get_settings().connector_downloads_dir, "manifest.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"version": None, "platforms": []}
    if _manifest["mtime"] != mtime:
        try:
            with open(path) as f:
                _manifest["data"] = json.load(f)
            _manifest["mtime"] = mtime
        except (OSError, ValueError):
            return {"version": None, "platforms": []}
    data = _manifest["data"]
    files = data.get("files") or {}
    labels = {k: label for k, (label, _) in PLATFORMS.items()}
    if "mac-arm64" not in files:
        labels["mac-x64"] = "Mac"  # the Intel build also runs on Apple-chip Macs (through Rosetta)
    return {
        "version": data.get("version"),
        "platforms": [{"id": k, "label": labels[k], "size": files[k].get("size")} for k in PLATFORMS if k in files],
    }


def _label(url: str) -> str:
    u = urlsplit(url)
    return u._replace(netloc=(u.hostname or "") + (f":{u.port}" if u.port else "")).geturl()


async def connector_view(conn, row: dict) -> dict:
    found = row.pop("found", None) or {}
    labels = {
        r.stream_label
        for r in (
            await conn.execute(text("select stream_label from cameras where connector_id = :c and archived_at is null"), {"c": row["id"]})
        ).all()
    }
    reads = (
        (
            await conn.execute(
                text(
                    "select id, host, status, error, result, created_at, done_at, (login_enc is not null) has_login from connector_jobs "
                    "where connector_id = :c and kind = 'read' and created_at > now() - interval '30 minutes' order by created_at desc limit 10"
                ),
                {"c": row["id"]},
            )
        )
        .mappings()
        .all()
    )
    out_reads = []
    for r in reads:
        res = r["result"] or None
        if res:
            res = res | {"cameras": [c | {"added": _label(c["stream"]) in labels} for c in res.get("cameras", [])]}
            for c in res["cameras"]:
                c.pop("stream", None)
        out_reads.append(dict(r) | {"result": res, "can_add": r["status"] == "done" and r["has_login"]})
    scan_open = (
        await conn.execute(
            text("select 1 from connector_jobs where connector_id = :c and kind = 'scan' and status in ('waiting', 'sent')"),
            {"c": row["id"]},
        )
    ).first()
    return row | {
        "found": {"devices": found.get("devices", []), "networks": found.get("networks", []),
                  "checked_every_address": bool(found.get("checked_every_address"))} if found else None,
        "scanning": bool(row.get("scanning")) or scan_open is not None,
        "reads": out_reads,
        "downloads": downloads(),
    }  # fmt: skip


# --- The connector's side ----------------------------------------------------------------------------------------------


async def take_jobs(conn, connector_id) -> list[dict]:
    """Requests waiting for this connector, marked sent. A read request carries the owner's login (sealed until now)."""
    await conn.execute(
        text(
            "update connector_jobs set login_enc = null where connector_id = :c and login_enc is not null and created_at < now() - make_interval(mins => :m)"
        ),
        {"c": connector_id, "m": LOGIN_MINUTES},
    )
    await conn.execute(
        text(
            "update connector_jobs set status = 'failed', error = 'The connector didn''t answer. Check that its computer is on.', done_at = now() "
            "where connector_id = :c and status in ('waiting', 'sent') and created_at < now() - make_interval(mins => :m)"
        ),
        {"c": connector_id, "m": JOB_TIMEOUT_MINUTES},
    )
    rows = (
        await conn.execute(
            text(
                "update connector_jobs set status = 'sent', sent_at = now() where connector_id = :c and status = 'waiting' returning id, kind, host, login_enc"
            ),
            {"c": connector_id},
        )
    ).all()
    jobs = []
    for r in rows:
        if r.kind == "scan":
            jobs.append({"id": r.id, "type": "scan"})
            continue
        login = json.loads(streams.unseal(r.login_enc) or "{}") if r.login_enc else {}
        jobs.append({"id": r.id, "type": "read", "host": r.host, "login": {"username": login.get("u", ""), "password": login.get("p", "")}})
    return jobs


def _clean_result(result: dict, host: str) -> dict | None:
    """Keep only what the page needs, and only stream addresses on the device that was asked, with no login in them."""
    cams = []
    for c in (result.get("cameras") or [])[:64]:
        try:
            number = int(c.get("number"))
            stream = str(c.get("stream") or "")
            u = urlsplit(stream)
        except (TypeError, ValueError):
            continue
        if not (1 <= number <= 256) or u.scheme != "rtsp" or u.hostname != host or u.username or u.password or len(stream) > 300:
            continue
        cams.append({"number": number, "name": str(c.get("name") or f"Camera {number}")[:60].strip() or f"Camera {number}",
                     "online": bool(c.get("online", True)), "stream": stream})  # fmt: skip
    if not cams:
        return None
    return {"model": str(result.get("model") or "")[:100], "name": str(result.get("name") or "")[:100], "cameras": cams,
            "rtsp_open": bool(result.get("rtsp_open", True))}  # fmt: skip


async def record_beat(conn, c, body: ConnectorBeatIn) -> bool:
    """Store a check-in. True when something the page shows has changed (so open pages refresh)."""
    prev = (
        await conn.execute(
            text("select last_seen_at, scanning, now() - last_seen_at > interval '90 seconds' stale from site_connectors where id = :c"),
            {"c": c.id},
        )
    ).first()
    found = body.found.model_dump() if body.found else None
    await conn.execute(
        text(
            "update site_connectors set last_seen_at = now(), version = :v, platform = :p, scanning = :s, "
            "found = coalesce(cast(:f as jsonb), found), found_at = case when :f is null then found_at else now() end where id = :c"
        ),
        {"v": body.version, "p": body.platform, "s": body.scanning, "f": json.dumps(found) if found else None, "c": c.id},
    )
    changed = found is not None or prev is None or prev.last_seen_at is None or bool(prev.stale) or prev.scanning != body.scanning
    for cam in body.cameras:
        detail = {"relaying": "Relaying to the cloud", "connecting": "Connecting", "failed": "Relay failed"}[cam.status]
        r = await conn.execute(
            text("update cameras set relay_status = :s where id = :id and connector_id = :c and relay_status is distinct from :s"),
            {"s": (f"{detail}: {cam.detail}" if cam.detail else detail)[:200], "id": cam.id, "c": c.id},
        )
        changed = changed or r.rowcount > 0
    for res in body.results:
        job = (
            await conn.execute(
                text("select kind, host from connector_jobs where id = :j and connector_id = :c and status = 'sent'"),
                {"j": res.id, "c": c.id},
            )
        ).first()
        if job is None:
            continue
        clean = _clean_result(res.result or {}, job.host) if res.ok and job.kind == "read" else None
        ok = res.ok and (clean is not None or job.kind == "scan")
        error = None if ok else (res.error or "No cameras came back from that device.")[:300]
        await conn.execute(
            text(
                "update connector_jobs set status = :s, result = cast(:r as jsonb), error = :e, done_at = now(), "
                "login_enc = case when :s = 'done' then login_enc else null end where id = :j"
            ),  # fmt: skip
            {"s": "done" if ok else "failed", "r": json.dumps(clean) if clean else None, "e": error, "j": res.id},
        )
        changed = True
    return changed


# --- The owner's side ---------------------------------------------------------------------------------------------------


async def _connector(conn, connector_id: uuid.UUID, paired: bool = True):
    r = (
        await conn.execute(
            text(
                "select id, name, found, token_hash is not null paired from site_connectors where id = :c and revoked_at is null for update"
            ),
            {"c": connector_id},
        )
    ).first()
    if r is None:
        raise ApiError(404, "not_found", "Connector not found.")
    if paired and not r.paired:
        raise ApiError(409, "not_paired", "This connector hasn't been opened on the restaurant's computer yet.")
    return r


async def _watch(conn, connector_id) -> None:
    await conn.execute(text("update site_connectors set watch_until = now() + interval '20 minutes' where id = :c"), {"c": connector_id})


@router.post("/vision/connectors/{connector_id}/scan")
async def scan(connector_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Ask the connector to search its network again (every address this time)."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await _connector(conn, connector_id)
        if not (
            await conn.execute(
                text("select 1 from connector_jobs where connector_id = :c and kind = 'scan' and status in ('waiting', 'sent')"),
                {"c": connector_id},
            )
        ).first():
            await conn.execute(
                text("insert into connector_jobs (tenant_id, connector_id, kind, created_by) values (:t, :c, 'scan', :u)"),
                {"t": tid, "c": connector_id, "u": p.user_id},
            )
        await _watch(conn, connector_id)
        await emit(conn, tid, "vision", None)
        return await media._cameras_payload(conn, p)


@router.post("/vision/connectors/{connector_id}/read")
async def read_device(connector_id: uuid.UUID, body: ReadDeviceIn, p: Principal = Depends(current_principal)):
    """Ask the connector to read one found device's camera list with this login (one attempt on the device)."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        x = await _connector(conn, connector_id)
        hosts = {d.get("host") for d in ((x.found or {}).get("devices") or [])}
        if body.host not in hosts:
            raise ApiError(
                422, "validation_error", "Some fields need attention.", {"host": "This connector hasn't found that device. Search again."}
            )
        recent = (
            await conn.execute(
                text(
                    "select count(*) from connector_jobs where connector_id = :c and kind = 'read' and created_at > now() - interval '10 minutes'"
                ),
                {"c": connector_id},
            )
        ).scalar_one()
        if recent >= READS_PER_10_MIN:
            raise ApiError(429, "rate_limited", "That's a lot of tries. Wait a few minutes, so the recorder doesn't lock the account.")
        await conn.execute(
            text(
                "update connector_jobs set status = 'failed', error = 'Replaced by a newer try.', login_enc = null, done_at = now() "
                "where connector_id = :c and kind = 'read' and host = :h and status in ('waiting', 'done')"
            ),  # fmt: skip
            {"c": connector_id, "h": body.host},
        )
        job = (
            await conn.execute(
                text(
                    "insert into connector_jobs (tenant_id, connector_id, kind, host, login_enc, created_by) values (:t, :c, 'read', :h, :l, :u) returning id"
                ),
                {
                    "t": tid,
                    "c": connector_id,
                    "h": body.host,
                    "l": streams.seal(json.dumps({"u": body.username, "p": body.password})),
                    "u": p.user_id,
                },
            )
        ).scalar_one()
        await _watch(conn, connector_id)
        await audit(conn, tid, p.user_id, "connector.read_requested", str(connector_id), {"host": body.host})  # never the login
        await emit(conn, tid, "vision", None)
        return await media._cameras_payload(conn, p) | {"job_id": job}


async def _insert_cameras(conn, tid, connector_id, user_id, login: dict, items: list[tuple[str, str, uuid.UUID | None]]) -> int:
    """Add cameras from a device the connector read. The login goes into each camera's sealed address. Returns how many."""
    from .cameras import MAX_CAMERAS, _section_ok

    # The connector's own branch: it is the computer at that restaurant.
    outlet = (await conn.execute(text("select outlet_id from site_connectors where id = :c"), {"c": connector_id})).scalar_one()
    have = {
        r.stream_label
        for r in (
            await conn.execute(
                text("select stream_label from cameras where connector_id = :c and archived_at is null"), {"c": connector_id}
            )
        ).all()
    }
    count = (
        await conn.execute(text("select count(*) from cameras where outlet_id = :o and archived_at is null"), {"o": outlet})
    ).scalar_one()
    added = 0
    for name, stream, section_id in items:
        await _section_ok(conn, section_id)
        u = urlsplit(stream)
        url = u._replace(
            netloc=f"{quote(login['u'], safe='')}:{quote(login['p'], safe='')}@{u.hostname}" + (f":{u.port}" if u.port else "")
        ).geturl()
        label = await streams.validate("rtsp", "onsite", url)
        if label in have:
            continue
        if count >= MAX_CAMERAS:
            raise ApiError(409, "too_many", f"An outlet can have up to {MAX_CAMERAS} cameras.")
        cid = (
            await conn.execute(
                text(
                    "insert into cameras (tenant_id, outlet_id, section_id, name, source_kind, network, stream_enc, stream_label, modules, connector_id) "
                    "values (:t, :o, :s, :n, 'connector', 'onsite', :enc, :label, :m, :conn) returning id"
                ),
                {"t": tid, "o": outlet, "s": section_id, "n": name, "enc": streams.seal(url), "label": label,
                 "m": ["occupancy", "raised_hand"], "conn": connector_id},
            )
        ).scalar_one()  # fmt: skip
        await audit(conn, tid, user_id, "camera.added", str(cid), {"name": name, "source": label, "via": "connector"})
        have.add(label)
        count += 1
        added += 1
    if added:
        await conn.execute(
            text("update onboarding_steps set status = 'done', updated_at = now() where step = 'cameras' and status <> 'done'")
        )
    return added


@router.post("/vision/connectors/{connector_id}/add")
async def add_found(connector_id: uuid.UUID, body: AddFoundIn, p: Principal = Depends(current_principal)):
    """Add the ticked cameras from a device the connector read with the login typed here."""
    tid = p.require_role(*MANAGERS)
    async with tx(tid, p.user_id) as conn:
        await _connector(conn, connector_id)
        job = (
            await conn.execute(
                text(
                    "select id, host, result, login_enc from connector_jobs where id = :j and connector_id = :c and kind = 'read' and status = 'done' for update"
                ),
                {"j": body.job_id, "c": connector_id},
            )
        ).first()
        login = json.loads(streams.unseal(job.login_enc) or "{}") if job and job.login_enc else None
        if job is None or not login:
            raise ApiError(409, "login_needed", "Type the device's login again, then add the cameras.")
        streams_by_number = {c["number"]: c["stream"] for c in (job.result or {}).get("cameras", [])}
        items = []
        for cam in body.cameras:
            if cam.number not in streams_by_number:
                raise ApiError(
                    422, "validation_error", "Some fields need attention.", {"cameras": f"Camera {cam.number} isn't on that device."}
                )
            items.append((cam.name, streams_by_number[cam.number], cam.section_id))
        added = await _insert_cameras(conn, tid, connector_id, p.user_id, login, items)
        # The login now lives only inside each camera's sealed address.
        await conn.execute(text("update connector_jobs set status = 'added', login_enc = null where id = :j"), {"j": job.id})
        await _watch(conn, connector_id)
        await emit(conn, tid, "vision", None)
        return await media._cameras_payload(conn, p) | {"added": added}


@router.post("/connector/cameras")
async def connector_adds_cameras(body: ConnectorAddIn, c: media.Connector = Depends(media.current_connector)):
    """Cameras added on the connector's own page (on the restaurant's computer, with the login typed there).

    Only for a device the connector found on its own network, and only stream addresses on that device without a login
    in them; the login goes into each camera's sealed address, as when it is typed in DineCaptain.
    """
    async with tx(c.tenant_id) as conn:
        x = (await conn.execute(text("select found from site_connectors where id = :c for update"), {"c": c.id})).first()
        if body.host not in {d.get("host") for d in ((x.found if x else None) or {}).get("devices", [])}:
            raise ApiError(422, "validation_error", "This connector hasn't reported that device. Search again.")
        clean = _clean_result({"cameras": [cam.model_dump() for cam in body.cameras]}, body.host)
        if clean is None or len(clean["cameras"]) != len(body.cameras):
            raise ApiError(422, "validation_error", "A camera address isn't on that device.")
        items = [(cam["name"], cam["stream"], None) for cam in clean["cameras"]]
        added = await _insert_cameras(conn, c.tenant_id, c.id, None, {"u": body.username, "p": body.password}, items)
        await emit(conn, c.tenant_id, "vision", None)
    return {"added": added}


def _mac_zip(src: str, code: str) -> tempfile.SpooledTemporaryFile:
    """The Mac app with the pairing code in its folder name (the app reads it from there). Contents untouched."""
    out = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115 - returned to the caller, closed after sending
    new_root = f"DineCaptain Connector {code}.app"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for info in zin.infolist():
            name = new_root + info.filename[len(MAC_APP) :] if info.filename.startswith(MAC_APP) else info.filename
            zi = zipfile.ZipInfo(name, date_time=info.date_time)
            zi.external_attr, zi.create_system = info.external_attr, info.create_system
            link = (info.external_attr >> 16) & 0o170000 == 0o120000
            zi.compress_type = zipfile.ZIP_STORED if link or info.is_dir() else zipfile.ZIP_DEFLATED
            zout.writestr(zi, zin.read(info), compresslevel=1)
    out.seek(0)
    return out


@router.get("/vision/connectors/{connector_id}/download/{platform}")
async def download(connector_id: uuid.UUID, platform: str, p: Principal = Depends(current_principal)):
    """The connector for this computer, with its one-time pairing code in the file name."""
    tid = p.require_role(*MANAGERS)
    if platform not in PLATFORMS:
        raise ApiError(404, "not_found", "No download for that computer.")
    downloads()  # refresh the manifest
    entry = (_manifest["data"].get("files") or {}).get(platform)
    path = os.path.join(get_settings().connector_downloads_dir, os.path.basename(entry["file"])) if entry else ""
    if not entry or not os.path.isfile(path):
        raise ApiError(404, "not_published", "The connector download isn't published on this installation yet.")
    async with tx(tid, p.user_id) as conn:
        await _connector(conn, connector_id, paired=False)
        code = await media.current_code(conn, connector_id)
        await audit(conn, tid, p.user_id, "connector.downloaded", str(connector_id), {"platform": platform})
        await emit(conn, tid, "vision", None)
    name = f"DineCaptain-Connector-{code}{PLATFORMS[platform][1]}"
    headers = {"content-disposition": f'attachment; filename="{name}"', "cache-control": "no-store", "x-content-type-options": "nosniff"}
    if platform.startswith("mac-"):
        data = await anyio.to_thread.run_sync(_mac_zip, path, code)
        size = data.seek(0, io.SEEK_END)
        data.seek(0)

        def chunks():
            with data:
                while block := data.read(1024 * 1024):
                    yield block

        return StreamingResponse(chunks(), media_type="application/zip", headers=headers | {"content-length": str(size)})

    def file_chunks():
        with open(path, "rb") as f:
            while block := f.read(1024 * 1024):
                yield block

    return StreamingResponse(file_chunks(), media_type="application/octet-stream",
                             headers=headers | {"content-length": str(os.path.getsize(path))})  # fmt: skip
