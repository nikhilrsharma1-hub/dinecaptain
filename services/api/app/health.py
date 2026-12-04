"""Server health for DineCaptain's own team: disk, load and database size, with a push alert to the platform admins.

An outside uptime monitor is still the only thing that can report the whole server being down; this covers the
problems that build up slowly (disk filling, a server that is overloaded) and can be fixed before they bite.
"""

import json
import os
import shutil
import time

import httpx
import structlog
from sqlalchemy import text

from . import push
from .config import get_settings
from .db import tx

log = structlog.get_logger("health")
STARTED = time.time()
DISK_ALERT = 85  # percent used
QUIET = 6 * 3600  # at most one alert of each kind in this many seconds
_last: dict[str, float] = {}


async def snapshot() -> dict:
    disk = shutil.disk_usage("/")
    cpus = os.cpu_count() or 1
    load1, load5, _ = os.getloadavg()
    async with tx() as conn:
        db_bytes = (await conn.execute(text("select pg_database_size(current_database())"))).scalar_one()
    return {
        "disk_used_pct": round(disk.used / disk.total * 100, 1),
        "disk_free_gb": round(disk.free / 1e9, 1),
        "load_1m": round(load1, 2),
        "load_5m": round(load5, 2),
        "cpus": cpus,
        "db_mb": round(db_bytes / 1e6, 1),
        "api_up_minutes": int((time.time() - STARTED) // 60),
        "alerts_to": len([e for e in get_settings().platform_admins.split(",") if e.strip()]),
        "push": push.enabled(),
    }


def problems(s: dict) -> dict[str, str]:
    out = {}
    if s["disk_used_pct"] >= DISK_ALERT:
        out["disk"] = f"Server disk is {s['disk_used_pct']}% full ({s['disk_free_gb']} GB free)."
    if s["load_5m"] > s["cpus"] * 1.5:
        out["load"] = f"Server is overloaded: load {s['load_5m']} on {s['cpus']} CPUs for 5 minutes."
    return out


async def check() -> int:
    """Run from the scheduler. Sends a push to every platform admin device for each new problem."""
    s = get_settings()
    emails = [e.strip().lower() for e in s.platform_admins.split(",") if e.strip()]
    found = problems(await snapshot())
    now = time.time()
    fresh = {k: v for k, v in found.items() if now - _last.get(k, 0) > QUIET}
    if not fresh or not emails or not push.enabled():
        if fresh:
            log.warning("health_problem", problems=list(fresh.values()))
        return 0
    async with tx() as conn:
        subs = (await conn.execute(text("select * from app.admin_push_targets(:e)"), {"e": emails})).all()
    sent = 0
    async with httpx.AsyncClient(timeout=6, follow_redirects=False, trust_env=False) as client:
        for kind, msg in fresh.items():
            _last[kind] = now
            log.warning("health_problem", problem=msg)
            message = json.dumps({"title": "DineCaptain server", "body": msg, "url": "/admin", "tag": f"health-{kind}"}).encode()
            for sub in subs:
                if await push._send(client, sub, message) == "ok":
                    sent += 1
    return sent
