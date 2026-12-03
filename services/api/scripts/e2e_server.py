"""Start the API against a fresh, migrated database for browser end-to-end tests.

Usage: uv run python scripts/e2e_server.py [port]
Env: TEST_ADMIN_URL (default postgresql://postgres@127.0.0.1:5432/postgres)
"""

import os
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
ADMIN = os.environ.get("TEST_ADMIN_URL", "postgresql://postgres@127.0.0.1:5432/postgres")
DB = "dinecaptain_e2e"
base = ADMIN.rsplit("/", 1)[0]
host = base.split("@")[1]
port = sys.argv[1] if len(sys.argv) > 1 else "8010"

with psycopg.connect(ADMIN, autocommit=True) as c:
    c.execute(f"drop database if exists {DB} with (force)")
    c.execute(f"create database {DB}")
    c.execute((ROOT.parents[1] / "infra/postgres/init.sql").read_text())

env = os.environ | {
    "DC_ENV": "test",
    "DC_DATABASE_URL": f"postgresql+asyncpg://dc_app:dc_app@{host}/{DB}",
    "DC_MIGRATION_DATABASE_URL": base.replace("postgresql://", "postgresql+psycopg://") + f"/{DB}",
    "DC_RATE_LIMIT_ENABLED": "false",
    "DC_OUTBOX_WORKER": "false",
    "DC_PUBLIC_APP_URL": "http://localhost:4174",
    "DC_EDGE_HOSTNAME": "edge.dinecaptain.test",
    "DC_EDGE_IPS": '["203.0.113.10"]',
}
subprocess.run(["alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)  # noqa: S603,S607
os.execvpe("uvicorn", ["uvicorn", "app.main:app", "--port", port, "--no-access-log"], env)  # noqa: S606,S607
