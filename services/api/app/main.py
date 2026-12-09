import asyncio
import contextlib
import logging
import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from . import health, live, mail, messaging
from . import push as webpush
from .config import get_settings
from .db import dispose, tx
from .deps import UNSAFE
from .errors import ApiError, api_error_handler, validation_handler
from .events import hub
from .routers import (
    admin,
    auth,
    billing,
    cameras,
    connectors,
    domains,
    floor,
    growthops,
    guest,
    incidents,
    inventory,
    kds,
    media,
    members,
    menu,
    offers,
    operator,
    ops,
    payments,
    push,
    qrkit,
    reception,
    shifts,
    staff,
    takeaway,
    workspace,
)

VERSION = "0.1.0"

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
)
log = structlog.get_logger("api")


async def scheduler(stop: asyncio.Event) -> None:
    """Escalates unanswered tasks and re-checks domains waiting for DNS. Safe to run in every API process: rows are claimed with SKIP LOCKED."""
    tick = 0
    while not stop.is_set():
        try:
            await live.run_escalations()
        except Exception as e:  # noqa: BLE001 - a database blip must not kill the loop
            log.warning("escalation_tick_failed", error=type(e).__name__)
        if tick % 6 == 3:  # about every 30 seconds: dishes running late
            try:
                await live.run_late_food()
            except Exception as e:  # noqa: BLE001
                log.warning("late_food_tick_failed", error=type(e).__name__)
        try:
            await webpush.drain()
        except Exception as e:  # noqa: BLE001 - push is a convenience; never let it stop escalations
            log.warning("push_tick_failed", error=type(e).__name__)
        tick += 1
        if tick % 120 == 30:  # about every 10 minutes: disk and load
            try:
                await health.check()
            except Exception as e:  # noqa: BLE001
                log.warning("health_tick_failed", error=type(e).__name__)
        if tick % 12 == 6:  # about once a minute: WhatsApp campaigns, automations and sending
            try:
                await messaging.tick()
            except Exception as e:  # noqa: BLE001
                log.warning("messaging_tick_failed", error=type(e).__name__)
        if tick % 12 == 0 and get_settings().edge_hostname:  # about once a minute: domains waiting for DNS
            try:
                await domains.recheck_pending()
            except Exception as e:  # noqa: BLE001
                log.warning("domain_recheck_tick_failed", error=type(e).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), 5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    stop = asyncio.Event()
    jobs = [asyncio.create_task(hub.run(stop))]
    if s.outbox_worker:
        jobs.append(asyncio.create_task(mail.worker(stop)))
    if s.scheduler:
        jobs.append(asyncio.create_task(scheduler(stop)))
    yield
    stop.set()
    await asyncio.gather(*jobs, return_exceptions=True)
    await dispose()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="DineCaptain API",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None if s.is_prod else "/api/docs",
        openapi_url=None if s.is_prod else "/api/openapi.json",
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = rid[:64]
        structlog.contextvars.bind_contextvars(request_id=request.state.request_id)
        # Writes must be JSON: a cross-site HTML form can't send that without a CORS preflight.
        # One exception: site connectors post camera pictures as JPEG, with a bearer token (no cookies, so no CSRF risk).
        picture = request.url.path.startswith("/api/v1/connector/frames/") and request.headers.get("content-type", "") == "image/jpeg"
        if request.method in UNSAFE and request.headers.get("content-length", "0") != "0" and not picture:
            if not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse(
                    {
                        "error": {
                            "code": "unsupported_media_type",
                            "message": "Send JSON.",
                            "fields": {},
                            "request_id": request.state.request_id,
                        }
                    },
                    status_code=415,
                )
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        response.headers["x-request-id"] = request.state.request_id
        # Everything is private and uncached, except public assets that say otherwise (restaurant logos).
        if not request.url.path.startswith(("/api/v1/public/logo/", "/api/v1/public/dish/")):
            response.headers["cache-control"] = "no-store"
        response.headers["x-content-type-options"] = "nosniff"
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            ms=round((time.perf_counter() - start) * 1000, 1),
            request_id=request.state.request_id,
        )
        return response

    if s.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=s.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["content-type", "x-csrf-token"],
        )

    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_handler)

    @app.get("/api/health", tags=["ops"])
    async def health():
        try:
            async with tx() as conn:
                await conn.execute(text("select 1"))
            db = "ok"
        except Exception:  # noqa: BLE001
            db = "down"
        return JSONResponse(
            {"status": "ok" if db == "ok" else "degraded", "db": db, "version": VERSION}, status_code=200 if db == "ok" else 503
        )

    if not s.is_prod:

        @app.get("/api/v1/dev/outbox", tags=["dev"])
        async def dev_outbox(to: str | None = None):
            """Local/test only: read queued emails (reset and invite links) without an SMTP server."""
            async with tx() as conn:
                rows = (
                    (
                        await conn.execute(
                            text(
                                "select id, to_email, subject, body_text, kind, created_at from app.email_outbox "
                                "where (cast(:to as text) is null or to_email = :to) order by id desc limit 20"
                            ),
                            {"to": to.lower() if to else None},
                        )
                    )
                    .mappings()
                    .all()
                )
            return [dict(r) for r in rows]

    for r in (
        auth.router,
        workspace.router,
        staff.router,
        floor.router,
        menu.router,
        shifts.router,
        guest.router,
        ops.router,
        kds.router,
        billing.router,
        payments.router,
        operator.router,
        cameras.router,
        domains.router,
        inventory.router,
        qrkit.router,
        members.router,
        takeaway.router,
        offers.router,
        growthops.router,
        media.router,
        connectors.router,
        reception.router,
        incidents.router,
        reception.public,
        menu.public,
        push.router,
        admin.router,
        media.internal,
        domains.internal,
    ):
        app.include_router(r)
    return app


app = create_app()
