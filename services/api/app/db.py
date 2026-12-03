import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from .config import get_settings

_engine: AsyncEngine | None = None


def engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_size=10, max_overflow=10, pool_pre_ping=True)
    return _engine


async def dispose() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None


@asynccontextmanager
async def tx(tenant_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None) -> AsyncIterator[AsyncConnection]:
    """One transaction with the tenant context set LOCAL to it.

    Row-level security policies read app.tenant_id, so every tenant-scoped query in this
    transaction can only see and write that tenant's rows, whatever the SQL says.
    """
    async with engine().begin() as conn:
        await conn.execute(
            text("select set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true)"),
            {"t": str(tenant_id) if tenant_id else "", "u": str(user_id) if user_id else ""},
        )
        yield conn
