"""Tests run against a real Postgres (dinecaptain_test), migrated from scratch, with the API connected as dc_app."""

import os
import subprocess
import uuid
from pathlib import Path

import psycopg
import pytest

ADMIN = os.environ.get("TEST_ADMIN_URL", "postgresql://postgres@127.0.0.1:5432/postgres")
DB = "dinecaptain_test"
HOST = ADMIN.rsplit("/", 1)[0].split("@")[1]
os.environ.update(
    {
        "DC_ENV": "test",
        "DC_DATABASE_URL": f"postgresql+asyncpg://dc_app:dc_app@{HOST}/{DB}",
        "DC_MIGRATION_DATABASE_URL": ADMIN.replace("postgresql://", "postgresql+psycopg://").rsplit("/", 1)[0] + f"/{DB}",
        "DC_RATE_LIMIT_ENABLED": "false",
        "DC_OUTBOX_WORKER": "false",
        "DC_SCHEDULER": "false",
        "DC_PUBLIC_APP_URL": "http://app.test",
    }
)
ROOT = Path(__file__).resolve().parents[1]


def pytest_sessionstart(session):
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"drop database if exists {DB} with (force)")
        c.execute(f"create database {DB}")
        c.execute((ROOT.parents[1] / "infra/postgres/init.sql").read_text())
    subprocess.run(["alembic", "upgrade", "head"], cwd=ROOT, check=True, env=os.environ.copy())


import httpx  # noqa: E402

from app.main import create_app  # noqa: E402
from app.security import token_hash  # noqa: E402,F401


class Client(httpx.AsyncClient):
    """Behaves like the web app: sends cookies and echoes the CSRF cookie as a header on writes."""

    async def request(self, method, url, **kw):
        csrf = self.cookies.get("dc_csrf")
        if csrf and method.upper() in {"POST", "PATCH", "PUT", "DELETE"}:
            headers = dict(kw.get("headers") or {})
            headers.setdefault("x-csrf-token", csrf)
            kw["headers"] = headers
        return await super().request(method, url, **kw)


@pytest.fixture(scope="session")
def app():
    return create_app()


@pytest.fixture
def client(app):
    return Client(transport=httpx.ASGITransport(app=app), base_url="http://api.test")


@pytest.fixture
def new_client(app):
    return lambda: Client(transport=httpx.ASGITransport(app=app), base_url="http://api.test")


PASSWORD = "Tandoor-Nights-42"


def uniq(prefix="u") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


async def signup(c: Client, **over) -> dict:
    tag = uniq()
    body = {
        "full_name": "Asha Rao",
        "email": f"{tag}@example.com",
        "password": PASSWORD,
        "restaurant_name": f"Spice Route {tag}",
        "accept_terms": True,
    } | over
    r = await c.post("/api/v1/auth/signup", json=body)
    assert r.status_code == 201, r.text
    return r.json() | {"_email": body["email"]}


def admin_sql(sql: str, *args):
    with psycopg.connect(ADMIN.rsplit("/", 1)[0] + f"/{DB}", autocommit=True) as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else None


def app_sql(sql: str, tenant: str | None = None, *args):
    """Run SQL exactly as the API role does, with an optional tenant context."""
    with psycopg.connect(f"postgresql://dc_app:dc_app@{HOST}/{DB}") as c:
        c.execute("select set_config('app.tenant_id', %s, true)", (tenant or "",))
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else None
