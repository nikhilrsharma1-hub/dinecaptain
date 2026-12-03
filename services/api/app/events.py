"""Realtime fan-out.

Every write that changes live state calls `emit` inside its transaction. Postgres delivers the
notification only if that transaction commits, to one listener connection per API process, which
hands it to the open event streams of that restaurant. Streams carry no data, only "something
changed" hints: the client refetches through the normal, authorised endpoints.
"""

import asyncio
import contextlib
import json
import time
import uuid

import asyncpg
import structlog
from fastapi import Request
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from .config import get_settings

log = structlog.get_logger("events")
CHANNEL = "dc_events"
STREAM_MAX_S = 30 * 60  # streams end after this; the browser reconnects and is authorised again
PING_S = 15


async def emit(conn, tenant_id: uuid.UUID, kind: str, session_id: uuid.UUID | None = None) -> None:
    payload = json.dumps({"t": str(tenant_id), "k": kind, "s": str(session_id) if session_id else None})
    await conn.execute(text("select pg_notify(:c, :p)"), {"c": CHANNEL, "p": payload})


class Hub:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = {}

    def subscribe(self, tenant_id: uuid.UUID) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subs.setdefault(str(tenant_id), set()).add(q)
        return q

    def unsubscribe(self, tenant_id: uuid.UUID, q: asyncio.Queue) -> None:
        subs = self._subs.get(str(tenant_id))
        if subs:
            subs.discard(q)
            if not subs:
                self._subs.pop(str(tenant_id), None)

    def publish(self, event: dict) -> None:
        for q in self._subs.get(event.get("t", ""), ()):
            with contextlib.suppress(asyncio.QueueFull):  # a stuck client just misses hints; it resyncs on reconnect
                q.put_nowait(event)

    def resync_all(self) -> None:
        for tenant, subs in self._subs.items():
            for q in subs:
                with contextlib.suppress(asyncio.QueueFull):
                    q.put_nowait({"t": tenant, "k": "resync", "s": None})

    def _on_notify(self, _conn, _pid, _channel, payload: str) -> None:
        try:
            self.publish(json.loads(payload))
        except ValueError:
            log.warning("bad_event_payload")

    async def run(self, stop: asyncio.Event) -> None:
        """Hold one LISTEN connection for the life of the process, reconnecting if it drops."""
        dsn = get_settings().database_url.replace("+asyncpg", "")
        while not stop.is_set():
            conn = None
            try:
                conn = await asyncpg.connect(dsn)
                await conn.add_listener(CHANNEL, self._on_notify)
                self.resync_all()  # anything emitted while we were disconnected was missed
                while not stop.is_set():
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(stop.wait(), 20)
                    await conn.execute("select 1")
            except Exception as e:  # noqa: BLE001 - keep the listener alive whatever the database does
                log.warning("event_listener_reconnecting", error=type(e).__name__)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), 2)
            finally:
                if conn is not None:
                    with contextlib.suppress(Exception):
                        await conn.close(timeout=2)


hub = Hub()


def stream(request: Request, tenant_id: uuid.UUID, session_id: uuid.UUID | None = None) -> StreamingResponse:
    """Server-sent events for one restaurant. A guest stream only hears about its own table and the menu."""
    q = hub.subscribe(tenant_id)
    only = str(session_id) if session_id else None

    async def gen():
        started = time.monotonic()
        try:
            yield "retry: 2000\n\nevent: hello\ndata: {}\n\n"
            while time.monotonic() - started < STREAM_MAX_S:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), PING_S)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if only and ev["k"] not in ("menu", "resync") and ev.get("s") != only:
                    continue
                yield f"data: {json.dumps({'k': ev['k']})}\n\n"
        finally:
            hub.unsubscribe(tenant_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"x-accel-buffering": "no"})
